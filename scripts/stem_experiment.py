#!/usr/bin/env python3
"""
Standalone stem-separation experiment harness (no web server / library_manager).

Runs one or more audio-separator models on one or more audio files, saves the
resulting vocal/instrumental stems as FLAC for A/B listening, and records timings
plus an optional vocal-leak metric for instrumental-only windows.

Examples:
    # Quick 30s excerpt of Picture to Burn, current model vs BS-Roformer
    python3 scripts/stem_experiment.py library/audio/e17666af2f19ed0e.opus \
        --models UVR-MDX-NET-Inst_HQ_3.onnx model_bs_roformer_ep_368_sdr_12.9628.ckpt \
        --start 0 --duration 30 --leak-range 0:9

    # Full-song comparison set
    python3 scripts/stem_experiment.py song1.opus song2.mp3 \
        --models model_bs_roformer_ep_368_sdr_12.9628.ckpt

Outputs go to experiments/stem-runs/<song>/<model>/{vocals,instrumental}.flac
and experiments/stem-runs/results.json.
"""

import argparse
import json
import math
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

DEFAULT_MODEL_DIR = os.environ.get(
    "AUDIO_SEPARATOR_MODEL_DIR",
    os.path.expanduser("~/.cache/audio-separator-models"),
)
DEFAULT_MODELS = [
    "UVR-MDX-NET-Inst_HQ_3.onnx",
    "MDX23C-8KFFT-InstVoc_HQ.ckpt",
    "model_bs_roformer_ep_368_sdr_12.9628.ckpt",
]
DEFAULT_OUT = Path(__file__).resolve().parent.parent / "experiments" / "stem-runs"


def slugify(text: str) -> str:
    slug = re.sub(r"[^A-Za-z0-9._-]+", "_", text.strip()).strip("_")
    return slug or "audio"


def friendly_source_name(audio_path: Path) -> str:
    """Use 'title' from a sibling library song JSON when present, else the filename stem."""
    if audio_path.parent.name == "audio":
        sidecar = audio_path.parent.parent / "songs" / f"{audio_path.stem}.json"
        if sidecar.is_file():
            try:
                meta = (json.loads(sidecar.read_text(encoding="utf-8")).get("metadata") or {})
                title = meta.get("title")
                artist = meta.get("artist")
                if title:
                    return slugify(f"{title} - {artist}" if artist else title)[:120]
            except Exception:
                pass
    return slugify(audio_path.stem)[:120]


def classify_stem(path: str) -> str:
    """Return 'vocals' or 'instrumental' based on audio-separator's output filename."""
    base = os.path.basename(path).lower()
    if "(no vocals)" in base or "_no_vocals" in base:
        return "instrumental"
    paren = re.search(r"\((vocals|instrumental|accompaniment)\)", base)
    if paren:
        return "vocals" if paren.group(1) == "vocals" else "instrumental"
    # Fallback for underscore-style names: the stem token precedes the model name,
    # so take the earliest match (model filenames can themselves contain "vocals").
    matches = []
    for token, stem in (
        ("_vocals", "vocals"),
        ("_instrumental", "instrumental"),
        ("_accompaniment", "instrumental"),
    ):
        idx = base.find(token)
        if idx != -1:
            matches.append((idx, stem))
    if matches:
        return min(matches)[1]
    return ""


def prepare_input(source: Path, dest: Path, start: float, duration: float) -> None:
    """Decode/slice input to a clean 44.1 kHz stereo WAV for consistent comparisons."""
    cmd = ["ffmpeg", "-y", "-hide_banner", "-loglevel", "error", "-i", str(source)]
    if start:
        cmd += ["-ss", f"{start:.3f}"]
    if duration:
        cmd += ["-t", f"{duration:.3f}"]
    cmd += ["-ar", "44100", "-ac", "2", "-c:a", "pcm_s16le", str(dest)]
    res = subprocess.run(cmd, capture_output=True, text=True)
    if res.returncode != 0:
        raise RuntimeError(f"ffmpeg input preparation failed: {res.stderr.strip()}")


