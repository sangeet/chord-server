"""
Standalone Clean Chord Chart Generator (Ultimate Guitar Style).
Provides distraction-free, responsive chord sheets with transpose, auto-scroll,
and mobile/tablet touch optimization.
"""

import html
import re

SEMITONES = ['C', 'C#', 'D', 'D#', 'E', 'F', 'F#', 'G', 'G#', 'A', 'A#', 'B']
FLAT_TO_SHARP = {
    'Db': 'C#', 'Eb': 'D#', 'Gb': 'F#', 'Ab': 'G#', 'Bb': 'A#'
}

def normalize_chord_root(root):
    return FLAT_TO_SHARP.get(root, root)

def transpose_chord_name(chord_str, semitones):
    """Transpose a chord string like 'Em7', 'G/B', 'F#m' by N semitones."""
    if not chord_str or semitones == 0:
        return chord_str
        
    parts = chord_str.split('/')
    transposed_parts = []
    
    for p in parts:
        m = re.match(r'^([A-G][b#]?)(.*)$', p.strip())
        if not m:
            transposed_parts.append(p)
            continue
        root, quality = m.group(1), m.group(2)
        norm_root = normalize_chord_root(root)
        if norm_root in SEMITONES:
            idx = SEMITONES.index(norm_root)
            new_root = SEMITONES[(idx + semitones) % 12]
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

def generate_ug_text(song_data):
    """
    Generates authentic Ultimate Guitar plain text format with natural 2-bar line wrapping
    and chords positioned right over the lyrics.
    """
    bars = song_data.get("bars", [])
    meta = song_data.get("metadata", {})
    title = meta.get("title") or song_data.get("filename", "Untitled")
    artist = meta.get("artist") or "Unknown Artist"
    key = song_data.get("key", "--")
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
            ch_list = [" ".join(b.get("chords", [])) for b in p_bars if b.get("chords")]
            if ch_list:
                out.append("  ".join(ch_list))
                out.append("")
        else:
            chord_chars = []
            lyric_chars = []
            
            for b in p_bars:
                ch = " ".join(b.get("chords", []))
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

def render_clean_chart_html(song_data):
    """
    Renders a standalone, distraction-free Ultimate Guitar style HTML sheet
    optimized for music stands, tablets, printing, and live performance.
    """
    meta = song_data.get("metadata", {})
    title = meta.get("title") or song_data.get("filename", "Untitled")
    artist = meta.get("artist") or "Unknown Artist"
    key = song_data.get("key", "--")
    bpm = song_data.get("bpm", "--")
    song_id = song_data.get("song_id", "")
    
    plain_ug = generate_ug_text(song_data)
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
                    chord_pills.append(f'<span class="chord-tag" data-orig-chord="{html.escape(c)}">{html.escape(c)}</span>')
            if chord_pills:
                rendered_rows_html.append(f'<div class="chord-only-line">{" ".join(chord_pills)}</div>')
        else:
            row_items = []
            for b in p_bars:
                chords = b.get("chords", [])
                lyric = b.get("lyrics", "").strip()
                ch_html = " ".join([f'<span class="chord-tag" data-orig-chord="{html.escape(c)}">{html.escape(c)}</span>' for c in chords])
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
        <span class="pill" id="meta-key-pill">Key: {html.escape(key)}</span>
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
    const SEMITONES = ['C', 'C#', 'D', 'D#', 'E', 'F', 'F#', 'G', 'G#', 'A', 'A#', 'B'];
    const FLAT_TO_SHARP = {{ 'Db': 'C#', 'Eb': 'D#', 'Gb': 'F#', 'Ab': 'G#', 'Bb': 'A#' }};
    const BASE_KEY = "{html.escape(key)}";
    let currentTranspose = 0;
    let baseFontSize = 1.05;

    function transposeChord(chord, semitones) {{
      if (!chord || semitones === 0) return chord;
      const parts = chord.split('/');
      return parts.map(p => {{
        const m = p.match(/^([A-G][b#]?)(.*)$/);
        if (!m) return p;
        let root = m[1];
        const quality = m[2];
        if (FLAT_TO_SHARP[root]) root = FLAT_TO_SHARP[root];
        const idx = SEMITONES.indexOf(root);
        if (idx === -1) return p;
        let newIdx = (idx + semitones) % 12;
        if (newIdx < 0) newIdx += 12;
        return SEMITONES[newIdx] + quality;
      }}).join('/');
    }}

    function applyTranspose(delta) {{
      currentTranspose += delta;
      document.querySelectorAll('.chord-tag').forEach(tag => {{
        const orig = tag.dataset.origChord;
        if (orig) {{
          tag.textContent = transposeChord(orig, currentTranspose);
        }}
      }});

      const newKey = transposeChord(BASE_KEY, currentTranspose);
      const sign = currentTranspose > 0 ? '+' + currentTranspose : (currentTranspose < 0 ? currentTranspose : '0');
      document.getElementById('transpose-label').textContent = `Key: ${{newKey}} (${{sign}})`;
      document.getElementById('meta-key-pill').textContent = `Key: ${{newKey}}`;
    }}

    document.getElementById('btn-transpose-up').addEventListener('click', () => applyTranspose(1));
    document.getElementById('btn-transpose-down').addEventListener('click', () => applyTranspose(-1));
    document.getElementById('btn-transpose-reset').addEventListener('click', () => applyTranspose(-currentTranspose));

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
