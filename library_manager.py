"""
Library and Cache Manager for Offline Chord Finder
Stores full song metadata, chord analysis, and audio files on disk.
"""

import os
import json
import hashlib
import time
from datetime import datetime
import mutagen

from config import DEFAULT_STEM_MODEL

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
# CHORD_LIBRARY_DIR lets installs, tests, and experiments keep user data outside the code dir.
LIBRARY_DIR = os.path.abspath(os.path.expanduser(
    os.environ.get("CHORD_LIBRARY_DIR") or os.path.join(BASE_DIR, "library")
))
SONGS_DIR = os.path.join(LIBRARY_DIR, "songs")
AUDIO_DIR = os.path.join(LIBRARY_DIR, "audio")

os.makedirs(SONGS_DIR, exist_ok=True)
os.makedirs(AUDIO_DIR, exist_ok=True)

STEM_META_FILENAME = "meta.json"


def get_stem_cache_state(song_id):
    """Return cached-stem files and whether they were produced by the current model."""
    stem_dir = os.path.join(LIBRARY_DIR, "stems", song_id)
    vocals_path = os.path.join(stem_dir, "vocals.opus")
    inst_path = os.path.join(stem_dir, "instrumental.opus")
    has_vocals = os.path.isfile(vocals_path) and os.path.getsize(vocals_path) > 0
    has_instrumental = os.path.isfile(inst_path) and os.path.getsize(inst_path) > 0

    stored_model = None
    meta_path = os.path.join(stem_dir, STEM_META_FILENAME)
    try:
        with open(meta_path, "r", encoding="utf-8") as f:
            stored_model = (json.load(f) or {}).get("model")
    except Exception:
        pass

    has_files = has_vocals and has_instrumental
    return {
        "has_vocals": has_vocals,
        "has_instrumental": has_instrumental,
        "has_files": has_files,
        "stored_model": stored_model,
        "current": has_files and stored_model == DEFAULT_STEM_MODEL,
    }


def write_stem_meta(song_id, model_name, extra=None):
    """Record which separation model produced a song's cached stems."""
    stem_dir = os.path.join(LIBRARY_DIR, "stems", song_id)
    os.makedirs(stem_dir, exist_ok=True)
    meta_path = os.path.join(stem_dir, STEM_META_FILENAME)
    tmp_path = meta_path + ".tmp"
    payload = {
        "model": model_name,
        "created_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
    }
    if extra:
        payload.update(extra)
    with open(tmp_path, "w", encoding="utf-8") as f:
        json.dump(payload, f)
    os.replace(tmp_path, meta_path)

def compute_song_id(file_bytes=None, file_path=None, filename=""):
    """Generate a consistent, unique song ID based on content hash or file path."""
    hasher = hashlib.sha256()
    if file_bytes:
        # Hash first 64KB + length + last 64KB for speed, or full file if < 50MB
        if len(file_bytes) <= 50 * 1024 * 1024:
            hasher.update(file_bytes)
        else:
            hasher.update(file_bytes[:65536])
            hasher.update(str(len(file_bytes)).encode('utf-8'))
            hasher.update(file_bytes[-65536:])
    elif file_path and os.path.exists(file_path):
        size = os.path.getsize(file_path)
        hasher.update(str(size).encode('utf-8'))
        with open(file_path, 'rb') as f:
            hasher.update(f.read(65536))
            if size > 65536:
                f.seek(max(0, size - 65536))
                hasher.update(f.read(65536))
    else:
        hasher.update(filename.encode('utf-8'))

    return hasher.hexdigest()[:16]

def extract_embedded_lyrics(file_path):
    """Extract embedded lyrics (LRC or plain) from audio container metadata."""
    if not file_path or not os.path.exists(file_path):
        return None
    try:
        audio = mutagen.File(file_path)
        if audio is None:
            return None
        # ID3 (MP3)
        if hasattr(audio, 'tags') and audio.tags and hasattr(audio.tags, 'values'):
            for tag in audio.tags.values():
                if hasattr(tag, 'text') and getattr(tag, 'FrameID', None) in ('USLT', 'SYLT'):
                    t = getattr(tag, 'text', None)
                    if t:
                        return str(t)
        # FLAC / OGG / Vorbis
        if hasattr(audio, 'tags') and audio.tags:
            for k in ['lyrics', 'unsyncedlyrics']:
                if k in audio.tags:
                    val = audio.tags[k]
                    return str(val[0] if isinstance(val, (list, tuple)) else val)
            # MP4 / M4A
            if '\xa9lyr' in audio.tags:
                val = audio.tags['\xa9lyr']
                return str(val[0] if isinstance(val, (list, tuple)) else val)
    except Exception as e:
        print(f"Error reading embedded lyrics: {e}")
    return None

