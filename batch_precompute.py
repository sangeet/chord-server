#!/usr/bin/env python3
"""
Batch Pre-Compute Pipeline for Chord Server
Pre-calculates BTC chords, quantizes 4-beat bars with harmonic deduplication,
aligns embedded LRC timestamped lyrics, and transcodes vocal songs to 96k Opus.
Instrumental tracks have chords computed without audio transcoding.
"""

import os
import sys
import json
import time
import traceback
import mutagen

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
if BASE_DIR not in sys.path:
    sys.path.insert(0, BASE_DIR)

from chord_analyzer import ChordAnalyzer
import library_manager as lm
import lyrics_transcriber

SEMANTIC_DB = os.path.expanduser("~/.config/Clementine/semantic_library.json")

def get_audio_duration(path):
    try:
        a = mutagen.File(path)
        return a.info.length if a and a.info else 0
    except Exception:
        return 0

def run_batch(max_duration_sec=900):
    if not os.path.exists(SEMANTIC_DB):
        print(f"❌ Semantic database not found at {SEMANTIC_DB}")
        return

    with open(SEMANTIC_DB, "r", encoding="utf-8") as f:
        semantic_data = json.load(f)

    # Strictly filter for vocal songs only (exclude all instrumental)
    tracks = [t for t in semantic_data.values() if not t.get("is_instrumental", False)]
    total = len(tracks)
    print(f"\n=======================================================")
    print(f"🎵 CHORD SERVER VOCAL BATCH PRE-COMPUTATION")
    print(f"📊 Total Vocal Tracks to Process: {total}")
    print(f"⏱️  Max track duration limit: {max_duration_sec / 60:.1f} minutes")
    print(f"💡 Instrumental tracks: Excluded completely")
    print(f"=======================================================\n")

    print("Initializing BTC Neural Engine...")
    analyzer = ChordAnalyzer(use_large_voca=True)
    print("Ready. Starting batch pass...\n")

    processed = 0
    skipped_cached = 0
    skipped_long = 0
    errors = 0
    start_all = time.time()

    for idx, track in enumerate(tracks, 1):
        path = track.get("path")
        if not path or not os.path.exists(path):
            continue

        filename = os.path.basename(path)
        title = track.get("title") or filename
        artist = track.get("artist") or "Unknown Artist"
        is_inst = bool(track.get("is_instrumental", False))
        song_id = lm.compute_song_id(file_path=path, filename=filename)

        # 1. Check if already calculated
        if lm.get_cached_song(song_id):
            skipped_cached += 1
            # Check if this is Passenger's song, ensure favorite
            if "passenger" in artist.lower() and "little" in title.lower():
                lm.set_favorite(song_id, True)
            print(f"[{idx}/{total}] ⚡ Already cached: {title} ({artist})")
            continue

        # 2. Check duration
        dur = get_audio_duration(path)
        if dur > max_duration_sec:
            skipped_long += 1
            print(f"[{idx}/{total}] ⏩ Skipped (Long compilation {dur/60:.1f}m > {max_duration_sec/60:.1f}m): {title}")
            continue

        # 3. Analyze chords with BTC
        t0 = time.time()
        print(f"[{idx}/{total}] 🎼 Processing: {title} - {artist} ({'Instrumental' if is_inst else 'Vocal'})...", end="", flush=True)

        try:
            res = analyzer.analyze(path)
            analysis_time = time.time() - t0

            # 4. Extract and merge metadata
            meta = lm.extract_metadata(path, original_filename=filename)
            meta["source_path"] = path
            meta["is_instrumental"] = is_inst
            if track.get("title") and (not meta.get("title") or meta.get("title") == filename):
                meta["title"] = track["title"]
            if track.get("artist") and (not meta.get("artist") or meta.get("artist") == "Unknown Artist"):
                meta["artist"] = track["artist"]

            res["filename"] = filename
            res["metadata"] = meta
            res["is_instrumental"] = is_inst

            # Check if favorite
            if "passenger" in artist.lower() and "little" in title.lower():
                res["is_favorite"] = True

            # 5. Embedded lyrics auto-alignment
            emb_lyr = meta.get("embedded_lyrics")
            if emb_lyr and "[" in emb_lyr and "]" in emb_lyr:
                bars, full_transcript = lyrics_transcriber.align_lrc_to_bars(res["bars"], emb_lyr)
                res["bars"] = bars
                res["lrc_lyrics"] = emb_lyr
                res["full_transcript"] = full_transcript
                res["lyrics_source"] = "metadata"
                res["lyrics_aligned"] = True
                lyrics_note = " [🎵 LRC Synced]"
            else:
                lyrics_note = ""

            # 6. Save song (auto-transcodes vocal songs to 96k Opus; keeps instrumental as 0-byte duplicate)
            lm.save_song(
                song_id=song_id,
                analysis_data=res,
                audio_path=path,
                ext=os.path.splitext(path)[1],
                is_instrumental=is_inst
            )

            processed += 1
            print(f" ✅ ({analysis_time:.1f}s) Key: {res.get('key')} | BPM: {res.get('bpm')}{lyrics_note}")

        except Exception as e:
            errors += 1
            print(f" ❌ Error: {e}")
            traceback.print_exc()

    elapsed = time.time() - start_all
    print(f"\n=======================================================")
    print(f"🎉 BATCH PRE-COMPUTATION COMPLETE in {elapsed/60:.1f} minutes!")
    print(f"✅ Newly Processed: {processed}")
    print(f"⚡ Previously Cached: {skipped_cached}")
    print(f"⏩ Skipped (Duration > {max_duration_sec/60:.1f}m): {skipped_long}")
    print(f"❌ Errors: {errors}")
    print(f"=======================================================\n")

if __name__ == "__main__":
    run_batch()
