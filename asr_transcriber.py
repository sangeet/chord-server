"""
Optional Offline Lyric Transcription via Qwen3-ASR (0.6B / 1.7B).

Designed as a fallback when synced lyrics aren't available online.
- Prefers isolated vocal stem (library/stems/<song_id>/vocals.opus) when present.
- Automatically romanizes Devanagari output to readable Hinglish so lyrics are
  universally readable and ready for Meta MMS_FA Deep Align.
- Models are NOT bundled or pre-downloaded during default setup; the UI warns
  users of the exact download size before fetching a model for the first time.
"""

import gc
import os
import subprocess
import tempfile
import threading
import time
from typing import Dict, Optional

import numpy as np
import soundfile as sf

import library_manager as lm
import lyrics_transcriber as lt

ASR_MODELS: Dict[str, Dict] = {
    "0.6b": {
        "repo_id": "Qwen/Qwen3-ASR-0.6B-hf",
        "label": "Compact / Fast (0.6B)",
        "size_label": "~1.6 GB",
        "note": "Faster than realtime on CPU (~3 min/song). Good English & Hinglish drafts.",
    },
    "1.7b": {
        "repo_id": "Qwen/Qwen3-ASR-1.7B-hf",
        "label": "Higher Accuracy (1.7B)",
        "size_label": "~4.1 GB",
        "note": "Noticeably better English (~11% WER) and Hindi phrasing (~4.5–7.5 min/song on CPU).",
    },
}

_lock = threading.Lock()
_jobs: Dict[str, Dict] = {}


def _hf_cache_dir() -> str:
    return os.environ.get(
        "HF_HOME",
        os.path.join(os.path.expanduser("~"), ".cache", "huggingface"),
    )


def is_model_cached(model_key: str) -> bool:
    info = ASR_MODELS.get(model_key)
    if not info:
        return False
    slug = "models--" + info["repo_id"].replace("/", "--")
    snaps_dir = os.path.join(_hf_cache_dir(), "hub", slug, "snapshots")
    if not os.path.isdir(snaps_dir):
        return False
    for snap in os.listdir(snaps_dir):
        p = os.path.join(snaps_dir, snap, "model.safetensors")
        if os.path.exists(p) and os.path.getsize(p) > 50_000_000:
            return True
    return False


def list_models_status() -> list[Dict]:
    return [
        {
            "key": k,
            "repo_id": v["repo_id"],
            "label": v["label"],
            "size_label": v["size_label"],
            "note": v["note"],
            "cached": is_model_cached(k),
        }
        for k, v in ASR_MODELS.items()
    ]


def get_job_status(song_id: str) -> Dict:
    with _lock:
        job = _jobs.get(song_id)
        if not job:
            return {"status": "idle", "song_id": song_id}
        return dict(job)


def _set_job(song_id: str, **updates):
    with _lock:
        cur = _jobs.get(song_id, {"song_id": song_id})
        cur.update(updates)
        _jobs[song_id] = cur