def extract_metadata(file_path, original_filename=""):
    """Extract full ID3/container tags and audio stream properties using Mutagen and PyAV."""
    meta = {
        "title": os.path.splitext(original_filename or os.path.basename(file_path))[0],
        "artist": "Unknown Artist",
        "album": "Unknown Album",
        "year": None,
        "genre": None,
        "duration": 0,
        "sample_rate": 44100,
        "channels": 2,
        "bitrate": None,
        "format": os.path.splitext(file_path)[1].replace('.', '').upper() or "AUDIO",
        "file_size_mb": round(os.path.getsize(file_path) / (1024 * 1024), 2) if os.path.exists(file_path) else 0
    }

    # Try mutagen for tag extraction
    try:
        audio = mutagen.File(file_path)
        if audio is not None:
            if hasattr(audio, 'info') and audio.info is not None:
                meta["duration"] = round(getattr(audio.info, 'length', 0), 2)
                meta["sample_rate"] = getattr(audio.info, 'sample_rate', 44100)
                meta["channels"] = getattr(audio.info, 'channels', 2)
                bitrate = getattr(audio.info, 'bitrate', None)
                if bitrate:
                    meta["bitrate"] = f"{int(bitrate / 1000)} kbps"

            tags = audio.tags
            if tags:
                # Helper to get first valid tag string
                def get_tag(*keys):
                    for k in keys:
                        if k in tags:
                            val = tags[k]
                            if isinstance(val, (list, tuple)) and len(val):
                                return str(val[0])
                            return str(val)
                    return None

                t = get_tag('TIT2', 'title', '\xa9nam')
                if t: meta["title"] = t
                a = get_tag('TPE1', 'artist', '\xa9ART')
                if a: meta["artist"] = a
                alb = get_tag('TALB', 'album', '\xa9alb')
                if alb: meta["album"] = alb
                y = get_tag('TDRC', 'date', '\xa9day', 'TYER')
                if y: meta["year"] = str(y)[:4]
                g = get_tag('TCON', 'genre', '\xa9gen')
                if g: meta["genre"] = g

            # Also check for embedded lyrics
            emb_lyr = extract_embedded_lyrics(file_path)
            if emb_lyr:
                meta["has_embedded_lyrics"] = True
                meta["embedded_lyrics"] = emb_lyr
    except Exception as e:
        print(f"Mutagen tag read error: {e}")

    # Check container and codec with PyAV
    try:
        import av
        with av.open(file_path) as container:
            if container.streams.audio:
                s = container.streams.audio[0]
                codec_name = s.codec_context.name.lower()
                if codec_name == 'alac':
                    meta["format"] = "M4A (ALAC Lossless)"
                elif codec_name == 'aac':
                    meta["format"] = "M4A (AAC)"
                elif codec_name == 'mp3':
                    meta["format"] = "MP3"
                elif codec_name == 'flac':
                    meta["format"] = "FLAC Lossless"

                if not meta["duration"] and container.duration:
                    meta["duration"] = round(float(container.duration) / 1000000, 2)
                meta["sample_rate"] = s.rate
                meta["channels"] = s.channels

                if not meta.get("title") and container.metadata.get("title"):
                    meta["title"] = container.metadata.get("title")
                if container.metadata.get("artist") and meta.get("artist") == "Unknown Artist":
                    meta["artist"] = container.metadata.get("artist")
                if container.metadata.get("album") and meta.get("album") == "Unknown Album":
                    meta["album"] = container.metadata.get("album")
    except Exception:
        pass

    return meta

def transcode_to_opus_96k(input_path, output_path):
    """Transcode any audio format to 96 kbps Opus for ultra-compact storage and fast streaming."""
    import subprocess
    cmd = [
        "ffmpeg", "-y", "-i", input_path,
        "-c:a", "libopus", "-b:a", "96k",
        "-v", "error", output_path
    ]
    subprocess.run(cmd, check=True)
    return output_path

