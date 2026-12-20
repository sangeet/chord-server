# AGENTS.md — Offline Chord Finder & Song Library (Chord Server)

Self-hosted LAN web application for offline neural chord recognition (BTC), vocal/instrumental stem separation (ONNX MDX-Net), multilingual lyric forced alignment (Meta MMS_FA), and tablet-friendly chord-over-lyric editing.

## Environment & Commands
- **Project path:** `/home/khatri/Projects/music/offline-chord-finder`
- **Server port:** `8085` (managed by systemd user service `chord-finder.service`)
- **CLI controls:** `chord-server start | stop | restart | status | logs`
- **Restart after backend (`*.py`) changes:** `chord-server restart` (`index.html`, `static/style.css`, and `static/app.js` are served dynamically; no restart needed for frontend-only edits).
- **Hardware:** AMD Ryzen 7 PRO 7730U (16 threads, 30 GB RAM), CPU builds for PyTorch (`2.15.0+cpu`) and ONNX Runtime (`1.32.0`).

## Key Files
- `server.py` — FastAPI backend, `/static` mount, audio/stem range streaming, lyrics fetch/shift/align endpoints.
- `library_manager.py` — Song JSON persistence, metadata extraction, `list_library_songs()`, cleanup on delete.
- `stem_separator.py` — Subprocess-based ONNX MDX-Net (`UVR-MDX-NET-Inst_HQ_3.onnx`) stem separator outputting cached 96k Opus files to `library/stems/<song_id>/{vocals,instrumental}.opus` with live `tqdm` progress parsing.
- `lyrics_transcriber.py` — LRC parser/sanitizer (strips enhanced-LRC inline `<mm:ss.xxx>`, `v1:` prefixes, and NetEase CJK credit headers), `shift_lrc_timestamps(scope="all"|"after"|"before")`, LRC-anchored MMS_FA (`neural_align_lyrics_to_bars`), and vocal-gated global whole-song MMS_FA (`deep_align_lyrics_to_bars`).
- `index.html` — Lean HTML shell (467 lines) linking `/static/style.css` and `/static/app.js` (with `defer`).
- `static/style.css` — All main app styles (dark/light themes, 3-row toolbar, overflow menus, floating FAB, modals).
- `static/app.js` — All main app JavaScript (library sidebar, playback, stem switching, drag-shift editor, alignment popovers, Fetch & Sync modal, Shift modal).
- `chord_analyzer.py` / `btc_engine/` — Offline BTC 170-chord neural recognition.
- `chart_view.py` — Standalone clean chart renderer.

## Git & Commit Discipline
- **Always commit each logical feature or fix cleanly on `master`** once verified (syntax check + live smoke check).
- **Never commit user media, caches, logs, or PIDs:** `library/audio/`, `library/stems/`, `library/backups/`, `library/songs/*.json`, `*.log`, `*.pid` are gitignored.
- Do not stage unrelated permission/weight changes in `btc_engine/` unless explicitly asked.
