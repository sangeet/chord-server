# Features & Architecture Showcase

**Offline Chord Finder** is a self-hosted, LAN-ready web app for musicians who want accurate chord-over-lyric charts, clean vocal/instrumental stems, tight multilingual lyric sync, print-ready PDFs, and wireless tablet playback — all running locally on a normal laptop CPU.

---

## Processing Pipeline

```mermaid
flowchart LR
    A["Audio File / YouTube Link"] --> B["ffmpeg Decode & 96k Opus Cache"]
    B --> C["BTC 170-Chord Model + Smoothing"]
    C --> D["Slash-Chord & Krumhansl Key Detection"]
    B --> E["ONNX MDX-Net Stem Separation"]
    E --> F["vocals.opus & instrumental.opus"]
    F --> G["Meta MMS_FA Forced Alignment"]
    H["Synced LRC or Plain Text Lyrics"] --> G
    D --> I["Interactive Canvas / Sheet UI"]
    G --> I
    I --> J["Direct Vector PDF Export"]
    I --> K["PC Speaker ↔ Tablet Remote (/ws/remote)"]
```

---

## Screenshots

> Add your screenshots to `docs/screenshots/` and they will render automatically here.

| View | Preview |
|---|---|
| **Sheet View (Warm Parchment Light Theme)** | `![Sheet View Light](screenshots/sheet-light.png)` |
| **Canvas Editor (Drag-to-Shift Words & Chords)** | `![Canvas Editor](screenshots/canvas-editor.png)` |
| **Batch Stem Manager** | `![Batch Stem Manager](screenshots/batch-stems.png)` |
| **Dark Theme / Tablet View** | `![Tablet View](screenshots/tablet-remote.png)` |

---

## Feature Deep Dive

### 1. Offline Chord & Key Recognition (`chord_analyzer.py`, `btc_engine/`)
- Runs the vendored **Bi-directional Transformer for Chord Recognition (BTC)** large-vocabulary model (170 chord classes) locally on CPU.
- **Flicker smoothing (`smooth_raw_chords`):** Removes brief noisy transients caused by vocal melodies and percussion hits, especially in busy intros.
- **Walking-bass slash-chord detection (`detect_slash_chords`):** Conservatively detects inversions (e.g., `Eb/G` instead of flat `Eb`) without introducing false positives.
- **Krumhansl-Schmuckler key estimation (`estimate_key_from_chords`):** Replaces naive "most common chord" heuristics with musical major/minor key-profile correlation (e.g., correctly identifying *Hotel California* as `Bm` instead of `F#7`).
- **Non-destructive Simplify toggle:** Strips extensions (`7`, `maj7`, `sus2/4`, `dim`, `6`) on the fly while preserving minor (`m`) and slash bass (`/G`).

### 2. Zero-Hitch Vocal & Instrumental Stems (`stem_separator.py`)
- Uses **ONNX MDX-Net (`UVR-MDX-NET-Inst_HQ_3.onnx`, ~67 MB)** via `audio-separator` in an isolated subprocess with live `tqdm` progress reporting.
- Outputs compact **96k Opus** stems cached in `library/stems/<song_id>/{vocals,instrumental}.opus` (~6 MB per 4-minute song).
- **Preloaded synced audio elements:** Master mix (`#native-audio`) plus hidden `#stem-audio-vox` and `#stem-audio-bg` elements allow **instant mute/unmute switching** between `Full | Vox | BG` with zero re-buffering hitch.
- **Batch Stem Manager:** Queue dozens of songs sequentially with live progress, ETA, and cancellation.

### 3. Multilingual Lyric Forced Alignment (`lyrics_transcriber.py`)
- **LRC Sanitizer:** Strips enhanced-LRC inline `<mm:ss.xxx>` tags, `v1:` prefixes, and NetEase CJK credit headers automatically.
- **LRC-Anchored Align:** Uses Meta `MMS_FA` to lock every syllable/word into exact musical bars when rough LRC timestamps already exist.
- **Deep Re-Align (Ignore LRC):** Global whole-song forced alignment with RMS silence gating (prefers `vocals.opus` when available) — works even when you paste **plain text lyrics with zero timestamps** (including Hindi/Urdu/English code-switched tracks).
- **Scoped Shift / Anchor Modal:** Fix tracks with extended or trimmed intros/outros by shifting `all`, `before`, or `after` the current playhead.

### 4. Interactive Canvas Editor & Sheet Viewer (`index.html`, `static/`)
- **Canvas Mode:** Drag individual lyric words across chords, click any unit to replay, live beat/chord highlight.
- **Sheet Mode:** Compact, readable layout with auto-detected verse/chorus paragraph breaks, held active chord indicator (never blanks out between chords), `A-/A+` live scaling, and a 12-key dropdown transpose picker.
- **Warm Parchment Light Theme & Dark Theme:** Tuned for low eye fatigue on tablets and laptops, with accessible monochrome icons.
- **Mobile/Tablet Ergonomics:** Floating Play/Pause FAB plus quick-switch `Vocals` / `Instruments` FABs, keyboard shortcuts (`Space`, `Ctrl+/`, `↑/↓/Enter`).

### 5. Direct Vector PDF Export (`pdf_exporter.py`)
- Server-side **ReportLab** generator producing crisp, searchable vector PDFs matching the **exact line grouping** of Sheet view.
- Works directly on **iOS Safari** and desktop browsers without relying on broken browser print dialogs.
- Respects current transpose, accidental mode (`♭`/`♯`), and Simplify toggle.

### 6. PC Speaker ↔ Tablet Remote Mode (`/ws/remote`)
- Built with FastAPI's native WebSockets (`RemoteAudioHub` in `server.py`).
- Set your desktop tab as **Use as PC Speaker** (connected to studio monitors/speakers, e.g., alongside a piano VST/MIDI setup).
- Set your tablet tab as **Remote Control PC** — the tablet stays completely silent while controlling **song selection, play/pause, seek, click-to-play chords/words, `Full | Vox | BG` stems, mute, and volume** on the PC.
- Playback position and highlights stream back at ~4 Hz so the tablet stays smoothly in sync. View mode, font size, and transpose remain independent per screen.

---

## Tech Stack

| Layer | Technology |
|---|---|
| Backend | Python, FastAPI, Uvicorn, WebSockets |
| Chord & Key Analysis | PyTorch (CPU), BTC 170-chord Transformer, Librosa, NumPy/SciPy |
| Stem Separation | ONNX Runtime, `audio-separator` (`UVR-MDX-NET-Inst_HQ_3.onnx`), `ffmpeg` |
| Lyric Alignment | Meta `MMS_FA` (`torchaudio.pipelines.MMS_FA`), `syncedlyrics` |
| PDF Generation | ReportLab (vector PDF) |
| Frontend | Vanilla HTML / CSS / JS (no build step, fast load, LAN-friendly) |
| Persistence | Local JSON files + cached 96k Opus audio/stems |
