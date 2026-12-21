"""
Vocal / Instrumental Stem Separation for Offline Chord Finder.

Uses the vocals-first ONNX MDX-Net model (Kim_Vocal_1.onnx) via
audio-separator on CPU (fast & lightweight without requiring CUDA/ROCm).
Stems are cached as 96k Opus files under:
    library/stems/<song_id>/vocals.opus
    library/stems/<song_id>/instrumental.opus
alongside meta.json recording which model produced them.
"""

import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from typing import Dict, Optional

import library_manager as lm
from config import DEFAULT_STEM_MODEL, MODEL_CACHE_DIR

STEMS_DIR = os.path.join(lm.LIBRARY_DIR, "stems")
os.makedirs(STEMS_DIR, exist_ok=True)

DEFAULT_MODEL = DEFAULT_STEM_MODEL

_state_lock = threading.Lock()
_jobs: Dict[str, Dict] = {}

_TQDM_RE = re.compile(
    r"(\d+)%\|[^|]*\|\s*(\d+)/(\d+)\s*\[([^\]<]+)(?:<([^,\]]+))?"
)


def _update_job(song_id: str, **fields) -> None:
    with _state_lock:
        cur = _jobs.get(song_id, {})
        cur.update(fields)
        _jobs[song_id] = cur


def get_song_stems_dir(song_id: str) -> str:
    return os.path.join(STEMS_DIR, song_id)


def get_stem_paths(song_id: str) -> Dict[str, str]:
    song_dir = get_song_stems_dir(song_id)
    return {
        "vocals": os.path.join(song_dir, "vocals.opus"),
        "instrumental": os.path.join(song_dir, "instrumental.opus"),
    }


def get_stem_status(song_id: str) -> Dict:
    state = lm.get_stem_cache_state(song_id)
    has_vocals = state["has_vocals"]
    has_inst = state["has_instrumental"]
    available = state["current"]
    stale = state["has_files"] and not available

    with _state_lock:
        job = dict(_jobs.get(song_id, {}))

    in_progress = bool(job.get("in_progress", False))
    started_at = job.get("started_at")
    elapsed = job.get("elapsed_sec")
    if in_progress and started_at:
        elapsed = round(time.time() - started_at, 1)

    if in_progress:
        stage = job.get("stage") or "Separating..."
        progress = job.get("progress", 0)
    elif available:
        stage = "Ready"
        progress = 100
    elif stale:
        stage = "Stale stems (model changed)"
        progress = 0
    else:
        stage = job.get("stage") if job.get("error") else "Not separated"
        progress = 0

    return {
        "song_id": song_id,
        "available": available,
        "stale": stale,
        "vocals": has_vocals,
        "instrumental": has_inst,
        "vocals_url": f"/api/songs/{song_id}/stems/vocals" if available else None,
        "instrumental_url": f"/api/songs/{song_id}/stems/instrumental" if available else None,
        "in_progress": in_progress,
        "progress": progress,
        "stage": stage,
        "chunk_done": job.get("chunk_done"),
        "chunk_total": job.get("chunk_total"),
        "eta": job.get("eta"),
        "error": job.get("error"),
        "elapsed_sec": elapsed,
        "model": job.get("model") or DEFAULT_MODEL,
        "stored_model": state["stored_model"],
    }


