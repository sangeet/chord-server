"""
Direct vector PDF exporter for Offline Chord Finder.
Generates a clean, compact, chord-over-lyric A4 PDF matching Sheet view,
respecting live transpose, flat/sharp accidental mode, and simplify toggle.
"""

import io
import re
from typing import Dict, List

from reportlab.lib.pagesizes import A4
from reportlab.lib.units import mm
from reportlab.pdfgen import canvas

from chord_utils import format_chord


def _safe_ascii(text: str) -> str:
    """Keep built-in PDF Helvetica/Courier fonts safe when lyrics contain smart quotes etc."""
    if not text:
        return ''
    return (
        text.replace('\u2019', "'")
        .replace('\u2018', "'")
        .replace('\u201c', '"')
        .replace('\u201d', '"')
        .replace('\u2014', '-')
        .replace('\u2013', '-')
        .replace('\u2026', '...')
    )


def _detect_section_break_times(song_data: Dict) -> List[float]:
    """
    Detect chorus/verse transition timestamps using repeated LRC lines (pure formatting,
    zero ML): marks both the start of a repeated chorus block AND the start of the
    first non-repeated line immediately after it.
    """
    lrc = song_data.get('lrc_lyrics') or ''
    ts_re = re.compile(r'^\[(\d+):(\d+(?:\.\d+)?)\](.*)$')
    entries = []
    for ln in lrc.splitlines():
        m = ts_re.match(ln.strip())
        if not m:
            continue
        t = int(m.group(1)) * 60.0 + float(m.group(2))
        txt = m.group(3).strip()
        if not txt or txt.startswith(('ar:', 'ti:', 'al:', 'by:', 'length:')):
            continue
        norm = re.sub(r'[^a-z0-9\s]+', '', txt.lower()).strip()
        if len(norm.split()) >= 3:
            entries.append((t, norm))
    if len(entries) < 6:
        return []
    freq: Dict[str, int] = {}
    for _, norm in entries:
        freq[norm] = freq.get(norm, 0) + 1
    is_rep = [freq[n] >= 2 for _, n in entries]
    breaks: List[float] = []
    for i in range(1, len(entries)):
        if is_rep[i] != is_rep[i - 1]:
            breaks.append(entries[i][0])
    return breaks


def _clean_lyric_line(raw: str) -> str:
    s = (raw or '').strip()
    if not s:
        return ''
    if re.match(r'^\[[A-Za-z]+:.*\]$', s):
        return ''
    s = re.sub(r'^\[\d+:\d+(?:\.\d+)?\]\s*', '', s)
    s = re.sub(r'<\d+:\d+(?:\.\d+)?>', '', s)
    s = re.sub(r'^[vV]\d+:\s*', '', s)
    return s.strip()


def _split_lyric_words(text: str) -> List[str]:
    return (text or '').strip().split()


def _norm_lyric_word(word: str) -> str:
    return re.sub(r'[^\w]+', '', (word or '').lower())


def _transcript_line_candidates(song_data: Dict) -> List[List[Dict]]:
    candidates: List[List[Dict]] = []
    seen = set()
    for src in (song_data.get('full_transcript'), song_data.get('lrc_lyrics')):
        if not src or not str(src).strip() or src in seen:
            continue
        seen.add(src)
        lines: List[Dict] = []
        for raw in str(src).splitlines():
            text = _clean_lyric_line(raw)
            if not text:
                continue
            words = _split_lyric_words(text)
            if words:
                lines.append({'text': text, 'words': words})
        if lines:
            candidates.append(lines)
    return candidates


def _build_lyric_line_groups(bars: List[Dict], song_data: Dict) -> List[Dict]:
    bar_tokens = []
    for b_idx, bar in enumerate(bars):
        for word in _split_lyric_words(bar.get('lyrics')):
            bar_tokens.append((b_idx, word, _norm_lyric_word(word)))
    if not bar_tokens:
        return []
    for lines in _transcript_line_candidates(song_data):
        flat = [_norm_lyric_word(w) for ln in lines for w in ln['words']]
        if len(flat) != len(bar_tokens):
            continue
        same = sum(1 for i, (_, _, n) in enumerate(bar_tokens) if n and n == flat[i])
        if same / max(1, len(flat)) < 0.6:
            continue
        groups: List[Dict] = []
        pos = 0
        for li, ln in enumerate(lines):
            count = len(ln['words'])
            take = bar_tokens[pos:pos + count]
            pos += count
            if not take:
                continue
            fragments: List[Dict] = []
            cur = None
            for b_idx, word, _ in take:
                if cur is None or cur['barIndex'] != b_idx:
                    cur = {'barIndex': b_idx, 'words': [], 'lineIndex': li}
                    fragments.append(cur)
                cur['words'].append(word)
            for frag in fragments:
                frag['text'] = ' '.join(frag['words'])
            first_bar = bars[fragments[0]['barIndex']]
            last_bar = bars[fragments[-1]['barIndex']]
            groups.append({
                'lineIndex': li,
                'fragments': fragments,
                'start': float(first_bar.get('start') or 0),
                'end': float(last_bar.get('end') or first_bar.get('start') or 0),
            })
        return groups
    return []


