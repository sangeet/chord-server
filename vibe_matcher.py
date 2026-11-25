#!/usr/bin/env python3
import os
import sys
import json
import subprocess
import numpy as np
from typing import List, Dict, Optional, Any

CACHE_FILE = os.path.expanduser("~/.config/Clementine/semantic_library.json")
VECTORS_FILE = os.path.expanduser("~/.config/Clementine/semantic_vectors.npz")
PLAYLIST_DIR = os.path.expanduser("~/Music/AI_Playlists")

_model = None
_items = None
_vectors = None
_ids = None

def get_model():
    global _model
    if _model is None:
        from fastembed import TextEmbedding
        _model = TextEmbedding(model_name="BAAI/bge-small-en-v1.5")
    return _model

def get_catalog_and_vectors():
    global _items, _vectors, _ids
    if _items is None or _vectors is None:
        if not os.path.exists(CACHE_FILE):
            raise FileNotFoundError(f"Semantic catalog not found at {CACHE_FILE}")
        with open(CACHE_FILE, "r", encoding="utf-8") as f:
            catalog = json.load(f)
        _items = list(catalog.values())

        if os.path.exists(VECTORS_FILE):
            data = np.load(VECTORS_FILE)
            _vectors = data["vectors"]
            _ids = data["ids"]
        else:
            raise FileNotFoundError(f"Semantic vectors not found at {VECTORS_FILE}")
    return _items, _vectors, _ids

def search_library_songs(query: str, limit: int = 15) -> List[Dict[str, Any]]:
    """Fast substring search across titles, artists, and albums for seed track picker."""
    q = (query or "").lower().strip()
    if not q:
        return []
    items, _, _ = get_catalog_and_vectors()
    matches = []
    for s in items:
        title = s.get("title", "")
        artist = s.get("artist", "")
        album = s.get("album", "")
        if q in title.lower() or q in artist.lower() or q in album.lower():
            af = s.get("audio_features", {}) or {}
            prof = s.get("profile", {}) or {}
            matches.append({
                "id": s.get("id"),
                "title": title,
                "artist": artist,
                "album": album,
                "bpm": af.get("bpm"),
                "key": af.get("key", "N/A"),
                "genre": prof.get("origin_genre", s.get("genre", "")),
                "is_instrumental": s.get("is_instrumental", False)
            })
            if len(matches) >= limit:
                break
    return matches

