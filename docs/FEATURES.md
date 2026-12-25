# Features & Architecture Showcase

**Offline Chord Finder** is a self-hosted, LAN-ready web app for musicians who want accurate chord-over-lyric charts, separated vocals & backing tracks, tight multilingual lyric sync, print-ready PDFs, and wireless tablet playback — all running locally on a normal laptop CPU.

![Canvas Editor Overview](screenshots/01-canvas-overview.webp)

---

## Processing Pipeline

```mermaid
flowchart LR
    A["Audio File / YouTube Link"] --> B["ffmpeg Decode & 96k Opus Cache"]
    B --> C["BTC 170-Chord Model + Smoothing"]
    C --> D["Slash-Chord & Krumhansl Key Detection"]
    B --> E["ONNX MDX-Net Vocal Separation"]
    E --> F["vocals.opus & instrumental.opus"]
    F --> G["Optional Qwen3-ASR (0.6B / 1.7B)"]
    G --> H["Meta MMS_FA Forced Alignment"]
    I["Synced LRC or Plain Text Lyrics"] --> J["Devanagari → Romanized Hinglish"]
    J --> H
    D --> K["Interactive Canvas / Sheet UI"]
    H --> K
    K --> L["Direct Vector PDF Export"]
    K --> M["PC Speaker ↔ Tablet Remote (/ws/remote)"]
```

---

## Feature Deep Dive

### 1. Canvas Editor & Interactive Library
- Clean 3-row toolbar, responsive sidebar with `All / Fav / YT` primary filters and `Lyrics / No Lyrics / Vocals` sub-filters, keyboard shortcuts (`Space` play/pause, `Ctrl+/` search, `↑/↓/Enter` select song).
- Warm parchment light theme and dark theme with high-contrast monochrome badges.
- Automatic background vocal separation starts right after importing any song while keeping chords and playback immediately usable.

### 2. Sheet View, Formatting & Direct Vector PDF Export
- Compact, readable layout with auto-detected verse/chorus paragraph breaks, held active chord highlighting, `Plain` / `ChordPro` views, `A-/A+` live scaling, **Simplify Chords** toggle, `Copy`, `Print`, and direct server-side **ReportLab vector PDF export** (works reliably on both desktop and iOS Safari).

![Sheet View with transpose, text scaling, simplify, print, and PDF export](screenshots/02-sheet-view.webp)

