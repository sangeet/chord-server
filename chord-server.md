# Offline Chord Finder & Song Library — System Manual & Architecture

A complete, self-hosted web application and CLI daemon for neural chord recognition, timestamped lyric synchronization, and interactive chord-over-lyric chart editing.

The system is managed via the `chord-server` CLI utility located at `~/.local/bin/chord-server`.

---

## 🚀 Quick Start & CLI Controls

You can manage the server daemon from any directory in your terminal:

```bash
# Check status, PID, and live LAN URLs (PC & Tablet)
chord-server status

# Start the server daemon
chord-server start

# Stop the server
chord-server stop

# Restart the server
chord-server restart

# View / follow live server logs
chord-server logs

# Pre-calculate BTC chords, align LRC lyrics & transcode 96k Opus for entire library
chord-server precompute
```

### Automatic Startup on Computer Boot (Optional)
The server integrates with systemd user services:
```bash
# Enable auto-start on login/boot
chord-server enable

# Disable auto-start
chord-server disable
```

---

## 🌐 Network Access & Port Configuration

The server runs on **Port 8085** (moved from 8080 to prevent conflicts with local LLM servers like `llama-server`):

- **Local PC**: [http://localhost:8085](http://localhost:8085)
- **Tablet / Phone on Local Wi-Fi**: `http://<LAN_IP>:8085` (e.g. [http://192.168.1.6:8085](http://192.168.1.6:8085))

---

## 🎨 Interactive Web Canvas & Ultimate Guitar Interface

The front-end (`index.html`) is designed specifically around authentic Ultimate Guitar chord charts and tablet-friendly performance:

1. **Lyrics-First Flow**:
   - Lyrics serve as the main driver; chords are placed directly on top in readable cyan badges (`#38bdf8`).
   - Timestamps and technical measure boxes are hidden to keep the canvas clean and readable.

2. **Harmonic Phrase Compacting**:
   - Consecutive measures sustaining the same chord without new lyrics are collapsed into a single phrase unit. This eliminates redundant ghost boxes and prevents playback highlights from racing ahead of sung vocals.

3. **Active Chord & Word Highlighting**:
   - During audio playback, the currently active chord glows in bright amber (`#f59e0b`) with a golden drop shadow, while the active singing phrase highlights beneath it.

4. **Centered Auto-Scrolling**:
   - As music plays, the canvas smoothly centers the active line in the viewport, ensuring context from previous lines and upcoming chords remain visible.

5. **Double-Click Replay**:
   - Double-clicking any chord badge, lyric word, or bar immediately jumps playback to that exact point and begins playing.

6. **Dual Editing Modes**:
   - **✋ Word Shift Mode (Default)**:
     - Every word becomes an interactive draggable chip.
     - Dragging a word automatically moves that word **and all subsequent words to the right** within that phrase.
     - **Word-Level Insertion**: Hovering over the left or right half of a word displays a green insertion indicator (`drop-before` / `drop-after`), allowing words to be spliced directly before or after specific target words.
   - **✏️ Text Mode**:
     - Direct inline text editing with auto-sizing inputs and debounced auto-save.

7. **Universal Export**:
   - One-click copy/export to **Authentic Ultimate Guitar text format** (chord-over-lyric) and **ChordPro format** (`[C] lyric [G]`).

---

## 🎵 Lyrics Integration: Metadata & SyncedLyrics API

The application supports dual-source timestamped (LRC) lyric alignment:

1. **Embedded Audio Metadata Extraction (Offline)**:
   - When an audio file is uploaded or analyzed, `library_manager.py` checks for pre-existing embedded timestamped lyrics:
     - **MP3**: ID3 `USLT` / `SYLT` frames
     - **FLAC / OGG / Opus**: Vorbis comment `LYRICS`
     - **M4A / MP4**: QuickTime atom `©lyr`
   - If embedded LRC lyrics are found, the song is automatically pre-filled and aligned into musical bars without any external network calls.

2. **Online `syncedlyrics` Integration (`/api/songs/{song_id}/fetch_syncedlyrics`)**:
   - If a song does not have embedded lyrics, clicking the **`🎵 Sync Lyrics`** button queries providers (Musixmatch, NetEase, Megalobiz, Genius) using clean metadata (`Artist - Title`).
   - Fetched timestamped lyrics are aligned into musical bars and saved to disk.

3. **Offline Whisper Transcription & Forced Alignment**:
   - **Auto-Transcribe**: Uses `faster-whisper` (CPU INT8) for fully offline speech-to-text.
   - **Paste Official Lyrics & Align**: Uses acoustic cross-attention matrices to align custom text to audio timestamps.

---

## 🧠 AI / ML Engine: Neural Chord Recognition

1. **BTC Neural Model (Bi-directional Transformer for Chord Recognition)**:
   - Deep neural network with multi-head self-attention.
   - Recognizes **170 chord variations** (Maj, Min, 7th, Maj7, Min7, Dim, Aug, Sus2, Sus4, etc.).
   - Quantized and optimized for CPU inference with zero external cloud dependencies.

2. **Redundant Cross-Bar Suppression**:
   - The analysis engine tracks harmonic state transitions across measure boundaries.
   - If a chord rings out across a bar line (e.g. `A` continuing into the next bar), redundant repetitions like `[A] -> [A, D]` are suppressed to display only the actual harmonic change (`[D]`).

3. **Beat & Tempo Tracking**:
   - `librosa` CQT spectrogram feature extraction with automatic BPM and beat grid tracking.

4. **Zero-Second Instant Caching**:
   - Once a song is analyzed, its chords, measures, and metadata are saved to `library/songs/<song_id>.json`. Reopening a previously analyzed song loads in **0.0 seconds**.

---

## 📁 Repository Directory Structure

```text
offline-chord-finder/
├── chord-server              # Master CLI controller script (symlinked to ~/.local/bin/chord-server)
├── server.py                 # FastAPI backend server (Port 8085, CORS, Audio Streaming, REST API)
├── chord_analyzer.py         # BTC Transformer inference & measure quantizer
├── library_manager.py        # Disk caching, metadata extraction, ALAC transcoding & embedded lyric reader
├── lyrics_transcriber.py     # LRC parsing, word-to-bar alignment, and Whisper transcription
├── index.html                # Responsive web app (UG canvas, Word Shift mode, audio player, export)
├── chord-server.md           # System documentation and operational manual
├── README.md                 # Project overview and quick start
├── btc_engine/               # Underlying PyTorch BTC model definitions and weights
│   ├── btc_model.py
│   └── test/btc_model_large_voca.pt
└── library/
    ├── songs/                # JSON cache files for analyzed songs
    └── audio/                # Streamable audio files (with automatic MP3 transcode fallback for ALAC)
```

---

## 📦 Python Dependencies

The system runs on Python 3 with the following key packages:
- `fastapi`, `uvicorn`, `python-multipart` (Web server & API)
- `torch`, `torchvision`, `torchaudio` (BTC neural network inference)
- `numpy`, `scipy`, `librosa` (Audio signal processing & beat grid tracking)
- `mutagen` (Audio metadata & embedded lyrics extraction)
- `syncedlyrics` (Timestamped LRC lyric provider fetching)
- `av` (PyAV audio stream decoding & transcoding)