def search_vibe_tracks(
    prompt: Optional[str] = None,
    seed_song_id: Optional[Any] = None,
    artist_filter: Optional[str] = None,
    key_filter: Optional[str] = None,
    tempo_filter: Optional[str] = None,
    instrumental_filter: Optional[str] = None,
    limit: Optional[int] = None,
    min_score: Optional[float] = None
) -> Dict[str, Any]:
    items, vectors, ids = get_catalog_and_vectors()
    clean_prompt = (prompt or "").strip()

    seed_idx = None
    seed_song = None
    if seed_song_id is not None:
        str_id = str(seed_song_id).strip()
        for i, s in enumerate(items):
            if str(s.get("id")) == str_id:
                seed_idx = i
                seed_song = s
                break

    if seed_idx is None and not clean_prompt:
        raise ValueError("Either a prompt or a seed song must be provided.")

    model = get_model()
    
    if seed_idx is not None and clean_prompt:
        # Hybrid embedding: 65% seed song + 35% text prompt
        seed_vec = vectors[seed_idx]
        p_vec = list(model.embed([clean_prompt]))[0]
        q_vec = 0.65 * seed_vec + 0.35 * p_vec
        q_vec = q_vec / np.linalg.norm(q_vec)
    elif seed_idx is not None:
        # Pure song similarity
        q_vec = vectors[seed_idx]
    else:
        # Pure text prompt
        q_vec = list(model.embed([clean_prompt]))[0]

    scores = np.dot(vectors, q_vec)

    # Blend true audio spectrum similarity (35-d MFCC + spectral contrast + percussive/onset density)
    # when a seed song is used, falling back to RMS + brightness if audio_vector is absent.
    if seed_song is not None:
        s_af = seed_song.get("audio_features", {}) or {}
        s_avec = s_af.get("audio_vector")
        s_rms = s_af.get("rms_energy")
        s_bright = s_af.get("brightness_hz")

        audio_weight = 0.40 if clean_prompt else 0.50
        text_weight = 1.0 - audio_weight

        if s_avec is not None:
            s_avec_np = np.array(s_avec, dtype=np.float32)
            s_norm = np.linalg.norm(s_avec_np) + 1e-8
            blended_scores = np.copy(scores)
            for i, item in enumerate(items):
                af = item.get("audio_features", {}) or {}
                avec = af.get("audio_vector")
                if avec is not None:
                    avec_np = np.array(avec, dtype=np.float32)
                    a_sim = float(np.dot(s_avec_np, avec_np) / (s_norm * (np.linalg.norm(avec_np) + 1e-8)))
                    a_sim = max(0.0, a_sim)
                else:
                    a_sim = float(scores[i])
                blended_scores[i] = text_weight * float(scores[i]) + audio_weight * a_sim
            scores = blended_scores
        elif s_rms is not None and s_bright is not None:
            blended_scores = np.copy(scores)
            for i, item in enumerate(items):
                af = item.get("audio_features", {}) or {}
                rms = af.get("rms_energy", s_rms)
                bright = af.get("brightness_hz", s_bright)
                rms_diff = abs(rms - s_rms) / 0.15
                bright_diff = abs(bright - s_bright) / 1500.0
                acoustic_sim = max(0.0, 1.0 - 0.5 * (rms_diff + bright_diff))
                blended_scores[i] = 0.65 * float(scores[i]) + 0.35 * acoustic_sim
            scores = blended_scores

    sorted_indices = np.argsort(scores)[::-1]

    # Calculate top score (excluding seed song if present)
    candidate_top = None
    for idx in sorted_indices:
        if seed_idx is not None and idx == seed_idx:
            continue
        candidate_top = float(scores[idx])
        break

    top_score = candidate_top if candidate_top is not None else 0.50

    if min_score is not None:
        effective_cutoff = min_score
    else:
        # For seed song similarity, scores naturally sit higher (0.65 - 0.85)
        if seed_idx is not None:
            effective_cutoff = max(0.55, top_score - 0.12)
        else:
            if top_score >= 0.50:
                effective_cutoff = max(0.42, top_score - 0.10)
            else:
                effective_cutoff = max(0.38, top_score - 0.08)

    results = []
    if seed_song is not None:
        af = seed_song.get("audio_features", {}) or {}
        prof = seed_song.get("profile", {}) or {}
        results.append({
            "id": seed_song.get("id"),
            "title": seed_song.get("title", "Unknown"),
            "artist": seed_song.get("artist", "Unknown"),
            "album": seed_song.get("album", ""),
            "path": seed_song.get("path", ""),
            "score": 1.0,
            "match_pct": 100,
            "bpm": af.get("bpm"),
            "key": af.get("key", "N/A"),
            "language": prof.get("language", ""),
            "style": prof.get("origin_genre", seed_song.get("genre", "")),
            "mood": prof.get("mood", ""),
            "vibe_summary": prof.get("vibe_summary", seed_song.get("vibe", "")),
            "is_instrumental": seed_song.get("is_instrumental", False)
        })

    for idx in sorted_indices:
        if seed_idx is not None and idx == seed_idx:
            continue # Already prepended as the first track

        s = items[idx]
        if artist_filter and artist_filter.lower() not in s.get("artist", "").lower():
            continue

        if key_filter and key_filter != "Any Key":
            af = s.get("audio_features", {}) or {}
            song_key = af.get("key", "").lower()
            if key_filter.lower() not in song_key:
                continue

        # Instrumental filter: 'vocal_only', 'instrumental_only', or None/'all'
        is_inst = s.get("is_instrumental", False)
        if instrumental_filter == "vocal_only" and is_inst:
            continue
        if instrumental_filter == "instrumental_only" and not is_inst:
            continue

        # Tempo filter: comma-separated list like 'slow', 'slow,medium', 'fast', or None/'all'
        if tempo_filter and tempo_filter != "all":
            selected_tempos = [t.strip().lower() for t in tempo_filter.split(",") if t.strip()]
            if selected_tempos:
                prof = s.get("profile", {}) or {}
                te = prof.get("tempo_energy", "").lower()
                bpm = s.get("audio_features", {}).get("bpm", 0)

                is_slow = ("upbeat" not in te and "dance" not in te and "high" not in te) and (te == "slow ballad" or bpm <= 85)
                is_fast = ("upbeat" in te or "dance" in te or "high" in te or bpm >= 135)
                is_med = ("upbeat" not in te and "dance" not in te and "high" not in te) and not is_slow and not is_fast

                matches_tempo = False
                if "slow" in selected_tempos and is_slow:
                    matches_tempo = True
                if "medium" in selected_tempos and is_med:
                    matches_tempo = True
                if "fast" in selected_tempos and is_fast:
                    matches_tempo = True

                if not matches_tempo:
                    continue

        score = float(scores[idx])
        if score < effective_cutoff:
            break

        path = s.get("path", "")
        if not os.path.exists(path):
            continue

        prof = s.get("profile", {}) or {}
        af = s.get("audio_features", {}) or {}
        results.append({
            "id": s.get("id"),
            "score": round(score, 3),
            "match_pct": int(round(score * 100)),
            "artist": s.get("artist", "Unknown Artist"),
            "title": s.get("title", "Unknown Title"),
            "album": s.get("album", ""),
            "path": path,
            "bpm": af.get("bpm"),
            "key": af.get("key", "N/A"),
            "tempo_energy": prof.get("tempo_energy", ""),
            "style": prof.get("origin_genre", ""),
            "mood": prof.get("mood", ""),
            "language": prof.get("language", ""),
            "vibe_summary": prof.get("vibe_summary", s.get("vibe", "")),
            "is_instrumental": is_inst
        })

        if limit and len(results) >= limit:
            break

    seed_info = None
    if seed_song is not None:
        seed_info = {
            "id": seed_song.get("id"),
            "title": seed_song.get("title"),
            "artist": seed_song.get("artist"),
            "album": seed_song.get("album")
        }

    return {
        "prompt": clean_prompt,
        "seed_song": seed_info,
        "total_matched": len(results),
        "top_score": round(top_score, 3),
        "cutoff": round(effective_cutoff, 3),
        "tracks": results
    }

