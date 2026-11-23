"""
Standalone Clean Chord Chart Generator (Ultimate Guitar Style).
Provides distraction-free, responsive chord sheets with transpose, auto-scroll,
audio playbar, multiple views (Sheet, Interactive, Plain Text, ChordPro),
and a responsive, fast-switching song library sidebar for desktop and tablets.
"""

import html
import json
import re

SEMITONES_SHARP = ['C', 'C#', 'D', 'D#', 'E', 'F', 'F#', 'G', 'G#', 'A', 'A#', 'B']
SEMITONES_FLAT  = ['C', 'Db', 'D', 'Eb', 'E', 'F', 'Gb', 'G', 'Ab', 'A', 'Bb', 'B']

SHARP_TO_FLAT = {
    'C#': 'Db', 'D#': 'Eb', 'F#': 'Gb', 'G#': 'Ab', 'A#': 'Bb'
}
FLAT_TO_SHARP = {
    'Db': 'C#', 'Eb': 'D#', 'Gb': 'F#', 'Ab': 'G#', 'Bb': 'A#'
}

def normalize_chord_root(root):
    return FLAT_TO_SHARP.get(root, root)

def convert_chord_accidental(chord_str, mode='flat'):
    """Converts chord root and slash bass note to flat or sharp representation."""
    if not chord_str:
        return chord_str
    parts = chord_str.split('/')
    converted = []
    mapping = SHARP_TO_FLAT if mode == 'flat' else FLAT_TO_SHARP
    for p in parts:
        m = re.match(r'^([A-G][b#]?)(.*)$', p.strip())
        if not m:
            converted.append(p)
            continue
        root, quality = m.group(1), m.group(2)
        new_root = mapping.get(root, root)
        converted.append(new_root + quality)
    return '/'.join(converted)

def transpose_chord_name(chord_str, semitones, mode='flat'):
    """Transpose a chord string like 'Em7', 'G/B', 'F#m' by N semitones, respecting accidental mode."""
    if not chord_str:
        return chord_str
        
    parts = chord_str.split('/')
    transposed_parts = []
    semitone_list = SEMITONES_FLAT if mode == 'flat' else SEMITONES_SHARP
    
    for p in parts:
        m = re.match(r'^([A-G][b#]?)(.*)$', p.strip())
        if not m:
            transposed_parts.append(p)
            continue
        root, quality = m.group(1), m.group(2)
        norm_root = normalize_chord_root(root)
        if norm_root in SEMITONES_SHARP:
            idx = SEMITONES_SHARP.index(norm_root)
            new_root = semitone_list[(idx + semitones) % 12]
            transposed_parts.append(new_root + quality)
        else:
            transposed_parts.append(p)
            
    return '/'.join(transposed_parts)

def chunk_bars_into_ug_phrases(bars):
    """
    Groups musical bars into natural lyrical phrases / lines (1-2 bars per line for vocals,
    up to 4 for instrumental intro/turnaround), preventing long runaway lines.
    Does not insert artificial intro/interlude/outro labels.
    """
    phrases = []
    current_phrase = []
    
    for i, bar in enumerate(bars):
        lyric = bar.get("lyrics", "").strip()
        has_lyric = bool(lyric)
        
        current_phrase.append(bar)
        
        should_break = False
        if not has_lyric:
            next_has_lyric = (i + 1 < len(bars)) and bool(bars[i+1].get("lyrics", "").strip())
            if len(current_phrase) >= 4 or next_has_lyric:
                should_break = True
        else:
            total_lyric_len = sum(len(b.get("lyrics", "").strip()) for b in current_phrase)
            last_text = lyric
            # Natural UG break: 2 bars, or ~42 characters, or sentence punctuation
            if len(current_phrase) >= 2 or total_lyric_len >= 42 or last_text.endswith((".", "!", "?", ",", ";", ":")):
                should_break = True
                
        if should_break:
            has_vox = any(b.get("lyrics", "").strip() for b in current_phrase)
            phrases.append({
                "type": "vocal" if has_vox else "instrumental",
                "bars": current_phrase
            })
            current_phrase = []
            
    if current_phrase:
        has_vox = any(b.get("lyrics", "").strip() for b in current_phrase)
        phrases.append({
            "type": "vocal" if has_vox else "instrumental",
            "bars": current_phrase
        })
        
    return phrases

def generate_ug_text(song_data, accidental='flat', semitones=0):
    """
    Generates authentic Ultimate Guitar plain text format with natural 2-bar line wrapping
    and chords positioned right over the lyrics, formatted with chosen accidental and transposition.
    Separates musical sections/stanzas with newlines when there is timing space or type change,
    without artificial intro/interlude/outro labels.
    """
    bars = song_data.get("bars", [])
    meta = song_data.get("metadata", {})
    title = meta.get("title") or song_data.get("filename", "Untitled")
    artist = meta.get("artist") or "Unknown Artist"
    raw_key = song_data.get("key", "--")
    key = transpose_chord_name(raw_key, semitones, accidental) if raw_key != "--" else "--"
    bpm = song_data.get("bpm", "--")
    
    out = []
    out.append(f"{title} - Chords")
    out.append(f"by {artist}")
    out.append(f"Key: {key} | Tempo: {bpm} BPM | Tuning: Standard (E A D G B E)\n")
    
    phrases = chunk_bars_into_ug_phrases(bars)
    prev_phrase = None
    
    for phrase in phrases:
        p_bars = phrase["bars"]
        has_lyrics = any(b.get("lyrics", "").strip() for b in p_bars)
        ch_list = [
            " ".join([transpose_chord_name(c, semitones, accidental) for c in b.get("chords", [])])
            for b in p_bars if b.get("chords")
        ]
        
        if not has_lyrics and not ch_list:
            continue
            
        if prev_phrase is not None:
            prev_has_lyrics = any(b.get("lyrics", "").strip() for b in prev_phrase["bars"])
            prev_end = prev_phrase["bars"][-1].get("end", 0)
            curr_start = p_bars[0].get("start", 0)
            prev_bar_idx = prev_phrase["bars"][-1].get("index", 0)
            curr_bar_idx = p_bars[0].get("index", 0)
            
            is_type_change = (prev_has_lyrics != has_lyrics)
            is_gap = (curr_bar_idx - prev_bar_idx > 1) or (curr_start - prev_end >= 2.5)
            if is_type_change or is_gap:
                out.append("")
                
        if not has_lyrics:
            if ch_list:
                out.append("  ".join(ch_list))
        else:
            chord_chars = []
            lyric_chars = []
            
            for b in p_bars:
                chords = [transpose_chord_name(c, semitones, accidental) for c in b.get("chords", [])]
                ch = " ".join(chords)
                ly = b.get("lyrics", "").strip()
                
                start_col = len(lyric_chars)
                if start_col > 0 and lyric_chars[-1] != " ":
                    lyric_chars.append(" ")
                    start_col += 1
                    
                while len(chord_chars) < start_col:
                    chord_chars.append(" ")
                    
                if ch:
                    for c in ch:
                        chord_chars.append(c)
                for c in ly:
                    lyric_chars.append(c)
                    
            chord_str = "".join(chord_chars).rstrip()
            lyric_str = "".join(lyric_chars).rstrip()
            if chord_str:
                out.append(chord_str)
            if lyric_str:
                out.append(lyric_str)
                
        prev_phrase = phrase
        
    return "\n".join(out)

