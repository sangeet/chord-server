#!/usr/bin/env python3
"""
Pre-download all runtime ML models for Offline Chord Finder.

Run once during initial setup so the app works reliably offline without
unexpected mid-session downloads or failed fetches:
  1. Verifies bundled BTC chord recognition weights (btc_engine/test/*.pt)
  2. Downloads UVR-MDX-NET-Inst_HQ_3.onnx (~67 MB) for stem separation
  3. Downloads Meta MMS_FA bundle for multilingual lyric forced alignment
"""

import os
import sys

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if BASE_DIR not in sys.path:
    sys.path.insert(0, BASE_DIR)

MODEL_CACHE_DIR = os.environ.get(
    "AUDIO_SEPARATOR_MODEL_DIR",
    os.path.expanduser("~/.cache/audio-separator-models"),
)
DEFAULT_STEM_MODEL = os.environ.get("CHORD_STEM_MODEL", "UVR-MDX-NET-Inst_HQ_3.onnx")


def check_btc_weights() -> bool:
    print("[1/3] Checking bundled BTC chord recognition weights...")
    required = [
        os.path.join(BASE_DIR, "btc_engine", "test", "btc_model_large_voca.pt"),
        os.path.join(BASE_DIR, "btc_engine", "test", "btc_model.pt"),
    ]
    missing = [p for p in required if not os.path.exists(p)]
    if missing:
        print("  ERROR: Missing BTC model weights:")
        for p in missing:
            print(f"    - {p}")
        return False
    print("  OK: BTC weights found locally.")
    return True


def download_stem_model() -> bool:
    print(f"[2/3] Downloading stem separation model ({DEFAULT_STEM_MODEL})...")
    os.makedirs(MODEL_CACHE_DIR, exist_ok=True)
    target = os.path.join(MODEL_CACHE_DIR, DEFAULT_STEM_MODEL)
    if os.path.exists(target) and os.path.getsize(target) > 10_000_000:
        size_mb = os.path.getsize(target) / (1024 * 1024)
        print(f"  OK: Already cached ({size_mb:.1f} MB) at {target}")
        return True
    try:
        from audio_separator.separator import Separator

        sep = Separator(model_file_dir=MODEL_CACHE_DIR)
        sep.load_model(model_filename=DEFAULT_STEM_MODEL)
        print(f"  OK: Cached in {MODEL_CACHE_DIR}")
        return True
    except Exception as exc:
        print(f"  ERROR: Failed to download {DEFAULT_STEM_MODEL}: {exc}")
        return False


def download_mms_fa_model() -> bool:
    print("[3/3] Downloading Meta MMS_FA lyric alignment model...")
    try:
        import torchaudio

        bundle = torchaudio.pipelines.MMS_FA
        _ = bundle.get_model().eval()
        print("  OK: MMS_FA model cached and verified.")
        return True
    except Exception as exc:
        print(f"  ERROR: Failed to download MMS_FA model: {exc}")
        return False


def main() -> int:
    print("=== Offline Chord Finder — Model Pre-Download ===\n")
    ok_btc = check_btc_weights()
    ok_stem = download_stem_model()
    ok_mms = download_mms_fa_model()

    print("\n=== Summary ===")
    print(f"  BTC chords:      {'READY' if ok_btc else 'FAILED'}")
    print(f"  Stem separation: {'READY' if ok_stem else 'FAILED'}")
    print(f"  MMS_FA aligner:  {'READY' if ok_mms else 'FAILED'}")

    if ok_btc and ok_stem and ok_mms:
        print("\nAll models are cached locally. You are ready to run ./start.sh!")
        return 0

    print("\nOne or more models failed to verify. Re-run this script after fixing the error above.")
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
