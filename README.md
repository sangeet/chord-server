# Offline Chord Finder & Song Library

A self-hosted LAN web app for musicians to analyze local audio files or YouTube links into **interactive chord-over-lyric charts**, separate **vocals vs. instrumental stems**, **force-align lyrics** (including non-English / multilingual tracks), export **vector PDFs**, and control playback from a **tablet while audio plays through your PC speakers**.

Everything runs locally on **CPU** (Linux & macOS).

![Offline Chord Finder Canvas Overview](docs/screenshots/01-canvas-overview.webp)

> **Deep dive:** See **[docs/FEATURES.md](docs/FEATURES.md)** for the full architecture diagram, pipeline breakdown, and illustrated feature walkthrough.

---

## Features

- **Offline Chord & Key Analysis:** Vendored BTC 170-chord neural model (`btc_engine/`) with flicker smoothing, walking-bass slash-chord detection, and Krumhansl-Schmuckler key estimation.
- **Vocal / Instrumental Stem Separation:** Vocals-first ONNX MDX-Net (`Kim_Vocal_1.onnx`, ~67 MB, auto-downloaded on first use) outputting cached 96k Opus stems with instant zero-hitch `Full | Vox | BG` switching and a Batch Stem Manager queue. Stems are loudness-normalized to the original mix (separate per-stem gains + peak limiter) and tagged with the model that produced them, so older-model caches are treated as stale and can be re-separated from the Stems button or Batch Manager.
- **Multilingual Lyric Alignment:**
  - Online synced lyrics search (`syncedlyrics`) + plain-text paste support.
  - **LRC-Anchored** and **Deep Re-Align (Ignore LRC)** using Meta `MMS_FA` forced alignment (prefers `vocals.opus` when stems exist).
  - **Shift / Anchor Lyrics** modal with scoped shifts (`all`, `before`, `after`).
- **Interactive Canvas & Sheet Views:** Drag-to-shift chords, click chords/words to play, 12-key dropdown transpose, Simplify Chords toggle, warm parchment light theme & dark theme, floating mobile/tablet FABs.
- **Direct Vector PDF Export:** Server-side ReportLab PDF matching Sheet view layout (works cleanly on desktop and iOS Safari).
- **PC Speaker ↔ Tablet Remote Mode (`/ws/remote`):** Play audio through your computer's speakers (e.g. alongside a piano VST / MIDI rig) while controlling song selection, play/pause, seek, stems, mute, and volume silently from your tablet.

---

## How It Works

