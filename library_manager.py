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

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
LIBRARY_DIR = os.path.join(BASE_DIR, "library")
SONGS_DIR = os.path.join(LIBRARY_DIR, "songs")
AUDIO_DIR = os.path.join(LIBRARY_DIR, "audio")

os.makedirs(SONGS_DIR, exist_ok=True)
os.makedirs(AUDIO_DIR, exist_ok=True)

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
    If the audio was saved as ALAC or incompatible format, it provides or creates
    a 320kbps MP3 version.
    """
    import glob
    # If a transcoded .mp3 version already exists, use it
    mp3_path = os.path.join(AUDIO_DIR, f"{song_id}.mp3")
    if os.path.exists(mp3_path):
        return mp3_path, 'audio/mpeg'

    matches = glob.glob(os.path.join(AUDIO_DIR, f"{song_id}.*"))
    if not matches:
        return None, None

    orig_path = matches[0]
    ext = os.path.splitext(orig_path)[1].lower()

    # Check if codec is incompatible (like ALAC in .m4a)
    if is_codec_browser_incompatible(orig_path):
        print(f"🔄 Transcoding ALAC file {orig_path} to MP3 for browser playback...")
        try:
            transcode_to_mp3(orig_path, mp3_path)
            return mp3_path, 'audio/mpeg'
        except Exception as e:
            print(f"Transcoding failed: {e}")

    media_types = {
        '.mp3': 'audio/mpeg',
        '.m4a': 'audio/mp4',
        '.wav': 'audio/wav',
        '.flac': 'audio/flac',
        '.ogg': 'audio/ogg',
        '.aac': 'audio/aac',
        '.webm': 'audio/webm'
    }
    return orig_path, media_types.get(ext, 'application/octet-stream')

def get_cached_song(song_id):
    """Retrieve full analysis and metadata from JSON cache if present."""
    json_path = os.path.join(SONGS_DIR, f"{song_id}.json")
    if os.path.exists(json_path):
        try:
            with open(json_path, 'r', encoding='utf-8') as f:
                data = json.load(f)
                data["is_cached"] = True
                return data
        except Exception as e:
            print(f"Error reading cached song {song_id}: {e}")
    return None

def save_song(song_id, analysis_data, audio_path=None, audio_bytes=None, ext=".mp3"):
    """Persist song analysis and audio file to library."""
    if not ext.startswith('.'):
        ext = f".{ext}"
    target_audio_file = os.path.join(AUDIO_DIR, f"{song_id}{ext}")

    if audio_path and os.path.exists(audio_path) and not os.path.exists(target_audio_file):
        import shutil
        shutil.copy2(audio_path, target_audio_file)
    elif audio_bytes and not os.path.exists(target_audio_file):
        with open(target_audio_file, 'wb') as f:
            f.write(audio_bytes)

    # Pre-transcode if codec is incompatible (ALAC) so browser playback is instant
    if os.path.exists(target_audio_file) and is_codec_browser_incompatible(target_audio_file):
        mp3_path = os.path.join(AUDIO_DIR, f"{song_id}.mp3")
        if not os.path.exists(mp3_path):
            try:
                print(f"🔄 Pre-transcoding ALAC audio to universal MP3 for web & tablet...")
                transcode_to_mp3(target_audio_file, mp3_path)
            except Exception as e:
                print(f"Pre-transcoding error: {e}")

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

def update_song_data(song_id, update_fields):
    """Update fields like edited lyrics or modified chords in the saved song JSON."""
    json_path = os.path.join(SONGS_DIR, f"{song_id}.json")
    if not os.path.exists(json_path):
        return None

    with open(json_path, 'r', encoding='utf-8') as f:
        data = json.load(f)

    for k, v in update_fields.items():
        if k in ("bars", "lyrics", "key", "bpm"):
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
                        "updated_at": data.get("updated_at") or data.get("created_at", "")
                    })
            except Exception as e:
                print(f"Error loading {fname}: {e}")

    # Sort descending by updated_at
    songs.sort(key=lambda s: s["updated_at"], reverse=True)
    return songs
