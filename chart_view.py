"""
Standalone Clean Chord Chart Generator (Ultimate Guitar Style).
Provides distraction-free, responsive chord sheets with transpose, auto-scroll,
and mobile/tablet touch optimization.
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
    """
    phrases = []
    current_phrase = []
    in_intro = True
    section_counter = {"verse": 0, "chorus": 0}
    
    for i, bar in enumerate(bars):
        lyric = bar.get("lyrics", "").strip()
        has_lyric = bool(lyric)
        has_chords = bool(bar.get("chords"))
        
        # Section transition check
        if in_intro and has_lyric:
            in_intro = False
            if current_phrase:
                phrases.append({
                    "section": "[Intro]",
                    "type": "instrumental",
                    "bars": current_phrase
                })
                current_phrase = []
                
        current_phrase.append(bar)
        
        should_break = False
        if not has_lyric:
            # Check if next bar starts vocal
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
            sec = None
            if in_intro:
                sec = "[Intro]"
            elif not has_vox:
                sec = "[Interlude]"
                
            phrases.append({
                "section": sec,
                "type": "vocal" if has_vox else "instrumental",
                "bars": current_phrase
            })
            current_phrase = []
            
    if current_phrase:
        has_vox = any(b.get("lyrics", "").strip() for b in current_phrase)
        phrases.append({
            "section": "[Outro]" if not has_vox else None,
            "type": "vocal" if has_vox else "instrumental",
            "bars": current_phrase
        })
        
    return phrases

