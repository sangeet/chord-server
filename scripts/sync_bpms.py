#!/usr/bin/env python3
"""Pull precomputed BPM values from Clementine's semantic_library.json into chord server songs.

Safe to re-run: preserves the original chord-analyzer BPM in `bpm_detected` when
overwriting for the first time, and leaves unmatched songs untouched.
"""

from __future__ import annotations

import argparse
import json
import os
import re
from pathlib import Path


DEFAULT_SEMANTIC_LIB = Path.home() / ".config" / "Clementine" / "semantic_library.json"
DEFAULT_LIBRARY_DIR = Path(os.environ.get("CHORD_LIBRARY_DIR") or Path(__file__).resolve().parent.parent / "library")


def _norm(text: str | None) -> str:
    return re.sub(r"[^a-z0-9]+", "", (text or "").lower())


def load_semantic_index(path: Path) -> tuple[dict, dict, dict, dict]:
    raw = json.loads(path.read_text(encoding="utf-8"))
    entries = raw.values() if isinstance(raw, dict) else raw

    by_realpath: dict[str, tuple[float, dict]] = {}
    by_filename: dict[str, tuple[float, dict]] = {}
    by_title_artist: dict[tuple[str, str], tuple[float, dict]] = {}
    by_title: dict[str, list[tuple[float, dict]]] = {}

    for entry in entries:
        if not isinstance(entry, dict):
            continue
        af = entry.get("audio_features") or {}
        bpm = af.get("bpm")
        if bpm is None:
            continue
        try:
            bpm_f = float(bpm)
        except (TypeError, ValueError):
            continue
        if bpm_f <= 0:
            continue

        entry_path = entry.get("path") or ""
        if entry_path:
            by_realpath[os.path.realpath(entry_path)] = (bpm_f, entry)
            by_filename[Path(entry_path).name.lower()] = (bpm_f, entry)

        t = _norm(entry.get("title"))
        a = _norm(entry.get("artist"))
        if t and a:
            by_title_artist[(t, a)] = (bpm_f, entry)
        if t:
            by_title.setdefault(t, []).append((bpm_f, entry))

    return by_realpath, by_filename, by_title_artist, by_title


def sync_bpms(semantic_path: Path, library_dir: Path, dry_run: bool = False) -> int:
    if not semantic_path.exists():
        print(f"[sync-bpms] Semantic library not found: {semantic_path}")
        return 1

    songs_dir = library_dir / "songs"
    if not songs_dir.is_dir():
        print(f"[sync-bpms] Chord songs directory not found: {songs_dir}")
        return 1

    by_realpath, by_filename, by_title_artist, by_title = load_semantic_index(semantic_path)
    song_files = sorted(songs_dir.glob("*.json"))

    matched = 0
    updated = 0
    unchanged = 0
    unmatched: list[str] = []
    match_counts = {"path": 0, "filename": 0, "title_artist": 0, "title": 0}
    sample_changes: list[str] = []

    for song_file in song_files:
        data = json.loads(song_file.read_text(encoding="utf-8"))
        meta = data.get("metadata") or {}
        source_path = data.get("source_path") or meta.get("source_path") or ""
        filename = (data.get("filename") or "").lower()
        title_n = _norm(meta.get("title"))
        artist_n = _norm(meta.get("artist"))

        hit = None
        how = ""
        if source_path and os.path.realpath(source_path) in by_realpath:
            hit = by_realpath[os.path.realpath(source_path)]
            how = "path"
        elif filename and filename in by_filename:
            hit = by_filename[filename]
            how = "filename"
        elif title_n and artist_n and (title_n, artist_n) in by_title_artist:
            hit = by_title_artist[(title_n, artist_n)]
            how = "title_artist"
        elif title_n and len(by_title.get(title_n, [])) == 1:
            hit = by_title[title_n][0]
            how = "title"

        if not hit:
            unmatched.append(meta.get("title") or data.get("filename") or song_file.stem)
            continue

        matched += 1
        match_counts[how] += 1
        sem_bpm, _ = hit
        new_bpm = int(round(sem_bpm))
        new_bpm_exact = round(sem_bpm, 1)
        old_bpm = data.get("bpm")

        needs_update = (
            old_bpm != new_bpm
            or data.get("bpm_source") != "semantic_library"
            or data.get("bpm_exact") != new_bpm_exact
        )
        if not needs_update:
            unchanged += 1
            continue

        updated += 1
        if old_bpm != new_bpm and len(sample_changes) < 12:
            label = meta.get("title") or data.get("filename") or song_file.stem
            sample_changes.append(f"  {label}: {old_bpm} -> {new_bpm} (exact {new_bpm_exact})")

        if not dry_run:
            if "bpm_detected" not in data and old_bpm is not None:
                data["bpm_detected"] = old_bpm
            data["bpm"] = new_bpm
            data["bpm_exact"] = new_bpm_exact
            data["bpm_source"] = "semantic_library"
            song_file.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")

    mode = "DRY RUN" if dry_run else "UPDATED"
    print(f"[sync-bpms] {mode} | Total songs: {len(song_files)} | Matched: {matched} | Updated: {updated} | Unchanged: {unchanged} | Unmatched: {len(unmatched)}")
    print(f"[sync-bpms] Match breakdown: {match_counts}")
    if sample_changes:
        print("[sync-bpms] Sample BPM changes:")
        for line in sample_changes:
            print(line)
    if unmatched:
        print(f"[sync-bpms] Unmatched ({len(unmatched)}): {', '.join(unmatched[:10])}")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="Sync BPM data from semantic_library.json into chord server songs.")
    parser.add_argument("--semantic-library", type=Path, default=DEFAULT_SEMANTIC_LIB)
    parser.add_argument("--library-dir", type=Path, default=DEFAULT_LIBRARY_DIR)
    parser.add_argument("--dry-run", action="store_true", help="Preview changes without modifying song JSON files.")
    args = parser.parse_args()
    return sync_bpms(args.semantic_library, args.library_dir, dry_run=args.dry_run)


if __name__ == "__main__":
    raise SystemExit(main())