def _fallback_intermediate_rows(bars: List[Dict]) -> List[Dict]:
    rows: List[Dict] = []
    chord_buf: List[tuple] = []
    cur = None

    def flush_chords():
        nonlocal chord_buf
        if not chord_buf:
            return
        for i in range(0, len(chord_buf), 6):
            chunk = chord_buf[i:i + 6]
            rows.append({
                'type': 'chords',
                'bars': [it[0] for it in chunk],
                'start': float(chunk[0][0].get('start') or 0),
                'end': float(chunk[-1][0].get('end') or 0),
                'firstBarIdx': chunk[0][1],
                'lastBarIdx': chunk[-1][1],
            })
        chord_buf = []

    def flush_lyric():
        nonlocal cur
        if cur is not None:
            rows.append(cur)
            cur = None

    for idx, bar in enumerate(bars):
        lyric = (bar.get('lyrics') or '').strip()
        has_lyrics = bool(lyric)
        has_chords = bool(bar.get('chords'))
        if not has_lyrics and not has_chords:
            continue
        if not has_lyrics:
            flush_lyric()
            chord_buf.append((bar, idx))
            continue
        flush_chords()
        gap = (float(bar.get('start') or 0) - float(cur['end'])) if cur else 999.0
        prev_text = ' '.join(f['text'] for f in cur['fragments']) if cur else ''
        too_long = len(prev_text) + 1 + len(lyric) > 60
        boundary = (
            cur is None
            or gap >= 1.0
            or bool(re.search(r'[.!?]["\')\]]?$', prev_text.strip()))
            or too_long
            or (cur is not None and idx - cur['lastBarIdx'] > 1)
        )
        if boundary:
            flush_lyric()
            cur = {
                'type': 'lyric',
                'fragments': [],
                'start': float(bar.get('start') or 0),
                'end': float(bar.get('end') or 0),
                'firstBarIdx': idx,
                'lastBarIdx': idx,
            }
        cur['fragments'].append({
            'barIndex': idx,
            'bar': bar,
            'text': lyric,
            'lineIndex': None,
            'useBarChords': has_chords,
            'heldChord': None,
        })
        cur['end'] = float(bar.get('end') or cur['end'])
        cur['lastBarIdx'] = idx
    flush_lyric()
    flush_chords()
    return rows


def _build_intermediate_rows(bars: List[Dict], song_data: Dict) -> List[Dict]:
    groups = _build_lyric_line_groups(bars, song_data)
    if not groups:
        return _fallback_intermediate_rows(bars)

    held_through: List[str] = []
    held = None
    for bar in bars:
        chords = bar.get('chords') or []
        if chords:
            held = chords[-1]
        held_through.append(held)

    claimed = set()
    line_rows: List[Dict] = []
    row_by_line: Dict[int, Dict] = {}
    for group in groups:
        fragments = []
        for f in group['fragments']:
            bar = bars[f['barIndex']]
            frag = {
                'barIndex': f['barIndex'],
                'bar': bar,
                'text': f['text'],
                'lineIndex': group['lineIndex'],
                'useBarChords': False,
                'heldChord': None,
            }
            if f['barIndex'] not in claimed and (bar.get('chords') or []):
                claimed.add(f['barIndex'])
                frag['useBarChords'] = True
            fragments.append(frag)
        if fragments and not fragments[0]['useBarChords']:
            hc = held_through[fragments[0]['barIndex']]
            if hc:
                fragments[0]['heldChord'] = hc
        row = {
            'type': 'lyric',
            'lineIndex': group['lineIndex'],
            'fragments': fragments,
            'start': group['start'],
            'end': group['end'],
            'firstBarIdx': group['fragments'][0]['barIndex'],
            'lastBarIdx': group['fragments'][-1]['barIndex'],
        }
        line_rows.append(row)
        row_by_line[group['lineIndex']] = row

    bar_has_frag = set()
    for row in line_rows:
        for frag in row['fragments']:
            bar_has_frag.add(frag['barIndex'])
    for row in line_rows:
        for bi in range(row['firstBarIdx'] + 1, row['lastBarIdx']):
            if bi in bar_has_frag:
                continue
            bar = bars[bi]
            if (bar.get('lyrics') or '').strip() or not (bar.get('chords') or []):
                continue
            row['fragments'].append({
                'barIndex': bi,
                'bar': bar,
                'text': '',
                'lineIndex': row['lineIndex'],
                'useBarChords': True,
                'heldChord': None,
            })
            bar_has_frag.add(bi)
            claimed.add(bi)
        row['fragments'].sort(key=lambda x: x['barIndex'])

    fragments_by_bar: Dict[int, List[Dict]] = {}
    for row in line_rows:
        for frag in row['fragments']:
            fragments_by_bar.setdefault(frag['barIndex'], []).append(frag)

    rows: List[Dict] = []
    chord_buf: List[tuple] = []

    def flush_chords():
        nonlocal chord_buf
        if not chord_buf:
            return
        for i in range(0, len(chord_buf), 6):
            chunk = chord_buf[i:i + 6]
            rows.append({
                'type': 'chords',
                'bars': [it[0] for it in chunk],
                'start': float(chunk[0][0].get('start') or 0),
                'end': float(chunk[-1][0].get('end') or 0),
                'firstBarIdx': chunk[0][1],
                'lastBarIdx': chunk[-1][1],
            })
        chord_buf = []

    emitted = set()
    active_line = None
    for idx, bar in enumerate(bars):
        frags = fragments_by_bar.get(idx, [])
        if frags:
            for frag in frags:
                li = frag['lineIndex']
                if li == active_line:
                    continue
                flush_chords()
                row = row_by_line.get(li)
                if row is not None and li not in emitted:
                    rows.append(row)
                    emitted.add(li)
                active_line = li
        elif (bar.get('chords') or []) and not (bar.get('lyrics') or '').strip():
            chord_buf.append((bar, idx))
    flush_chords()
    return rows


