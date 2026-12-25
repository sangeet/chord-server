# Offline Chord Charts

A self-hosted LAN web app for musicians to analyze local audio files or YouTube links into **interactive chord-over-lyric charts**, separate **vocals vs. instrumental stems**, **force-align lyrics** (including non-English / multilingual tracks), export **vector PDFs**, and control playback from a **tablet while audio plays through your PC speakers**.

Everything runs locally on **CPU** (Linux & macOS).

![Offline Chord Charts Canvas Overview](docs/screenshots/01-canvas-overview.webp)

> **Deep dive:** See **[docs/FEATURES.md](docs/FEATURES.md)** for the full architecture diagram, pipeline breakdown, and illustrated feature walkthrough.

---

## Features

- **Offline Chord & Key Analysis:** Scans a song and calculates its chords and key, with flicker smoothing and walking-bass slash-chord detection.
- **Vocal / Instrument Stem Separation:** Splits a song into separate vocals and instrumental tracks that you can switch between (Full, Vocals, Background) on the fly — great for practising melodic lines or practising an accompaniment with just the vocals.
- **Lyrics Management & Alignment:**
  - Fetch synced lyrics online, paste your own lyrics, or transcribe them automatically from the audio (transcription can contain errors).
  - Align lyrics manually in the Canvas editor, or automatically using the app's alignment models.
- **Canvas:** Edit a song's lyrics and manually align them to the right places with a clean drag-and-drop interface.
- **Sheet:** A clean Ultimate Guitar–style chord sheet with playback and transpose support for playing along with your instrument.
- **PDF Export:** Export the current Sheet view as a PDF for printing or sharing.
- **PC Speaker ↔ Tablet Remote Mode:** Play audio through your computer's speakers (e.g. alongside a piano VST / MIDI rig) while controlling song selection, play/pause, seek, stems, mute, and volume silently from your tablet.
- **Metronome:** Syncs with the playing song using auto-calculated BPM (with rate, beat shift, and timing adjustments remembered per song) or runs independently for practice.

---

## How It Works

1. **Add a song** — Upload an audio file from your computer or paste a YouTube link.
2. **Play with chords right away** — The app saves the track and figures out its chords and key, so it's ready to listen and play along with immediately.
3. **Lyrics & vocal separation** — Any available lyrics are grabbed automatically during import, while the song is quietly split into separate vocals and background music in the background (so you don't have to wait).
4. **Add or refine lyrics** — If a song didn't have lyrics yet (or had the wrong ones), fetch them online, paste your own text, or let the app transcribe them offline straight from the isolated vocals.
5. **Align & compare** — Choose between different alignment styles (or drag any word directly onto the chord where it's sung) until the timing feels right, and switch between saved versions anytime to compare.

---

## Technical Details

- **Chord analysis:** Vendored BTC 170-chord neural model (`btc_engine/`) with flicker smoothing, walking-bass slash-chord detection, and Krumhansl-Schmuckler key estimation.
- **Stem separation:** Vocals-first ONNX MDX-Net (`Kim_Vocal_1.onnx`, ~67 MB, auto-downloaded on first use) outputting cached 96k Opus stems, with zero-hitch `Full | Vox | BG` switching and a Batch Stem Manager queue. Stems are loudness-normalized to the original mix (separate per-stem gains + peak limiter).
- **Metronome & BPM sync:** Offline Web Audio API lookahead scheduler sharing a single `AudioContext` mixer with `<audio>` and stems (`createMediaElementSource()`) for zero stream-latency drift; `scripts/sync_bpms.py` pulls precomputed BPMs from `~/.config/Clementine/semantic_library.json` into song JSONs.
- **Lyrics & alignment:**
  - **Lyrics sources:** embedded metadata, online synced search (`syncedlyrics`), pasted LRC or plain text, or offline Qwen3-ASR transcription (`0.6B` / `1.7B`, optional `requirements-asr.txt`). Devanagari lyrics are automatically romanized before alignment.
  - **With LRC timestamps:** timestamps are first slotted into musical bars as a fast baseline, then **LRC-Anchored Align** uses Meta `MMS_FA` forced alignment within each line window for precise word timing. If acoustic alignment fails, the LRC-based placement is kept.
  - **Without timestamps, or to ignore them:** **Deep Re-Align (Ignore LRC)** runs whole-song `MMS_FA` without relying on timestamps. It uses `vocals.opus` when available, otherwise the full mix; pasted plain text and ASR transcription use this path.
  - **Offline transcription:** Qwen3-ASR runs on `vocals.opus` when stems exist (otherwise the full mix), then automatically chains into Deep Re-Align.
  - **Manual control:** drag words onto beats or edit text in the Canvas, or use **Shift / Anchor Lyrics** to offset all lines or only lines before/after a chosen point.
  - **Saved versions:** LRC-Anchored, Deep, and ASR (`0.6B` / `1.7B`) alignments are stored separately and switchable without overwriting each other.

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

> "Set up and start Offline Chord Charts on this machine following `README.md` and `AGENTS.md`. Make sure `ffmpeg` is installed, create a Python virtual environment (prefer Python 3.11 or 3.12), install `requirements.txt` and `audio-separator` using the `--no-deps` ONNX wheel recipe so `diffq` doesn't fail to compile, run `python3 scripts/download_models.py` to pre-download all models (including `Kim_Vocal_1.onnx` for stem separation and Meta `MMS_FA` for lyric alignment), and start the server with `./start.sh`."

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

# 6. Pre-download ALL models up front: caches Kim_Vocal_1.onnx (~67 MB) for stem
#    separation and Meta MMS_FA for lyric alignment (no mid-session downloads later!)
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
  - `Kim_Vocal_1.onnx` (~67 MB) is pre-cached during setup by `python3 scripts/download_models.py` (or downloads automatically on first stem separation if that step is skipped).
  - Meta `MMS_FA` weights are also pre-cached during setup by `python3 scripts/download_models.py` (or download automatically on first lyric alignment if skipped).

---

## License & Attributions

Released under the [MIT License](LICENSE).

- **BTC Chord Recognition** (`btc_engine/`): vendored; see `btc_engine/LICENSE`.
- **Meta MMS_FA**: downloaded on demand via `torchaudio`.
- **UVR-MDX-Net (`Kim_Vocal_1.onnx`)**: downloaded on demand via `audio-separator`.
