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

SEMITONES_SHARP = ['C', 'C#', 'D', 'D#', 'E', 'F', 'F#', 'G', 'G#', 'A', 'A#', 'B']
SEMITONES_FLAT = ['C', 'Db', 'D', 'Eb', 'E', 'F', 'Gb', 'G', 'Ab', 'A', 'Bb', 'B']
FLAT_TO_SHARP = {'Db': 'C#', 'Eb': 'D#', 'Gb': 'F#', 'Ab': 'G#', 'Bb': 'A#'}


def _simplify_chord(chord: str) -> str:
    if not chord or chord == '--':
        return chord
    parts = chord.split('/')
    out = []
    for idx, part in enumerate(parts):
        if idx > 0:
            out.append(part)
            continue
        m = re.match(r'^([A-G][b#]?)(.*)$', part)
        if not m:
            out.append(part)
            continue
        root, q = m.group(1), m.group(2)
        is_min = q.startswith('m') and not q.startswith('maj')
        out.append(f"{root}m" if is_min else root)
    return '/'.join(out)


def format_chord(chord: str, transpose: int = 0, mode: str = 'flat', simplify: bool = False) -> str:
    if not chord or chord == '--':
        return chord or ''
    scale = SEMITONES_FLAT if mode == 'flat' else SEMITONES_SHARP
    parts = []
    for p in chord.split('/'):
        m = re.match(r'^([A-G][b#]?)(.*)$', p)
        if not m:
            parts.append(p)
            continue
        root, qual = m.group(1), m.group(2)
        root = FLAT_TO_SHARP.get(root, root)
        if root not in SEMITONES_SHARP:
            parts.append(p)
            continue
        new_idx = (SEMITONES_SHARP.index(root) + transpose) % 12
        parts.append(scale[new_idx] + qual)
    res = '/'.join(parts)
    return _simplify_chord(res) if simplify else res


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


def _group_bars_into_rows(bars: List[Dict], section_breaks: List[float] = None) -> List[Dict]:
    """
    Compact, human-readable Sheet/PDF rows:
      - Consecutive chord-only bars are packed together (skipping empty gap bars)
        and rendered as tidy horizontal lines of up to 6 chords each.
      - Lyric bars with NO new chord change are MERGED onto the previous lyric line
        (e.g. 'On a' + 'dark desert highway,' -> ONE line 'On a dark desert highway,'),
        breaking only on a new chord change, a musical gap >= 2.5s, or a detected
        chorus/verse section break.
    """
    rows: List[Dict] = []
    chord_buf: List[Dict] = []
    prev_end = None
    prev_type = None
    used_breaks = set()
    breaks = section_breaks or []

    def flush_chords():
        nonlocal chord_buf, prev_type
        if not chord_buf:
            return
        rows.append({'type': 'chords', 'bars': chord_buf, 'gap': prev_type == 'lyrics'})
        chord_buf = []
        prev_type = 'chords'

    for b in bars:
        has_chords = bool(b.get('chords'))
        has_lyrics = bool((b.get('lyrics') or '').strip())
        if not has_chords and not has_lyrics:
            continue

        start = float(b.get('start') or 0)
        end = float(b.get('end') or start)
        has_gap = prev_end is not None and (start - prev_end) >= 2.5

        is_section_break = False
        for bi, bt in enumerate(breaks):
            if bi not in used_breaks and (start - 1.5) <= bt <= (end + 0.5):
                used_breaks.add(bi)
                is_section_break = True
                break

        if not has_lyrics:
            chord_buf.append(b)
        else:
            gap_before = has_gap or is_section_break or (prev_type == 'chords')
            flush_chords()
            # Merge onto previous lyric line when there is NO chord change and NO break
            if (
                not has_chords
                and not gap_before
                and rows
                and rows[-1]['type'] == 'lyric'
            ):
                rows[-1]['bars'].append(b)
            else:
                rows.append({'type': 'lyric', 'bars': [b], 'gap': gap_before})
            prev_type = 'lyrics'

        prev_end = end

    flush_chords()
    return rows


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
    rows = _group_bars_into_rows(song_data.get('bars') or [], section_breaks=section_breaks)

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

        # Merged lyric line — join bars that have no chord change onto one crisp line
        lyr_parts = []
        chs = []
        for b in row['bars']:
            part_l = _safe_ascii((b.get('lyrics') or '').strip())
            if part_l:
                lyr_parts.append(part_l)
            for ch in (b.get('chords') or []):
                chs.append(format_chord(ch, transpose=transpose, mode=mode, simplify=simplify))
        lyr = " ".join(lyr_parts)
        ch_str = "  ".join(chs)

        col_w = max(len(lyr), len(ch_str))
        chord_line = ch_str.ljust(col_w).rstrip()
        lyric_line = lyr.ljust(col_w).rstrip()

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