def _group_bars_into_rows(bars: List[Dict], section_breaks: List[float] = None, song_data: Dict = None) -> List[Dict]:
    """
    Compact, human-readable Sheet/PDF rows:
      - Consecutive chord-only bars are packed together (skipping empty gap bars)
        and rendered as tidy horizontal lines of up to 6 chords each.
      - Consecutive lyric-bar fragments are grouped back into the original lyric
        lines from full_transcript/LRC (matching Sheet view), with bars split across
        line boundaries when needed.
      - Blank gaps on musical gaps >= 2.5s, type changes, or detected section breaks.
    """
    breaks = section_breaks or []
    intermediate = _build_intermediate_rows(bars, song_data or {})
    final_rows: List[Dict] = []
    used_breaks = set()
    prev_row = None
    for row in intermediate:
        if row['type'] == 'chords':
            segments = list(row.get('bars') or [])
        else:
            segments = []
            for frag in row.get('fragments') or []:
                bar = frag['bar']
                chords = list(bar.get('chords') or []) if frag['useBarChords'] else []
                if not chords and frag.get('heldChord'):
                    chords = [frag['heldChord']]
                segments.append({
                    'lyrics': frag.get('text') or '',
                    'chords': chords,
                    'start': bar.get('start') or 0,
                    'end': bar.get('end') or 0,
                    'index': bar.get('index'),
                })

        has_lyrics = row['type'] == 'lyric'
        gap = False
        if prev_row is not None:
            prev_has_lyrics = prev_row['type'] == 'lyric'
            curr_start = float(row.get('start') or 0)
            prev_end = float(prev_row.get('end') or 0)
            prev_bi = prev_row.get('lastBarIdx') or 0
            curr_bi = row.get('firstBarIdx') or 0
            is_gap = (curr_bi - prev_bi > 1) or (curr_start - prev_end >= 2.5)
            is_type_change = prev_has_lyrics != has_lyrics
            is_section_break = False
            if has_lyrics:
                curr_end = float(row.get('end') or curr_start)
                for bi, bt in enumerate(breaks):
                    if bi not in used_breaks and (curr_start - 1.5) <= bt <= (curr_end + 0.5):
                        used_breaks.add(bi)
                        is_section_break = True
                        break
            gap = bool(is_gap or is_type_change or is_section_break)
        final_rows.append({'type': row['type'], 'bars': segments, 'gap': gap})
        prev_row = row
    return final_rows