def transcode_to_mp3(input_path, output_path, bitrate=320000):
    """Transcode any audio format (including ALAC) to standard 320 kbps MP3 for universal browser playback."""
    import av
    with av.open(input_path) as in_c:
        in_stream = in_c.streams.audio[0]
        with av.open(output_path, 'w') as out_c:
            out_stream = out_c.add_stream('mp3', rate=min(48000, in_stream.rate))
            out_stream.bit_rate = bitrate
            for frame in in_c.decode(in_stream):
                frame.pts = None
                for packet in out_stream.encode(frame):
                    out_c.mux(packet)
            for packet in out_stream.encode():
                out_c.mux(packet)
    return output_path

def is_codec_browser_incompatible(file_path):
    """Check if the audio file uses a codec that browsers (like Chrome on Linux) reject, such as ALAC."""
    try:
        import av
        with av.open(file_path) as c:
            if c.streams.audio:
                codec = c.streams.audio[0].codec_context.name.lower()
                if codec in ('alac', 'wma', 'wmav2', 'wmavoice'):
                    return True
    except Exception:
        pass
    return False

def get_streamable_audio_path(song_id):
    """
    Returns (file_path, media_type) guaranteed to be playable in HTML5 browsers.
    Prioritizes 96k Opus, falls back to other cached audio or direct source path.
    """
    import glob

    # 1. 96k Opus transcoded version
    opus_path = os.path.join(AUDIO_DIR, f"{song_id}.opus")
    if os.path.exists(opus_path):
        return opus_path, 'audio/ogg; codecs=opus'

    # 2. Existing cached audio in library/audio
    matches = glob.glob(os.path.join(AUDIO_DIR, f"{song_id}.*"))
    for p in matches:
        ext = os.path.splitext(p)[1].lower()
        if ext in ('.mp3', '.m4a', '.wav', '.flac', '.ogg', '.aac', '.webm'):
            media_types = {
                '.mp3': 'audio/mpeg',
                '.m4a': 'audio/mp4',
                '.wav': 'audio/wav',
                '.flac': 'audio/flac',
                '.ogg': 'audio/ogg',
                '.aac': 'audio/aac',
                '.webm': 'audio/webm'
            }
            return p, media_types.get(ext, 'audio/mpeg')

    # 3. Direct streaming from source_path (e.g. for instrumental songs or un-duplicated files)
    cached = get_cached_song(song_id)
    if cached:
        meta = cached.get("metadata", {})
        source_path = meta.get("source_path")
        if source_path and os.path.exists(source_path):
            ext = os.path.splitext(source_path)[1].lower()
            media_types = {
                '.mp3': 'audio/mpeg',
                '.m4a': 'audio/mp4',
                '.wav': 'audio/wav',
                '.flac': 'audio/flac',
                '.ogg': 'audio/ogg',
                '.opus': 'audio/ogg; codecs=opus',
                '.aac': 'audio/aac',
                '.webm': 'audio/webm'
            }
            return source_path, media_types.get(ext, 'audio/mpeg')

    return None, None

