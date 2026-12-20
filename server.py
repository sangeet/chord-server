#!/usr/bin/env python3
"""
FastAPI Server for Offline Chord Finder & Song Library
Exposed over LAN for Tablets, Phones, and PCs.
"""

import os
import glob
import shutil
import tempfile
import socket
import json
import asyncio
import threading
from typing import Optional
from fastapi import FastAPI, UploadFile, File, Form, HTTPException, Request, Body, WebSocket, WebSocketDisconnect
from fastapi.responses import HTMLResponse, JSONResponse, FileResponse, StreamingResponse, Response
from fastapi.staticfiles import StaticFiles
from fastapi.middleware.cors import CORSMiddleware
import uvicorn

from chord_analyzer import ChordAnalyzer
import library_manager as lm
import stem_separator

app = FastAPI(title="Offline Chord Finder & Song Library")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
STATIC_DIR = os.path.join(BASE_DIR, "static")
os.makedirs(STATIC_DIR, exist_ok=True)
app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")

# Pre-load BTC analyzer into memory
print("Initializing offline BTC Neural Engine...")
analyzer = ChordAnalyzer(use_large_voca=True)
print("BTC Model initialized and ready.")

def get_lan_ip():
    """Detect LAN IP address for tablet access."""
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.settimeout(0.2)
        # Doesn't need to be reachable, just triggers OS routing decision
        s.connect(('10.254.254.254', 1))
        ip = s.getsockname()[0]
        s.close()
        return ip
    except Exception:
        return "127.0.0.1"

LAN_IP = get_lan_ip()

@app.get("/", response_class=HTMLResponse)
@app.head("/", response_class=HTMLResponse)
@app.get("/index.html", response_class=HTMLResponse)
@app.head("/index.html", response_class=HTMLResponse)
async def get_index():
    with open(os.path.join(BASE_DIR, "index.html"), "r", encoding="utf-8") as f:
        return f.read()

@app.api_route("/songs/{song_id}", methods=["GET", "HEAD"], response_class=HTMLResponse)
@app.api_route("/songs/{song_id}/canvas", methods=["GET", "HEAD"], response_class=HTMLResponse)
@app.api_route("/songs/{song_id}/chart", methods=["GET", "HEAD"], response_class=HTMLResponse)
@app.api_route("/songs/{song_id}/sheet", methods=["GET", "HEAD"], response_class=HTMLResponse)
async def get_song_page(song_id: str):
    """Serve the unified song application."""
    song_data = lm.get_cached_song(song_id)
    if not song_data:
        raise HTTPException(status_code=404, detail="Song not found")
    with open(os.path.join(BASE_DIR, "index.html"), "r", encoding="utf-8") as f:
        return f.read()

@app.api_route("/songs/{song_id}/raw_chart", methods=["GET", "HEAD"], response_class=HTMLResponse)
async def view_clean_chart_endpoint(song_id: str):
    """
    Renders a standalone, distraction-free Ultimate Guitar chord chart
    with live transpose, auto-scroll, multiple views, and responsive sidebar.
    """
    song_data = lm.get_cached_song(song_id)
    if not song_data:
        raise HTTPException(status_code=404, detail="Song not found")

    library_songs = lm.list_library_songs()
    import chart_view
    return HTMLResponse(chart_view.render_clean_chart_html(song_data, library_songs=library_songs))

PORT = int(os.environ.get("CHORD_SERVER_PORT", 8085))

@app.get("/api/lan_info")
async def get_lan_info():
    """Return local host IP and tablet access URL."""
    return {
        "local_url": f"http://localhost:{PORT}",
        "tablet_url": f"http://{LAN_IP}:{PORT}",
        "lan_ip": LAN_IP,
        "port": PORT
    }

@app.get("/api/songs")
async def list_songs_endpoint():
    """Return list of all previously analyzed and saved songs."""
    songs = lm.list_library_songs()
    return JSONResponse(songs)

@app.get("/api/songs/{song_id}")
async def get_song_endpoint(song_id: str):
    """Retrieve full analysis, chords, and metadata for a previously calculated song."""
    song_data = lm.get_cached_song(song_id)
    if not song_data:
        raise HTTPException(status_code=404, detail="Song not found in library")
    return JSONResponse(song_data)

@app.api_route("/api/songs/{song_id}/audio", methods=["GET", "HEAD"])
async def stream_song_audio(song_id: str):
    """Stream audio file for tablet / browser playback with range support and ALAC fallback."""
    audio_path, media_type = lm.get_streamable_audio_path(song_id)
    if not audio_path or not os.path.exists(audio_path):
        raise HTTPException(status_code=404, detail="Audio file not found")
    return FileResponse(audio_path, media_type=media_type)

@app.get("/api/songs/{song_id}/pdf")
async def download_song_pdf(
    song_id: str,
    transpose: int = 0,
    mode: str = "flat",
    simplify: bool = False,
):
    """Generate and return a clean, downloadable chord-over-lyric A4 PDF."""
    import re
    import pdf_exporter

    song_data = lm.get_cached_song(song_id)
    if not song_data:
        raise HTTPException(status_code=404, detail="Song not found in library")

    pdf_bytes = pdf_exporter.build_chord_sheet_pdf(
        song_data,
        transpose=int(transpose),
        mode="sharp" if mode == "sharp" else "flat",
        simplify=bool(simplify),
    )

    meta = song_data.get("metadata") or {}
    raw_name = str(meta.get("title") or song_data.get("filename") or song_id)
    artist = str(meta.get("artist") or "")
    if artist and artist != "Unknown Artist":
        raw_name = f"{raw_name} - {artist}"
    safe_name = re.sub(r'[^A-Za-z0-9._ -]+', '', raw_name).strip() or song_id

    return Response(
        content=pdf_bytes,
        media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="{safe_name}.pdf"'},
    )

@app.get("/api/songs/{song_id}/stems")
async def get_song_stems_endpoint(song_id: str):
    """Return status and URLs for separated vocal / instrumental stems."""
    if not lm.get_cached_song(song_id):
        raise HTTPException(status_code=404, detail="Song not found in library")
    return JSONResponse(stem_separator.get_stem_status(song_id))