def _load_audio_16k(audio_path: str) -> tuple[np.ndarray, int]:
    with tempfile.NamedTemporaryFile(suffix=".wav", delete=False) as tf:
        wav_path = tf.name
    try:
        subprocess.run(
            ["ffmpeg", "-y", "-i", audio_path, "-ac", "1", "-ar", "16000", wav_path],
            check=True,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        audio, sr = sf.read(wav_path, dtype="float32")
        return audio, sr
    finally:
        if os.path.exists(wav_path):
            os.remove(wav_path)


def _resolve_audio_path(song_id: str) -> tuple[Optional[str], bool]:
    """Prefer isolated vocals.opus if available; fallback to full song audio."""
    stem_vox = os.path.join(lm.LIBRARY_DIR, "stems", song_id, "vocals.opus")
    if os.path.exists(stem_vox):
        return stem_vox, True
    audio_path, _ = lm.get_streamable_audio_path(song_id)
    if audio_path and os.path.exists(audio_path):
        return audio_path, False
    return None, False


def _run_transcribe_job(song_id: str, model_key: str, language: str):
    info = ASR_MODELS[model_key]
    model_id = info["repo_id"]
    cached = is_model_cached(model_key)

    audio_path, used_vocal_stem = _resolve_audio_path(song_id)
    if not audio_path:
        _set_job(song_id, status="error", phase="error", error="Audio file not found for this song.")
        return

    model = None
    processor = None
    try:
        import torch
        from transformers import AutoModelForMultimodalLM, AutoProcessor

        _set_job(
            song_id,
            status="running",
            phase="download" if not cached else "load",
            pct=5,
            used_vocal_stem=used_vocal_stem,
            model_key=model_key,
            message=(
                f"Downloading {info['label']} ({info['size_label']})..."
                if not cached
                else f"Loading {info['label']} on CPU..."
            ),
        )

        processor = AutoProcessor.from_pretrained(model_id)
        model = AutoModelForMultimodalLM.from_pretrained(
            model_id,
            dtype=torch.float32,
            device_map="cpu",
            use_kernels=False,
        )
        model.eval()

        _set_job(song_id, phase="audio", pct=15, message="Preparing 16 kHz audio...")
        audio, sr = _load_audio_16k(audio_path)
        dur = len(audio) / sr if sr else 0.0
        chunk_sec = 30
        chunk_samples = chunk_sec * sr
        chunks = [
            (i / sr, min(dur, (i + chunk_samples) / sr), audio[i : i + chunk_samples])
            for i in range(0, len(audio), chunk_samples)
        ]
        total = max(1, len(chunks))

        lines = []
        t0 = time.time()
        lang_arg = None if (not language or language.lower() == "auto") else language

        for idx, (st, en, seg) in enumerate(chunks, 1):
            rms = float(np.sqrt(np.mean(seg * seg))) if len(seg) else 0.0
            pct = 18 + int((idx - 1) / total * 78)
            if rms < 0.006:
                _set_job(
                    song_id,
                    phase="transcribe",
                    pct=pct,
                    chunk=idx,
                    total_chunks=total,
                    message=f"Skipping silence chunk {idx}/{total} ({st:.0f}–{en:.0f}s)...",
                )
                continue

            _set_job(
                song_id,
                phase="transcribe",
                pct=pct,
                chunk=idx,
                total_chunks=total,
                message=f"Transcribing chunk {idx}/{total} ({st:.0f}–{en:.0f}s){' [vocals]' if used_vocal_stem else ''}...",
            )
            inputs = processor.apply_transcription_request(
                audio=seg,
                sampling_rate=sr,
                language=lang_arg,
            ).to(model.device, model.dtype)
            with torch.no_grad():
                out_ids = model.generate(**inputs, max_new_tokens=256)
            gen_ids = out_ids[:, inputs["input_ids"].shape[1] :]
            text = processor.decode(gen_ids, return_format="transcription_only")[0].strip()

            # Drop pure placeholder "Music." labels from instrumental chunks
            if text and text.lower().strip(".! ") != "music":
                text = lt.romanize_if_devanagari(text)
                lines.append(text)

        elapsed = round(time.time() - t0, 1)
        transcript = "\n".join(lines).strip()
        if not transcript:
            _set_job(song_id, status="error", phase="error", error="No vocals/lyrics detected in audio.")
            return

        _set_job(
            song_id,
            status="done_transcribe",
            phase="transcribed",
            pct=74,
            elapsed_sec=elapsed,
            duration_sec=round(dur, 1),
            used_vocal_stem=used_vocal_stem,
            text=transcript,
            message=f"Transcribed in {elapsed:.1f}s — starting alignment automatically…",
        )
    except ImportError as exc:
        _set_job(
            song_id,
            status="error",
            phase="error",
            error=(
                "Optional dependency missing: install transformers>=5.13.0 and accelerate "
                f"to use offline Qwen3-ASR transcription. ({exc})"
            ),
        )
    except Exception as exc:
        _set_job(song_id, status="error", phase="error", error=str(exc))
    finally:
        del model, processor
        gc.collect()


def start_transcribe(song_id: str, model_key: str = "0.6b", language: str = "auto") -> Dict:
    if model_key not in ASR_MODELS:
        raise ValueError(f"Unknown model '{model_key}'. Choose from: {', '.join(ASR_MODELS)}")
    with _lock:
        existing = _jobs.get(song_id)
        if existing and existing.get("status") == "running":
            return dict(existing)
        _jobs[song_id] = {
            "song_id": song_id,
            "status": "running",
            "phase": "starting",
            "pct": 1,
            "model_key": model_key,
            "message": "Starting offline transcription...",
        }
    t = threading.Thread(
        target=_run_transcribe_job,
        args=(song_id, model_key, language),
        daemon=True,
    )
    t.start()
    return get_job_status(song_id)