def _transcode_to_opus(input_wav: str, output_opus: str, bitrate: str = "96k", gain: float = 1.0) -> None:
    tmp_out = output_opus + ".tmp.opus"
    filters = []
    if gain and abs(gain - 1.0) > 0.01:
        filters.append(f"volume={gain:.6f}")
        if gain > 1.0:
            # alimiter with a 5 ms attack has a 219-sample lookahead at 44.1 kHz;
            # trim and pad so the stem stays sample-aligned with the original mix.
            filters.append("alimiter=limit=0.90:attack=5:release=50:level=disabled")
            filters.append("atrim=start_sample=219,asetpts=PTS-STARTPTS,apad=pad_len=219")
    cmd = ["ffmpeg", "-y", "-hide_banner", "-loglevel", "error", "-i", input_wav]
    if filters:
        cmd += ["-af", ",".join(filters)]
    cmd += [
        "-c:a", "libopus",
        "-b:a", bitrate,
        "-vbr", "on",
        "-ar", "48000",
        tmp_out,
    ]
    res = subprocess.run(cmd, capture_output=True, text=True)
    if res.returncode != 0:
        if os.path.exists(tmp_out):
            os.remove(tmp_out)
        raise RuntimeError(f"FFmpeg Opus transcode failed: {res.stderr.strip()}")
    os.replace(tmp_out, output_opus)


def _find_source_audio(song_id: str) -> Optional[str]:
    audio_path, _ = lm.get_streamable_audio_path(song_id)
    if audio_path and os.path.exists(audio_path):
        return audio_path
    return None


def _classify_stem_output(path: str) -> str:
    """Return 'vocals' / 'instrumental' from an audio-separator output filename."""
    base = os.path.basename(path).lower()
    if "(no vocals)" in base or "_no_vocals" in base:
        return "instrumental"
    paren = re.search(r"\((vocals|instrumental|accompaniment)\)", base)
    if paren:
        return "vocals" if paren.group(1) == "vocals" else "instrumental"
    matches = []
    for token, stem in (
        ("_vocals", "vocals"),
        ("_instrumental", "instrumental"),
        ("_accompaniment", "instrumental"),
    ):
        idx = base.find(token)
        if idx != -1:
            matches.append((idx, stem))
    return min(matches)[1] if matches else ""


def _prepare_input_wav(source_audio: str, dest_wav: str) -> None:
    """Decode the source to a clean 44.1 kHz stereo 16-bit WAV before separation.

    Feeding compressed audio (e.g. 48 kHz Opus) directly to audio-separator makes
    its MDX instrumental stem pick up inverted vocal residue. Pre-decoding with
    ffmpeg keeps the separation identical to the clean experiment results.
    """
    cmd = [
        "ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
        "-i", source_audio,
        "-ar", "44100", "-ac", "2", "-c:a", "pcm_s16le",
        dest_wav,
    ]
    res = subprocess.run(cmd, capture_output=True, text=True)
    if res.returncode != 0:
        raise RuntimeError(f"FFmpeg input decode failed: {res.stderr.strip()}")


def _compute_stem_gains(mix_wav: str, vocals_wav: str, inst_wav: str):
    """Least-squares gains so that vocal_gain*vocals + inst_gain*inst ≈ mix.

    The separator attenuates vocals and instrumental by different amounts;
    restoring each stem's true scale makes instrumental-only sections match
    the original track's loudness while keeping the stems' balance intact.
    """
    import math
    import numpy as np
    import soundfile as sf

    mix, _ = sf.read(mix_wav, always_2d=True, dtype="float64")
    v, _ = sf.read(vocals_wav, always_2d=True, dtype="float64")
    i, _ = sf.read(inst_wav, always_2d=True, dtype="float64")
    n = min(len(mix), len(v), len(i))
    m = mix[:n].mean(axis=1)
    vv = v[:n].mean(axis=1)
    ii = i[:n].mean(axis=1)
    coef, *_ = np.linalg.lstsq(np.stack([vv, ii], axis=1), m, rcond=None)

    def sane(x: float, fallback: float = 1.0) -> float:
        return x if math.isfinite(x) and 0.05 < x < 5.0 else fallback

    return sane(float(coef[0])), sane(float(coef[1]))


