#!/usr/bin/env python3
"""
Fast smoke test for Offline Chord Finder.

Runs the app against an isolated temporary library (never touches real user
data), checks the HTTP API, PDF export, chord/key helpers, Devanagari
romanization, and the PC Speaker <-> Tablet WebSocket relay.

Usage:
    python3 scripts/smoke_test.py
"""

import asyncio
import json
import os
import socket
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

RESULTS = []


def check(name, ok, detail=""):
    RESULTS.append((name, bool(ok)))
    suffix = f" ({detail})" if detail and not ok else ""
    print(f"{'PASS' if ok else 'FAIL'}  {name}{suffix}")


def http_get(url, timeout=10):
    req = urllib.request.Request(url, method="GET")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.status, resp.headers, resp.read()
    except urllib.error.HTTPError as exc:
        return exc.code, exc.headers, exc.read()


def free_port():
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def make_fixture(lib_dir):
    from config import DEFAULT_STEM_MODEL

    (lib_dir / "songs").mkdir(parents=True)
    (lib_dir / "audio").mkdir()
    stems_dir = lib_dir / "stems" / "smoke-test"
    stems_dir.mkdir(parents=True)
    (lib_dir / "audio" / "smoke-test.opus").write_bytes(b"OggS-smoke-audio")
    (stems_dir / "vocals.opus").write_bytes(b"OggS-smoke-vocals")
    (stems_dir / "instrumental.opus").write_bytes(b"OggS-smoke-inst")
    (stems_dir / "meta.json").write_text(
        json.dumps({"model": DEFAULT_STEM_MODEL}), encoding="utf-8"
    )

    song = {
        "song_id": "smoke-test",
        "filename": "Smoke Test.mp3",
        "metadata": {"title": "Smoke Test", "artist": "Tester", "format": "MP3"},
        "bpm": 120,
        "key": "C",
        "duration": 8.0,
        "is_instrumental": False,
        "is_favorite": False,
        "lyrics_aligned": True,
        "lrc_lyrics": "[00:00.00] hello world\n[00:02.00] nice to meet you",
        "created_at": "2026-01-01T00:00:00",
        "updated_at": "2026-01-01T00:00:00",
        "bars": [
            {"index": 0, "start": 0.0, "end": 2.0, "chords": ["C", "G"], "lyrics": "hello world"},
            {"index": 1, "start": 2.0, "end": 4.0, "chords": ["Am", "F"], "lyrics": "nice to meet you"},
        ],
        "raw_chords": [
            {"chord": "C", "start": 0.0, "end": 1.0},
            {"chord": "G", "start": 1.0, "end": 2.0},
            {"chord": "Am", "start": 2.0, "end": 3.0},
            {"chord": "F", "start": 3.0, "end": 4.0},
        ],
    }
    (lib_dir / "songs" / "smoke-test.json").write_text(
        json.dumps(song, ensure_ascii=False), encoding="utf-8"
    )
    stale_song = json.loads(json.dumps(song))
    stale_song["song_id"] = "stale-test"
    stale_song["filename"] = "Stale Test.mp3"
    stale_song["metadata"]["title"] = "Stale Test"
    stale_stems = lib_dir / "stems" / "stale-test"
    stale_stems.mkdir(parents=True)
    (stale_stems / "vocals.opus").write_bytes(b"OggS-stale-vocals")
    (stale_stems / "instrumental.opus").write_bytes(b"OggS-stale-inst")
    (lib_dir / "songs" / "stale-test.json").write_text(
        json.dumps(stale_song, ensure_ascii=False), encoding="utf-8"
    )