def encode_flac(wav_path: str, flac_path: Path) -> None:
    tmp_path = flac_path.with_suffix(".tmp.flac")
    cmd = [
        "ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
        "-i", wav_path, "-c:a", "flac", "-compression_level", "5", str(tmp_path),
    ]
    res = subprocess.run(cmd, capture_output=True, text=True)
    if res.returncode != 0:
        if tmp_path.exists():
            tmp_path.unlink()
        raise RuntimeError(f"ffmpeg FLAC encode failed: {res.stderr.strip()}")
    os.replace(tmp_path, flac_path)


def rms(segment) -> float:
    import numpy as np

    if len(segment) == 0:
        return 0.0
    return float(np.sqrt(np.mean(np.square(segment.astype("float64")))))


def vocal_leak_metrics(vocals_wav: str, mix_wav: str, windows) -> dict:
    """Vocal-stem level relative to the original mix in given instrumental-only windows.

    More negative dB = less music/instrument bleed in the vocal stem (better).
    """
    import soundfile as sf

    v, sr = sf.read(vocals_wav, always_2d=True, dtype="float32")
    m, sr_m = sf.read(mix_wav, always_2d=True, dtype="float32")
    if sr != sr_m:
        raise RuntimeError("sample rate mismatch in leak metric")
    v = v.mean(axis=1)
    m = m.mean(axis=1)
    duration = min(len(v), len(m)) / sr
    out = {}
    for start, end in windows:
        end = min(end, duration)
        if end <= start:
            continue
        a, b = int(start * sr), int(end * sr)
        v_rms, m_rms = rms(v[a:b]), rms(m[a:b])
        out[f"{start:g}-{end:g}s"] = round(20 * math.log10((v_rms + 1e-9) / (m_rms + 1e-9)), 2)
    return out


def run_separation(
    source: Path,
    model: str,
    out_root: Path,
    model_dir: Path,
    start: float,
    duration: float,
    leak_ranges,
    skip_existing: bool,
) -> dict:
    from audio_separator.separator import Separator

    source_slug = friendly_source_name(source)
    model_slug = slugify(Path(model).stem)
    out_dir = out_root / source_slug / model_slug
    vocals_out = out_dir / "vocals.flac"
    inst_out = out_dir / "instrumental.flac"

    record = {
        "source": str(source),
        "source_slug": source_slug,
        "model": model,
        "start": start,
        "duration_limit": duration,
        "model_load_sec": None,
        "separate_sec": None,
        "audio_duration_sec": None,
        "realtime_factor": None,
        "leak_db": {},
        "vocals_flac": str(vocals_out),
        "instrumental_flac": str(inst_out),
    }

    if skip_existing and vocals_out.is_file() and inst_out.is_file():
        record["skipped"] = True
        print(f"[skip] {source_slug} / {model} (outputs already exist)")
        return record

    out_dir.mkdir(parents=True, exist_ok=True)
    print(f"\n=== {source_slug} :: {model} ===")
    with tempfile.TemporaryDirectory(prefix="stem-exp-") as tmp:
        tmp_dir = Path(tmp)
        mix_wav = tmp_dir / "input.wav"
        work_dir = tmp_dir / "work"
        work_dir.mkdir()

        t_prep = time.perf_counter()
        prepare_input(source, mix_wav, start, duration)
        record["prepare_input_sec"] = round(time.perf_counter() - t_prep, 2)

        import soundfile as sf
        info = sf.info(str(mix_wav))
        record["audio_duration_sec"] = round(info.frames / info.samplerate, 2)

        t0 = time.perf_counter()
        separator = Separator(
            output_dir=str(work_dir),
            output_format="WAV",
            model_file_dir=str(model_dir),
        )
        separator.load_model(model_filename=model)
        record["model_load_sec"] = round(time.perf_counter() - t0, 2)
        print(f"Model loaded in {record['model_load_sec']}s; separating {record['audio_duration_sec']}s of audio...")

        t1 = time.perf_counter()
        output_files = separator.separate(str(mix_wav))
        sep_sec = time.perf_counter() - t1
        record["separate_sec"] = round(sep_sec, 2)
        record["realtime_factor"] = round(record["audio_duration_sec"] / sep_sec, 2) if sep_sec > 0 else None
        print(f"Separated in {record['separate_sec']}s ({record['realtime_factor']}x realtime)")

        found = {"vocals": None, "instrumental": None}
        for raw in output_files:
            full = raw if os.path.isabs(raw) else str(work_dir / raw)
            if not os.path.isfile(full):
                cand = work_dir / os.path.basename(raw)
                full = str(cand) if cand.is_file() else full
            stem = classify_stem(full)
            if stem:
                found[stem] = full
        if not found["vocals"] or not found["instrumental"]:
            raise RuntimeError(f"Could not classify stem outputs: {output_files}")

        if leak_ranges:
            record["leak_db"] = vocal_leak_metrics(
                found["vocals"], str(mix_wav), leak_ranges
            )
            print("Vocal leak in instrumental windows:", record["leak_db"])

        encode_flac(found["vocals"], vocals_out)
        encode_flac(found["instrumental"], inst_out)
        print(f"Saved: {vocals_out}\n       {inst_out}")

    return record


