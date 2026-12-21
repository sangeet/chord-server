"""Shared runtime configuration constants for Offline Chord Finder."""

import os

DEFAULT_STEM_MODEL = os.environ.get("CHORD_STEM_MODEL", "UVR-MDX-NET-Voc_FT.onnx")
MODEL_CACHE_DIR = os.environ.get(
    "AUDIO_SEPARATOR_MODEL_DIR",
    os.path.expanduser("~/.cache/audio-separator-models"),
)
