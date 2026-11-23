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
from fastapi import FastAPI, UploadFile, File, Form, HTTPException, Request, Body
from fastapi.responses import HTMLResponse, JSONResponse, FileResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from fastapi.middleware.cors import CORSMiddleware
import uvicorn

from chord_analyzer import ChordAnalyzer
import library_manager as lm

app = FastAPI(title="Offline Chord Finder & Song Library")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

BASE_DIR = os.path.dirname(os.path.abspath(__file__))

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

@app.post("/api/songs/{song_id}/update")
async def update_song_endpoint(song_id: str, payload: dict = Body(...)):
    """Save user edits (lyrics, custom chord modifications) back to the song's JSON file."""
    updated = lm.update_song_data(song_id, payload)
    if not updated:
        raise HTTPException(status_code=404, detail="Song not found")
    return JSONResponse(updated)

@app.post("/api/songs/{song_id}/favorite")
async def toggle_favorite_endpoint(song_id: str):
    """Toggle favorite status for a song."""
    new_fav = lm.toggle_favorite(song_id)
    if new_fav is None:
        raise HTTPException(status_code=404, detail="Song not found")
    return JSONResponse({"song_id": song_id, "is_favorite": new_fav})

@app.post("/api/songs/{song_id}/fetch_syncedlyrics")
async def fetch_syncedlyrics_endpoint(song_id: str, payload: dict = Body(default={})):
    """
    Fetch synced LRC lyrics from online sources or use embedded metadata lyrics,
    and instantly align words into musical bars.
    """
    song_data = lm.get_cached_song(song_id)
    if not song_data:
        raise HTTPException(status_code=404, detail="Song not found")

    import lyrics_transcriber
    import syncedlyrics

    meta = song_data.get("metadata", {})
    query = payload.get("query")
    use_embedded_only = payload.get("use_embedded_only", False)
    lrc_text = None
    source = "online"

    # 1. First check if audio file already has embedded lyrics in metadata
    audio_path, _ = lm.get_streamable_audio_path(song_id)
    if not query and audio_path and os.path.exists(audio_path):
        embedded = lm.extract_embedded_lyrics(audio_path)
        if embedded and ("[" in embedded and "]" in embedded):
            lrc_text = embedded
            source = "metadata"
            print(f"📄 Found embedded LRC lyrics in metadata for {song_id}")

    # Also check source_path if available
    if not lrc_text and not query and meta.get("source_path") and os.path.exists(meta["source_path"]):
        embedded = lm.extract_embedded_lyrics(meta["source_path"])
        if embedded and ("[" in embedded and "]" in embedded):
            lrc_text = embedded
            source = "source_file_metadata"
            print(f"📄 Found embedded LRC lyrics in original source file for {song_id}")

    # 2. If no embedded lyrics (or custom query passed, or not use_embedded_only), fetch via syncedlyrics
    if not lrc_text and not use_embedded_only:
        if not query:
            artist = meta.get("artist")
            title = meta.get("title")
            if artist and artist != "Unknown Artist" and title:
                query = f"{artist} - {title}"
            elif title:
                query = title
            else:
                query = song_data.get("filename", "")

        print(f"🌐 Fetching synced lyrics online for: '{query}'...")
        try:
            lrc_text = syncedlyrics.search(query, synced_only=True)
            if not lrc_text:
                # Fallback to unsynced if synced not found
                lrc_text = syncedlyrics.search(query, synced_only=False)
            source = "syncedlyrics_api"
        except Exception as e:
            print(f"Syncedlyrics search error: {e}")

    if not lrc_text:
        raise HTTPException(status_code=404, detail=f"No lyrics found for query '{query or song_data.get('filename')}'")

    # 3. Align LRC timestamps into musical bars
    bars, full_transcript = lyrics_transcriber.align_lrc_to_bars(song_data["bars"], lrc_text)

    # 4. Save and return
    updated = lm.update_song_data(song_id, {
        "bars": bars,
        "lrc_lyrics": lrc_text,
        "full_transcript": full_transcript,
        "lyrics_source": source,
        "lyrics_aligned": True
    })

    return JSONResponse(updated or song_data)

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
                    updated = lm.update_song_data(song_id, {
                        "bars": res["bars"],
                        "full_transcript": res["full_transcript"] or song_data.get("full_transcript", ""),
                        "lyrics_aligned": True,
                        "lyrics_neural_aligned": True
                    })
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
        updated = lm.update_song_data(song_id, {
            "bars": res["bars"],
            "full_transcript": res["full_transcript"] or song_data.get("full_transcript", ""),
            "lyrics_aligned": True,
            "lyrics_neural_aligned": True
        })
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

        # Auto-align embedded lyrics if already present in metadata
        if metadata.get("embedded_lyrics") and ("[" in metadata["embedded_lyrics"] and "]" in metadata["embedded_lyrics"]):
            import lyrics_transcriber
            print(f"⚡ Pre-filling song {song_id} with embedded metadata lyrics...")
            bars, full_transcript = lyrics_transcriber.align_lrc_to_bars(result["bars"], metadata["embedded_lyrics"])
            result["bars"] = bars
            result["lrc_lyrics"] = metadata["embedded_lyrics"]
            result["full_transcript"] = full_transcript
            result["lyrics_source"] = "metadata"
            result["lyrics_aligned"] = True

        # 3. Save to persistent file storage
        saved_data = lm.save_song(
            song_id=song_id,
            analysis_data=result,
            audio_path=tmp_path,
            ext=ext
        )
        saved_data["is_cached"] = False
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

        # Auto-align embedded lyrics if already present in metadata
        if metadata.get("embedded_lyrics") and ("[" in metadata["embedded_lyrics"] and "]" in metadata["embedded_lyrics"]):
            import lyrics_transcriber
            print(f"⚡ Pre-filling song {song_id} with embedded metadata lyrics...")
            bars, full_transcript = lyrics_transcriber.align_lrc_to_bars(result["bars"], metadata["embedded_lyrics"])
            result["bars"] = bars
            result["lrc_lyrics"] = metadata["embedded_lyrics"]
            result["full_transcript"] = full_transcript
            result["lyrics_source"] = "metadata"
            result["lyrics_aligned"] = True

        saved_data = lm.save_song(
            song_id=song_id,
            analysis_data=result,
            audio_path=path,
            ext=ext,
            is_instrumental=payload.get("is_instrumental", False)
        )
        saved_data["is_cached"] = False
        return JSONResponse(saved_data)
    except Exception as e:
        import traceback
        traceback.print_exc()
        return JSONResponse({"error": str(e)}, status_code=500)

app.mount("/static", StaticFiles(directory=BASE_DIR), name="static")

if __name__ == "__main__":
    print("\n" + "=" * 65)
    print("🎵 OFFLINE CHORD FINDER & SONG LIBRARY")
    print(f"💻 Local URL:   http://localhost:{PORT}")
    print(f"📱 Tablet URL:  http://{LAN_IP}:{PORT}")
    print("=" * 65 + "\n")
    # Bind to 0.0.0.0 so tablets and other devices on the LAN can access
    uvicorn.run(app, host="0.0.0.0", port=PORT, log_level="info")