@app.post("/api/songs/{song_id}/stems/separate")
async def separate_song_stems_endpoint(song_id: str, payload: dict = Body(default={})):
    """Start background vocal / instrumental stem separation for a song."""
    if not lm.get_cached_song(song_id):
        raise HTTPException(status_code=404, detail="Song not found in library")
    force = bool((payload or {}).get("force", False))
    model_name = (payload or {}).get("model")
    try:
        status = stem_separator.start_separation_background(song_id, force=force, model_name=model_name)
        return JSONResponse(status)
    except FileNotFoundError as e:
        raise HTTPException(status_code=404, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

@app.api_route("/api/songs/{song_id}/stems/{stem}", methods=["GET", "HEAD"])
async def stream_song_stem(song_id: str, stem: str):
    """Stream separated vocals or instrumental Opus stem with range support."""
    if stem not in ("vocals", "instrumental"):
        raise HTTPException(status_code=400, detail="Invalid stem; must be 'vocals' or 'instrumental'")
    paths = stem_separator.get_stem_paths(song_id)
    stem_path = paths[stem]
    if not os.path.isfile(stem_path):
        raise HTTPException(status_code=404, detail=f"{stem} stem not generated yet")
    return FileResponse(stem_path, media_type="audio/ogg; codecs=opus")

@app.get("/api/stems/batch/status")
async def get_batch_stems_status():
    """Return status of the sequential background stem-separation batch queue."""
    return JSONResponse(stem_separator.get_batch_status())

@app.post("/api/stems/batch")
async def start_batch_stems(payload: dict = Body(...)):
    """Enqueue multiple song IDs for sequential stem separation."""
    song_ids = (payload or {}).get("song_ids") or []
    force = bool((payload or {}).get("force", False))
    if not isinstance(song_ids, list) or not song_ids:
        raise HTTPException(status_code=400, detail="Provide a non-empty 'song_ids' list")
    return JSONResponse(stem_separator.enqueue_batch(song_ids, force=force))

@app.post("/api/stems/batch/cancel")
async def cancel_batch_stems():
    """Cancel remaining queued batch songs (finishes current song cleanly)."""
    return JSONResponse(stem_separator.cancel_batch())

@app.post("/api/songs/{song_id}/update")
async def update_song_endpoint(song_id: str, payload: dict = Body(...)):
    """Save user edits (lyrics, custom chord modifications) back to the song's JSON file."""
    updated = lm.update_song_data(song_id, payload)
    if not updated:
        raise HTTPException(status_code=404, detail="Song not found")
    return JSONResponse(updated)

@app.post("/api/songs/{song_id}/update_metadata")
async def update_metadata_endpoint(song_id: str, payload: dict = Body(...)):
    """Update title, artist, album metadata for a song."""
    song_data = lm.get_cached_song(song_id)
    if not song_data:
        raise HTTPException(status_code=404, detail="Song not found")

    meta = song_data.get("metadata", {})
    if "title" in payload and payload["title"] is not None:
        meta["title"] = str(payload["title"]).strip()
    if "artist" in payload and payload["artist"] is not None:
        meta["artist"] = str(payload["artist"]).strip()
    if "album" in payload and payload["album"] is not None:
        meta["album"] = str(payload["album"]).strip()

    updated = lm.update_song_data(song_id, {"metadata": meta})
    return JSONResponse(updated or song_data)

@app.post("/api/songs/{song_id}/favorite")
async def toggle_favorite_endpoint(song_id: str):
    """Toggle favorite status for a song."""
    new_fav = lm.toggle_favorite(song_id)
    if new_fav is None:
        raise HTTPException(status_code=404, detail="Song not found")
    return JSONResponse({"song_id": song_id, "is_favorite": new_fav})

@app.delete("/api/songs/{song_id}")
async def delete_song_endpoint(song_id: str):
    """Permanently delete a song and its audio from disk."""
    try:
        deleted = lm.delete_song(song_id)
        if not deleted:
            raise HTTPException(status_code=404, detail="Song not found")
        return JSONResponse({"success": True, "song_id": song_id, "message": "Song deleted from library"})
    except ValueError as ve:
        raise HTTPException(status_code=403, detail=str(ve))
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


def clean_youtube_title(raw_title, uploader=""):
    """Extracts clean artist and title from YouTube video title and channel."""
    import re
    title = raw_title or ""
    patterns = [
        r'\[.*?\]',
        r'\(official\s*(?:music)?\s*(?:video|audio|lyric|lyrics|track|hd|4k)?\)',
        r'\(lyric\s*video\)',
        r'\(audio\)',
        r'\(visualizer\)',
        r'\|.*$',
        r'ft\..*$',
        r'feat\..*$'
    ]
    for p in patterns:
        title = re.sub(p, '', title, flags=re.IGNORECASE)
    title = title.strip()

    artist = uploader or "Unknown Artist"
    if " - " in title:
        parts = title.split(" - ", 1)
        artist = parts[0].strip()
        title = parts[1].strip()

    return artist, title

def auto_sync_lyrics_for_song(bars, metadata, original_filename="", audio_path=None):
    """
    Attempts to fetch and align lyrics automatically:
    1. Check embedded lyrics from metadata.
    2. If absent, search syncedlyrics online using artist + title.
    3. Aligns timestamped LRC lyrics directly into bars, then automatically
       runs MMS_FA acoustic forced alignment to snap words into musical bars.
    Returns:
        dict with updated bars, lrc_lyrics, full_transcript, lyrics_source, lyrics_aligned, lyrics_neural_aligned
    """
    import lyrics_transcriber
    import syncedlyrics

    lrc_text = None
    source = None

    # 1. Embedded lyrics
    emb = metadata.get("embedded_lyrics")
    if emb and ("[" in emb and "]" in emb):
        lrc_text = emb
        source = "metadata"
        print("📄 Found embedded metadata lyrics")

    # 2. Online search
    if not lrc_text:
        artist = metadata.get("artist")
        title = metadata.get("title")
        query = ""
        if artist and artist != "Unknown Artist" and title and title != "--":
            query = f"{artist} - {title}"
        elif title and title != "--":
            query = title
        elif original_filename:
            query = os.path.splitext(original_filename)[0]

        if query:
            print(f"🌐 Auto-searching synced lyrics online for '{query}'...")
            try:
                lrc_text = syncedlyrics.search(query, synced_only=True)
                if not lrc_text:
                    lrc_text = syncedlyrics.search(query, synced_only=False)
                if lrc_text:
                    source = "syncedlyrics_api"
                    print(f"✅ Found lyrics online for '{query}'")
                else:
                    print(f"ℹ️ No synced lyrics found online for '{query}'")
            except Exception as e:
                print(f"Auto-fetch syncedlyrics failed for '{query}': {e}")

    if lrc_text:
        # Quick mathematical alignment first
        b_aligned, full_t = lyrics_transcriber.align_lrc_to_bars(bars, lrc_text)
        is_neural = False

        # Automatically trigger MMS_FA neural forced alignment if audio file is available
        if audio_path and os.path.exists(audio_path):
            try:
                print("🧠 Auto-triggering Meta MMS_FA acoustic forced alignment...")
                res_neural = lyrics_transcriber.neural_align_lyrics_to_bars(
                    audio_path=audio_path,
                    bars=bars,
                    lyrics_text=lrc_text
                )
                b_aligned = res_neural["bars"]
                full_t = res_neural["full_transcript"] or full_t
                is_neural = True
                print("✅ Auto acoustic forced alignment complete (MMS AI)")
            except Exception as e:
                print(f"⚠️ Neural alignment fallback to standard LRC: {e}")

        return {
            "bars": b_aligned,
            "lrc_lyrics": lrc_text,
            "full_transcript": full_t,
            "lyrics_source": source,
            "lyrics_aligned": True,
            "lyrics_neural_aligned": is_neural
        }

    return {
        "bars": bars,
        "lrc_lyrics": "",
        "full_transcript": "",
        "lyrics_source": None,
        "lyrics_aligned": False,
        "lyrics_neural_aligned": False
    }

@app.post("/api/songs/{song_id}/fetch_syncedlyrics")
async def fetch_syncedlyrics_endpoint(song_id: str, payload: dict = Body(default={})):
    """
    Fetch synced LRC lyrics from online sources or use embedded metadata lyrics,
    supporting custom manual search queries across providers (LRCLIB, NetEase, Musixmatch).
    """
    song_data = lm.get_cached_song(song_id)
    if not song_data:
        raise HTTPException(status_code=404, detail="Song not found")

    import lyrics_transcriber
    import syncedlyrics

    meta = song_data.get("metadata", {})
    query = payload.get("query", "").strip()
    title = payload.get("title", "").strip()
    artist = payload.get("artist", "").strip()
    use_embedded_only = payload.get("use_embedded_only", False)
    lrc_text = None
    source = "online"

    # 1. First check if audio file already has embedded lyrics in metadata
    audio_path, _ = lm.get_streamable_audio_path(song_id)
    if not query and not title and audio_path and os.path.exists(audio_path):
        embedded = lm.extract_embedded_lyrics(audio_path)
        if embedded and ("[" in embedded and "]" in embedded):
            lrc_text = embedded
            source = "metadata"

    if not lrc_text and not query and not title and meta.get("source_path") and os.path.exists(meta["source_path"]):
        embedded = lm.extract_embedded_lyrics(meta["source_path"])
        if embedded and ("[" in embedded and "]" in embedded):
            lrc_text = embedded
            source = "source_file_metadata"

    # 2. Online search
    if not lrc_text and not use_embedded_only:
        if not query:
            if title and artist:
                query = f"{artist} - {title}"
            elif title:
                query = title
            elif meta.get("artist") and meta.get("title") and meta["artist"] != "Unknown Artist":
                query = f"{meta['artist']} - {meta['title']}"
            elif meta.get("title") and meta["title"] != "--":
                query = meta["title"]
            else:
                query = os.path.splitext(song_data.get("filename", ""))[0]

        print(f"🌐 Searching synced lyrics online for query: '{query}'...")
        try:
            lrc_text = syncedlyrics.search(query, synced_only=True)
            if not lrc_text:
                lrc_text = syncedlyrics.search(query, synced_only=False)
            source = "syncedlyrics_api"
        except Exception as e:
            print(f"Syncedlyrics search error for '{query}': {e}")

    if not lrc_text:
        raise HTTPException(
            status_code=404,
            detail=f"No lyrics found for '{query}'. Try varying the title or artist spelling."
        )

    lrc_text = lyrics_transcriber.romanize_if_devanagari(lrc_text)

    # 3. Align LRC timestamps into musical bars (auto-triggering MMS_FA neural alignment)
    bars, full_transcript = lyrics_transcriber.align_lrc_to_bars(song_data["bars"], lrc_text)
    is_neural = False

    if audio_path and os.path.exists(audio_path):
        try:
            print(f"🧠 Auto-triggering MMS_FA neural forced alignment for {song_id}...")
            res_neural = lyrics_transcriber.neural_align_lyrics_to_bars(
                audio_path=audio_path,
                bars=song_data["bars"],
                lyrics_text=lrc_text
            )
            min_expected_words = max(5, int(len(full_transcript.splitlines()) * 0.4))
            if res_neural.get("words_count", 0) >= min_expected_words:
                bars = res_neural["bars"]
                full_transcript = res_neural["full_transcript"] or full_transcript
                is_neural = True
                print(f"✅ Auto acoustic forced alignment complete ({res_neural.get('words_count')} words)")
            else:
                print(f"⚠️ MMS_FA aligned {res_neural.get('words_count', 0)} words (< min {min_expected_words}). Preserving robust LRC-timed bars.")
        except Exception as e:
            print(f"⚠️ Neural alignment fallback to standard LRC: {e}")

    # 4. Save and return
    updated = lm.update_song_data(song_id, {
        "bars": bars,
        "lrc_lyrics": lrc_text,
        "full_transcript": full_transcript,
        "lyrics_source": source,
        "lyrics_aligned": True,
        "lyrics_neural_aligned": is_neural
    })

    # Prepare preview snippet
    preview_lines = [line.strip() for line in lrc_text.splitlines() if line.strip() and not line.startswith(('[ar:', '[ti:', '[al:', '[by:', '[length:'))]
    sample_preview = "\n".join(preview_lines[:6])

    bounds = lyrics_transcriber.get_lrc_bounds(lrc_text)
    song_dur = float(song_data.get("duration") or (song_data.get("metadata") or {}).get("duration") or 0)
    duration_warning = None
    if bounds["last"] is not None and song_dur > 0 and bounds["last"] > song_dur + 10.0:
        diff = round(bounds["last"] - song_dur, 1)
        duration_warning = f"Fetched LRC ends {diff}s after song duration ({round(bounds['last'])}s vs {round(song_dur)}s). Use Shift/Anchor Lyrics if misaligned."

    return JSONResponse({
        "song_id": song_id,
        "success": True,
        "source": source,
        "query": query,
        "preview": sample_preview,
        "total_lines": len(preview_lines),
        "duration_warning": duration_warning,
        "lrc_bounds": bounds,
        "song": updated or song_data,
    })

@app.post("/api/songs/{song_id}/shift_lyrics")
async def shift_song_lyrics_endpoint(song_id: str, payload: dict = Body(...)):
    """
    Shift all LRC timestamps for a song either by a relative delta_sec
    or by anchoring the first LRC line to anchor_time (seconds).
    """
    import lyrics_transcriber

    song_data = lm.get_cached_song(song_id)
    if not song_data:
        raise HTTPException(status_code=404, detail="Song not found in library")

    lrc_text = song_data.get("lrc_lyrics") or ""
    bounds = lyrics_transcriber.get_lrc_bounds(lrc_text)
    if bounds["count"] == 0 or bounds["first"] is None:
        raise HTTPException(status_code=400, detail="Song has no timestamped LRC lyrics to shift")

    if payload.get("anchor_time") is not None:
        anchor_time = max(0.0, float(payload["anchor_time"]))
        delta_sec = anchor_time - bounds["first"]
    elif payload.get("delta_sec") is not None:
        delta_sec = float(payload["delta_sec"])
    else:
        raise HTTPException(status_code=400, detail="Provide either 'delta_sec' or 'anchor_time'")

    scope = str(payload.get("scope") or "all").lower()
    if scope not in ("all", "after", "before"):
        raise HTTPException(status_code=400, detail="scope must be 'all', 'after', or 'before'")
    pivot_time = float(payload["pivot_time"]) if payload.get("pivot_time") is not None else None

    shifted_lrc = lyrics_transcriber.shift_lrc_timestamps(lrc_text, delta_sec, scope=scope, pivot_time=pivot_time)
    bars, full_transcript = lyrics_transcriber.align_lrc_to_bars(song_data.get("bars") or [], shifted_lrc)
    new_bounds = lyrics_transcriber.get_lrc_bounds(shifted_lrc)

    updated = lm.update_song_data(song_id, {
        "bars": bars,
        "lrc_lyrics": shifted_lrc,
        "full_transcript": full_transcript,
        "lyrics_aligned": True,
        "lyrics_neural_aligned": False,
    })

    return JSONResponse({
        "success": True,
        "song_id": song_id,
        "delta_sec": round(delta_sec, 2),
        "scope": scope,
        "pivot_time": pivot_time,
        "lrc_bounds": new_bounds,
        "song": updated,
    })

_deep_align_lock = threading.Lock()
_deep_align_jobs = {}

@app.get("/api/songs/{song_id}/deep_align/status")
async def get_deep_align_status(song_id: str):
    """Return progress/status of global MMS_FA deep re-alignment for a song."""
    with _deep_align_lock:
        job = dict(_deep_align_jobs.get(song_id, {}))
    return JSONResponse({
        "song_id": song_id,
        "in_progress": bool(job.get("in_progress", False)),
        "progress": job.get("progress", 0),
        "message": job.get("message", ""),
        "used_vocal_stem": job.get("used_vocal_stem"),
        "error": job.get("error"),
        "done": bool(job.get("done", False)),
    })

import time

def _infer_lyric_version_key(song_data: dict) -> str:
    cur = song_data.get("active_lyric_version")
    if cur in ("lrc", "deep", "asr_0.6b", "asr_1.7b", "asr"):
        return cur
    method = str(song_data.get("lyrics_align_method") or "")
    if "1.7b" in method:
        return "asr_1.7b"
    if "0.6b" in method:
        return "asr_0.6b"
    if "asr" in method or "qwen" in method:
        return "asr_0.6b"
    if "global_mms" in method or "deep" in method:
        return "deep"
    return "lrc"


def _make_lyric_overlay(bars: list, full_transcript: str, lrc_lyrics: str, method: str, label: str) -> dict:
    return {
        "label": label,
        "method": method,
        "full_transcript": full_transcript or "",
        "lrc_lyrics": lrc_lyrics or "",
        "saved_at": int(time.time()),
        "bars_overlay": [
            {
                "lyrics": b.get("lyrics", ""),
                "word_timings": b.get("word_timings"),
            }
            for b in (bars or [])
        ],
    }


def _persist_lyric_version(song_id: str, song_data: dict, version_key: str, bars: list, full_transcript: str, lrc_lyrics: str, method: str, label: str):
    versions = dict(song_data.get("lyric_versions") or {})
    # Preserve existing alignment as a switchable version if not yet snapshotted
    existing_bars = song_data.get("bars") or []
    has_existing_lyrics = any((b.get("lyrics") or "").strip() for b in existing_bars)
    if has_existing_lyrics:
        prev_key = _infer_lyric_version_key(song_data)
        if prev_key not in versions and prev_key != version_key:
            prev_label = {
                "lrc": "LRC-Anchored Align",
                "deep": "Deep Align (Ignore LRC)",
                "asr": "Offline Transcribe + Align",
                "asr_0.6b": "Offline Transcribe (0.6B) + Align",
                "asr_1.7b": "Offline Transcribe (1.7B) + Align",
            }.get(prev_key, prev_key)
            prev_method = song_data.get("lyrics_align_method") or (
                "lrc_mms" if prev_key == "lrc" else "global_mms"
            )
            versions[prev_key] = _make_lyric_overlay(
                existing_bars,
                song_data.get("full_transcript", ""),
                song_data.get("lrc_lyrics", ""),
                prev_method,
                prev_label,
            )

    versions[version_key] = _make_lyric_overlay(bars, full_transcript, lrc_lyrics, method, label)
    return lm.update_song_data(song_id, {
        "bars": bars,
        "lrc_lyrics": lrc_lyrics,
        "full_transcript": full_transcript,
        "lyrics_aligned": True,
        "lyrics_neural_aligned": True,
        "lyrics_align_method": method,
        "lyric_versions": versions,
        "active_lyric_version": version_key,
    })


@app.post("/api/songs/{song_id}/switch_lyric_version")
async def switch_lyric_version_endpoint(song_id: str, payload: dict = Body(...)):
    song_data = lm.get_cached_song(song_id)
    if not song_data:
        raise HTTPException(status_code=404, detail="Song not found in library")
    target = str((payload or {}).get("version", "")).strip()
    versions = song_data.get("lyric_versions") or {}
    if target not in versions:
        raise HTTPException(status_code=404, detail=f"No saved '{target}' lyric alignment version for this song")

    # Make sure current active version is snapshotted before switching away
    cur_key = _infer_lyric_version_key(song_data)
    cur_bars = song_data.get("bars") or []
    if cur_key not in versions and any((b.get("lyrics") or "").strip() for b in cur_bars):
        versions[cur_key] = _make_lyric_overlay(
            cur_bars,
            song_data.get("full_transcript", ""),
            song_data.get("lrc_lyrics", ""),
            song_data.get("lyrics_align_method") or ("lrc_mms" if cur_key == "lrc" else "global_mms"),
            {"lrc": "LRC-Anchored Align", "deep": "Deep Align (Ignore LRC)", "asr": "Offline Transcribe + Align"}.get(cur_key, cur_key),
        )

    entry = versions[target]
    overlay = entry.get("bars_overlay") or []
    new_bars = []
    for i, b in enumerate(cur_bars):
        nb = dict(b)
        if i < len(overlay):
            nb["lyrics"] = overlay[i].get("lyrics", "")
            wt = overlay[i].get("word_timings")
            if wt is not None:
                nb["word_timings"] = wt
            else:
                nb.pop("word_timings", None)
        else:
            nb["lyrics"] = ""
            nb.pop("word_timings", None)
        new_bars.append(nb)

    updated = lm.update_song_data(song_id, {
        "bars": new_bars,
        "full_transcript": entry.get("full_transcript", ""),
        "lrc_lyrics": entry.get("lrc_lyrics", song_data.get("lrc_lyrics", "")),
        "lyrics_aligned": True,
        "lyrics_neural_aligned": True,
        "lyrics_align_method": entry.get("method", target),
        "lyric_versions": versions,
        "active_lyric_version": target,
    })
    return JSONResponse(updated or song_data)


@app.post("/api/songs/{song_id}/deep_align")
async def start_deep_align_endpoint(song_id: str, payload: dict = Body(default={})):
    """
    Start background global whole-song MMS_FA alignment that ignores LRC timestamps.
    Accepts optional {"lyrics_text": "..."} to align newly pasted plain-text or LRC lyrics directly.
    Automatically prefers library/stems/<song_id>/vocals.opus if available.
    """
    song_data = lm.get_cached_song(song_id)
    if not song_data:
        raise HTTPException(status_code=404, detail="Song not found in library")

    provided_lyrics = ((payload or {}).get("lyrics_text") or "").strip()
    version_key = str((payload or {}).get("source") or "deep").strip().lower()
    if version_key not in ("deep", "asr", "asr_0.6b", "asr_1.7b"):
        version_key = "deep"
    lyrics_text = provided_lyrics or (song_data.get("lrc_lyrics") or "").strip() or (song_data.get("full_transcript") or "").strip()
    if not lyrics_text:
        raise HTTPException(status_code=400, detail="Song has no lyrics to align")

    with _deep_align_lock:
        if _deep_align_jobs.get(song_id, {}).get("in_progress"):
            return JSONResponse(dict(_deep_align_jobs[song_id]))
        _deep_align_jobs[song_id] = {
            "song_id": song_id,
            "in_progress": True,
            "progress": 5,
            "message": "Starting global alignment...",
            "used_vocal_stem": None,
            "error": None,
            "done": False,
        }

    def _run_deep():
        import lyrics_transcriber
        try:
            stem_paths = stem_separator.get_stem_paths(song_id)
            use_vocal = os.path.isfile(stem_paths["vocals"]) and os.path.getsize(stem_paths["vocals"]) > 0
            if use_vocal:
                audio_path = stem_paths["vocals"]
            else:
                audio_path, _ = lm.get_streamable_audio_path(song_id)
            if not audio_path or not os.path.exists(audio_path):
                raise FileNotFoundError("Audio file not found for song")

            with _deep_align_lock:
                _deep_align_jobs[song_id]["used_vocal_stem"] = use_vocal

            def _cb(info):
                with _deep_align_lock:
                    _deep_align_jobs[song_id]["progress"] = int(info.get("pct", 10))
                    prefix = "🎤 Vocals" if use_vocal else "🎵 Mix"
                    _deep_align_jobs[song_id]["message"] = f"{prefix} · {info.get('message', '')}"

            res = lyrics_transcriber.deep_align_lyrics_to_bars(
                audio_path=audio_path,
                bars=song_data.get("bars") or [],
                lyrics_text=lyrics_text,
                is_vocal_stem=use_vocal,
                progress_callback=_cb,
            )

            method_name = (
                ("qwen_asr_vocals" if use_vocal else "qwen_asr")
                if version_key == "asr"
                else ("global_mms_vocals" if use_vocal else "global_mms")
            )
            label_name = (
                "Offline Transcribe + Align"
                if version_key == "asr"
                else "Deep Align (Ignore LRC)"
            )
            _persist_lyric_version(
                song_id=song_id,
                song_data=song_data,
                version_key=version_key,
                bars=res["bars"],
                full_transcript=res["full_transcript"],
                lrc_lyrics=res["lrc_lyrics"],
                method=method_name,
                label=label_name,
            )

            with _deep_align_lock:
                _deep_align_jobs[song_id].update({
                    "in_progress": False,
                    "progress": 100,
                    "message": f"Aligned {res['words_count']} words ({'vocals stem' if use_vocal else 'full mix'})",
                    "error": None,
                    "done": True,
                })
        except Exception as e:
            print(f"❌ Deep alignment failed for {song_id}: {e}")
            with _deep_align_lock:
                _deep_align_jobs[song_id].update({
                    "in_progress": False,
                    "error": str(e),
                    "message": f"Failed: {e}",
                    "done": False,
                })

    threading.Thread(target=_run_deep, daemon=True, name=f"deep-align-{song_id}").start()
    return JSONResponse(dict(_deep_align_jobs[song_id]))

@app.post("/api/songs/{song_id}/search_lyrics")
async def search_lyrics_endpoint(song_id: str, payload: dict = Body(default={})):
    """
    Search online synced lyrics databases (LRCLIB, NetEase, Musixmatch) without applying immediately.
    Populates the lyrics editor in the UI so user can review, edit, or sync manually.
    """
    song_data = lm.get_cached_song(song_id)
    if not song_data:
        raise HTTPException(status_code=404, detail="Song not found")

    import syncedlyrics

    meta = song_data.get("metadata", {})
    query = payload.get("query", "").strip()
    title = payload.get("title", "").strip()
    artist = payload.get("artist", "").strip()

    if not query:
        if title and artist:
            query = f"{artist} - {title}"
        elif title:
            query = title
        elif meta.get("artist") and meta.get("title") and meta["artist"] != "Unknown Artist":
            query = f"{meta['artist']} - {meta['title']}"
        elif meta.get("title") and meta["title"] != "--":
            query = meta["title"]
        else:
            query = os.path.splitext(song_data.get("filename", ""))[0]

    print(f"🌐 Querying online lyrics databases for '{query}'...")
    try:
        lrc_text = syncedlyrics.search(query, synced_only=True)
        if not lrc_text:
            lrc_text = syncedlyrics.search(query, synced_only=False)
    except Exception as e:
        print(f"Lyrics search error for '{query}': {e}")
        raise HTTPException(status_code=500, detail=f"Lyrics search failed: {e}")

    if not lrc_text:
        raise HTTPException(
            status_code=404,
            detail=f"No lyrics found for '{query}'. Try varying the title or artist spelling."
        )

    import lyrics_transcriber
    lrc_text = lyrics_transcriber.romanize_if_devanagari(lrc_text)

    preview_lines = [l.strip() for l in lrc_text.splitlines() if l.strip() and not l.startswith(('[ar:', '[ti:', '[al:', '[by:', '[length:'))]
    return JSONResponse({
        "query": query,
        "lyrics": lrc_text,
        "preview": "\n".join(preview_lines[:6]),
        "total_lines": len(preview_lines),
        "source": "syncedlyrics_api"
    })

@app.get("/api/asr/models")
async def list_asr_models_endpoint():
    import asr_transcriber
    return JSONResponse({"models": asr_transcriber.list_models_status()})


@app.post("/api/songs/{song_id}/transcribe_lyrics")
async def transcribe_lyrics_endpoint(song_id: str, payload: dict = Body(default={})):
    """Start background Qwen3-ASR transcription -> auto Deep Align -> cache as asr_0.6b / asr_1.7b."""
    import asr_transcriber
    song_data = lm.get_cached_song(song_id)
    if not song_data:
        raise HTTPException(status_code=404, detail="Song not found")
    model_key = str(payload.get("model", "0.6b")).lower()
    language = str(payload.get("language", "auto"))
    auto_align = bool(payload.get("auto_align", True))
    if model_key not in asr_transcriber.ASR_MODELS:
        raise HTTPException(status_code=400, detail=f"Unknown model '{model_key}'")

    existing = asr_transcriber.get_job_status(song_id)
    if existing.get("status") == "running":
        return JSONResponse(existing)

    # Start transcription job
    status = asr_transcriber.start_transcribe(song_id, model_key=model_key, language=language)

    if auto_align:
        def _watch_and_align():
            import lyrics_transcriber
            # Poll until transcription completes
            while True:
                time.sleep(1.5)
                st = asr_transcriber.get_job_status(song_id)
                if st.get("status") == "error":
                    return
                if st.get("status") in ("done_transcribe", "done") and st.get("text"):
                    transcript = st["text"]
                    break
            # Immediately chain Deep Align in the background
            version_key = f"asr_{model_key}"
            label_name = f"Offline Transcribe ({model_key.upper()}) + Align"
            try:
                asr_transcriber._set_job(
                    song_id,
                    status="running",
                    phase="aligning",
                    pct=76,
                    model_key=model_key,
                    text=transcript,
                    message=f"Aligning {model_key.upper()} transcript to chords…",
                )
                fresh_song = lm.get_cached_song(song_id) or song_data
                stem_paths = stem_separator.get_stem_paths(song_id)
                use_vocal = os.path.isfile(stem_paths["vocals"]) and os.path.getsize(stem_paths["vocals"]) > 0
                audio_path = stem_paths["vocals"] if use_vocal else lm.get_streamable_audio_path(song_id)[0]
                if not audio_path or not os.path.exists(audio_path):
                    raise FileNotFoundError("Audio file not found for alignment")

                def _cb(info):
                    raw_pct = int(info.get("pct", 10))
                    mapped = 76 + int(raw_pct * 0.22)
                    asr_transcriber._set_job(
                        song_id,
                        status="running",
                        phase="aligning",
                        pct=min(98, mapped),
                        model_key=model_key,
                        message=f"Aligning {model_key.upper()} transcript · {info.get('message', '')}",
                    )

                res = lyrics_transcriber.deep_align_lyrics_to_bars(
                    audio_path=audio_path,
                    bars=fresh_song.get("bars") or [],
                    lyrics_text=transcript,
                    is_vocal_stem=use_vocal,
                    progress_callback=_cb,
                )
                method_name = f"qwen_asr_{model_key}_vocals" if use_vocal else f"qwen_asr_{model_key}"
                _persist_lyric_version(
                    song_id=song_id,
                    song_data=fresh_song,
                    version_key=version_key,
                    bars=res["bars"],
                    full_transcript=res["full_transcript"] or transcript,
                    lrc_lyrics=res.get("lrc_lyrics", ""),
                    method=method_name,
                    label=label_name,
                )
                asr_transcriber._set_job(
                    song_id,
                    status="done",
                    phase="done",
                    pct=100,
                    model_key=model_key,
                    version_key=version_key,
                    text=transcript,
                    message=f"{label_name} complete ({res['words_count']} words aligned)!",
                )
            except Exception as exc:
                print(f"❌ Auto-align after ASR failed for {song_id}: {exc}")
                asr_transcriber._set_job(
                    song_id,
                    status="error",
                    phase="error",
                    model_key=model_key,
                    text=transcript,
                    error=f"Transcription succeeded, but alignment failed: {exc}",
                )

        threading.Thread(target=_watch_and_align, daemon=True, name=f"asr-align-{song_id}").start()

    return JSONResponse(status)


@app.get("/api/songs/{song_id}/transcribe_lyrics/status")
async def transcribe_lyrics_status_endpoint(song_id: str):
    import asr_transcriber
    return JSONResponse(asr_transcriber.get_job_status(song_id))


@app.post("/api/songs/{song_id}/apply_lyrics")
async def apply_lyrics_endpoint(song_id: str, payload: dict = Body(...)):
    """
    Apply lyrics (from user edits, manual demo lyrics, or online search) directly into musical bars.
    Supports timestamped LRC format as well as plain text.
    """
    song_data = lm.get_cached_song(song_id)
    if not song_data:
        raise HTTPException(status_code=404, detail="Song not found")

    lyrics_text = payload.get("lyrics", "").strip()
    source = payload.get("source", "manual")
    run_neural = payload.get("run_neural", False)

    if not lyrics_text:
        raise HTTPException(status_code=400, detail="Lyrics text cannot be empty")

    import lyrics_transcriber
    lyrics_text = lyrics_transcriber.romanize_if_devanagari(lyrics_text)
    audio_path, _ = lm.get_streamable_audio_path(song_id)

    has_timestamps = "[" in lyrics_text and "]" in lyrics_text
    is_neural = False

    if has_timestamps:
        bars, full_transcript = lyrics_transcriber.align_lrc_to_bars(song_data["bars"], lyrics_text)
        if run_neural and audio_path and os.path.exists(audio_path):
            try:
                res_neural = lyrics_transcriber.neural_align_lyrics_to_bars(
                    audio_path=audio_path,
                    bars=song_data["bars"],
                    lyrics_text=lyrics_text
                )
                min_expected_words = max(5, int(len(full_transcript.splitlines()) * 0.4))
                if res_neural.get("words_count", 0) >= min_expected_words:
                    bars = res_neural["bars"]
                    full_transcript = res_neural["full_transcript"] or full_transcript
                    is_neural = True
            except Exception as e:
                print(f"Neural alignment fallback: {e}")
    else:
        # Plain text without timestamps
        if audio_path and os.path.exists(audio_path):
            try:
                res_neural = lyrics_transcriber.neural_align_lyrics_to_bars(
                    audio_path=audio_path,
                    bars=song_data["bars"],
                    lyrics_text=lyrics_text
                )
                bars = res_neural["bars"]
                full_transcript = res_neural["full_transcript"]
                is_neural = True
            except Exception as e:
                print(f"Neural alignment failed, falling back to basic distribution: {e}")
                bars, full_transcript = lyrics_transcriber.align_lrc_to_bars(song_data["bars"], lyrics_text)
        else:
            bars, full_transcript = lyrics_transcriber.align_lrc_to_bars(song_data["bars"], lyrics_text)

    updated = lm.update_song_data(song_id, {
        "bars": bars,
        "lrc_lyrics": lyrics_text,
        "full_transcript": full_transcript,
        "lyrics_source": source,
        "lyrics_aligned": True,
        "lyrics_neural_aligned": is_neural
    })

    bars_with_lyrics = len([b for b in bars if b.get("lyrics")])
    return JSONResponse({
        "song": updated or song_data,
        "total_bars_with_lyrics": bars_with_lyrics,
        "source": source
    })

@app.post("/api/import_youtube")
async def import_youtube_endpoint(payload: dict = Body(...)):
    """
    Downloads audio directly from YouTube via yt-dlp, extracts clean metadata,
    preserves native Opus stream without re-encoding, runs BTC chord analysis,
    auto-syncs lyrics, and saves to the library.
    """
    url = payload.get("url", "").strip()
    if not url:
        raise HTTPException(status_code=400, detail="No YouTube URL provided")

    import yt_dlp
    import hashlib
    import tempfile
    import subprocess

    with tempfile.TemporaryDirectory() as tmpdir:
        out_tmpl = os.path.join(tmpdir, "%(id)s.%(ext)s")
        ydl_opts = {
            "format": "bestaudio[ext=opus]/bestaudio/best",
            "outtmpl": out_tmpl,
            "quiet": True,
            "noplaylist": True,
            "js_runtimes": {"node": {}},
        }
        try:
            with yt_dlp.YoutubeDL(ydl_opts) as ydl:
                info = ydl.extract_info(url, download=True)
                downloaded_file = ydl.prepare_filename(info)
        except Exception as e:
            raise HTTPException(status_code=400, detail=f"YouTube extraction failed: {str(e)}")

        if not os.path.exists(downloaded_file):
            raise HTTPException(status_code=500, detail="Downloaded YouTube audio file not found")

        video_id = info.get("id") or hashlib.sha256(url.encode()).hexdigest()[:11]
        song_id = hashlib.sha256(f"youtube_{video_id}".encode()).hexdigest()[:16]

        # Check if already cached
        cached = lm.get_cached_song(song_id)
        if cached:
            print(f"⚡ Returning cached YouTube song: {cached.get('filename')} (ID: {song_id})")
            return JSONResponse(cached)

        raw_title = info.get("title") or "YouTube Audio"
        uploader = info.get("channel") or info.get("uploader") or ""
        artist, clean_title = clean_youtube_title(raw_title, uploader)

        target_opus = os.path.join(lm.AUDIO_DIR, f"{song_id}.opus")

        # Check codec: if opus, stream copy (zero re-encoding!); otherwise transcode
        try:
            import av
            is_opus = False
            with av.open(downloaded_file) as c:
                if c.streams.audio and c.streams.audio[0].codec_context.name.lower() == 'opus':
                    is_opus = True

            if is_opus:
                cmd = ["ffmpeg", "-y", "-i", downloaded_file, "-c:a", "copy", "-v", "error", target_opus]
                subprocess.run(cmd, check=True)
            else:
                lm.transcode_to_opus_96k(downloaded_file, target_opus)
        except Exception as e:
            print(f"Stream copy failed ({e}), transcoding to Opus 96k...")
            lm.transcode_to_opus_96k(downloaded_file, target_opus)

        # Run BTC chord analysis
        print(f"🎵 Analyzing YouTube song: '{clean_title}' by '{artist}' (ID: {song_id})...")
        result = analyzer.analyze(target_opus)
        result["filename"] = f"{artist} - {clean_title}.opus"

        metadata = {
            "title": clean_title,
            "artist": artist,
            "album": info.get("album") or "YouTube",
            "duration": round(float(info.get("duration") or result.get("duration", 0)), 2),
            "format": "Opus (YouTube Audio)",
            "youtube_url": url,
            "youtube_id": video_id,
            "thumbnail": info.get("thumbnail")
        }
        result["metadata"] = metadata

        # Auto-fetch and sync lyrics online (with automatic MMS_FA neural alignment)
        lyrics_res = auto_sync_lyrics_for_song(result["bars"], metadata, result["filename"], audio_path=target_opus)
        result.update(lyrics_res)

        # Save to library
        saved_data = lm.save_song(
            song_id=song_id,
            analysis_data=result,
            audio_path=target_opus,
            ext=".opus"
        )
        saved_data["is_cached"] = False
        try:
            stem_separator.enqueue_batch([song_id])
        except Exception as _stem_err:
            print(f"Auto stem separation queue warning for {song_id}: {_stem_err}")
        print(f"✅ Saved YouTube song to library: {clean_title} (ID: {song_id})")
        return JSONResponse(saved_data)

@app.post("/api/songs/{song_id}/neural_align")
async def neural_align_endpoint(song_id: str, stream: bool = False):
    """
    Runs acoustic forced alignment with Meta MMS_FA on the song's audio and lyrics,
    accurately slotting words into musical bars with pickup snapping and rest-bar protection.
    If stream=True, streams line-by-line NDJSON progress updates.
    """
    song_data = lm.get_cached_song(song_id)
    if not song_data:
        raise HTTPException(status_code=404, detail="Song not found")

    audio_path, _ = lm.get_streamable_audio_path(song_id)
    if not audio_path or not os.path.exists(audio_path):
        raise HTTPException(status_code=404, detail="Audio file not found")

    lrc_text = song_data.get("lrc_lyrics")
    if not lrc_text:
        meta = song_data.get("metadata", {})
        lrc_text = meta.get("embedded_lyrics")
    if not lrc_text:
        lrc_text = song_data.get("full_transcript")

    if not lrc_text:
        raise HTTPException(status_code=400, detail="No lyrics found to align. Fetch or paste lyrics first.")

    import lyrics_transcriber

    if stream:
        async def event_generator():
            queue = asyncio.Queue()
            loop = asyncio.get_running_loop()

            def sync_callback(info):
                loop.call_soon_threadsafe(queue.put_nowait, info)

            def worker():
                try:
                    res = lyrics_transcriber.neural_align_lyrics_to_bars(
                        audio_path=audio_path,
                        bars=song_data["bars"],
                        lyrics_text=lrc_text,
                        progress_callback=sync_callback
                    )
                    updated = _persist_lyric_version(
                        song_id=song_id,
                        song_data=song_data,
                        version_key="lrc",
                        bars=res["bars"],
                        full_transcript=res["full_transcript"] or song_data.get("full_transcript", ""),
                        lrc_lyrics=song_data.get("lrc_lyrics", ""),
                        method="lrc_mms",
                        label="LRC-Anchored Align",
                    )
                    loop.call_soon_threadsafe(queue.put_nowait, {"phase": "done", "song": updated or song_data})
                except Exception as e:
                    import traceback
                    traceback.print_exc()
                    loop.call_soon_threadsafe(queue.put_nowait, {"phase": "error", "error": str(e)})

            thread = threading.Thread(target=worker, daemon=True)
            thread.start()

            while True:
                item = await queue.get()
                yield json.dumps(item) + "\n"
                if item.get("phase") in ("done", "error"):
                    break

        return StreamingResponse(event_generator(), media_type="application/x-ndjson")

    try:
        print(f"🧠 Running MMS_FA neural alignment for {song_id}...")
        res = lyrics_transcriber.neural_align_lyrics_to_bars(
            audio_path=audio_path,
            bars=song_data["bars"],
            lyrics_text=lrc_text
        )
        updated = _persist_lyric_version(
            song_id=song_id,
            song_data=song_data,
            version_key="lrc",
            bars=res["bars"],
            full_transcript=res["full_transcript"] or song_data.get("full_transcript", ""),
            lrc_lyrics=song_data.get("lrc_lyrics", ""),
            method="lrc_mms",
            label="LRC-Anchored Align",
        )
        return JSONResponse(updated or song_data)
    except Exception as e:
        import traceback
        traceback.print_exc()
        return JSONResponse({"error": str(e)}, status_code=500)

@app.post("/api/songs/{song_id}/align_lyrics")
async def align_lyrics_endpoint(song_id: str, payload: dict = Body(...), stream: bool = False):
    """Force-align user-provided lyrics to audio timestamps using MMS_FA neural aligner."""
    song_data = lm.get_cached_song(song_id)
    if not song_data:
        raise HTTPException(status_code=404, detail="Song not found")

    audio_path, _ = lm.get_streamable_audio_path(song_id)
    if not audio_path or not os.path.exists(audio_path):
        raise HTTPException(status_code=404, detail="Audio file not found")

    lyrics_text = payload.get("lyrics", "").strip()
    if not lyrics_text:
        raise HTTPException(status_code=400, detail="No lyrics provided")

    import lyrics_transcriber

    if stream:
        async def event_generator():
            queue = asyncio.Queue()
            loop = asyncio.get_running_loop()

            def sync_callback(info):
                loop.call_soon_threadsafe(queue.put_nowait, info)

            def worker():
                try:
                    res = lyrics_transcriber.neural_align_lyrics_to_bars(
                        audio_path=audio_path,
                        bars=song_data["bars"],
                        lyrics_text=lyrics_text,
                        progress_callback=sync_callback
                    )
                    has_lrc = ("[" in lyrics_text and "]" in lyrics_text)
                    update_fields = {
                        "bars": res["bars"],
                        "official_lyrics": lyrics_text,
                        "full_transcript": res["full_transcript"] or lyrics_text,
                        "lyrics_aligned": True,
                        "lyrics_neural_aligned": True
                    }
                    if has_lrc:
                        update_fields["lrc_lyrics"] = lyrics_text

                    updated = lm.update_song_data(song_id, update_fields)
                    loop.call_soon_threadsafe(queue.put_nowait, {"phase": "done", "song": updated or song_data})
                except Exception as e:
                    import traceback
                    traceback.print_exc()
                    loop.call_soon_threadsafe(queue.put_nowait, {"phase": "error", "error": str(e)})

            thread = threading.Thread(target=worker, daemon=True)
            thread.start()

            while True:
                item = await queue.get()
                yield json.dumps(item) + "\n"
                if item.get("phase") in ("done", "error"):
                    break

        return StreamingResponse(event_generator(), media_type="application/x-ndjson")

    try:
        print(f"🎯 Running MMS_FA neural alignment for song {song_id} on provided lyrics...")
        res = lyrics_transcriber.neural_align_lyrics_to_bars(
            audio_path=audio_path,
            bars=song_data["bars"],
            lyrics_text=lyrics_text
        )
        has_lrc = ("[" in lyrics_text and "]" in lyrics_text)
        update_fields = {
            "bars": res["bars"],
            "official_lyrics": lyrics_text,
            "full_transcript": res["full_transcript"] or lyrics_text,
            "lyrics_aligned": True,
            "lyrics_neural_aligned": True
        }
        if has_lrc:
            update_fields["lrc_lyrics"] = lyrics_text

        updated = lm.update_song_data(song_id, update_fields)
        return JSONResponse(updated or song_data)
    except Exception as e:
        import traceback
        traceback.print_exc()
        return JSONResponse({"error": str(e)}, status_code=500)

@app.post("/api/analyze")
async def analyze_file_endpoint(
    audio: UploadFile = File(...),
    file_path: Optional[str] = Form(None)
):
    """
    Accepts audio upload, checks cache by hash/path.
    If cached: returns immediately (0 seconds).
    If new: runs BTC model, extracts full metadata, saves to disk library, returns result.
    """
    content = await audio.read()
    orig_filename = audio.filename or "song.mp3"
    ext = os.path.splitext(orig_filename)[1] or ".mp3"

    song_id = lm.compute_song_id(file_bytes=content, file_path=file_path, filename=orig_filename)

    # 1. Check if already calculated
    cached = lm.get_cached_song(song_id)
    if cached:
        print(f"⚡ Returning cached chords for {orig_filename} (Song ID: {song_id})")
        return JSONResponse(cached)

    # 2. Save to temp file for inference and metadata extraction
    with tempfile.NamedTemporaryFile(delete=False, suffix=ext) as tmp:
        tmp.write(content)
        tmp_path = tmp.name

    try:
        print(f"🎵 Analyzing new song: {orig_filename} (Song ID: {song_id})...")
        metadata = lm.extract_metadata(tmp_path, original_filename=orig_filename)
        if file_path:
            metadata["source_path"] = file_path

        # Run BTC analysis
        result = analyzer.analyze(tmp_path)
        result["filename"] = orig_filename
        result["metadata"] = metadata

        # Auto-fetch and sync lyrics (embedded or online, with automatic MMS_FA neural alignment)
        lyrics_res = auto_sync_lyrics_for_song(result["bars"], metadata, orig_filename, audio_path=tmp_path)
        result.update(lyrics_res)

        # 3. Save to persistent file storage
        saved_data = lm.save_song(
            song_id=song_id,
            analysis_data=result,
            audio_path=tmp_path,
            ext=ext
        )
        saved_data["is_cached"] = False
        try:
            stem_separator.enqueue_batch([song_id])
        except Exception as _stem_err:
            print(f"Auto stem separation queue warning for {song_id}: {_stem_err}")
        print(f"✅ Saved song {orig_filename} to library (Song ID: {song_id})")
        return JSONResponse(saved_data)
    except Exception as e:
        import traceback
        traceback.print_exc()
        return JSONResponse({"error": str(e)}, status_code=500)
    finally:
        if os.path.exists(tmp_path):
            os.remove(tmp_path)

@app.post("/api/analyze_path")
async def analyze_path_endpoint(payload: dict = Body(...)):
    """Analyze a song directly by absolute local path on the machine."""
    path = payload.get("path")
    if not path or not os.path.exists(path):
        raise HTTPException(status_code=400, detail=f"Path not found: {path}")

    filename = os.path.basename(path)
    ext = os.path.splitext(path)[1]
    song_id = lm.compute_song_id(file_path=path, filename=filename)

    cached = lm.get_cached_song(song_id)
    if cached:
        print(f"⚡ Returning cached chords for path: {path} (Song ID: {song_id})")
        return JSONResponse(cached)

    try:
        metadata = lm.extract_metadata(path, original_filename=filename)
        metadata["source_path"] = path

        result = analyzer.analyze(path)
        result["filename"] = filename
        result["metadata"] = metadata

        # Auto-fetch and sync lyrics (embedded or online, with automatic MMS_FA neural alignment)
        lyrics_res = auto_sync_lyrics_for_song(result["bars"], metadata, filename, audio_path=path)
        result.update(lyrics_res)

        saved_data = lm.save_song(
            song_id=song_id,
            analysis_data=result,
            audio_path=path,
            ext=ext,
            is_instrumental=payload.get("is_instrumental", False)
        )
        saved_data["is_cached"] = False
        try:
            stem_separator.enqueue_batch([song_id])
        except Exception as _stem_err:
            print(f"Auto stem separation queue warning for {song_id}: {_stem_err}")
        return JSONResponse(saved_data)
    except Exception as e:
        import traceback
        traceback.print_exc()
        return JSONResponse({"error": str(e)}, status_code=500)

class RemoteAudioHub:
    """In-memory relay pairing one PC 'speaker' tab with LAN 'remote' controller tabs."""

    def __init__(self):
        self.speaker: Optional[WebSocket] = None
        self.remotes: set[WebSocket] = set()
        self.last_state: dict = {}

    async def _send_json(self, ws: Optional[WebSocket], payload: dict) -> bool:
        if ws is None:
            return False
        try:
            await ws.send_json(payload)
            return True
        except Exception:
            return False

    async def broadcast_status(self):
        msg = {
            "type": "status",
            "speaker_connected": self.speaker is not None,
            "remote_count": len(self.remotes),
            "state": self.last_state,
        }
        await self._send_json(self.speaker, msg)
        dead = []
        for ws in list(self.remotes):
            if not await self._send_json(ws, msg):
                dead.append(ws)
        for ws in dead:
            self.remotes.discard(ws)

    async def set_role(self, ws: WebSocket, role: str):
        if role == "speaker":
            self.remotes.discard(ws)
            if self.speaker is not None and self.speaker is not ws:
                await self._send_json(self.speaker, {"type": "demoted"})
            self.speaker = ws
        elif role == "remote":
            if self.speaker is ws:
                self.speaker = None
            self.remotes.add(ws)
        else:
            if self.speaker is ws:
                self.speaker = None
            self.remotes.discard(ws)
        await self.broadcast_status()

    async def disconnect(self, ws: WebSocket):
        changed = False
        if self.speaker is ws:
            self.speaker = None
            changed = True
        if ws in self.remotes:
            self.remotes.discard(ws)
            changed = True
        if changed:
            await self.broadcast_status()

    async def relay_state(self, ws: WebSocket, data: dict):
        if self.speaker is not ws:
            return
        self.last_state = data
        dead = []
        for r in list(self.remotes):
            if not await self._send_json(r, data):
                dead.append(r)
        for r in dead:
            self.remotes.discard(r)

    async def relay_command(self, ws: WebSocket, data: dict):
        if self.speaker is None:
            await self._send_json(ws, {"type": "error", "message": "No PC Speaker tab connected."})
            return
        ok = await self._send_json(self.speaker, data)
        if not ok:
            self.speaker = None
            await self.broadcast_status()
            await self._send_json(ws, {"type": "error", "message": "PC Speaker tab disconnected."})


remote_hub = RemoteAudioHub()


@app.websocket("/ws/remote")
async def ws_remote(websocket: WebSocket):
    await websocket.accept()
    await remote_hub._send_json(websocket, {
        "type": "status",
        "speaker_connected": remote_hub.speaker is not None,
        "remote_count": len(remote_hub.remotes),
        "state": remote_hub.last_state,
    })
    try:
        while True:
            data = await websocket.receive_json()
            msg_type = data.get("type")
            if msg_type == "register":
                await remote_hub.set_role(websocket, str(data.get("role", "off")))
            elif msg_type == "state":
                await remote_hub.relay_state(websocket, data)
            elif msg_type == "command":
                await remote_hub.relay_command(websocket, data)
    except WebSocketDisconnect:
        pass
    except Exception:
        pass
    finally:
        await remote_hub.disconnect(websocket)


app.mount("/static", StaticFiles(directory=BASE_DIR), name="static")

if __name__ == "__main__":
    print("\n" + "=" * 65)
    print("🎵 OFFLINE CHORD FINDER & SONG LIBRARY")
    print(f"💻 Local URL:   http://localhost:{PORT}")
    print(f"📱 Tablet URL:  http://{LAN_IP}:{PORT}")
    print("=" * 65 + "\n")
    # Bind to 0.0.0.0 so tablets and other devices on the LAN can access
    uvicorn.run(app, host="0.0.0.0", port=PORT, log_level="info")
