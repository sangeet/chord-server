# AGENTS.md — Offline Chord Finder & Song Library

Self-hosted LAN web application for offline neural chord recognition (BTC), vocal/instrumental stem separation (ONNX MDX-Net), multilingual lyric forced alignment (Meta MMS_FA), direct vector PDF export, and PC Speaker ↔ Tablet remote audio playback.

## Environment & Setup Notes (for AI Agents)
- **System dependency:** Ensure `ffmpeg` is installed (`apt install ffmpeg` / `pacman -S ffmpeg` / `brew install ffmpeg`).
- **Python:** Prefer Python 3.11 or 3.12 in `.venv/`. (Python 3.13/3.14 also work.)
- **Stem separation install gotcha:** Install `audio-separator` with `--no-deps` so `diffq` (only needed for Demucs) is NOT compiled from source:
  ```bash
  pip install -r requirements.txt
  pip install --no-deps audio-separator>=0.40.0
  ```
  `requirements.txt` includes audio-separator's runtime dependencies and the version-appropriate `onnx2torch` wheel.
- **Pre-download all models during setup:** `python3 scripts/download_models.py` (verifies bundled BTC weights and caches `Kim_Vocal_1.onnx` + Meta `MMS_FA` so users never hit failed downloads mid-session).
- **Stem model:** `config.DEFAULT_STEM_MODEL` is the single source of truth (env override `CHORD_STEM_MODEL`). Cached stems are tagged in `library/stems/<song_id>/meta.json`; stems from another model are treated as stale (`available: false`), so re-separate after changing the model.
- **Start server:** `./start.sh` (or `python3 server.py`), listening on `0.0.0.0:8085`.
- **Optional systemd wrapper:** `chord-server` (Linux `systemctl --user`, `chord-finder.service`).
- **Smoke test:** `python3 scripts/smoke_test.py` — runs the server against a temporary library (never touches real songs) and checks API, PDF, alignment helpers, and `/ws/remote`.
- **Data dir override:** set `CHORD_LIBRARY_DIR=/path/to/library` to use a non-default data directory; `CHORD_SERVER_PORT` overrides port 8085.
- **Reloading:** Backend (`*.py`) changes require restarting the server. `index.html`, `static/style.css`, and `static/app.js` are served dynamically — always bump the `?v=...` cache-buster in `index.html` when changing `static/*`.

## Key Files
- `server.py` — FastAPI backend, `/static` mount, `/ws/remote` WebSocket relay (`RemoteAudioHub`), audio/stem range streaming, lyrics fetch/shift/align, batch stem endpoints, PDF export.
- `library_manager.py` — Song JSON persistence, metadata extraction, `list_library_songs()`, cleanup on delete.
- `stem_separator.py` — Subprocess-based vocals-first ONNX MDX-Net (`Kim_Vocal_1.onnx`) stem separator outputting cached 96k Opus to `library/stems/<song_id>/{vocals,instrumental}.opus` + `meta.json` with live `tqdm` progress parsing and sequential batch queue. The worker pre-decodes source audio to 44.1 kHz stereo WAV via ffmpeg before separation (feeding Opus directly causes inverted-vocal artifacts in the instrumental stem), then applies least-squares loudness gains (vocals/instrumental separately, limited to avoid clipping) so stems reconstruct the original mix level.
- `config.py` — Shared runtime constants (`DEFAULT_STEM_MODEL`, `MODEL_CACHE_DIR`).
- `lyrics_transcriber.py` — LRC parser/sanitizer, `shift_lrc_timestamps(scope="all"|"after"|"before")`, LRC-anchored MMS_FA (`neural_align_lyrics_to_bars`), and vocal-gated global whole-song MMS_FA (`deep_align_lyrics_to_bars`).
- `pdf_exporter.py` — Server-side ReportLab vector PDF exporter matching Sheet view line grouping.
- `chord_analyzer.py` / `btc_engine/` — Offline BTC 170-chord neural recognition, flicker smoothing, slash-chord detection, and Krumhansl-Schmuckler key estimation.
- `index.html` — Lean HTML shell linking `/static/style.css` and `/static/app.js` (`defer`).
- `static/style.css` — All main app styles (warm parchment light theme, dark theme, 3-row toolbar, overflow menus, floating FABs, modals).
- `static/app.js` — Main app JS (library sidebar, playback, zero-hitch preloaded stems, volume & Remote Audio mode, Canvas drag-shift editor, Sheet view, alignment & Shift modals).
- `scripts/smoke_test.py` — Isolated end-to-end smoke test.
- `scripts/download_models.py` — Pre-downloads stem and alignment models.
- `scripts/chord-finder.service` — Template systemd user unit for `chord-server`.

## Git & Commit Discipline
- Commit each logical feature or fix cleanly after verification (`python3 -m py_compile` / `node --check` + smoke check).
- Never commit user media, caches, logs, or PIDs (`library/audio/`, `library/stems/`, `library/backups/`, `library/songs/*.json`, `*.log`, `*.pid` are gitignored).
- Do not stage unrelated permission/weight changes in `btc_engine/` unless explicitly asked.