def run_helper_checks():
    from chord_analyzer import estimate_key_from_chords
    from chord_utils import convert_chord_accidental, transpose_chord
    from pdf_exporter import format_chord
    import lyrics_transcriber as lt

    roman = lt.devanagari_to_latin("नमस्ते दुनिया")
    check("Devanagari romanization", bool(roman) and "namaste" in roman.lower(), repr(roman))

    raw = [
        {"chord": c, "start": i, "end": i + 1}
        for i, c in enumerate(["C", "G", "Am", "F"])
    ]
    check("Key estimation (C-G-Am-F)", estimate_key_from_chords(raw) == "C")

    check(
        "Chord transpose + simplify",
        format_chord("Cmaj7", transpose=2, mode="sharp", simplify=True) == "D",
    )
    check("Accidental conversion", convert_chord_accidental("C#m7", "flat") == "Dbm7")
    check("Slash chord transpose", transpose_chord("G/B", 2, "sharp") == "A/C#")

    shifted = lt.shift_lrc_timestamps("[00:10.00] hello", 2)
    check("LRC timestamp shift", "[00:12.00] hello" in shifted, repr(shifted))


async def _recv_until(ws, predicate, timeout=4.0):
    deadline = time.monotonic() + timeout
    while True:
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise asyncio.TimeoutError()
        msg = json.loads(await asyncio.wait_for(ws.recv(), remaining))
        if predicate(msg):
            return msg


async def _ws_checks(ws_url):
    import websockets

    async with websockets.connect(ws_url) as speaker:
        first = json.loads(await asyncio.wait_for(speaker.recv(), 3))
        check("WS speaker initial status", first.get("type") == "status", repr(first))
        await speaker.send(json.dumps({"type": "register", "role": "speaker"}))
        await _recv_until(
            speaker,
            lambda m: m.get("type") == "status" and m.get("speaker_connected") is True,
        )

        async with websockets.connect(ws_url) as remote:
            first_remote = json.loads(await asyncio.wait_for(remote.recv(), 3))
            check(
                "WS remote sees speaker connected",
                first_remote.get("speaker_connected") is True,
                repr(first_remote),
            )
            await remote.send(json.dumps({"type": "register", "role": "remote"}))
            await _recv_until(
                remote,
                lambda m: m.get("type") == "status" and m.get("remote_count") == 1,
            )

            state = {
                "type": "state",
                "song_id": "smoke-test",
                "playing": True,
                "currentTime": 1.25,
                "duration": 8.0,
                "stemMode": "full",
                "muted": False,
                "volume": 0.8,
            }
            await speaker.send(json.dumps(state))
            relayed = await _recv_until(remote, lambda m: m.get("type") == "state")
            check(
                "WS state relay speaker -> remote",
                relayed.get("song_id") == "smoke-test" and relayed.get("playing") is True,
                repr(relayed),
            )

            await remote.send(json.dumps({"type": "command", "action": "play"}))
            command = await _recv_until(speaker, lambda m: m.get("type") == "command")
            check("WS command relay remote -> speaker", command.get("action") == "play", repr(command))