### 3. Automatic Key Detection & 12-Key Transpose
- **Offline BTC 170-chord neural recognition** (`btc_engine/`) with flicker smoothing and conservative walking-bass slash-chord detection (e.g., `Eb/G`).
- **Krumhansl-Schmuckler key-profile estimation** identifies true musical keys (e.g., *Hotel California* as `Bm` instead of `F#7`).
- Click the key pill for a single-click **4×3 transpose grid** (dot marks the song's original key).

![12-key dropdown transpose picker](screenshots/03-key-transpose.webp)

### 4. Drag-and-Drop Word Alignment
- Switch to **Canvas** mode and drag any word directly onto the chord where it is sung. Subsequent words shift naturally together, and double-clicking any unit replays from that exact beat.
- A **plain text edit mode** is also available alongside drag-and-drop mode for quick manual word/line edits.

![Drag and drop word alignment in Canvas editor](screenshots/04-drag-drop-align.webp)

### 5. Live Playback, Auto-Scroll, Stem Switching & Metronome
- **Vocals-first ONNX MDX-Net (`Kim_Vocal_1.onnx`)** separates tracks into compact 96k Opus files (`vocals.opus` and `instrumental.opus`) with a sequential **Batch Manager** queue. Per-stem least-squares gains restore the original mix level (instrumental-only sections match the full track) with a peak limiter for headroom.
- Preloaded hidden `<audio>` tracks allow **instant mute/unmute switching** between `Full | Vox | BG` with zero re-buffering hitch.
- Floating bottom-right **Play/Pause**, **Vocals**, **Instruments**, and a connected **Sample-Locked Metronome** control make one-handed tablet use effortless while the chart auto-scrolls with playback.
- **Metronome:** Syncs tightly with the playing song using auto-calculated BPM (or runs independently for practice), with quick controls to adjust tempo rate (`½× / 1× / 2×`), shift beat 1, and fine-tune timing sync. Settings are remembered per song.

![Floating Play/Pause, Vocals, Instruments, and sample-locked Metronome controls](screenshots/09-metronome.webp)

### 6. Lyrics Fetcher, Offline Transcriber & Auto-Romanization
- **Online fetch (`syncedlyrics`)** + plain-text paste support.
- **Optional Offline Transcribe (Qwen3-ASR `0.6B` / `1.7B`):** Runs locally on separated vocals when online lyrics aren't available (with clear one-time download warnings before fetching).
- **Automatic Devanagari → Romanized Hinglish transliteration:** Converts Hindi scripts into readable Romanized text everywhere (web-fetched, pasted, and ASR-transcribed) so anyone can read it and Meta `MMS_FA` can align it cleanly.

![Fetch & Sync Lyrics modal with optional offline Qwen3-ASR transcription](screenshots/06-lyrics-modal.webp)

### 7. Switchable 4-Way Lyric Alignment Versions
- Every song can store and compare **4 alignment versions independently** without overwriting previous work:
  - **LRC-Anchored Align** (`lrc`) — best when online/embedded LRC timestamps are mostly in sync.
  - **Deep Align (Ignore LRC)** (`deep`) — ignores LRC timestamps entirely; best when lyrics are shifted, off-beat, or have missing gaps.
  - **Offline Transcribe + Align (`0.6B` / `1.7B`)** (`asr_0.6b` / `asr_1.7b`) — runs Qwen3-ASR in the background on separated vocals, auto-romanizes Hindi, and automatically chains into Deep Align.
- Flip instantly between saved versions from the **Lyrics Align** dropdown.

![Lyrics Align dropdown with 4 switchable alignment versions](screenshots/07-align-versions.webp)

### 8. Remote Playback: PC Speaker ↔ Tablet Control (`/ws/remote`)
- Built with FastAPI's native WebSockets (`RemoteAudioHub`).
- **Real-world example setup:** Connect a **MIDI keyboard** to your computer running a piano **VST**. Keep the PC tab set to **Use as PC Speaker**, and open the app on a **tablet** on your music stand set to **Remote Control PC**.
- The tablet stays completely silent while controlling **song selection, play/pause, seek, click-to-play chords/words, `Full | Vox | BG` switching, mute, and volume** — so backing tracks and your live VST piano blend naturally through the same speakers while the tablet tracks highlights and auto-scroll at ~4 Hz.

![Copy WiFi Link, PC Speaker, and Remote Control PC menu](screenshots/08-remote-menu.webp)

---

## Tech Stack

| Layer | Technology |
|---|---|
| Backend | Python, FastAPI, Uvicorn, WebSockets |
| Chord & Key Analysis | PyTorch (CPU), BTC 170-chord Transformer, Librosa, NumPy/SciPy |
| Vocal Separation | ONNX Runtime, `audio-separator` (`Kim_Vocal_1.onnx`), `ffmpeg` |
| Lyric Transcription (Optional) | Hugging Face `transformers`, `Qwen/Qwen3-ASR-0.6B-hf` / `1.7B-hf` |
| Lyric Alignment | Meta `MMS_FA` (`torchaudio.pipelines.MMS_FA`), `syncedlyrics`, built-in Devanagari → Roman transliterator |
| PDF Generation | ReportLab (vector PDF) |
| Frontend | Vanilla HTML / CSS / JS (zero build step, fast load, LAN-friendly) |
| Persistence | Local JSON files + cached 96k Opus audio/stems |