1. **Add a song** — Upload an audio file from your computer or paste a YouTube link.
2. **Play with chords right away** — The app saves the track and figures out its chords and key, so it's ready to listen and play along with immediately.
3. **Lyrics & vocal separation** — Any available lyrics are grabbed automatically during import, while the song is quietly split into separate vocals and background music in the background (so you don't have to wait).
4. **Add or refine lyrics** — If a song didn't have lyrics yet (or had the wrong ones), fetch them online, paste your own text, or let the app transcribe them offline straight from the isolated vocals.
5. **Align & compare** — Choose between different alignment styles (or drag any word directly onto the chord where it's sung) until the timing feels right, and switch between saved versions anytime to compare.

---

## Required System Dependency: `ffmpeg`

**`ffmpeg` is required** for audio decoding, Opus transcoding, YouTube imports, and stem separation. Install it **before** running the app:

- **Ubuntu / Debian:** `sudo apt install ffmpeg`
- **Arch Linux:** `sudo pacman -S ffmpeg`
- **macOS (Homebrew):** `brew install ffmpeg`

Verify with `ffmpeg -version`.

---

## Quick Start (Ask an AI Coding Agent)

If you use an AI coding agent (Antigravity, Claude Code, Codex, Cursor, etc.), you can hand it this repo directly:

> "Set up and start Offline Chord Finder on this machine following `README.md` and `AGENTS.md`. Make sure `ffmpeg` is installed, create a Python virtual environment (prefer Python 3.11 or 3.12), install `requirements.txt` and `audio-separator` using the `--no-deps` ONNX wheel recipe so `diffq` doesn't fail to compile, run `python3 scripts/download_models.py` to pre-download all models, and start the server with `./start.sh`."

---

## Manual Setup (Linux & macOS)

**Recommended Python version:** Python **3.11 or 3.12** (smooth prebuilt wheels on Linux & macOS). Python 3.13/3.14 also work with the `--no-deps` recipe below.

```bash
# 1. Create & activate virtual environment
python3 -m venv .venv
source .venv/bin/activate

# 2. Install CPU PyTorch (optional on macOS; recommended on Linux without CUDA)
pip install --upgrade pip
pip install torch torchaudio --index-url https://download.pytorch.org/whl/cpu

# 3. Install core dependencies
pip install -r requirements.txt

# 4. Install stem separation (ONNX MDX-Net) WITHOUT building diffq
pip install --no-deps audio-separator>=0.40.0

# 5. Optional: offline lyric transcription (Qwen3-ASR, models download on first use)
pip install -r requirements-asr.txt

# 6. Pre-download ALL models up front (no mid-session downloads later!)
python3 scripts/download_models.py

# 7. Start the server (binds to 0.0.0.0:8085 for LAN access)
chmod +x start.sh
./start.sh
```

### Why `--no-deps` for `audio-separator`?
`audio-separator` lists `diffq` as a dependency for Demucs models. `diffq` requires C compilation and Python development headers (`python3-dev`), which often fails on fresh machines or Python 3.13+. This app only uses the **ONNX MDX-Net** model (`Kim_Vocal_1.onnx`), so installing `audio-separator` with `--no-deps` plus the wheel-only packages in `requirements.txt` avoids compiling anything from source.

> **macOS note:** If `soundfile` or `librosa` reports a missing `libsndfile`, install it with `brew install libsndfile`.

### Opening the App
- **On this computer:** `http://localhost:8085`
- **On your tablet / phone (same Wi-Fi):** `http://<your-local-ip>:8085` (shown in the terminal and via `⋮ → Copy WiFi Link`)

---

## Optional: Docker (Linux Self-Hosting)

On Linux, Docker has essentially **0% CPU overhead** and bundles `ffmpeg` automatically. (On macOS, native `venv` + `./start.sh` is recommended for better I/O performance.)

```bash
docker compose up --build -d
```

Songs, audio, and stems persist in `./library`, and downloaded models persist in the `chord_models` Docker volume.

---

## Remote Playback: PC Speaker ↔ Tablet Control

1. On your **PC** (`http://localhost:8085`), open `⋮` → **Use as PC Speaker** (green `Speaker` pill appears in the audio bar).
2. On your **tablet** (`http://<pc-ip>:8085`), open `⋮` → **Remote Control PC** (amber `→ PC` pill appears).
3. Your tablet stays silent while controlling **song loading, play/pause, seek, click-to-play chords/lyrics, `Full | Vox | BG` stems, mute, and volume** on your PC speakers. The tablet's seekbar, chord highlights, and auto-scroll stay synced in real time.

> If your PC browser blocks autoplay on the very first remote Play, click Play once directly in the PC tab to unlock audio output.

---

## Hardware & Performance Notes

- **Chord & key analysis:** Fast on any modern laptop CPU (~seconds per song).
- **Stem separation:** ~1.0× realtime on a modern 16-thread laptop CPU (~3 min for a 3-min song; slower on older CPUs), ~6 MB per song cached as 96k Opus in `library/stems/`.
- **Model downloads:**
  - `btc_engine/` weights (~36 MB) are already included in this repo.
  - `Kim_Vocal_1.onnx` (~67 MB) downloads automatically on first stem separation.
  - Meta `MMS_FA` weights download automatically on first lyric alignment.

---

## License & Attributions

Released under the [MIT License](LICENSE).

- **BTC Chord Recognition** (`btc_engine/`): vendored; see `btc_engine/LICENSE`.
- **Meta MMS_FA**: downloaded on demand via `torchaudio`.
- **UVR-MDX-Net (`Kim_Vocal_1.onnx`)**: downloaded on demand via `audio-separator`.