def _run_separation_worker(source_audio: str, song_dir: str, model_name: str) -> None:
    """Entry point executed inside a subprocess so progress can be streamed & RAM reclaimed."""
    from audio_separator.separator import Separator

    os.makedirs(MODEL_CACHE_DIR, exist_ok=True)
    os.makedirs(song_dir, exist_ok=True)

    print("STEM_STAGE:Loading separation model...", flush=True)
    with tempfile.TemporaryDirectory(prefix="stems_") as tmp_dir:
        prepared_wav = os.path.join(tmp_dir, "input.wav")
        out_dir = os.path.join(tmp_dir, "out")
        os.makedirs(out_dir, exist_ok=True)
        separator = Separator(
            output_dir=out_dir,
            output_format="WAV",
            model_file_dir=MODEL_CACHE_DIR,
        )
        separator.load_model(model_filename=model_name)
        _prepare_input_wav(source_audio, prepared_wav)
        print("STEM_STAGE:Separating vocals & background...", flush=True)
        output_files = separator.separate(prepared_wav)

        vocals_wav = None
        inst_wav = None
        for fname in output_files:
            full_p = fname if os.path.isabs(fname) else os.path.join(out_dir, fname)
            stem = _classify_stem_output(full_p)
            if stem == "vocals":
                vocals_wav = full_p
            elif stem == "instrumental":
                inst_wav = full_p

        if not vocals_wav or not inst_wav:
            raise RuntimeError(f"Expected vocals and instrumental outputs, got: {output_files}")

        vocal_gain, inst_gain = _compute_stem_gains(prepared_wav, vocals_wav, inst_wav)
        print("STEM_STAGE:Encoding Opus stems...", flush=True)
        _transcode_to_opus(vocals_wav, os.path.join(song_dir, "vocals.opus"), gain=vocal_gain)
        _transcode_to_opus(inst_wav, os.path.join(song_dir, "instrumental.opus"), gain=inst_gain)
        lm.write_stem_meta(
            os.path.basename(os.path.normpath(song_dir)),
            model_name,
            extra={"gains": {"vocals": round(vocal_gain, 4), "instrumental": round(inst_gain, 4)}},
        )
    print("STEM_STAGE:Done", flush=True)