def generate_chordpro_text(song_data, accidental='flat', semitones=0):
    """Generates ChordPro format."""
    bars = song_data.get("bars", [])
    meta = song_data.get("metadata", {})
    title = meta.get("title") or song_data.get("filename", "Song")
    artist = meta.get("artist") or "Unknown Artist"
    raw_key = song_data.get("key", "--")
    key = transpose_chord_name(raw_key, semitones, accidental) if raw_key != "--" else "--"
    bpm = song_data.get("bpm", "--")
    
    out = [f"{{title: {title}}}", f"{{artist: {artist}}}", f"{{key: {key}}}", f"{{tempo: {bpm}}}\n"]
    for b in bars:
        chords = b.get("chords", [])
        ch_tag = " ".join([f"[{transpose_chord_name(c, semitones, accidental)}]" for c in chords]) if chords else ""
        ly = b.get("lyrics", "").strip()
        if ch_tag or ly:
            out.append(f"{ch_tag} {ly}".strip())
        if b.get("index", 0) % 4 == 0 and (ch_tag or ly):
            out.append("")
    return "\n".join(out)

def render_clean_chart_html(song_data, accidental='flat', library_songs=None):
    """
    Renders a standalone, distraction-free Ultimate Guitar style HTML sheet
    optimized for music stands, tablets, printing, and live performance.
    Includes built-in audio player, responsive song library sidebar,
    and instantaneous switcher between Sheet, Interactive Canvas, Plain Text, and ChordPro.
    """
    meta = song_data.get("metadata", {})
    title = meta.get("title") or song_data.get("filename", "Untitled")
    artist = meta.get("artist") or "Unknown Artist"
    raw_key = song_data.get("key", "--")
    key = convert_chord_accidental(raw_key, accidental) if raw_key != "--" else "--"
    bpm = song_data.get("bpm", "--")
    song_id = song_data.get("song_id", "")
    duration = song_data.get("duration", 0)
    
    plain_ug = generate_ug_text(song_data, accidental=accidental, semitones=0)
    chordpro_ug = generate_chordpro_text(song_data, accidental=accidental, semitones=0)
    phrases = chunk_bars_into_ug_phrases(song_data.get("bars", []))
    
    # 1. Pre-render Formatted Sheet Rows
    rendered_rows_html = []
    prev_phrase = None
    
    for phrase in phrases:
        p_bars = phrase["bars"]
        has_lyrics = any(b.get("lyrics", "").strip() for b in p_bars)
        ch_list = [c for b in p_bars for c in b.get("chords", [])]
        
        if not has_lyrics and not ch_list:
            continue
            
        if prev_phrase is not None:
            prev_has_lyrics = any(b.get("lyrics", "").strip() for b in prev_phrase["bars"])
            prev_end = prev_phrase["bars"][-1].get("end", 0)
            curr_start = p_bars[0].get("start", 0)
            prev_bar_idx = prev_phrase["bars"][-1].get("index", 0)
            curr_bar_idx = p_bars[0].get("index", 0)
            
            is_type_change = (prev_has_lyrics != has_lyrics)
            is_gap = (curr_bar_idx - prev_bar_idx > 1) or (curr_start - prev_end >= 2.5)
            if is_type_change or is_gap:
                rendered_rows_html.append('<div class="phrase-gap"></div>')
                
        if not has_lyrics:
            row_items = []
            for b in p_bars:
                chords = b.get("chords", [])
                if not chords:
                    continue
                start_t = b.get("start", 0)
                end_t = b.get("end", 0)
                dur = max(0.1, end_t - start_t)
                step = dur / max(1, len(chords))
                ch_pills = []
                for idx, c in enumerate(chords):
                    c_disp = convert_chord_accidental(c, accidental)
                    c_start = round(start_t + idx * step, 2)
                    c_end = round(start_t + (idx + 1) * step, 2)
                    ch_pills.append(
                        f'<span class="sheet-chord-pill" data-real-start="{c_start}" data-real-end="{c_end}" '
                        f'data-orig-chord="{html.escape(c)}" title="{html.escape(c_disp)} ({c_start}s) • Click to seek">'
                        f'{html.escape(c_disp)}</span>'
                    )
                ch_html = "".join(ch_pills)
                row_items.append(
                    f'<div class="chord-word-pair chord-only-pair" data-start="{start_t}" data-end="{end_t}" title="Bar {b.get("index", "")} • Click to seek">'
                    f'  <div class="chord-slot">{ch_html}</div>'
                    f'  <div class="lyric-slot">&nbsp;</div>'
                    f'</div>'
                )
            if row_items:
                rendered_rows_html.append(f'<div class="phrase-line chord-only-line">{"".join(row_items)}</div>')
        else:
            row_items = []
            for b in p_bars:
                chords = b.get("chords", [])
                lyric = b.get("lyrics", "").strip()
                start_t = b.get("start", 0)
                end_t = b.get("end", 0)
                dur = max(0.1, end_t - start_t)
                step = dur / max(1, len(chords))
                ch_pills = []
                for idx, c in enumerate(chords):
                    c_disp = convert_chord_accidental(c, accidental)
                    c_start = round(start_t + idx * step, 2)
                    c_end = round(start_t + (idx + 1) * step, 2)
                    ch_pills.append(
                        f'<span class="sheet-chord-pill" data-real-start="{c_start}" data-real-end="{c_end}" '
                        f'data-orig-chord="{html.escape(c)}" title="{html.escape(c_disp)} ({c_start}s) • Click to seek">'
                        f'{html.escape(c_disp)}</span>'
                    )
                ch_html = "".join(ch_pills) if ch_pills else '&nbsp;'
                ly_html = html.escape(lyric) if lyric else '&nbsp;'
                
                row_items.append(
                    f'<div class="chord-word-pair" data-start="{start_t}" data-end="{end_t}">'
                    f'  <div class="chord-slot">{ch_html}</div>'
                    f'  <div class="lyric-slot">{ly_html}</div>'
                    f'</div>'
                )
            rendered_rows_html.append(f'<div class="phrase-line">{"".join(row_items)}</div>')
        prev_phrase = phrase
            
    content_html = "\n".join(rendered_rows_html)

    # 2. Pre-render Interactive Canvas units (clickable with timestamps)
    canvas_units_html = []
    prev_phrase = None
    for phrase in phrases:
        p_bars = phrase["bars"]
        has_lyrics = any(b.get("lyrics", "").strip() for b in p_bars)
        ch_list = [c for b in p_bars for c in b.get("chords", [])]
        if not has_lyrics and not ch_list:
            continue
            
        if prev_phrase is not None:
            prev_has_lyrics = any(b.get("lyrics", "").strip() for b in prev_phrase["bars"])
            prev_end = prev_phrase["bars"][-1].get("end", 0)
            curr_start = p_bars[0].get("start", 0)
            prev_bar_idx = prev_phrase["bars"][-1].get("index", 0)
            curr_bar_idx = p_bars[0].get("index", 0)
            
            is_type_change = (prev_has_lyrics != has_lyrics)
            is_gap = (curr_bar_idx - prev_bar_idx > 1) or (curr_start - prev_end >= 2.5)
            if is_type_change or is_gap:
                canvas_units_html.append('<div class="phrase-gap"></div>')

        unit_items = []
        for b in p_bars:
            chords = b.get("chords", [])
            lyric = b.get("lyrics", "").strip()
            ch_spans = []
            for c in chords:
                c_disp = convert_chord_accidental(c, accidental)
                start_t = b.get("start", 0)
                end_t = b.get("end", 0)
                ch_spans.append(
                    f'<span class="canvas-chord-pill" data-orig-chord="{html.escape(c)}" '
                    f'data-start="{start_t}" data-end="{end_t}" title="{html.escape(c_disp)} (click to jump)">'
                    f'{html.escape(c_disp)}</span>'
                )
            ch_str = " ".join(ch_spans)
            ly_str = html.escape(lyric) if lyric else '&nbsp;'
            unit_items.append(
                f'<div class="canvas-unit">'
                f'  <div class="canvas-chord-line">{ch_str if chords else "&nbsp;"}</div>'
                f'  <div class="canvas-lyric-line">{ly_str}</div>'
                f'</div>'
            )
        canvas_units_html.append(f'<div class="canvas-phrase-row">{"".join(unit_items)}</div>')
        prev_phrase = phrase
    canvas_html = "\n".join(canvas_units_html)

    all_songs_json = json.dumps(library_songs or [])

    return f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8">
  <meta name="viewport" content="width=device-width, initial-scale=1.0, maximum-scale=2.0">
  <title>{html.escape(title)} - Chords ({html.escape(artist)})</title>
  <style>
    :root {{
      --bg: #0f1318;
      --card-bg: #14181f;
      --sidebar-bg: #111419;
      --text: #d1d7d4;
      --text-muted: #8b9894;
      --chord-color: #fbbf24;
      --chord-bg: rgba(245, 158, 11, 0.12);
      --section-color: #34d399;
      --border: rgba(255, 255, 255, 0.08);
      --accent: #f59e0b;
      --font-mono: 'JetBrains Mono', 'Fira Code', Menlo, Consolas, monospace;
      --font-ui: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, Helvetica, Arial, sans-serif;
    }}

    body.light-theme {{
      --bg: #ffffff;
      --card-bg: #f8fafc;
      --sidebar-bg: #f1f5f9;
      --text: #0f172a;
      --text-muted: #64748b;
      --chord-color: #0284c7;
      --chord-bg: rgba(2, 132, 199, 0.08);
      --section-color: #7e22ce;
      --border: rgba(0, 0, 0, 0.12);
      --accent: #0284c7;
    }}

    * {{ box-sizing: border-box; }}

    body {{
      margin: 0;
      padding: 0;
      background: var(--bg);
      color: var(--text);
      font-family: var(--font-ui);
      line-height: 1.5;
      -webkit-font-smoothing: antialiased;
      overflow-x: hidden;
    }}

    /* Layout with Responsive Sidebar */
    .app-shell {{
      display: flex;
      min-height: 100vh;
      position: relative;
    }}

    /* Sidebar */
    .chart-sidebar {{
      width: 290px;
      flex-shrink: 0;
      background: var(--sidebar-bg);
      border-right: 1px solid var(--border);
      display: flex;
      flex-direction: column;
      height: 100vh;
      position: sticky;
      top: 0;
      z-index: 120;
      transition: all 0.25s ease;
    }}

    .chart-sidebar.collapsed {{
      margin-left: -290px;
    }}

    .sidebar-top {{
      padding: 0.75rem 0.85rem;
      border-bottom: 1px solid var(--border);
      display: flex;
      flex-direction: column;
      gap: 0.5rem;
    }}

    .sidebar-title-row {{
      display: flex;
      justify-content: space-between;
      align-items: center;
    }}

    .sidebar-title {{
      font-weight: 700;
      font-size: 0.92rem;
      display: flex;
      align-items: center;
      gap: 0.4rem;
    }}

    .btn-close-sidebar {{
      display: none;
      background: transparent;
      border: none;
      color: var(--text-muted);
      font-size: 1.1rem;
      cursor: pointer;
      padding: 2px 6px;
    }}

    .sidebar-search {{
      width: 100%;
      background: rgba(0,0,0,0.25);
      border: 1px solid var(--border);
      color: var(--text);
      padding: 0.4rem 0.65rem;
      border-radius: 6px;
      font-size: 0.82rem;
      outline: none;
    }}
    .sidebar-search:focus {{
      border-color: var(--accent);
    }}

    .sidebar-chips {{
      display: flex;
      gap: 0.35rem;
    }}

    .filter-chip {{
      background: rgba(255,255,255,0.05);
      border: 1px solid var(--border);
      color: var(--text-muted);
      padding: 0.2rem 0.5rem;
      border-radius: 4px;
      font-size: 0.75rem;
      font-weight: 500;
      cursor: pointer;
      transition: all 0.15s ease;
    }}

    .filter-chip:hover, .filter-chip.active {{
      background: var(--chord-bg);
      border-color: var(--accent);
      color: var(--accent);
    }}

    .sidebar-song-scroll {{
      flex: 1;
      overflow-y: auto;
      padding: 0.4rem;
    }}

    .sidebar-song-item {{
      padding: 0.5rem 0.65rem;
      border-radius: 6px;
      cursor: pointer;
      margin-bottom: 0.25rem;
      border: 1px solid transparent;
      transition: background 0.15s ease;
      text-decoration: none;
      display: block;
      color: inherit;
    }}

    .sidebar-song-item:hover {{
      background: rgba(255,255,255,0.06);
    }}

    .sidebar-song-item.active {{
      background: var(--chord-bg);
      border-color: rgba(245, 158, 11, 0.4);
    }}

    .song-item-t {{
      font-weight: 600;
      font-size: 0.86rem;
      white-space: nowrap;
      overflow: hidden;
      text-overflow: ellipsis;
    }}

    .song-item-a {{
      font-size: 0.76rem;
      color: var(--text-muted);
      white-space: nowrap;
      overflow: hidden;
      text-overflow: ellipsis;
      margin-top: 2px;
    }}

    .song-item-m {{
      display: flex;
      gap: 0.35rem;
      align-items: center;
      margin-top: 3px;
      font-size: 0.7rem;
    }}

    .badge-key {{
      background: rgba(245, 158, 11, 0.15);
      color: var(--chord-color);
      padding: 1px 4px;
      border-radius: 3px;
      font-family: var(--font-mono);
      font-weight: 700;
    }}

    .sidebar-backdrop {{
      display: none;
      position: fixed;
      inset: 0;
      background: rgba(0,0,0,0.65);
      z-index: 115;
      backdrop-filter: blur(2px);
    }}

    /* Main Chart Content Area */
    .chart-content-area {{
      flex: 1;
      min-width: 0;
      display: flex;
      flex-direction: column;
    }}

    /* Sticky Top Control Toolbar */
    .top-toolbar {{
      position: sticky;
      top: 0;
      z-index: 100;
      background: var(--card-bg);
      border-bottom: 1px solid var(--border);
      backdrop-filter: blur(8px);
      padding: 0.45rem 1rem;
      display: flex;
      justify-content: space-between;
      align-items: center;
      gap: 0.6rem;
      flex-wrap: wrap;
      box-shadow: 0 4px 12px rgba(0,0,0,0.25);
    }}

    .toolbar-group {{
      display: flex;
      align-items: center;
      gap: 0.35rem;
      flex-wrap: wrap;
    }}

    .btn {{
      background: rgba(255,255,255,0.06);
      border: 1px solid var(--border);
      color: var(--text);
      padding: 0.3rem 0.55rem;
      border-radius: 6px;
      font-size: 0.78rem;
      font-weight: 500;
      cursor: pointer;
      display: inline-flex;
      align-items: center;
      gap: 0.3rem;
      transition: all 0.15s ease;
      text-decoration: none;
      white-space: nowrap;
    }}

    .btn:hover {{
      background: rgba(255,255,255,0.12);
      border-color: rgba(255,255,255,0.25);
    }}

    .btn.active {{
      background: var(--chord-bg);
      border-color: var(--chord-color);
      color: var(--chord-color);
    }}

    /* Compact Audio Player in Toolbar */
    .clean-audio-bar {{
      display: inline-flex;
      align-items: center;
      gap: 0.5rem;
      background: rgba(0,0,0,0.25);
      padding: 0.2rem 0.6rem;
      border-radius: 6px;
      border: 1px solid var(--border);
      flex: 1;
      min-width: 180px;
    }}

    .clean-audio-bar .btn-play {{
      background: var(--accent);
      border: none;
      color: #0f1318;
      font-weight: 700;
      border-radius: 4px;
      padding: 0.2rem 0.55rem;
      cursor: pointer;
      font-size: 0.75rem;
      flex-shrink: 0;
    }}

    .clean-audio-time {{
      font-family: var(--font-mono);
      font-size: 0.75rem;
      color: var(--text-muted);
      min-width: 65px;
      flex-shrink: 0;
      white-space: nowrap;
    }}

    .clean-audio-seek {{
      flex: 1;
      width: 100%;
      min-width: 60px;
      cursor: pointer;
      accent-color: var(--accent);
    }}

    /* Sheet Wrapper */
    .sheet-wrapper {{
      max-width: 920px;
      margin: 0 auto;
      padding: 1.5rem 1.25rem 6rem;
      width: 100%;
    }}

    /* Header */
    .sheet-header {{
      border-bottom: 1px solid var(--border);
      padding-bottom: 0.85rem;
      margin-bottom: 1.5rem;
      display: flex;
      justify-content: space-between;
      align-items: flex-end;
      flex-wrap: wrap;
      gap: 0.75rem;
    }}

    .song-title {{
      margin: 0 0 0.25rem 0;
      font-size: 1.65rem;
      font-weight: 700;
      letter-spacing: -0.02em;
    }}

    .song-artist {{
      margin: 0;
      font-size: 1.05rem;
      color: var(--text-muted);
    }}

    .meta-pills {{
      display: flex;
      gap: 0.4rem;
      flex-wrap: wrap;
    }}

    .pill {{
      background: rgba(255,255,255,0.05);
      border: 1px solid var(--border);
      padding: 0.2rem 0.5rem;
      border-radius: 4px;
      font-size: 0.76rem;
      font-family: var(--font-mono);
      color: var(--text-muted);
    }}

    /* Section Headings */
    .section-heading {{
      color: var(--section-color);
      font-weight: 700;
      font-size: 0.92rem;
      font-family: var(--font-mono);
      margin: 1.5rem 0 0.5rem 0;
      text-transform: uppercase;
      letter-spacing: 0.05em;
    }}

    .phrase-gap {{
      height: 1.4rem;
      width: 100%;
    }}

    /* Collapse excess height for lines and pills without lyrics */
    .chord-only-line .lyric-slot,
    .chord-only-pair .lyric-slot {
      display: none !important;
    }

    .chord-only-pair .chord-slot {
      min-height: auto;
      line-height: 1;
    }

    .chord-only-pair {
      margin-right: 0.65rem;
      padding: 0;
    }

    .chord-only-line {
      align-items: center;
      padding-top: 0.2rem;
      padding-bottom: 0.2rem;
      margin-bottom: 0.4rem;
    }

    /* Responsive Chords Over Lyrics Lines (Formatted Sheet) */
    .phrase-line {{
      display: flex;
      flex-wrap: wrap;
      align-items: flex-end;
      margin-bottom: 0.5rem;
      row-gap: 0.55rem;
      padding: 0.35rem 0.65rem;
      border-radius: 4px;
      border-left: 3px solid transparent;
      transition: background 0.15s ease, border-left-color 0.15s ease;
    }}

    .phrase-line.playing {{
      background: rgba(245, 158, 11, 0.06);
      border-left-color: #f59e0b;
    }}

    .chord-word-pair {{
      display: inline-flex;
      flex-direction: column;
      vertical-align: bottom;
      margin-right: 0.45rem;
      cursor: pointer;
      border-radius: 4px;
      padding: 1px 3px;
      transition: color 0.15s ease;
    }}

    .chord-word-pair:hover {{
      background: rgba(255, 255, 255, 0.04);
    }}
    body.light-theme .chord-word-pair:hover {{
      background: rgba(0, 0, 0, 0.04);
    }}

    /* Active Playing Highlight - Prominent amber text color with subtle text shadow */
    .chord-word-pair.active-playing {{
      background: transparent !important;
      outline: none !important;
      border: none !important;
      box-shadow: none !important;
    }}

    .chord-word-pair.active-playing .chord-slot {{
      color: #fbbf24 !important;
      text-shadow: none !important;
    }}

    .chord-word-pair.active-playing .lyric-slot {{
      color: #fbbf24 !important;
      font-weight: 400 !important;
      text-shadow: 0 0 6px rgba(245, 158, 11, 0.45) !important;
    }}

    /* Day / Light Theme Fix for Active Playing */
    body.light-theme .chord-word-pair.active-playing {{
      background: transparent !important;
      outline: none !important;
      border: none !important;
      box-shadow: none !important;
    }}

    body.light-theme .phrase-line.playing {{
      background: rgba(217, 119, 6, 0.06);
      border-left-color: #d97706;
    }}

    body.light-theme .chord-word-pair.active-playing .chord-slot {{
      color: #b45309 !important;
      text-shadow: none !important;
    }}

    body.light-theme .chord-word-pair.active-playing .lyric-slot {{
      color: #b45309 !important;
      font-weight: 400 !important;
      text-shadow: 0 0 4px rgba(180, 83, 9, 0.3) !important;
    }}

    /* Sheet Chord Pill: space-efficient canvas-like chord pill */
    .sheet-chord-pill {{
      display: inline-flex;
      align-items: center;
      justify-content: center;
      padding: 0.1rem 0.35rem;
      margin-right: 0.3rem;
      border-radius: 4px;
      font-family: var(--font-mono, monospace);
      font-size: 0.85rem;
      font-weight: 700;
      background: rgba(245, 158, 11, 0.08);
      border: 1px solid rgba(245, 158, 11, 0.28);
      color: #fbbf24;
      cursor: pointer;
      user-select: none;
      line-height: 1.15;
      vertical-align: middle;
      transition: all 0.15s cubic-bezier(0.4, 0, 0.2, 1);
    }}

    .sheet-chord-pill:last-child {{
      margin-right: 0;
    }}

    .sheet-chord-pill:hover {{
      background: rgba(245, 158, 11, 0.22);
      border-color: #f59e0b;
    }}

    /* Live Active Chord Pill in Sheet mode - reduced glow (5px) and no text shifts */
    .sheet-chord-pill.active-chord {{
      background: #f59e0b !important;
      color: #0f1115 !important;
      font-weight: 700 !important;
      border-color: #fbbf24 !important;
      box-shadow: 0 0 5px rgba(245, 158, 11, 0.6) !important;
      transform: none !important;
    }}

    body.light-theme .sheet-chord-pill {{
      background: rgba(217, 119, 6, 0.08);
      border: 1px solid rgba(217, 119, 6, 0.3);
      color: #b45309;
    }}

    body.light-theme .sheet-chord-pill:hover {{
      background: rgba(217, 119, 6, 0.2);
      border-color: #d97706;
    }}

    body.light-theme .sheet-chord-pill.active-chord {{
      background: #d97706 !important;
      color: #ffffff !important;
      font-weight: 700 !important;
      border-color: #b45309 !important;
      box-shadow: 0 0 5px rgba(217, 119, 6, 0.45) !important;
      transform: none !important;
    }}

    .sidebar-sub-chips {{
      display: flex;
      gap: 0.3rem;
      margin-top: 0.35rem;
      padding-top: 0.35rem;
      border-top: 1px dashed rgba(255, 255, 255, 0.08);
    }}
    body.light-theme .sidebar-sub-chips {{
      border-top-color: rgba(0, 0, 0, 0.08);
    }}
    .subfilter-chip {{
      background: rgba(255,255,255,0.03);
      border: 1px solid var(--border);
      color: var(--text-muted);
      padding: 0.15rem 0.45rem;
      border-radius: 4px;
      font-size: 0.72rem;
      font-weight: 500;
      cursor: pointer;
      transition: all 0.15s ease;
      white-space: nowrap;
    }}
    .subfilter-chip:hover, .subfilter-chip.active {{
      background: var(--chord-bg);
      border-color: var(--accent);
      color: var(--accent);
    }}

    .chord-tag.active-playing {{
      background: #f59e0b !important;
      color: #0f1318 !important;
      border-radius: 3px;
      padding: 1px 4px;
      box-shadow: 0 0 10px rgba(245, 158, 11, 0.6);
    }}

    .chord-slot {{
      min-height: 1.35rem;
      font-family: var(--font-mono);
      font-weight: 700;
      color: var(--chord-color);
      font-size: 0.95rem;
      line-height: 1.2;
      white-space: nowrap;
      text-shadow: none !important;
    }}

    .lyric-slot {{
      font-family: var(--font-mono);
      font-size: 1.05rem;
      line-height: 1.3;
      color: var(--text);
      white-space: pre-wrap;
      font-weight: 400;
      text-shadow: none !important;
      transition: color 0.15s ease;
    }}

    .chord-tag {{
      display: inline-block;
      color: var(--chord-color);
      font-weight: 700;
      letter-spacing: 0.02em;
    }}

    .chord-only-line {{
      font-family: var(--font-mono);
      font-weight: 700;
      color: var(--chord-color);
      font-size: 1rem;
      margin: 0.4rem 0 0.8rem;
      letter-spacing: 0.15em;
    }}

    /* Interactive Canvas View */
    #canvas-view-container {{
      display: none;
    }}

    .canvas-phrase-row {{
      display: flex;
      flex-wrap: wrap;
      gap: 0.5rem;
      margin-bottom: 0.75rem;
    }}

    .canvas-unit {{
      display: inline-flex;
      flex-direction: column;
      background: rgba(255,255,255,0.03);
      border: 1px solid var(--border);
      padding: 0.4rem 0.5rem;
      border-radius: 6px;
    }}

    .canvas-chord-line {{
      min-height: 1.3rem;
    }}

    .canvas-chord-pill {{
      display: inline-block;
      background: var(--chord-bg);
      color: var(--chord-color);
      font-family: var(--font-mono);
      font-weight: 700;
      font-size: 0.82rem;
      padding: 1px 6px;
      border-radius: 4px;
      cursor: pointer;
      margin-right: 0.3rem;
      border: 1px solid rgba(245, 158, 11, 0.3);
      transition: all 0.15s ease;
    }}

    .canvas-chord-pill:hover {{
      transform: translateY(-1px);
      box-shadow: 0 2px 6px rgba(245, 158, 11, 0.4);
    }}

    .canvas-chord-pill.active-chord {{
      background: #f59e0b;
      color: #0f1318;
      box-shadow: 0 0 10px #f59e0b;
    }}

    .canvas-lyric-line {{
      font-size: 0.95rem;
      color: var(--text);
      margin-top: 0.2rem;
    }}

    /* Monospace Text View & ChordPro */
    #text-view-container, #chordpro-view-container {{
      display: none;
      width: 100%;
      background: rgba(0,0,0,0.2);
      border: 1px solid var(--border);
      border-radius: 6px;
      padding: 1.25rem;
      font-family: var(--font-mono);
      font-size: 0.95rem;
      color: var(--text);
      white-space: pre-wrap;
      word-break: break-word;
      line-height: 1.6;
    }}

    /* Tablet and Mobile Media Queries */
    @media (max-width: 899px) {{
      .chart-sidebar {{
        position: fixed;
        left: 0;
        top: 0;
        bottom: 0;
        height: 100vh;
        transform: translateX(-100%);
        box-shadow: 4px 0 24px rgba(0,0,0,0.6);
      }}

      .chart-sidebar.open {{
        transform: translateX(0);
      }}

      .sidebar-backdrop.active {{
        display: block;
      }}

      .btn-close-sidebar {{
        display: block;
      }}

      .sheet-wrapper {{
        padding: 1rem 0.75rem 5rem;
      }}
    }}

    /* Print Styles */
    @media print {{
      .top-toolbar, .chart-sidebar, .sidebar-backdrop {{ display: none !important; }}
      body {{ background: #fff !important; color: #000 !important; }}
      .sheet-wrapper {{ padding: 0 !important; max-width: 100% !important; }}
      .chord-slot, .chord-tag, .chord-only-line {{ color: #000 !important; font-weight: bold !important; }}
      .lyric-slot {{ color: #111 !important; }}
      .section-heading {{ color: #444 !important; }}
      .pill {{ border-color: #ccc !important; color: #333 !important; }}
    }}
  </style>
</head>
<body>
  <div class="app-shell">
    <!-- Song Library Sidebar -->
    <aside class="chart-sidebar" id="chart-sidebar">
      <div class="sidebar-top">
        <div class="sidebar-title-row">
          <span class="sidebar-title">📚 Song Library</span>
          <button class="btn-close-sidebar" id="btn-close-sidebar" title="Close Sidebar">✕</button>
        </div>
        <input type="text" class="sidebar-search" id="sidebar-search" placeholder="🔍 Search songs...">
        <div class="sidebar-chips">
          <button class="filter-chip active" data-filter="favorites" id="chip-fav">⭐ Fav</button>
          <button class="filter-chip" data-filter="all" id="chip-all">All</button>
          <button class="filter-chip" data-filter="youtube" id="chip-yt">▶ YT</button>
        </div>
        <div class="sidebar-sub-chips">
          <button class="subfilter-chip active" data-subfilter="all" id="subchip-all">All</button>
          <button class="subfilter-chip" data-subfilter="lyrics" id="subchip-lyrics">🎵 Lyrics</button>
          <button class="subfilter-chip" data-subfilter="nonlyrics" id="subchip-nonlyrics">No Lyrics</button>
        </div>
      </div>
      <div class="sidebar-song-scroll" id="sidebar-song-list">
        <!-- Rendered by JS -->
      </div>
    </aside>

    <div class="sidebar-backdrop" id="sidebar-backdrop"></div>

    <!-- Main Content -->
    <div class="chart-content-area">
      <!-- Sticky Top Control Toolbar -->
      <header class="top-toolbar">
        <div class="toolbar-group">
          <button class="btn" id="btn-toggle-sidebar" title="Toggle Song Library Sidebar">
            <span>☰</span> <span>Songs</span>
          </button>
          <a href="/songs/{song_id}" class="btn" title="Open in Main Editor">✏️ Editor</a>

          <!-- Audio Player -->
          <div class="clean-audio-bar">
            <button class="btn-play" id="btn-audio-play">▶</button>
            <span class="clean-audio-time" id="clean-audio-time">0:00 / 0:00</span>
            <input type="range" class="clean-audio-seek" id="clean-audio-seek" min="0" max="100" value="0" step="0.1">
            <audio id="clean-audio" src="/api/songs/{song_id}/audio" preload="metadata"></audio>
          </div>
        </div>

        <div class="toolbar-group">
          <!-- View Modes -->
          <button class="btn active" id="btn-view-rich" title="Formatted Sheet Music">🎨 Sheet</button>
          <button class="btn" id="btn-view-canvas" title="Interactive Clickable Chords">✋ Canvas</button>
          <button class="btn" id="btn-view-plain" title="Monospace Plain Text">🔤 Plain</button>
          <button class="btn" id="btn-view-chordpro" title="ChordPro Text">📄 ChordPro</button>

          <!-- Accidental Toggle -->
          <button class="btn" id="btn-accidental-toggle" title="Toggle Enharmonic: Flats (♭) / Sharps (♯)">
            <span id="accidental-icon">♭</span> <span id="accidental-label">Flats</span>
          </button>

          <!-- Transpose -->
          <button class="btn" id="btn-transpose-down" title="Transpose Down 1 Semitone">♭ -1</button>
          <span class="btn" id="transpose-label" style="cursor: default; font-family: var(--font-mono); font-weight: 700;">Key: {html.escape(key)}</span>
          <button class="btn" id="btn-transpose-up" title="Transpose Up 1 Semitone">♯ +1</button>
          <button class="btn" id="btn-transpose-reset" title="Reset Transposition" style="font-size: 0.75rem;">Reset</button>

          <!-- Font Sizing -->
          <button class="btn" id="btn-font-down" title="Decrease Font Size">A-</button>
          <button class="btn" id="btn-font-up" title="Increase Font Size">A+</button>

          <!-- Auto Scroll -->
          <button class="btn" id="btn-autoscroll" title="Hands-free auto-scroll">📜 Scroll</button>
          <button class="btn" id="btn-theme" title="Toggle Light / Dark Theme">🌓</button>
          <button class="btn" id="btn-copy" title="Copy Current View Text">📋 Copy</button>
          <button class="btn" id="btn-print" title="Print Sheet Music">🖨️</button>
        </div>
      </header>

      <!-- Sheet Music Content -->
      <main class="sheet-wrapper" id="sheet-wrapper">
        <div class="sheet-header">
          <div>
            <h1 class="song-title">{html.escape(title)}</h1>
            <div class="song-artist">by {html.escape(artist)}</div>
          </div>
          <div class="meta-pills">
            <span class="pill" id="meta-key-pill" title="Click to toggle Flats / Sharps" style="cursor: pointer;">Key: {html.escape(key)}</span>
            <span class="pill">Tempo: {html.escape(str(bpm))} BPM</span>
            <span class="pill">Tuning: Standard (E A D G B E)</span>
          </div>
        </div>

        <!-- View 1: Formatted Sheet -->
        <div id="rich-sheet-container">
          {content_html}
        </div>

        <!-- View 2: Interactive Canvas -->
        <div id="canvas-view-container">
          {canvas_html}
        </div>

        <!-- View 3: Plain Text Monospace Container -->
        <pre id="text-view-container">{html.escape(plain_ug)}</pre>

        <!-- View 4: ChordPro Container -->
        <pre id="chordpro-view-container">{html.escape(chordpro_ug)}</pre>
      </main>
    </div>
  </div>

  <script>
    const SEMITONES_SHARP = ['C', 'C#', 'D', 'D#', 'E', 'F', 'F#', 'G', 'G#', 'A', 'A#', 'B'];
    const SEMITONES_FLAT  = ['C', 'Db', 'D', 'Eb', 'E', 'F', 'Gb', 'G', 'Ab', 'A', 'Bb', 'B'];
    const FLAT_TO_SHARP   = {{ 'Db': 'C#', 'Eb': 'D#', 'Gb': 'F#', 'Ab': 'G#', 'Bb': 'A#' }};
    const SHARP_TO_FLAT   = {{ 'C#': 'Db', 'D#': 'Eb', 'F#': 'Gb', 'G#': 'Ab', 'A#': 'Bb' }};
    const RAW_SONG_DATA   = {json.dumps(song_data)};
    const CURRENT_SONG_ID = "{html.escape(song_id)}";
    const BASE_KEY        = "{html.escape(raw_key)}";
    const ALL_LIBRARY_SONGS = {all_songs_json};

    let currentTranspose = 0;
    let baseFontSize = 1.05;
    let currentAccidental = localStorage.getItem('accidental_mode') || 'flat';
    let currentActiveView = 'rich';
    let currentFilter = 'favorites';
    let currentSubFilter = 'all';

    function transposeChord(chord, semitones, mode = currentAccidental) {{
      if (!chord || chord === '--') return chord;
      const parts = chord.split('/');
      const semitoneList = mode === 'flat' ? SEMITONES_FLAT : SEMITONES_SHARP;
      return parts.map(p => {{
        const m = p.match(/^([A-G][b#]?)(.*)$/);
        if (!m) return p;
        let root = m[1];
        const quality = m[2];
        if (FLAT_TO_SHARP[root]) root = FLAT_TO_SHARP[root];
        const idx = SEMITONES_SHARP.indexOf(root);
        if (idx === -1) return p;
        let newIdx = (idx + semitones) % 12;
        if (newIdx < 0) newIdx += 12;
        return semitoneList[newIdx] + quality;
      }}).join('/');
    }}

    function updateSheet() {{
      const accBtn = document.getElementById('btn-accidental-toggle');
      const accIcon = document.getElementById('accidental-icon');
      const accLabel = document.getElementById('accidental-label');
      if (currentAccidental === 'flat') {{
        if (accIcon) accIcon.textContent = '♭';
        if (accLabel) accLabel.textContent = 'Flats';
        if (accBtn) accBtn.classList.add('active');
      }} else {{
        if (accIcon) accIcon.textContent = '♯';
        if (accLabel) accLabel.textContent = 'Sharps';
        if (accBtn) accBtn.classList.remove('active');
      }}

      // Update rich sheet & canvas chord tags
      document.querySelectorAll('.chord-tag, .sheet-chord-pill, .canvas-chord-pill').forEach(tag => {{
        const orig = tag.dataset.origChord;
        if (orig) {{
          tag.textContent = transposeChord(orig, currentTranspose, currentAccidental);
        }}
      }});

      const newKey = transposeChord(BASE_KEY, currentTranspose, currentAccidental);
      const sign = currentTranspose > 0 ? '+' + currentTranspose : (currentTranspose < 0 ? currentTranspose : '0');
      document.getElementById('transpose-label').textContent = `Key: ${{newKey}} (${{sign}})`;
      document.getElementById('meta-key-pill').textContent = `Key: ${{newKey}}`;

      rebuildPlainText();
      rebuildChordProText();
      renderSidebarList();
    }}

    function rebuildPlainText() {{
      const textView = document.getElementById('text-view-container');
      if (!textView || !RAW_SONG_DATA) return;
      
      const bars = RAW_SONG_DATA.bars || [];
      const meta = RAW_SONG_DATA.metadata || {{}};
      const title = meta.title || RAW_SONG_DATA.filename || 'Untitled';
      const artist = meta.artist || 'Unknown Artist';
      const key = transposeChord(BASE_KEY, currentTranspose, currentAccidental);
      const bpm = RAW_SONG_DATA.bpm || '--';

      const out = [
        `${{title}} - Chords`,
        `by ${{artist}}`,
        `Key: ${{key}} | Tempo: ${{bpm}} BPM | Tuning: Standard (E A D G B E)\n`
      ];

      const phrases = [];
      let currentPhrase = [];

      for (let i = 0; i < bars.length; i++) {{
        const bar = bars[i];
        const lyric = (bar.lyrics || '').trim();
        const hasLyric = Boolean(lyric);

        currentPhrase.push(bar);

        let shouldBreak = false;
        if (!hasLyric) {{
          const nextHasLyric = (i + 1 < bars.length) && Boolean((bars[i + 1].lyrics || '').trim());
          if (currentPhrase.length >= 4 || nextHasLyric) shouldBreak = true;
        }} else {{
          const totalLen = currentPhrase.reduce((acc, b) => acc + (b.lyrics || '').trim().length, 0);
          if (currentPhrase.length >= 2 || totalLen >= 42 || /[.!?,;:]$/.test(lyric)) shouldBreak = true;
        }}

        if (shouldBreak) {{
          phrases.push({{ bars: currentPhrase }});
          currentPhrase = [];
        }}
      }}

      if (currentPhrase.length) {{
        phrases.push({{ bars: currentPhrase }});
      }}

      let prevPhrase = null;
      for (const phrase of phrases) {{
        const pBars = phrase.bars;
        const hasLyrics = pBars.some(b => (b.lyrics || '').trim().length > 0);
        const chList = pBars.filter(b => b.chords && b.chords.length).map(b => 
          b.chords.map(c => transposeChord(c, currentTranspose, currentAccidental)).join(' ')
        );

        if (!hasLyrics && !chList.length) continue;

        if (prevPhrase) {{
          const prevHasLyrics = prevPhrase.bars.some(b => (b.lyrics || '').trim().length > 0);
          const prevEnd = prevPhrase.bars[prevPhrase.bars.length - 1].end || 0;
          const currStart = pBars[0].start || 0;
          const prevBarIdx = prevPhrase.bars[prevPhrase.bars.length - 1].index || 0;
          const currBarIdx = pBars[0].index || 0;

          const isTypeChange = (prevHasLyrics !== hasLyrics);
          const isGap = (currBarIdx - prevBarIdx > 1) || (currStart - prevEnd >= 2.5);
          if (isTypeChange || isGap) {{
            out.push('');
          }}
        }}

        if (!hasLyrics) {{
          if (chList.length) {{
            out.push(chList.join('  '));
          }}
        }} else {{
          const chordChars = [];
          const lyricChars = [];

          for (const b of pBars) {{
            const chords = (b.chords || []).map(c => transposeChord(c, currentTranspose, currentAccidental));
            const ch = chords.join(' ');
            const ly = (b.lyrics || '').trim();

            let startCol = lyricChars.length;
            if (startCol > 0 && lyricChars[lyricChars.length - 1] !== ' ') {{
              lyricChars.push(' ');
              startCol++;
            }}

            while (chordChars.length < startCol) chordChars.push(' ');

            if (ch) {{
              for (const c of ch) chordChars.push(c);
            }}
            for (const c of ly) lyricChars.push(c);
          }}

          const chordStr = chordChars.join('').trimEnd();
          const lyricStr = lyricChars.join('').trimEnd();
          if (chordStr) out.push(chordStr);
          if (lyricStr) out.push(lyricStr);
        }}

        prevPhrase = phrase;
      }}

      textView.textContent = out.join('\\n');
    }}

    function rebuildChordProText() {{
      const cpView = document.getElementById('chordpro-view-container');
      if (!cpView || !RAW_SONG_DATA) return;
      const bars = RAW_SONG_DATA.bars || [];
      const meta = RAW_SONG_DATA.metadata || {{}};
      const title = meta.title || RAW_SONG_DATA.filename || 'Song';
      const artist = meta.artist || 'Unknown Artist';
      const key = transposeChord(BASE_KEY, currentTranspose, currentAccidental);
      const bpm = RAW_SONG_DATA.bpm || '--';

      const lines = [`{{title: ${{title}}}}`, `{{artist: ${{artist}}}}`, `{{key: ${{key}}}}`, `{{tempo: ${{bpm}}}}\n`];
      for (const b of bars) {{
        const chords = b.chords || [];
        const chTag = chords.length ? chords.map(c => `[${{transposeChord(c, currentTranspose, currentAccidental)}}]`).join(' ') : '';
        const ly = (b.lyrics || '').trim();
        if (chTag || ly) {{
          lines.push(`${{chTag}} ${{ly}}`.trim());
        }}
        if (b.index % 4 === 0 && (chTag || ly)) {{
          lines.push('');
        }}
      }}
      cpView.textContent = lines.join('\\n');
    }}

    // Transpose Buttons
    document.getElementById('btn-transpose-up').addEventListener('click', () => {{ currentTranspose += 1; updateSheet(); }});
    document.getElementById('btn-transpose-down').addEventListener('click', () => {{ currentTranspose -= 1; updateSheet(); }});
    document.getElementById('btn-transpose-reset').addEventListener('click', () => {{ currentTranspose = 0; updateSheet(); }});

    // Accidental Toggle
    document.getElementById('btn-accidental-toggle').addEventListener('click', () => {{
      currentAccidental = currentAccidental === 'flat' ? 'sharp' : 'flat';
      localStorage.setItem('accidental_mode', currentAccidental);
      updateSheet();
    }});

    document.getElementById('meta-key-pill').addEventListener('click', () => {{
      document.getElementById('btn-accidental-toggle').click();
    }});

    // Font Sizing
    document.getElementById('btn-font-up').addEventListener('click', () => {{
      baseFontSize += 0.08;
      document.getElementById('sheet-wrapper').style.fontSize = baseFontSize + 'rem';
    }});

    document.getElementById('btn-font-down').addEventListener('click', () => {{
      if (baseFontSize > 0.7) {{
        baseFontSize -= 0.08;
        document.getElementById('sheet-wrapper').style.fontSize = baseFontSize + 'rem';
      }}
    }});

    // Theme Toggle
    document.getElementById('btn-theme').addEventListener('click', () => {{
      document.body.classList.toggle('light-theme');
    }});

    // View Switching
    const richView = document.getElementById('rich-sheet-container');
    const canvasView = document.getElementById('canvas-view-container');
    const textView = document.getElementById('text-view-container');
    const cpView = document.getElementById('chordpro-view-container');

    const btnRich = document.getElementById('btn-view-rich');
    const btnCanvas = document.getElementById('btn-view-canvas');
    const btnPlain = document.getElementById('btn-view-plain');
    const btnChordpro = document.getElementById('btn-view-chordpro');

    function switchView(mode) {{
      currentActiveView = mode;
      [btnRich, btnCanvas, btnPlain, btnChordpro].forEach(b => b.classList.remove('active'));
      richView.style.display = 'none';
      canvasView.style.display = 'none';
      textView.style.display = 'none';
      cpView.style.display = 'none';

      if (mode === 'rich') {{
        richView.style.display = 'block';
        btnRich.classList.add('active');
      }} else if (mode === 'canvas') {{
        canvasView.style.display = 'block';
        btnCanvas.classList.add('active');
      }} else if (mode === 'plain') {{
        textView.style.display = 'block';
        btnPlain.classList.add('active');
      }} else if (mode === 'chordpro') {{
        cpView.style.display = 'block';
        btnChordpro.classList.add('active');
      }}
    }}

    btnRich.addEventListener('click', () => switchView('rich'));
    btnCanvas.addEventListener('click', () => switchView('canvas'));
    btnPlain.addEventListener('click', () => switchView('plain'));
    btnChordpro.addEventListener('click', () => switchView('chordpro'));

    // Copy Content
    document.getElementById('btn-copy').addEventListener('click', () => {{
      let textToCopy = '';
      if (currentActiveView === 'chordpro') {{
        textToCopy = cpView.textContent;
      }} else {{
        textToCopy = textView.textContent;
      }}
      navigator.clipboard.writeText(textToCopy).then(() => {{
        const orig = document.getElementById('btn-copy').textContent;
        document.getElementById('btn-copy').textContent = '✅ Copied!';
        setTimeout(() => {{ document.getElementById('btn-copy').textContent = orig; }}, 1800);
      }});
    }});

    // Print
    document.getElementById('btn-print').addEventListener('click', () => window.print());

    // Auto-Scroll
    let scrollInterval = null;
    const autoScrollBtn = document.getElementById('btn-autoscroll');
    autoScrollBtn.addEventListener('click', () => {{
      if (scrollInterval) {{
        clearInterval(scrollInterval);
        scrollInterval = null;
        autoScrollBtn.classList.remove('active');
        autoScrollBtn.textContent = '📜 Scroll';
      }} else {{
        autoScrollBtn.classList.add('active');
        autoScrollBtn.textContent = '⏸ Pause';
        scrollInterval = setInterval(() => {{
          window.scrollBy({{ top: 1, behavior: 'auto' }});
          if ((window.innerHeight + window.scrollY) >= document.body.offsetHeight) {{
            clearInterval(scrollInterval);
            scrollInterval = null;
            autoScrollBtn.classList.remove('active');
            autoScrollBtn.textContent = '📜 Scroll';
          }}
        }}, 40);
      }}
    }});

    // Audio Playback Sync & Middle-of-Page Scrolling
    const cleanAudio = document.getElementById('clean-audio');
    const btnAudioPlay = document.getElementById('btn-audio-play');
    const audioTimeDisp = document.getElementById('clean-audio-time');
    const audioSeekSlider = document.getElementById('clean-audio-seek');

    let currentPlayingLineEl = null;
    let userScrolledRecentlyUntil = 0;

    window.addEventListener('wheel', () => {{ userScrolledRecentlyUntil = Date.now() + 3500; }}, {{ passive: true }});
    window.addEventListener('touchmove', () => {{ userScrolledRecentlyUntil = Date.now() + 3500; }}, {{ passive: true }});

    function scrollLineToViewportMiddle(el) {{
      if (!el) return;
      el.scrollIntoView({{
        behavior: 'smooth',
        block: 'center',
        inline: 'nearest'
      }});
    }}

    function fmtTime(sec) {{
      const m = Math.floor(sec / 60);
      const s = Math.floor(sec % 60);
      return `${{m}}:${{s < 10 ? '0' : ''}}${{s}}`;
    }}

    btnAudioPlay.addEventListener('click', () => {{
      if (cleanAudio.paused) {{
        cleanAudio.play().then(() => {{
          btnAudioPlay.textContent = '⏸';
        }}).catch(err => {{
          console.warn("Playback error or user gesture required:", err);
        }});
      }} else {{
        cleanAudio.pause();
        btnAudioPlay.textContent = '▶';
      }}
    }});

    cleanAudio.addEventListener('timeupdate', () => {{
      const cur = cleanAudio.currentTime;
      const dur = cleanAudio.duration || {duration} || 1;
      audioTimeDisp.textContent = `${{fmtTime(cur)}} / ${{fmtTime(dur)}}`;
      audioSeekSlider.value = (cur / dur) * 100;

      // 1. Highlight active chord/word pair in Formatted Sheet mode, highlight active line & scroll to middle
      let activeSheetLine = null;
      document.querySelectorAll('.chord-word-pair').forEach(pair => {{
        const st = parseFloat(pair.dataset.start);
        const en = parseFloat(pair.dataset.end);
        const isActive = !isNaN(st) && !isNaN(en) && en > st && cur >= st && cur < en;
        pair.classList.toggle('active-playing', isActive);
        if (isActive) {{
          const lineEl = pair.closest('.phrase-line');
          if (lineEl) activeSheetLine = lineEl;
        }}
      }});

      document.querySelectorAll('.phrase-line').forEach(line => {{
        line.classList.toggle('playing', line === activeSheetLine);
      }});

      if (activeSheetLine && activeSheetLine !== currentPlayingLineEl) {{
        currentPlayingLineEl = activeSheetLine;
        if (Date.now() > userScrolledRecentlyUntil) {{
          scrollLineToViewportMiddle(activeSheetLine);
        }}
      }}

      // 2. Highlight active chord pill with exact acoustic millisecond timing (Sheet & Canvas)
      document.querySelectorAll('.sheet-chord-pill, .canvas-chord-pill, .chord-only-line .chord-tag').forEach(pill => {{
        const st = parseFloat(pill.dataset.realStart || pill.dataset.start);
        const en = parseFloat(pill.dataset.realEnd || pill.dataset.end);
        if (!isNaN(st) && !isNaN(en)) {{
          pill.classList.toggle('active-chord', cur >= st && cur < en);
        }}
      }});
    }});

    cleanAudio.addEventListener('ended', () => {{
      btnAudioPlay.textContent = '▶';
      currentPlayingLineEl = null;
      document.querySelectorAll('.chord-word-pair, .chord-tag, .canvas-chord-pill, .sheet-chord-pill').forEach(el => {{
        el.classList.remove('active-playing', 'active-chord');
      }});
      document.querySelectorAll('.phrase-line.playing').forEach(el => el.classList.remove('playing'));
    }});

    audioSeekSlider.addEventListener('input', (e) => {{
      const dur = cleanAudio.duration || {duration} || 1;
      cleanAudio.currentTime = (e.target.value / 100) * dur;
    }});

    // Clicking ANY chord word pair, sheet chord pill, or canvas pill seeks audio & plays
    document.querySelectorAll('.chord-word-pair, .sheet-chord-pill, .canvas-chord-pill').forEach(el => {{
      el.addEventListener('click', (e) => {{
        if (el.classList.contains('sheet-chord-pill')) e.stopPropagation();
        const st = parseFloat(el.dataset.realStart || el.dataset.start);
        if (!isNaN(st)) {{
          cleanAudio.currentTime = st;
          cleanAudio.play().then(() => {{
            btnAudioPlay.textContent = '⏸';
          }}).catch(() => {{}});
        }}
      }});
    }});

    // Sidebar Functionality
    const sidebarEl = document.getElementById('chart-sidebar');
    const backdropEl = document.getElementById('sidebar-backdrop');
    const toggleSidebarBtn = document.getElementById('btn-toggle-sidebar');
    const closeSidebarBtn = document.getElementById('btn-close-sidebar');
    const sidebarSearch = document.getElementById('sidebar-search');
    const songListEl = document.getElementById('sidebar-song-list');

    function toggleSidebar() {{
      const isMobile = window.innerWidth <= 899;
      if (isMobile) {{
        sidebarEl.classList.toggle('open');
        backdropEl.classList.toggle('active', sidebarEl.classList.contains('open'));
      }} else {{
        sidebarEl.classList.toggle('collapsed');
      }}
    }}

    toggleSidebarBtn.addEventListener('click', toggleSidebar);
    closeSidebarBtn.addEventListener('click', toggleSidebar);
    backdropEl.addEventListener('click', toggleSidebar);

    // Filter Chips
    document.querySelectorAll('.sidebar-chips .filter-chip').forEach(chip => {{
      chip.addEventListener('click', () => {{
        document.querySelectorAll('.sidebar-chips .filter-chip').forEach(c => c.classList.remove('active'));
        chip.classList.add('active');
        currentFilter = chip.dataset.filter;
        renderSidebarList();
      }});
    }});

    // Sub-selector Filter Chips
    document.querySelectorAll('.sidebar-sub-chips .subfilter-chip').forEach(chip => {{
      chip.addEventListener('click', () => {{
        document.querySelectorAll('.sidebar-sub-chips .subfilter-chip').forEach(c => c.classList.remove('active'));
        chip.classList.add('active');
        currentSubFilter = chip.dataset.subfilter;
        renderSidebarList();
      }});
    }});

    sidebarSearch.addEventListener('input', renderSidebarList);

    function renderSidebarList() {{
      const query = (sidebarSearch.value || '').trim().toLowerCase();
      let list = ALL_LIBRARY_SONGS;

      if (currentFilter === 'favorites') {{
        list = list.filter(s => s.is_favorite);
      }} else if (currentFilter === 'youtube') {{
        list = list.filter(s => s.is_youtube);
      }}

      // Secondary filtration layer
      if (currentSubFilter === 'lyrics') {{
        list = list.filter(s => s.has_lyrics);
      }} else if (currentSubFilter === 'nonlyrics') {{
        list = list.filter(s => !s.has_lyrics);
      }}

      if (query) {{
        list = list.filter(s => 
          (s.title && s.title.toLowerCase().includes(query)) ||
          (s.artist && s.artist.toLowerCase().includes(query)) ||
          (s.filename && s.filename.toLowerCase().includes(query))
        );
      }}

      songListEl.innerHTML = '';
      if (!list.length) {{
        songListEl.innerHTML = '<div style="color:var(--text-muted);font-size:0.8rem;text-align:center;padding:1.5rem 0.5rem;">No songs found.</div>';
        return;
      }}

      list.forEach(s => {{
        const a = document.createElement('a');
        a.href = `/songs/${{s.song_id}}/chart`;
        a.className = 'sidebar-song-item' + (s.song_id === CURRENT_SONG_ID ? ' active' : '');
        const dispKey = transposeChord(s.key || '--', 0, currentAccidental);
        const isYt = s.is_youtube ? '<span style="color:#f87171;">▶ YT</span> • ' : '';
        const isFav = s.is_favorite ? '⭐ ' : '';
        a.innerHTML = `
          <div class="song-item-t">${{isFav}}${{escapeHtml(s.title || s.filename)}}</div>
          <div class="song-item-a">${{escapeHtml(s.artist || 'Unknown Artist')}}</div>
          <div class="song-item-m">
            <span class="badge-key">${{dispKey}}</span>
            <span>${{s.bpm ? s.bpm + ' BPM' : ''}}</span>
            <span>${{isYt}}${{fmtTime(s.duration || 0)}}</span>
          </div>
        `;
        songListEl.appendChild(a);
      }});
    }}

    function escapeHtml(str) {{
      return (str || '').replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;').replace(/"/g, '&quot;');
    }}

    // Initial load
    updateSheet();
  </script>
</body>
</html>
"""