def main():
    print("=== Offline Chord Finder smoke test ===\n")
    run_helper_checks()

    with tempfile.TemporaryDirectory(prefix="chord-smoke-") as tmp:
        lib_dir = Path(tmp)
        make_fixture(lib_dir)
        port = free_port()
        base = f"http://127.0.0.1:{port}"

        env = os.environ.copy()
        env["CHORD_LIBRARY_DIR"] = str(lib_dir)
        env["CHORD_SERVER_PORT"] = str(port)
        env["PYTHONUNBUFFERED"] = "1"

        proc = subprocess.Popen(
            [sys.executable, str(ROOT / "server.py")],
            cwd=str(ROOT),
            env=env,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
        )
        log_lines = []

        def _pump():
            for line in proc.stdout:
                log_lines.append(line.rstrip())

        threading.Thread(target=_pump, daemon=True).start()

        try:
            deadline = time.time() + 120
            while True:
                if proc.poll() is not None:
                    raise RuntimeError("Server exited early:\n" + "\n".join(log_lines[-30:]))
                try:
                    status, _, _ = http_get(base + "/api/lan_info", timeout=1)
                    if status == 200:
                        break
                except Exception:
                    pass
                if time.time() > deadline:
                    raise RuntimeError("Server did not start within 120s:\n" + "\n".join(log_lines[-30:]))
                time.sleep(0.25)

            status, _, body = http_get(base + "/")
            check("GET / serves app shell", status == 200 and b"app.js" in body, str(status))

            status, _, body = http_get(base + "/static/app.js")
            check("GET /static/app.js", status == 200 and len(body) > 10_000, str(status))

            status, _, body = http_get(base + "/static/style.css")
            check("GET /static/style.css", status == 200 and len(body) > 5_000, str(status))

            status, _, body = http_get(base + "/api/songs")
            songs = json.loads(body) if status == 200 else []
            by_id = {s.get("song_id"): s for s in songs}
            song_row = by_id.get("smoke-test", {})
            check(
                "GET /api/songs lists fixture",
                status == 200
                and len(songs) == 2
                and song_row.get("song_id") == "smoke-test"
                and song_row.get("title") == "Smoke Test",
                repr(song_row)[:200],
            )
            check(
                "Library flags (lyrics + stems)",
                song_row.get("has_lyrics") is True and song_row.get("has_stems") is True,
                repr(song_row)[:200],
            )
            check(
                "Old-model stems are reported as stale, not ready",
                by_id.get("stale-test", {}).get("has_stems") is False,
                repr(by_id.get("stale-test"))[:200],
            )

            status, _, body = http_get(base + "/api/songs/smoke-test")
            data = json.loads(body) if status == 200 else {}
            bars = data.get("bars") or []
            events_ok = True
            for bar in bars:
                events = bar.get("chord_events") or []
                starts = [e.get("start") for e in events]
                if not events or any(s is None for s in starts) or starts != sorted(starts):
                    events_ok = False
            check(
                "GET /api/songs/{id} returns chronologically sorted chord_events",
                status == 200 and len(bars) == 2 and events_ok,
                repr([b.get("chord_events") for b in bars])[:300],
            )

            status, _, body = http_get(base + "/api/songs/smoke-test/audio")
            check(
                "GET /api/songs/{id}/audio streams cached audio",
                status == 200 and body == b"OggS-smoke-audio",
                str(status),
            )

            status, _, body = http_get(base + "/api/songs/smoke-test/stems")
            stems = json.loads(body) if status == 200 else {}
            check(
                "GET /api/songs/{id}/stems reports ready stems",
                status == 200 and stems.get("available") is True,
                repr(stems)[:200],
            )

            status, _, body = http_get(base + "/api/songs/stale-test/stems")
            stale_stems = json.loads(body) if status == 200 else {}
            check(
                "GET /api/songs/{id}/stems flags old-model stems as stale",
                status == 200
                and stale_stems.get("available") is False
                and stale_stems.get("stale") is True,
                repr(stale_stems)[:200],
            )

            status, headers, body = http_get(
                base + "/api/songs/smoke-test/pdf?transpose=2&simplify=true"
            )
            check(
                "GET /api/songs/{id}/pdf returns vector PDF",
                status == 200
                and "application/pdf" in (headers.get("Content-Type") or "")
                and body.startswith(b"%PDF")
                and len(body) > 500,
                f"status={status} type={headers.get('Content-Type')} len={len(body)}",
            )

            status, _, _ = http_get(base + "/api/songs/does-not-exist")
            check("Unknown song returns 404", status == 404, str(status))

            try:
                asyncio.run(_ws_checks(f"ws://127.0.0.1:{port}/ws/remote"))
            except Exception as exc:
                check("WebSocket remote relay", False, f"{type(exc).__name__}: {exc}")
        finally:
            proc.terminate()
            try:
                proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait(timeout=5)

    passed = sum(1 for _, ok in RESULTS if ok)
    failed = len(RESULTS) - passed
    print(f"\n{passed} passed, {failed} failed")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