def separate_song_stems(song_id: str, force: bool = False, model_name: Optional[str] = None) -> Dict:
    """
    Separate a song into vocals.opus and instrumental.opus inside a child process
    while parsing live tqdm progress into _jobs[song_id].
    """
    model_name = model_name or DEFAULT_MODEL

    if not force:
        status = get_stem_status(song_id)
        if status["available"]:
            return status

    source_audio = _find_source_audio(song_id)
    if not source_audio:
        raise FileNotFoundError(f"Audio file not found for song {song_id}")

    t0 = time.time()
    with _state_lock:
        if _jobs.get(song_id, {}).get("in_progress"):
            return get_stem_status(song_id)
        _jobs[song_id] = {
            "in_progress": True,
            "progress": 2,
            "stage": "Starting separation...",
            "chunk_done": None,
            "chunk_total": None,
            "eta": None,
            "error": None,
            "started_at": t0,
            "elapsed_sec": 0.0,
            "model": model_name,
        }

    song_dir = get_song_stems_dir(song_id)
    os.makedirs(song_dir, exist_ok=True)

    env = os.environ.copy()
    env["PYTHONUNBUFFERED"] = "1"
    cmd = [
        sys.executable,
        os.path.abspath(__file__),
        "--worker",
        source_audio,
        song_dir,
        model_name,
    ]

    try:
        proc = subprocess.Popen(
            cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            env=env,
            bufsize=0,
        )

        # Read byte-by-byte / chunks and split on both \r and \n to capture tqdm updates live
        buf = ""
        pass_index = 0
        last_total = None
        tail_lines = []

        assert proc.stdout is not None
        while True:
            ch = proc.stdout.read(256)
            if not ch:
                break
            buf += ch.decode("utf-8", errors="replace")
            parts = re.split(r"[\r\n]+", buf)
            buf = parts.pop()  # keep incomplete tail

            for line in parts:
                s = line.strip()
                if not s:
                    continue
                tail_lines.append(s)
                if len(tail_lines) > 20:
                    tail_lines.pop(0)

                if s.startswith("STEM_STAGE:"):
                    stage_text = s.split("STEM_STAGE:", 1)[1].strip()
                    if "Loading" in stage_text:
                        _update_job(song_id, stage=stage_text, progress=3)
                    elif "Separating" in stage_text:
                        _update_job(song_id, stage=stage_text, progress=5)
                    elif "Encoding" in stage_text:
                        _update_job(song_id, stage=stage_text, progress=96, eta=None)
                    elif "Done" in stage_text:
                        _update_job(song_id, stage="Ready", progress=100, eta=None)
                    continue

                m = _TQDM_RE.search(s)
                if m:
                    pct = int(m.group(1))
                    done = int(m.group(2))
                    total = int(m.group(3))
                    eta_str = (m.group(5) or "").strip() or None
                    if eta_str == "?":
                        eta_str = None

                    # Detect transition from main ONNX pass (e.g. 54 chunks) to post-process pass
                    if last_total is not None and total != last_total and done <= 2:
                        pass_index += 1
                    last_total = total

                    if pass_index == 0:
                        overall = 5 + int(round(pct * 0.85))  # 5%..90%
                        stage = f"Separating stems ({done}/{total})"
                    else:
                        overall = 90 + int(round(pct * 0.05))  # 90%..95%
                        stage = f"Refining stems ({done}/{total})"

                    _update_job(
                        song_id,
                        progress=min(overall, 95),
                        stage=stage,
                        chunk_done=done,
                        chunk_total=total,
                        eta=eta_str,
                    )

        rc = proc.wait()
        if rc != 0:
            err_msg = tail_lines[-1] if tail_lines else f"Worker exited with code {rc}"
            raise RuntimeError(err_msg)

        elapsed = round(time.time() - t0, 1)
        _update_job(
            song_id,
            in_progress=False,
            progress=100,
            stage="Ready",
            eta=None,
            error=None,
            elapsed_sec=elapsed,
        )
        return get_stem_status(song_id)

    except Exception as e:
        _update_job(
            song_id,
            in_progress=False,
            stage="Failed",
            eta=None,
            error=str(e),
            elapsed_sec=round(time.time() - t0, 1),
        )
        raise


def start_separation_background(song_id: str, force: bool = False, model_name: Optional[str] = None) -> Dict:
    """Kick off stem separation in a daemon thread and return current status immediately."""
    if not force:
        status = get_stem_status(song_id)
        if status["available"] or status["in_progress"]:
            return status

    if not _find_source_audio(song_id):
        raise FileNotFoundError(f"Audio file not found for song {song_id}")

    with _state_lock:
        if _jobs.get(song_id, {}).get("in_progress"):
            return get_stem_status(song_id)

    def _runner():
        try:
            separate_song_stems(song_id, force=force, model_name=model_name)
        except Exception as e:
            print(f"❌ Stem separation failed for {song_id}: {e}")

    t = threading.Thread(target=_runner, daemon=True, name=f"stems-{song_id}")
    t.start()
    time.sleep(0.05)
    return get_stem_status(song_id)


def delete_song_stems(song_id: str) -> None:
    song_dir = get_song_stems_dir(song_id)
    if os.path.isdir(song_dir):
        shutil.rmtree(song_dir, ignore_errors=True)
    with _state_lock:
        _jobs.pop(song_id, None)


# ==========================================
# Sequential Batch Separation Queue
# ==========================================
_batch_lock = threading.Lock()
_batch_state: Dict = {
    "running": False,
    "cancel_requested": False,
    "current_song_id": None,
    "queued_ids": [],
    "completed_ids": [],
    "failed": [],
    "total": 0,
    "started_at": None,
}
_batch_thread: Optional[threading.Thread] = None