def get_cached_song(song_id):
    """Retrieve full analysis and metadata from JSON cache if present."""
    json_path = os.path.join(SONGS_DIR, f"{song_id}.json")
    if os.path.exists(json_path):
        try:
            with open(json_path, 'r', encoding='utf-8') as f:
                data = json.load(f)
                data["is_cached"] = True
                opus_path = os.path.join(AUDIO_DIR, f"{song_id}.opus")
                if os.path.exists(opus_path):
                    data["has_opus"] = True
                    data["opus_size_mb"] = round(os.path.getsize(opus_path) / (1024 * 1024), 2)
                else:
                    data["has_opus"] = False

                # Ensure each bar has precise chord_events from raw_chords
                if "raw_chords" in data and data.get("bars"):
                    raw = data["raw_chords"]
                    last_held = None
                    for b in data["bars"]:
                        b_start, b_end = b["start"], b["end"]
                        b_dur = max(0.1, b_end - b_start)
                        b_chords = b.get("chords", [])

                        overlaps = []
                        for c in raw:
                            s = max(b_start, c["start"])
                            e = min(b_end, c["end"])
                            if (e - s) >= 0.25 * b_dur or (e - s) >= 0.35:
                                if overlaps and overlaps[-1]["chord"] == c["chord"]:
                                    overlaps[-1]["end"] = round(e, 2)
                                    overlaps[-1]["real_end"] = round(c["end"], 2)
                                else:
                                    overlaps.append({
                                        "chord": c["chord"],
                                        "start": round(s, 2),
                                        "end": round(e, 2),
                                        "real_start": round(c["start"], 2),
                                        "real_end": round(c["end"], 2)
                                    })

                        changes = []
                        for seg in overlaps:
                            if seg["chord"] != last_held:
                                changes.append(seg)
                                last_held = seg["chord"]

                        b_events = []
                        if b_chords:
                            ch_idx = 0
                            for seg in changes:
                                if ch_idx < len(b_chords) and seg["chord"] == b_chords[ch_idx]:
                                    b_events.append(seg)
                                    ch_idx += 1
                            if len(b_events) < len(b_chords):
                                for chord in b_chords[len(b_events):]:
                                    cand = next((seg for seg in overlaps if seg["chord"] == chord), None)
                                    if cand and cand not in b_events:
                                        b_events.append(cand)
                                    else:
                                        b_events.append({
                                            "chord": chord,
                                            "start": b_start,
                                            "end": b_end,
                                            "real_start": b_start,
                                            "real_end": b_end
                                        })
                        b["chord_events"] = b_events

                return data
        except Exception as e:
            print(f"Error reading cached song {song_id}: {e}")
    return None

def save_song(song_id, analysis_data, audio_path=None, audio_bytes=None, ext=".mp3", is_instrumental=False):
    """
    Persist song analysis and optional audio file to library.
    Vocal songs are transcoded to compact 96kbps Opus.
    Instrumental songs are NOT transcoded or duplicated (streamed directly from source).
    """
    is_inst = is_instrumental or analysis_data.get("is_instrumental", False) or analysis_data.get("metadata", {}).get("is_instrumental", False)
    analysis_data["is_instrumental"] = is_inst

    if not is_inst:
        opus_file = os.path.join(AUDIO_DIR, f"{song_id}.opus")
        if audio_path and os.path.exists(audio_path) and not os.path.exists(opus_file):
            try:
                transcode_to_opus_96k(audio_path, opus_file)
            except Exception as e:
                print(f"⚠️ Opus transcoding failed for {audio_path}: {e}")
                # Fallback to copy if transcode fails
                if not ext.startswith('.'): ext = f".{ext}"
                target_audio_file = os.path.join(AUDIO_DIR, f"{song_id}{ext}")
                if not os.path.exists(target_audio_file):
                    import shutil
                    shutil.copy2(audio_path, target_audio_file)
        elif audio_bytes and not os.path.exists(opus_file):
            import tempfile
            if not ext.startswith('.'): ext = f".{ext}"
            with tempfile.NamedTemporaryFile(delete=False, suffix=ext) as tmp:
                tmp.write(audio_bytes)
                tmp_p = tmp.name
            try:
                transcode_to_opus_96k(tmp_p, opus_file)
            except Exception as e:
                print(f"⚠️ Opus transcode from bytes failed: {e}")
            finally:
                if os.path.exists(tmp_p): os.remove(tmp_p)

    # Attach relative audio URL
    analysis_data["song_id"] = song_id
    analysis_data["audio_url"] = f"/api/songs/{song_id}/audio"
    now_iso = datetime.now().isoformat()
    if "created_at" not in analysis_data:
        analysis_data["created_at"] = now_iso
    analysis_data["updated_at"] = now_iso

    json_path = os.path.join(SONGS_DIR, f"{song_id}.json")
    with open(json_path, 'w', encoding='utf-8') as f:
        json.dump(analysis_data, f, indent=2, ensure_ascii=False)

    return analysis_data

def toggle_favorite(song_id):
    """Toggle is_favorite flag for a given song."""
    json_path = os.path.join(SONGS_DIR, f"{song_id}.json")
    if not os.path.exists(json_path):
        return None
    with open(json_path, 'r', encoding='utf-8') as f:
        data = json.load(f)
    cur = data.get("is_favorite", False)
    data["is_favorite"] = not cur
    with open(json_path, 'w', encoding='utf-8') as f:
        json.dump(data, f, indent=2, ensure_ascii=False)
    return data["is_favorite"]