def build_chord_sheet_pdf(
    song_data: Dict,
    transpose: int = 0,
    mode: str = 'flat',
    simplify: bool = False,
) -> bytes:
    """Build a compact, searchable vector A4 PDF matching Sheet view with zero right-edge clipping."""
    buf = io.BytesIO()
    page_w, page_h = A4
    margin_x = 14 * mm
    margin_top = 14 * mm
    margin_bottom = 14 * mm
    usable_w = page_w - 2 * margin_x

    # Courier 9pt character width is 0.6 * 9 = 5.4pt; compute exact safe column cap
    font_size = 9.0
    char_w = font_size * 0.6
    max_chars = max(56, int(usable_w / char_w) - 2)

    c = canvas.Canvas(buf, pagesize=A4)
    meta = song_data.get('metadata') or {}
    title = _safe_ascii(str(meta.get('title') or song_data.get('filename') or 'Untitled'))
    artist = _safe_ascii(str(meta.get('artist') or ''))
    raw_key = song_data.get('key') or '--'
    display_key = format_chord(raw_key, transpose=transpose, mode=mode, simplify=False)
    c.setTitle(f"{title} - {artist}" if artist and artist != 'Unknown Artist' else title)

    y = page_h - margin_top
    page_num = 1

    def draw_footer():
        c.setFont('Helvetica', 8)
        c.setFillColorRGB(0.45, 0.45, 0.45)
        c.drawRightString(page_w - margin_x, 8 * mm, f"Page {page_num}")
        c.setFillColorRGB(0, 0, 0)

    def new_page():
        nonlocal y, page_num
        draw_footer()
        c.showPage()
        page_num += 1
        y = page_h - margin_top

    # Header block
    c.setFont('Helvetica-Bold', 17)
    c.setFillColorRGB(0.08, 0.08, 0.08)
    c.drawString(margin_x, y - 2, title[:70])
    y -= 19

    sub_parts = []
    if artist and artist != 'Unknown Artist':
        sub_parts.append(f"by {artist}")
    if display_key and display_key != '--':
        tr_note = f" ({transpose:+d})" if transpose else ""
        sub_parts.append(f"Key: {display_key}{tr_note}")
    if simplify:
        sub_parts.append("Simplified")
    if sub_parts:
        c.setFont('Helvetica', 9.5)
        c.setFillColorRGB(0.32, 0.32, 0.32)
        c.drawString(margin_x, y, "   |   ".join(sub_parts)[:100])
        y -= 9

    c.setStrokeColorRGB(0.75, 0.75, 0.75)
    c.setLineWidth(0.7)
    c.line(margin_x, y, page_w - margin_x, y)
    y -= 14

    section_breaks = _detect_section_break_times(song_data)
    rows = _group_bars_into_rows(
        song_data.get('bars') or [],
        section_breaks=section_breaks,
        song_data=song_data,
    )

    for row in rows:
        if row['gap']:
            y -= 10

        if row['type'] == 'chords':
            tokens = [
                format_chord(ch, transpose=transpose, mode=mode, simplify=simplify)
                for b in row['bars']
                for ch in (b.get('chords') or [])
            ]
            if not tokens:
                continue
            # Pack cleanly at 6 chords per line (compact, matches Sheet view intro blocks)
            for i in range(0, len(tokens), 6):
                line_txt = "   ".join(tokens[i:i + 6])
                if y < margin_bottom + 14:
                    new_page()
                c.setFont('Courier-Bold', font_size)
                c.setFillColorRGB(0.05, 0.05, 0.05)
                c.drawString(margin_x, y, line_txt[:max_chars])
                y -= 12.5
            continue

        # Lyric line — align each chord/fragment at its lyric start column
        chord_chars: List[str] = []
        lyric_chars: List[str] = []
        for b in row['bars']:
            part_l = _safe_ascii((b.get('lyrics') or '').strip())
            chs = [
                format_chord(ch, transpose=transpose, mode=mode, simplify=simplify)
                for ch in (b.get('chords') or [])
            ]
            ch_str = "  ".join(chs)
            start_col = len(lyric_chars)
            if start_col > 0 and lyric_chars[-1] != ' ':
                lyric_chars.append(' ')
                start_col += 1
            while len(chord_chars) < start_col:
                chord_chars.append(' ')
            if ch_str:
                chord_chars.extend(list(ch_str))
            if part_l:
                lyric_chars.extend(list(part_l))
        chord_line = "".join(chord_chars).rstrip()
        lyric_line = "".join(lyric_chars).rstrip()

        pos = 0
        total_len = max(len(chord_line), len(lyric_line), 1)
        while pos < total_len:
            end = min(total_len, pos + max_chars)
            if end < total_len and len(lyric_line) > end:
                sp = lyric_line.rfind(' ', pos, end)
                if sp > pos + 16:
                    end = sp + 1
            c_seg = chord_line[pos:end].rstrip()
            l_seg = lyric_line[pos:end].rstrip()
            pos = end

            needed_h = 24 if c_seg else 14
            if y < margin_bottom + needed_h:
                new_page()

            if c_seg:
                c.setFont('Courier-Bold', font_size)
                c.setFillColorRGB(0.05, 0.05, 0.05)
                c.drawString(margin_x, y, c_seg)
                y -= 10.5
            if l_seg:
                c.setFont('Courier', font_size)
                c.setFillColorRGB(0.15, 0.15, 0.15)
                c.drawString(margin_x, y, l_seg)
                y -= 13.0

    draw_footer()
    c.save()
    return buf.getvalue()