def parse_leak_ranges(specs):
    ranges = []
    for spec in specs or []:
        for part in spec.split(","):
            part = part.strip()
            if not part:
                continue
            if ":" not in part:
                raise argparse.ArgumentTypeError(f"Leak range must be START:END, got {part!r}")
            a, b = part.split(":", 1)
            ranges.append((float(a), float(b)))
    return ranges


def main() -> int:
    parser = argparse.ArgumentParser(description="Compare audio-separator stem models outside the web app.")
    parser.add_argument("audio", nargs="+", help="Audio file paths to separate")
    parser.add_argument("--models", nargs="+", default=DEFAULT_MODELS, help="audio-separator model filenames")
    parser.add_argument("--out", default=str(DEFAULT_OUT), help="Output directory for stems + results.json")
    parser.add_argument("--model-dir", default=DEFAULT_MODEL_DIR, help="Model cache directory")
    parser.add_argument("--start", type=float, default=0.0, help="Optional excerpt start (seconds)")
    parser.add_argument("--duration", type=float, default=0.0, help="Optional excerpt duration (seconds)")
    parser.add_argument(
        "--leak-range",
        action="append",
        default=[],
        help="Instrumental-only window(s) START:END (seconds) for vocal-leak metric; repeatable/comma-separated",
    )
    parser.add_argument("--skip-existing", action="store_true", help="Skip source/model pairs already saved")
    args = parser.parse_args()

    if not shutil.which("ffmpeg"):
        print("ERROR: ffmpeg is required on PATH.", file=sys.stderr)
        return 2
    leak_ranges = parse_leak_ranges(args.leak_range)
    out_root = Path(args.out).resolve()
    out_root.mkdir(parents=True, exist_ok=True)
    model_dir = Path(args.model_dir).expanduser()
    model_dir.mkdir(parents=True, exist_ok=True)

    results_path = out_root / "results.json"
    records = []
    if results_path.is_file():
        try:
            records = json.loads(results_path.read_text(encoding="utf-8"))
        except Exception:
            records = []

    failures = 0
    for audio in args.audio:
        source = Path(audio).expanduser().resolve()
        if not source.is_file():
            print(f"ERROR: audio not found: {source}", file=sys.stderr)
            failures += 1
            continue
        for model in args.models:
            try:
                rec = run_separation(
                    source, model, out_root, model_dir,
                    args.start, args.duration, leak_ranges, args.skip_existing,
                )
            except Exception as exc:
                failures += 1
                print(f"FAILED {source.name} / {model}: {type(exc).__name__}: {exc}", file=sys.stderr)
                continue
            records = [
                r for r in records
                if not (r.get("source") == rec["source"] and r.get("model") == rec["model"]
                        and r.get("start") == rec["start"] and r.get("duration_limit") == rec["duration_limit"])
            ]
            records.append(rec)
            results_path.write_text(json.dumps(records, indent=2), encoding="utf-8")

    if records:
        print("\n=== Summary ===")
        for r in records:
            leak = ", ".join(f"{k}: {v} dB" for k, v in (r.get("leak_db") or {}).items())
            print(
                f"{r.get('source_slug', '')[:36]:36} | {Path(r.get('model', '')).stem[:38]:38} | "
                f"{r.get('separate_sec', '?')}s sep ({r.get('realtime_factor', '?')}x) | "
                f"load {r.get('model_load_sec', '?')}s | {leak}"
            )
    print(f"\nResults JSON: {results_path}")
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