def save_m3u_playlist(name: str, tracks: List[Dict[str, Any]], auto_play: bool = False) -> Dict[str, Any]:
    os.makedirs(PLAYLIST_DIR, exist_ok=True)
    clean_name = name.strip() or "Vibe_Mix"
    filename = f"{clean_name.replace(' ', '_')}.m3u"
    m3u_path = os.path.join(PLAYLIST_DIR, filename)

    valid_tracks = [t for t in tracks if os.path.exists(t.get("path", ""))]
    if not valid_tracks:
        raise ValueError("None of the selected tracks exist on disk.")

    with open(m3u_path, "w", encoding="utf-8") as f:
        f.write("#EXTM3U\n")
        for t in valid_tracks:
            artist = t.get("artist", "Unknown Artist")
            title = t.get("title", "Unknown Title")
            f.write(f"#EXTINF:-1,{artist} - {title}\n")
            f.write(f"{t['path']}\n")

    # If space in name, also write alt with space
    if " " in clean_name:
        alt_path = os.path.join(PLAYLIST_DIR, f"{clean_name}.m3u")
        with open(alt_path, "w", encoding="utf-8") as f:
            f.write("#EXTM3U\n")
            for t in valid_tracks:
                artist = t.get("artist", "Unknown Artist")
                title = t.get("title", "Unknown Title")
                f.write(f"#EXTINF:-1,{artist} - {title}\n")
                f.write(f"{t['path']}\n")

    # Signal Clementine
    try:
        subprocess.run(["clementine", "-c", clean_name, m3u_path], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=5)
        if auto_play:
            subprocess.run(["clementine", "-l", m3u_path], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=5)
            subprocess.run(["clementine", "-p"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=5)
    except Exception as e:
        print(f"Notice: Clementine signal skipped: {e}")

    return {
        "success": True,
        "name": clean_name,
        "count": len(valid_tracks),
        "m3u_path": m3u_path,
        "auto_play": auto_play
    }

def get_clementine_mpris_status() -> Dict[str, Any]:
    """Inspects Clementine playback state and current track via DBus MPRIS."""
    status_dict = {
        "running": False,
        "playback_status": "Stopped",
        "title": "",
        "artist": "",
        "album": ""
    }
    try:
        res = subprocess.run([
            "dbus-send", "--print-reply", "--dest=org.mpris.MediaPlayer2.clementine",
            "/org/mpris/MediaPlayer2", "org.freedesktop.DBus.Properties.Get",
            "string:org.mpris.MediaPlayer2.Player", "string:PlaybackStatus"
        ], capture_output=True, text=True, timeout=2)
        if res.returncode == 0:
            status_dict["running"] = True
            for line in res.stdout.splitlines():
                if 'string "' in line:
                    status_dict["playback_status"] = line.split('string "')[1].rstrip('"')

        meta_res = subprocess.run([
            "dbus-send", "--print-reply", "--dest=org.mpris.MediaPlayer2.clementine",
            "/org/mpris/MediaPlayer2", "org.freedesktop.DBus.Properties.Get",
            "string:org.mpris.MediaPlayer2.Player", "string:Metadata"
        ], capture_output=True, text=True, timeout=2)
        if meta_res.returncode == 0:
            lines = meta_res.stdout.splitlines()
            for i, l in enumerate(lines):
                if 'xesam:title' in l and i + 1 < len(lines):
                    if 'string "' in lines[i + 1]:
                        status_dict["title"] = lines[i + 1].split('string "')[1].rstrip('"')
                if 'xesam:artist' in l and i + 2 < len(lines):
                    if 'string "' in lines[i + 2]:
                        status_dict["artist"] = lines[i + 2].split('string "')[1].rstrip('"')
                if 'xesam:album' in l and i + 1 < len(lines):
                    if 'string "' in lines[i + 1]:
                        status_dict["album"] = lines[i + 1].split('string "')[1].rstrip('"')
    except Exception:
        pass

    return status_dict

def clementine_player_control(action: str) -> Dict[str, Any]:
    """Controls playback via Clementine MPRIS DBus."""
    action_map = {
        "play": "Play",
        "pause": "Pause",
        "play_pause": "PlayPause",
        "stop": "Stop",
        "next": "Next",
        "prev": "Previous"
    }
    mpris_method = action_map.get(action.lower())
    if not mpris_method:
        return {"success": False, "error": f"Unknown action: {action}"}

    try:
        subprocess.run([
            "dbus-send", "--type=method_call", "--dest=org.mpris.MediaPlayer2.clementine",
            "/org/mpris/MediaPlayer2", f"org.mpris.MediaPlayer2.Player.{mpris_method}"
        ], capture_output=True, text=True, timeout=2)
        return {"success": True, "action": action}
    except Exception as e:
        return {"success": False, "error": str(e)}