def set_favorite(song_id, status=True):
    """Set is_favorite flag for a given song."""
    json_path = os.path.join(SONGS_DIR, f"{song_id}.json")
    if not os.path.exists(json_path):
        return None
    with open(json_path, 'r', encoding='utf-8') as f:
        data = json.load(f)
    data["is_favorite"] = status
    with open(json_path, 'w', encoding='utf-8') as f:
        json.dump(data, f, indent=2, ensure_ascii=False)
    return data["is_favorite"]

def update_song_data(song_id, update_fields):
    """Update fields like edited lyrics or modified chords in the saved song JSON."""
    json_path = os.path.join(SONGS_DIR, f"{song_id}.json")
    if not os.path.exists(json_path):
        return None

    with open(json_path, 'r', encoding='utf-8') as f:
        data = json.load(f)

    for k, v in update_fields.items():
        data[k] = v

    data["updated_at"] = datetime.now().isoformat()

    with open(json_path, 'w', encoding='utf-8') as f:
        json.dump(data, f, indent=2, ensure_ascii=False)

    return data

def list_library_songs():
    """List all saved songs sorted by most recently accessed/analyzed."""
    songs = []
    for fname in os.listdir(SONGS_DIR):
        if fname.endswith(".json"):
            json_path = os.path.join(SONGS_DIR, fname)
            try:
                with open(json_path, 'r', encoding='utf-8') as f:
                    data = json.load(f)
                    meta = data.get("metadata", {})
                    has_lyrics = bool(data.get("lrc_lyrics") or meta.get("has_embedded_lyrics") or data.get("lyrics_aligned"))
                    is_yt = bool(meta.get("youtube_url") or meta.get("youtube_id") or meta.get("album") == "YouTube" or "youtube" in meta.get("format", "").lower() or data.get("is_youtube", False))
                    songs.append({
                        "song_id": data.get("song_id", fname[:-5]),
                        "filename": data.get("filename", ""),
                        "title": meta.get("title") or data.get("filename", "Untitled"),
                        "artist": meta.get("artist") or "Unknown Artist",
                        "album": meta.get("album") or "",
                        "year": meta.get("year"),
                        "genre": meta.get("genre"),
                        "duration": data.get("duration", 0),
                        "bpm": data.get("bpm"),
                        "key": data.get("key"),
                        "format": meta.get("format", "AUDIO"),
                        "file_size_mb": meta.get("file_size_mb", 0),
                        "bars_count": len(data.get("bars", [])),
                        "audio_url": data.get("audio_url", f"/api/songs/{data.get('song_id', fname[:-5])}/audio"),
                        "updated_at": data.get("updated_at") or data.get("created_at", ""),
                        "is_favorite": bool(data.get("is_favorite", False)),
                        "is_instrumental": bool(data.get("is_instrumental", False) or meta.get("is_instrumental", False)),
                        "has_lyrics": has_lyrics,
                        "lyrics_aligned": bool(data.get("lyrics_aligned", False)),
                        "lyrics_neural_aligned": bool(data.get("lyrics_neural_aligned", False)),
                        "lyrics_align_method": data.get("lyrics_align_method") or (
                            "mms" if data.get("lyrics_neural_aligned") else ("lrc" if data.get("lyrics_aligned") else None)
                        ),
                        "has_stems": get_stem_cache_state(data.get("song_id", fname[:-5]))["current"],
                        "is_youtube": is_yt
                    })
            except Exception as e:
                print(f"Error loading {fname}: {e}")

    # Sort descending by updated_at
    songs.sort(key=lambda s: s["updated_at"], reverse=True)
    return songs

def delete_song(song_id):
    """
    Permanently delete a song JSON and associated audio files from disk.
    """
    json_path = os.path.join(SONGS_DIR, f"{song_id}.json")
    deleted = False

    if os.path.exists(json_path):
        os.remove(json_path)
        deleted = True

    # Also clean up audio file in AUDIO_DIR
    if os.path.exists(AUDIO_DIR):
        for f in os.listdir(AUDIO_DIR):
            if f.startswith(song_id):
                try:
                    os.remove(os.path.join(AUDIO_DIR, f))
                except Exception as e:
                    print(f"Error removing audio file {f}: {e}")

    # Clean up separated stems if present
    stems_dir = os.path.join(LIBRARY_DIR, "stems", song_id)
    if os.path.isdir(stems_dir):
        import shutil
        shutil.rmtree(stems_dir, ignore_errors=True)

    return deleted