def _run_batch_worker() -> None:
    global _batch_thread
    while True:
        with _batch_lock:
            if _batch_state["cancel_requested"] or not _batch_state["queued_ids"]:
                _batch_state["running"] = False
                _batch_state["current_song_id"] = None
                _batch_state["queued_ids"] = []
                _batch_thread = None
                return
            next_id = _batch_state["queued_ids"].pop(0)
            _batch_state["current_song_id"] = next_id

        try:
            st = get_stem_status(next_id)
            if not st["available"]:
                separate_song_stems(next_id, force=False)
            with _batch_lock:
                _batch_state["completed_ids"].append(next_id)
        except Exception as e:
            print(f"❌ Batch stem separation failed for {next_id}: {e}")
            with _batch_lock:
                _batch_state["failed"].append({"song_id": next_id, "error": str(e)})
        finally:
            with _batch_lock:
                _batch_state["current_song_id"] = None


def enqueue_batch(song_ids, force: bool = False) -> Dict:
    """Add song IDs to the sequential background stem-separation queue."""
    global _batch_thread
    clean_ids = []
    seen = set()
    for sid in song_ids or []:
        sid = str(sid).strip()
        if not sid or sid in seen:
            continue
        seen.add(sid)
        if not force and get_stem_status(sid)["available"]:
            continue
        if _find_source_audio(sid):
            clean_ids.append(sid)

    with _batch_lock:
        if _batch_state["running"]:
            existing = set(_batch_state["queued_ids"])
            if _batch_state["current_song_id"]:
                existing.add(_batch_state["current_song_id"])
            added = [s for s in clean_ids if s not in existing]
            _batch_state["queued_ids"].extend(added)
            _batch_state["total"] += len(added)
            _batch_state["cancel_requested"] = False
        else:
            _batch_state.update({
                "running": bool(clean_ids),
                "cancel_requested": False,
                "current_song_id": None,
                "queued_ids": list(clean_ids),
                "completed_ids": [],
                "failed": [],
                "total": len(clean_ids),
                "started_at": time.time() if clean_ids else None,
            })
            if clean_ids:
                _batch_thread = threading.Thread(target=_run_batch_worker, daemon=True, name="stems-batch")
                _batch_thread.start()

    return get_batch_status()


def cancel_batch() -> Dict:
    """Stop after the currently running song finishes and clear the remaining queue."""
    with _batch_lock:
        _batch_state["cancel_requested"] = True
        _batch_state["queued_ids"] = []
    return get_batch_status()


def get_batch_status() -> Dict:
    with _batch_lock:
        st = {
            "running": _batch_state["running"],
            "cancel_requested": _batch_state["cancel_requested"],
            "current_song_id": _batch_state["current_song_id"],
            "queued_ids": list(_batch_state["queued_ids"]),
            "completed_ids": list(_batch_state["completed_ids"]),
            "failed": list(_batch_state["failed"]),
            "total": _batch_state["total"],
            "done_count": len(_batch_state["completed_ids"]) + len(_batch_state["failed"]),
            "started_at": _batch_state["started_at"],
        }

    cur_id = st["current_song_id"]
    if cur_id:
        cur_job = get_stem_status(cur_id)
        song_data = lm.get_cached_song(cur_id) or {}
        st["current_title"] = (song_data.get("metadata") or {}).get("title") or cur_id
        st["current_progress"] = cur_job.get("progress", 0)
        st["current_stage"] = cur_job.get("stage", "Separating...")
        st["current_eta"] = cur_job.get("eta")
    else:
        st["current_title"] = None
        st["current_progress"] = 0
        st["current_stage"] = None
        st["current_eta"] = None

    return st


if __name__ == "__main__":
    if len(sys.argv) == 5 and sys.argv[1] == "--worker":
        _run_separation_worker(sys.argv[2], sys.argv[3], sys.argv[4])
    else:
        print("Usage: python3 stem_separator.py --worker <source_audio> <song_dir> <model_name>")
        sys.exit(2)