def generate_ug_text(song_data, accidental='flat', semitones=0):
    """
    Generates authentic Ultimate Guitar plain text format with natural 2-bar line wrapping
    and chords positioned right over the lyrics, formatted with chosen accidental and transposition.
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
    current_sec = None
    
    for phrase in phrases:
        sec = phrase.get("section")
        if sec and sec != current_sec:
            out.append(f"{sec}")
            current_sec = sec
            
        p_bars = phrase["bars"]
        has_lyrics = any(b.get("lyrics", "").strip() for b in p_bars)
        
        if not has_lyrics:
            ch_list = [
                " ".join([transpose_chord_name(c, semitones, accidental) for c in b.get("chords", [])])
                for b in p_bars if b.get("chords")
            ]
            if ch_list:
                out.append("  ".join(ch_list))
                out.append("")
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
            out.append("")
            
    return "\n".join(out)

def render_clean_chart_html(song_data, accidental='flat'):
    """
    Renders a standalone, distraction-free Ultimate Guitar style HTML sheet
    optimized for music stands, tablets, printing, and live performance.
    Defaults to Flats ('flat') with instant toggle to Sharps ('sharp').
    """
    meta = song_data.get("metadata", {})
    title = meta.get("title") or song_data.get("filename", "Untitled")
    artist = meta.get("artist") or "Unknown Artist"
    raw_key = song_data.get("key", "--")
    key = convert_chord_accidental(raw_key, accidental) if raw_key != "--" else "--"
    bpm = song_data.get("bpm", "--")
    song_id = song_data.get("song_id", "")
    
    plain_ug = generate_ug_text(song_data, accidental=accidental, semitones=0)
    phrases = chunk_bars_into_ug_phrases(song_data.get("bars", []))
    
    # Pre-render phrase rows for responsive HTML view
    rendered_rows_html = []
    curr_sec = None
    
    for phrase in phrases:
        sec = phrase.get("section")
        if sec and sec != curr_sec:
            rendered_rows_html.append(f'<div class="section-heading">{html.escape(sec)}</div>')
            curr_sec = sec
            
        p_bars = phrase["bars"]
        has_lyrics = any(b.get("lyrics", "").strip() for b in p_bars)
        
        if not has_lyrics:
            chord_pills = []
            for b in p_bars:
                for c in b.get("chords", []):
                    c_disp = convert_chord_accidental(c, accidental)
                    chord_pills.append(f'<span class="chord-tag" data-orig-chord="{html.escape(c)}">{html.escape(c_disp)}</span>')
            if chord_pills:
                rendered_rows_html.append(f'<div class="chord-only-line">{" ".join(chord_pills)}</div>')
        else:
            row_items = []
            for b in p_bars:
                chords = b.get("chords", [])
                lyric = b.get("lyrics", "").strip()
                ch_html = " ".join([
                    f'<span class="chord-tag" data-orig-chord="{html.escape(c)}">{html.escape(convert_chord_accidental(c, accidental))}</span>'
                    for c in chords
                ])
                ly_html = html.escape(lyric) if lyric else '&nbsp;'
                
                row_items.append(
                    f'<div class="chord-word-pair">'
                    f'  <div class="chord-slot">{ch_html if chords else "&nbsp;"}</div>'
                    f'  <div class="lyric-slot">{ly_html}</div>'
                    f'</div>'
                )
            rendered_rows_html.append(f'<div class="phrase-line">{"".join(row_items)}</div>')
            
    content_html = "\n".join(rendered_rows_html)

    return f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8">
  <meta name="viewport" content="width=device-width, initial-scale=1.0, maximum-scale=2.0">
  <title>{html.escape(title)} - Chords ({html.escape(artist)})</title>
  <style>
    :root {{
      --bg: #0b0f17;
      --card-bg: #131926;
      --text: #f1f5f9;
      --text-muted: #94a3b8;
      --chord-color: #38bdf8;
      --chord-bg: rgba(56, 189, 248, 0.12);
      --section-color: #c084fc;
      --border: rgba(255, 255, 255, 0.1);
      --font-mono: 'JetBrains Mono', 'Fira Code', Menlo, Consolas, monospace;
      --font-ui: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, Helvetica, Arial, sans-serif;
    }}

    body.light-theme {{
      --bg: #ffffff;
      --card-bg: #f8fafc;
      --text: #0f172a;
      --text-muted: #64748b;
      --chord-color: #0284c7;
      --chord-bg: rgba(2, 132, 199, 0.08);
      --section-color: #7e22ce;
      --border: rgba(0, 0, 0, 0.12);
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
    }}

    /* Sticky Top Control Toolbar */
    .top-toolbar {{
      position: sticky;
      top: 0;
      z-index: 100;
      background: var(--card-bg);
      border-bottom: 1px solid var(--border);
      backdrop-filter: blur(8px);
      padding: 0.6rem 1.25rem;
      display: flex;
      justify-content: space-between;
      align-items: center;
      gap: 0.75rem;
      box-shadow: 0 4px 12px rgba(0,0,0,0.25);
    }}

    .toolbar-group {{
      display: flex;
      align-items: center;
      gap: 0.4rem;
      flex-wrap: wrap;
    }}

    .btn {{
      background: rgba(255,255,255,0.06);
      border: 1px solid var(--border);
      color: var(--text);
      padding: 0.35rem 0.65rem;
      border-radius: 6px;
      font-size: 0.82rem;
      font-weight: 500;
      cursor: pointer;
      display: inline-flex;
      align-items: center;
      gap: 0.35rem;
      transition: all 0.15s ease;
      text-decoration: none;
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

    /* Sheet Container */
    .sheet-wrapper {{
      max-width: 900px;
      margin: 0 auto;
      padding: 2rem 1.5rem 6rem;
    }}

    /* Header */
    .sheet-header {{
      border-bottom: 1px solid var(--border);
      padding-bottom: 1.25rem;
      margin-bottom: 2rem;
    }}

    .song-title {{
      margin: 0 0 0.35rem 0;
      font-size: 1.85rem;
      font-weight: 700;
      letter-spacing: -0.02em;
    }}

    .song-artist {{
      margin: 0 0 0.85rem 0;
      font-size: 1.15rem;
      color: var(--text-muted);
    }}

    .meta-pills {{
      display: flex;
      gap: 0.5rem;
      flex-wrap: wrap;
    }}

    .pill {{
      background: rgba(255,255,255,0.05);
      border: 1px solid var(--border);
      padding: 0.2rem 0.55rem;
      border-radius: 4px;
      font-size: 0.78rem;
      font-family: var(--font-mono);
      color: var(--text-muted);
    }}

    /* Section Headings like [Intro], [Verse 1] */
    .section-heading {{
      color: var(--section-color);
      font-weight: 700;
      font-size: 0.95rem;
      font-family: var(--font-mono);
      margin: 1.75rem 0 0.6rem 0;
      text-transform: uppercase;
      letter-spacing: 0.05em;
    }}

    /* Responsive Chords Over Lyrics Lines */
    .phrase-line {{
      display: flex;
      flex-wrap: wrap;
      align-items: flex-end;
      margin-bottom: 0.75rem;
      row-gap: 0.65rem;
    }}

    .chord-word-pair {{
      display: inline-flex;
      flex-direction: column;
      vertical-align: bottom;
      margin-right: 0.45rem;
    }}

    .chord-slot {{
      min-height: 1.35rem;
      font-family: var(--font-mono);
      font-weight: 700;
      color: var(--chord-color);
      font-size: 0.95rem;
      line-height: 1.2;
      white-space: nowrap;
    }}

    .lyric-slot {{
      font-size: 1.05rem;
      line-height: 1.3;
      color: var(--text);
      white-space: pre-wrap;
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
      font-size: 1.05rem;
      margin: 0.5rem 0 1rem;
      letter-spacing: 0.15em;
    }}

    /* Monospace Text View (Toggleable) */
    #text-view-container {{
      display: none;
      width: 100%;
      background: transparent;
      border: none;
      font-family: var(--font-mono);
      font-size: 1rem;
      color: var(--text);
      white-space: pre-wrap;
      word-break: break-word;
      line-height: 1.6;
    }}

    /* Print Styles */
    @media print {{
      .top-toolbar {{ display: none !important; }}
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

  <!-- Sticky Top Toolbar -->
  <header class="top-toolbar">
    <div class="toolbar-group">
      <a href="/" class="btn" title="Back to Chord Finder App">← Back to App</a>
      <button class="btn" id="btn-theme" title="Toggle Light / Dark Paper Theme">🌓 Theme</button>
    </div>

    <div class="toolbar-group">
      <!-- Accidental Toggle: Flats vs Sharps -->
      <button class="btn active" id="btn-accidental-toggle" title="Toggle Enharmonic: Flats (♭) / Sharps (♯)">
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
      <button class="btn" id="btn-autoscroll" title="Hands-free auto-scroll for playing">📜 Auto-Scroll</button>

      <!-- View Toggle -->
      <button class="btn" id="btn-toggle-view" title="Toggle between Formatted Sheet and Plain Text">🔤 Plain Text</button>

      <!-- Copy / Print -->
      <button class="btn" id="btn-copy" title="Copy UG Plain Text">📋 Copy</button>
      <button class="btn" id="btn-print" title="Print Sheet Music">🖨️ Print</button>
    </div>
  </header>

  <!-- Sheet Music Content -->
  <main class="sheet-wrapper" id="sheet-wrapper">
    <div class="sheet-header">
      <h1 class="song-title">{html.escape(title)}</h1>
      <div class="song-artist">by {html.escape(artist)}</div>
      <div class="meta-pills">
        <span class="pill" id="meta-key-pill" title="Click to toggle Flats / Sharps" style="cursor: pointer;">Key: {html.escape(key)}</span>
        <span class="pill">Tempo: {html.escape(str(bpm))} BPM</span>
        <span class="pill">Tuning: Standard (E A D G B E)</span>
        <span class="pill">Authentic UG Format</span>
      </div>
    </div>

    <!-- Rendered Chord Sheet -->
    <div id="rich-sheet-container">
      {content_html}
    </div>

    <!-- Plain Text Monospace Container -->
    <pre id="text-view-container">{html.escape(plain_ug)}</pre>
  </main>

  <script>
    const SEMITONES_SHARP = ['C', 'C#', 'D', 'D#', 'E', 'F', 'F#', 'G', 'G#', 'A', 'A#', 'B'];
    const SEMITONES_FLAT  = ['C', 'Db', 'D', 'Eb', 'E', 'F', 'Gb', 'G', 'Ab', 'A', 'Bb', 'B'];
    const FLAT_TO_SHARP   = {{ 'Db': 'C#', 'Eb': 'D#', 'Gb': 'F#', 'Ab': 'G#', 'Bb': 'A#' }};
    const SHARP_TO_FLAT   = {{ 'C#': 'Db', 'D#': 'Eb', 'F#': 'Gb', 'G#': 'Ab', 'A#': 'Bb' }};
    const RAW_SONG_DATA   = {json.dumps(song_data)};
    const BASE_KEY        = "{html.escape(raw_key)}";

    let currentTranspose = 0;
    let baseFontSize = 1.05;
    let currentAccidental = localStorage.getItem('accidental_mode') || 'flat';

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

      document.querySelectorAll('.chord-tag').forEach(tag => {{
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
      let inIntro = true;

      for (let i = 0; i < bars.length; i++) {{
        const bar = bars[i];
        const lyric = (bar.lyrics || '').trim();
        const hasLyric = Boolean(lyric);

        if (inIntro && hasLyric) {{
          inIntro = false;
          if (currentPhrase.length) {{
            phrases.push({{ section: '[Intro]', bars: currentPhrase }});
            currentPhrase = [];
          }}
        }}

        currentPhrase.push(bar);

        let shouldBreak = false;
        if (!hasLyric) {{
          const nextHasLyric = (i + 1 < bars.length) && Boolean((bars[i + 1].lyrics || '').trim());
          if (currentPhrase.length >= 4 || nextHasLyric) {{
            shouldBreak = true;
          }}
        }} else {{
          const totalLen = currentPhrase.reduce((acc, b) => acc + (b.lyrics || '').trim().length, 0);
          if (currentPhrase.length >= 2 || totalLen >= 42 || /[.!?,;:]$/.test(lyric)) {{
            shouldBreak = true;
          }}
        }}

        if (shouldBreak) {{
          const hasVox = currentPhrase.some(b => (b.lyrics || '').trim().length > 0);
          phrases.push({{
            section: inIntro ? '[Intro]' : (!hasVox ? '[Interlude]' : null),
            bars: currentPhrase
          }});
          currentPhrase = [];
        }}
      }}

      if (currentPhrase.length) {{
        const hasVox = currentPhrase.some(b => (b.lyrics || '').trim().length > 0);
        phrases.push({{
          section: !hasVox ? '[Outro]' : null,
          bars: currentPhrase
        }});
      }}

      let currentSec = null;
      for (const phrase of phrases) {{
        if (phrase.section && phrase.section !== currentSec) {{
          out.push(phrase.section);
          currentSec = phrase.section;
        }}

        const pBars = phrase.bars;
        const hasLyrics = pBars.some(b => (b.lyrics || '').trim().length > 0);

        if (!hasLyrics) {{
          const chList = pBars.filter(b => b.chords && b.chords.length).map(b => 
            b.chords.map(c => transposeChord(c, currentTranspose, currentAccidental)).join(' ')
          );
          if (chList.length) {{
            out.push(chList.join('  '));
            out.push('');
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
          out.push('');
        }}
      }}

      textView.textContent = out.join('\n');
    }}

    function applyTranspose(delta) {{
      currentTranspose += delta;
      updateSheet();
    }}

    document.getElementById('btn-transpose-up').addEventListener('click', () => applyTranspose(1));
    document.getElementById('btn-transpose-down').addEventListener('click', () => applyTranspose(-1));
    document.getElementById('btn-transpose-reset').addEventListener('click', () => applyTranspose(-currentTranspose));

    document.getElementById('btn-accidental-toggle').addEventListener('click', () => {{
      currentAccidental = currentAccidental === 'flat' ? 'sharp' : 'flat';
      localStorage.setItem('accidental_mode', currentAccidental);
      updateSheet();
    }});

    document.getElementById('meta-key-pill').addEventListener('click', () => {{
      document.getElementById('btn-accidental-toggle').click();
    }});

    // Initialize
    updateSheet();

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

    // View Toggle
    const richView = document.getElementById('rich-sheet-container');
    const textView = document.getElementById('text-view-container');
    const toggleBtn = document.getElementById('btn-toggle-view');

    toggleBtn.addEventListener('click', () => {{
      if (richView.style.display === 'none') {{
        richView.style.display = 'block';
        textView.style.display = 'none';
        toggleBtn.textContent = '🔤 Plain Text';
      }} else {{
        richView.style.display = 'none';
        textView.style.display = 'block';
        toggleBtn.textContent = '🎨 Rich Sheet';
      }}
    }});

    // Copy Plain Text
    document.getElementById('btn-copy').addEventListener('click', () => {{
      const text = textView.textContent;
      navigator.clipboard.writeText(text).then(() => {{
        const orig = document.getElementById('btn-copy').textContent;
        document.getElementById('btn-copy').textContent = '✅ Copied!';
        setTimeout(() => {{ document.getElementById('btn-copy').textContent = orig; }}, 1800);
      }});
    }});

    // Print
    document.getElementById('btn-print').addEventListener('click', () => {{
      window.print();
    }});

    // Auto-Scroll for live performance
    let scrollInterval = null;
    let scrollSpeed = 1;
    const autoScrollBtn = document.getElementById('btn-autoscroll');

    autoScrollBtn.addEventListener('click', () => {{
      if (scrollInterval) {{
        clearInterval(scrollInterval);
        scrollInterval = null;
        autoScrollBtn.classList.remove('active');
        autoScrollBtn.textContent = '📜 Auto-Scroll';
      }} else {{
        autoScrollBtn.classList.add('active');
        autoScrollBtn.textContent = '⏸ Pause Scroll';
        scrollInterval = setInterval(() => {{
          window.scrollBy({{ top: 1, behavior: 'auto' }});
          if ((window.innerHeight + window.scrollY) >= document.body.offsetHeight) {{
            clearInterval(scrollInterval);
            scrollInterval = null;
            autoScrollBtn.classList.remove('active');
            autoScrollBtn.textContent = '📜 Auto-Scroll';
          }}
        }}, 40);
      }}
    }});
  </script>
</body>
</html>
"""
