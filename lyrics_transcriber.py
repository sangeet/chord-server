"""
Neural Lyrics Forced Aligner using Meta MMS_FA (torchaudio.pipelines.MMS_FA).
Runs 100% offline on CPU.
Performs acoustic forced alignment to extract word-level timestamps,
and intelligently slots words into musical bars with pickup-snapping (anacrusis)
and rest-bar protection.
"""

import os
import re
import numpy as np
import av
import torch

_mms_model = None
_mms_tokenizer = None
_mms_aligner = None

def get_mms_bundle():
    """Lazy load MMS_FA model, tokenizer, and CTC aligner on CPU."""
    global _mms_model, _mms_tokenizer, _mms_aligner
    if _mms_model is None:
        import torchaudio
        print("🧠 Loading Meta MMS_FA forced alignment model on CPU...")
        bundle = torchaudio.pipelines.MMS_FA
        _mms_model = bundle.get_model().eval()
        _mms_tokenizer = bundle.get_tokenizer()
        _mms_aligner = bundle.get_aligner()
        print("✅ MMS_FA model ready for acoustic alignment.")
    return _mms_model, _mms_tokenizer, _mms_aligner

def unload_mms_bundle():
    """Unload MMS_FA model and trim glibc/PyTorch CPU memory arenas."""
    global _mms_model, _mms_tokenizer, _mms_aligner
    _mms_model = None
    _mms_tokenizer = None
    _mms_aligner = None
    import gc
    gc.collect()
    try:
        import ctypes
        ctypes.CDLL("libc.so.6").malloc_trim(0)
    except Exception:
        pass

def load_audio_mono_16k(path):
    """Decode any audio format directly to 16kHz mono float32 numpy array using PyAV."""
    container = av.open(path)
    resampler = av.AudioResampler(format='fltp', layout='mono', rate=16000)
    frames = []
    for frame in container.decode(audio=0):
        for resampled in resampler.resample(frame):
            frames.append(resampled.to_ndarray()[0])
    for resampled in resampler.resample(None):
        frames.append(resampled.to_ndarray()[0])
    container.close()
    if frames:
        return np.concatenate(frames)
    raise ValueError("No audio frames decoded")

def parse_lrc_lines(lrc_text):
    """
    Parses LRC timestamped lyrics into a list of {'time': seconds, 'text': line}.
    Supports formats like [mm:ss.xx], [mm:ss.xxx], or [mm:ss].
    Strips enhanced-LRC inline word timestamps (<mm:ss.xxx>), voice prefixes (v1:),
    and skips metadata/credit header lines (including NetEase 作词/作曲/编曲 headers).
    """
    if not lrc_text:
        return []
    entries = []
    pattern = re.compile(r'\[(\d+):(\d+(?:\.\d+)?)\](.*)')
    inline_ts_re = re.compile(r'<\d{1,2}:\d{2}(?:[.:]\d{1,3})?>|\[\d{1,2}:\d{2}(?:[.:]\d{1,3})?\]')
    voice_prefix_re = re.compile(r'^\s*v\d+\s*:\s*', re.IGNORECASE)
    credit_header_re = re.compile(r'^\s*(?:[\u4e00-\u9fff]{1,6})\s*[:：]')

    for line in lrc_text.splitlines():
        line = line.strip()
        m = pattern.match(line)
        if m:
            mins = int(m.group(1))
            secs = float(m.group(2))
            timestamp = mins * 60.0 + secs
            text = m.group(3).strip()
            # Strip voice tags (e.g. "v1:") and enhanced-LRC inline timestamps (<00:40.703>)
            text = voice_prefix_re.sub('', text)
            text = inline_ts_re.sub(' ', text)
            text = re.sub(r'\s+', ' ', text).strip()
            text = romanize_if_devanagari(text)
            # Ignore filler markers, metadata headers, and NetEase credit lines
            if (
                text
                and text != '...'
                and not text.startswith(('id:', 'ar:', 'ti:', 'al:', 'by:', 'length:'))
                and not credit_header_re.match(text)
            ):
                entries.append({'time': timestamp, 'text': text})
    return sorted(entries, key=lambda x: x['time'])

def format_lrc_timestamp(seconds):
    """Format seconds as [mm:ss.xx], clamped to >= 0."""
    s = max(0.0, float(seconds))
    mins = int(s // 60)
    rem = s - mins * 60
    return f"[{mins:02d}:{rem:05.2f}]"

def get_lrc_bounds(lrc_text):
    """Return {'first': float|None, 'last': float|None, 'count': int} for parsed LRC lines."""
    entries = parse_lrc_lines(lrc_text)
    if not entries:
        return {"first": None, "last": None, "count": 0}
    return {
        "first": round(entries[0]["time"], 3),
        "last": round(entries[-1]["time"], 3),
        "count": len(entries),
    }

def shift_lrc_timestamps(lrc_text, delta_sec, scope="all", pivot_time=None):
    """
    Shift [mm:ss.xx] timestamps in an LRC string by delta_sec (positive or negative).
    scope:
      - 'all': shift every timestamp
      - 'after': shift timestamps >= pivot_time (from playhead onward)
      - 'before': shift timestamps <= pivot_time (before playhead)
    """
    if not lrc_text:
        return ""
    scope = (scope or "all").lower()
    pivot = float(pivot_time) if pivot_time is not None else 0.0
    pattern = re.compile(r'\[(\d+):(\d+(?:\.\d+)?)\]')

    def _repl(m):
        mins = int(m.group(1))
        secs = float(m.group(2))
        cur_t = mins * 60.0 + secs
        should_shift = (
            scope == "all"
            or (scope == "after" and cur_t >= pivot - 0.05)
            or (scope == "before" and cur_t <= pivot + 0.05)
        )
        if not should_shift:
            return m.group(0)
        new_t = max(0.0, cur_t + float(delta_sec))
        return format_lrc_timestamp(new_t)

    return pattern.sub(_repl, lrc_text)

def sanitize_lyrics_text(text):
    """
    Strips structural non-lyric markers like 'Verse 1', '[Chorus]', '(Bridge)',
    'Outro:', 'Hook', etc., which confuse speech forced alignment.
    Also romanizes any Devanagari script so lyrics remain readable and alignable.
    """
    if not text:
        return ""
    text = romanize_if_devanagari(text)
    pattern = re.compile(
        r'^\s*(?:\[|\()?\s*(?:verse|chorus|bridge|intro|outro|hook|pre-chorus|post-chorus|interlude|instrumental|solo)\b[^\]\)\n]*(?:\]|\))?\s*:?\s*$',
        re.IGNORECASE | re.MULTILINE
    )
    cleaned = pattern.sub('', text)
    cleaned = re.sub(r'^\s*[\[\(][\s\w\d_-]*[\]\)]\s*$', '', cleaned, flags=re.MULTILINE)
    cleaned = re.sub(r'\n{3,}', '\n\n', cleaned).strip()
    return cleaned

DEVA_MAP = {
    'अ': 'a', 'आ': 'aa', 'इ': 'i', 'ई': 'ee', 'उ': 'u', 'ऊ': 'oo', 'ऋ': 'ri',
    'ए': 'e', 'ऐ': 'ai', 'ओ': 'o', 'औ': 'au', 'अं': 'an', 'अः': 'ah',
    'क': 'k', 'ख': 'kh', 'ग': 'g', 'घ': 'gh', 'ङ': 'ng',
    'च': 'ch', 'छ': 'chh', 'ज': 'j', 'झ': 'jh', 'ञ': 'ny',
    'ट': 't', 'ठ': 'th', 'ड': 'd', 'ढ': 'dh', 'ण': 'n',
    'त': 't', 'थ': 'th', 'द': 'd', 'ध': 'dh', 'न': 'n',
    'प': 'p', 'फ': 'ph', 'ब': 'b', 'भ': 'bh', 'म': 'm',
    'य': 'y', 'र': 'r', 'ल': 'l', 'व': 'v', 'श': 'sh', 'ष': 'sh', 'स': 's', 'ह': 'h',
    'ा': 'a', 'ि': 'i', 'ी': 'i', 'ु': 'u', 'ू': 'oo', 'ृ': 'ri',
    'े': 'e', 'ै': 'ai', 'ो': 'o', 'ौ': 'au', 'ं': 'n', 'ँ': 'n', '्': '',
    'क़': 'q', 'ख़': 'kh', 'ग़': 'gh', 'ज़': 'z', 'ड़': 'r', 'ढ़': 'rh', 'फ़': 'f',
    '।': '.', '॥': '.', '़': '', 'ॐ': 'om',
}

_DEVA_NUKTA_MAP = {
    'क': 'q', 'ख': 'kh', 'ग': 'gh', 'ज': 'z', 'ड': 'r', 'ढ': 'rh', 'फ': 'f',
}

_DEVA_CONSONANTS = set('कखगघङचछजझञटठडढणतथदधनपफबभमयरलवशषसहक़ख़ग़ज़ड़ढ़फ़')
_DEVA_MATRAS = set('ािीुूृेैोौ्ंँ़')
_DEVA_LABIAL = set('पफबभम')

def _has_devanagari(text: str) -> bool:
    return any(0x0900 <= ord(c) <= 0x097F for c in text)

def _devanagari_word_to_latin(word: str) -> str:
    """Convert a single Devanagari token to natural readable Hinglish (with schwa deletion)."""
    chars = list(word)
    n = len(chars)
    out = []
    i = 0
    while i < n:
        c = chars[i]
        # Handle combining nukta (e.g. ज + ़ -> z, ड + ़ -> r, फ + ़ -> f)
        if c in _DEVA_NUKTA_MAP and i + 1 < n and chars[i + 1] == '़':
            mapped = _DEVA_NUKTA_MAP[c]
            out.append(mapped)
            i += 2
            # Determine if inherent 'a' follows
            next_c = chars[i] if i < n else ''
            if next_c and next_c not in _DEVA_MATRAS and next_c in _DEVA_CONSONANTS:
                # Word-final single consonant after vowel omits trailing schwa
                if i + 1 < n or not (out and i >= 2):
                    out.append('a')
            continue

        if c in ('ं', 'ँ'):
            next_c = chars[i + 1] if i + 1 < n else ''
            out.append('m' if next_c in _DEVA_LABIAL else 'n')
            i += 1
            continue

        if c in DEVA_MAP:
            out.append(DEVA_MAP[c])
            if c in _DEVA_CONSONANTS:
                next_c = chars[i + 1] if i + 1 < n else ''
                if next_c in ('ं', 'ँ'):
                    # Insert inherent 'a' before anusvara/chandrabindu (रंग -> rang, ढंग -> dhang)
                    out.append('a')
                elif next_c and next_c not in _DEVA_MATRAS:
                    # Only insert inherent 'a' when followed by another Devanagari char
                    if 0x0900 <= ord(next_c) <= 0x097F:
                        out.append('a')
        else:
            out.append(c)
        i += 1
    return ''.join(out)

def devanagari_to_latin(text):
    """Transliterate Devanagari script to natural Romanized Hinglish while preserving Latin/timestamps."""
    if not text or not _has_devanagari(text):
        return text or ""
    # Replace only Devanagari character runs so English, punctuation, and [mm:ss.xx] stay intact
    return re.sub(r'[\u0900-\u097F]+', lambda m: _devanagari_word_to_latin(m.group(0)), text)

def romanize_if_devanagari(text: str) -> str:
    """Public helper: force-transliterate any Devanagari in lyrics/LRC to readable Latin."""
    if not text:
        return ""
    return devanagari_to_latin(text)

def clean_word_for_tokenizer(w):
    """Removes punctuation for character-level CTC tokenization, romanizing Devanagari if present."""
    if any(ord(c) >= 0x0900 and ord(c) <= 0x097F for c in w):
        w = devanagari_to_latin(w)
    return re.sub(r"[^a-zA-Z']", "", w).lower()

def count_syllables(word):
    """Estimate syllable count of an English or romanized word."""
    w = re.sub(r'[^a-zA-Z]', '', word).lower()
    if not w:
        return 1
    count = len(re.findall(r'[aeiouy]+', w))
    if w.endswith('e') and len(w) > 2 and not w.endswith('le'):
        count = max(1, count - 1)
    return max(1, count)

def align_lrc_to_bars(bars, lrc_text):
    """
    Fast mathematical heuristic alignment of LRC into musical bars.
    Used for instant metadata prefilling without neural inference overhead.
    """
    entries = parse_lrc_lines(lrc_text)
    if not entries or not bars:
        return bars, ""

    for b in bars:
        b['lyrics'] = ''

    plain_lines = []
    for i, cur in enumerate(entries):
        t_start = cur['time']
        raw_text = cur['text']
        plain_lines.append(raw_text)
        words = raw_text.split()
        if not words:
            continue

        if i + 1 < len(entries):
            gap = entries[i + 1]['time'] - t_start
            if gap <= 7.5:
                t_end = entries[i + 1]['time']
            else:
                t_end = t_start + min(gap, max(2.5, len(words) * 0.45))
        else:
            t_end = t_start + max(2.5, len(words) * 0.45)

        cand_bars = []
        for b in bars:
            b_s = b['start']
            b_e = b['end']
            b_dur = b_e - b_s

            eff_start = b_s if (0 <= b_s - t_start <= 0.45) else t_start
            overlap = min(b_e, t_end) - max(b_s, eff_start)

            if overlap >= 0.30 * b_dur or overlap >= 0.4:
                cand_bars.append((b, overlap))

        if not cand_bars:
            closest_bar = min(bars, key=lambda b: abs((b['start'] + b['end']) / 2.0 - t_start))
            cand_bars = [(closest_bar, 1.0)]

        if len(cand_bars) == 1:
            b = cand_bars[0][0]
            if b.get('lyrics'):
                b['lyrics'] += " " + raw_text
            else:
                b['lyrics'] = raw_text
        else:
            total_overlap = sum(ov for _, ov in cand_bars)
            syllables = [count_syllables(w) for w in words]
            total_sylls = sum(syllables)

            w_idx = 0
            for b_idx, (b, ov) in enumerate(cand_bars):
                if b_idx == len(cand_bars) - 1:
                    slice_words = words[w_idx:]
                else:
                    target_sylls = (ov / total_overlap) * total_sylls
                    accum = 0
                    split_at = w_idx
                    while split_at < len(words) and (accum + syllables[split_at] * 0.6) <= target_sylls:
                        accum += syllables[split_at]
                        split_at += 1

                    if split_at == w_idx and w_idx < len(words) - (len(cand_bars) - 1 - b_idx):
                        split_at = w_idx + 1

                    slice_words = words[w_idx:split_at]
                    w_idx = split_at

                if slice_words:
                    chunk = " ".join(slice_words)
                    if b.get('lyrics'):
                        b['lyrics'] += " " + chunk
                    else:
                        b['lyrics'] = chunk

    for b in bars:
        if b.get('lyrics'):
            b['lyrics'] = b['lyrics'].strip()

    full_transcript = "\n".join(plain_lines)
    return bars, full_transcript

def slot_words_into_bars(aligned_words, bars, default_snap_window=0.35):
    """
    Slots acoustic-aligned words into musical bars with:
    1. Anacrusis / Pickup Snapping:
       If a word starts up to 0.35s before a bar that introduces chords,
       and the previous bar is an unchorded rest or the chord change occurs at the bar line,
       snap the word into the upcoming chord bar.
    2. Rest Bar Protection:
       If a word is the trailing end of a lyric line and extends slightly into
       an unchorded turnaround/rest bar, hold it in the preceding chord bar.
    """
    if not bars or not aligned_words:
        return bars

    # If alignment found almost nothing (< 4 words) but bars already contain lyrics, preserve existing
    existing_lyrics_count = sum(1 for b in bars if b.get('lyrics'))
    if len(aligned_words) < 4 and existing_lyrics_count >= 4:
        print(f"⚠️ MMS_FA aligned only {len(aligned_words)} words; keeping {existing_lyrics_count} existing bars with lyrics.")
        return bars

    bar_words = {b['index']: [] for b in bars}

    for w in aligned_words:
        ws = w['start']
        we = w['end']
        w_mid = (ws + we) / 2.0

        assigned_bar = None
        for i, b in enumerate(bars):
            # Lookahead for pickup: if w is near end of b, but within snap window before b[i+1] which has chords
            if i + 1 < len(bars):
                next_b = bars[i + 1]
                if 0 < (next_b['start'] - ws) <= default_snap_window and len(next_b.get('chords', [])) > 0:
                    if not b.get('chords') or (next_b['start'] - w_mid) < (w_mid - b['start']):
                        assigned_bar = next_b
                        break

            # Normal containment in b
            if b['start'] <= w_mid < b['end']:
                # Rest bar protection: if current bar is empty (no chords) and preceded by a chorded bar
                if not b.get('chords') and i > 0 and len(bars[i - 1].get('chords', [])) > 0:
                    if ws < b['start'] + 0.30:
                        assigned_bar = bars[i - 1]
                        break
                assigned_bar = b
                break

        if not assigned_bar:
            assigned_bar = min(bars, key=lambda b: abs((b['start'] + b['end']) / 2.0 - w_mid))

        bar_words[assigned_bar['index']].append(w['word'])

    for b in bars:
        words = bar_words.get(b['index'], [])
        b['lyrics'] = " ".join(words).strip()

    return bars

def neural_align_lyrics_to_bars(audio_path, bars, lyrics_text, progress_callback=None):
    """
    High-precision acoustic forced alignment using local Meta MMS_FA.
    Works on both timestamped LRC lines and plain text lyrics.
    Calls progress_callback(dict) on each phase and line if provided.
    Returns:
        bars: updated bars with lyrics accurately placed
        full_transcript: str
        words_count: int
        aligned_words: list of {'word': str, 'start': float, 'end': float}
    """
    if not lyrics_text or not lyrics_text.strip():
        raise ValueError("Lyrics text is empty.")

    if progress_callback:
        progress_callback({"phase": "model", "message": "Preparing MMS model & PyTorch runtime..."})

    model, tokenizer, aligner = get_mms_bundle()

    if progress_callback:
        progress_callback({"phase": "audio", "message": "Decoding 16kHz vocal audio..."})

    # 1. Decode audio to 16kHz mono PyTorch tensor
    audio_np = load_audio_mono_16k(audio_path)
    audio_tensor = torch.from_numpy(audio_np).unsqueeze(0)
    total_dur = audio_tensor.size(1) / 16000.0

    # 2. Check if lyrics have LRC timestamps
    lrc_entries = parse_lrc_lines(lyrics_text)

    aligned_words = []
    plain_lines = []

    if lrc_entries:
        # Auto global pre-shift when LRC extends significantly past the audio duration
        # (common when a music-video LRC with a long intro is paired with an album-edit track)
        last_t = lrc_entries[-1]['time']
        first_t = lrc_entries[0]['time']
        if total_dur > 0 and last_t > total_dur + 5.0:
            auto_delta = (total_dur - 2.0) - last_t
            if first_t + auto_delta < 0.0:
                auto_delta = -first_t
            if abs(auto_delta) >= 2.0:
                print(f"⏱️ Auto pre-shifting LRC by {auto_delta:+.2f}s (LRC ended at {last_t:.1f}s > audio {total_dur:.1f}s)")
                lrc_entries = [
                    {'time': max(0.0, e['time'] + auto_delta), 'text': e['text']}
                    for e in lrc_entries
                ]
                if progress_callback:
                    progress_callback({
                        "phase": "preshift",
                        "message": f"Auto-shifted lyrics by {auto_delta:+.1f}s to fit track length..."
                    })

        print(f"🎯 Running line-anchored MMS_FA alignment across {len(lrc_entries)} LRC lines...")
        for i, entry in enumerate(lrc_entries):
            l_start = entry['time']
            raw_text = entry['text']
            plain_lines.append(raw_text)

            if progress_callback:
                pct = int((i + 1) / len(lrc_entries) * 100)
                progress_callback({
                    "phase": "aligning",
                    "current": i + 1,
                    "total": len(lrc_entries),
                    "pct": pct,
                    "line": raw_text
                })

            words = raw_text.split()
            word_clean_pairs = []
            for w in words:
                c = clean_word_for_tokenizer(w)
                if c:
                    word_clean_pairs.append((w, c))

            if not word_clean_pairs:
                continue

            # Determine line window bounds
            if i + 1 < len(lrc_entries):
                next_t = lrc_entries[i + 1]['time']
                l_end = min(next_t, l_start + max(2.5, len(words) * 0.55 + 1.0))
            else:
                l_end = l_start + max(2.5, len(words) * 0.55 + 1.0)

            win_start = max(0.0, l_start - 0.40)
            win_end = min(total_dur, l_end + 0.30)
            win_dur = win_end - win_start

            sf = int(win_start * 16000)
            ef = int(win_end * 16000)
            clip = audio_tensor[:, sf:ef]
            if clip.size(1) < 1600:
                continue

            try:
                tokens = tokenizer([c for _, c in word_clean_pairs])
                with torch.inference_mode():
                    emission, _ = model(clip)
                spans = aligner(emission[0], tokens)
                num_f = emission.size(1)

                for p_idx, span in enumerate(spans):
                    if span:
                        sf_idx = span[0].start
                        ef_idx = span[-1].end
                        ws = win_start + (sf_idx / num_f) * win_dur
                        we = win_start + (ef_idx / num_f) * win_dur
                        orig_word = word_clean_pairs[p_idx][0]
                        aligned_words.append({
                            'word': orig_word,
                            'start': round(ws, 2),
                            'end': round(we, 2)
                        })
            except Exception as e:
                # If alignment encounters an anomaly on this line, linearly distribute
                w_dur = win_dur / max(1, len(word_clean_pairs))
                for w_i, (orig_w, _) in enumerate(word_clean_pairs):
                    aligned_words.append({
                        'word': orig_w,
                        'start': round(win_start + w_i * w_dur, 2),
                        'end': round(win_start + (w_i + 1) * w_dur, 2)
                    })

    else:
        # Plain text without timestamps (e.g. user pasted raw song lyrics)
        print("📝 Aligning plain-text lyrics using acoustic phrase distribution...")
        cleaned_text = sanitize_lyrics_text(lyrics_text)
        lines = [line.strip() for line in cleaned_text.splitlines() if line.strip()]
        plain_lines = lines

        # Find musical singing region from bars that have chords
        chord_bars = [b for b in bars if b.get('chords')]
        if chord_bars:
            singing_start = max(0.0, chord_bars[0]['start'])
            singing_end = min(total_dur, chord_bars[-1]['end'])
        else:
            singing_start = 0.0
            singing_end = total_dur

        total_singing_time = max(5.0, singing_end - singing_start)
        all_words_clean = []
        for line in lines:
            for w in line.split():
                c = clean_word_for_tokenizer(w)
                if c:
                    all_words_clean.append((w, c))

        # Distribute across lines in windows
        line_dur = total_singing_time / max(1, len(lines))
        for l_idx, line in enumerate(lines):
            if progress_callback:
                pct = int((l_idx + 1) / len(lines) * 100)
                progress_callback({
                    "phase": "aligning",
                    "current": l_idx + 1,
                    "total": len(lines),
                    "pct": pct,
                    "line": line
                })
            line_w_start = singing_start + l_idx * line_dur
            line_w_end = min(total_dur, line_w_start + line_dur)
            win_dur = line_w_end - line_w_start

            words = line.split()
            word_clean_pairs = [(w, clean_word_for_tokenizer(w)) for w in words if clean_word_for_tokenizer(w)]
            if not word_clean_pairs:
                continue

            sf = int(line_w_start * 16000)
            ef = int(line_w_end * 16000)
            clip = audio_tensor[:, sf:ef]

            try:
                tokens = tokenizer([c for _, c in word_clean_pairs])
                with torch.inference_mode():
                    emission, _ = model(clip)
                spans = aligner(emission[0], tokens)
                num_f = emission.size(1)

                for p_idx, span in enumerate(spans):
                    if span:
                        sf_idx = span[0].start
                        ef_idx = span[-1].end
                        ws = line_w_start + (sf_idx / num_f) * win_dur
                        we = line_w_start + (ef_idx / num_f) * win_dur
                        orig_word = word_clean_pairs[p_idx][0]
                        aligned_words.append({
                            'word': orig_word,
                            'start': round(ws, 2),
                            'end': round(we, 2)
                        })
            except Exception:
                w_dur = win_dur / max(1, len(word_clean_pairs))
                for w_i, (orig_w, _) in enumerate(word_clean_pairs):
                    aligned_words.append({
                        'word': orig_w,
                        'start': round(line_w_start + w_i * w_dur, 2),
                        'end': round(line_w_start + (w_i + 1) * w_dur, 2)
                    })

    if progress_callback:
        progress_callback({"phase": "slotting", "message": "Snapping words to chords & musical bars..."})

    # 3. Slot into musical bars with pickup snapping and rest-bar protection
    updated_bars = slot_words_into_bars(aligned_words, bars)
    full_transcript = "\n".join(plain_lines)

    # Free MMS_FA model and audio tensor so idle server stays lightweight (~500 MB)
    model = tokenizer = aligner = audio_tensor = None
    unload_mms_bundle()

    print(f"✅ Successfully aligned {len(aligned_words)} words to musical bars.")
    return {
        "bars": updated_bars,
        "full_transcript": full_transcript,
        "words_count": len(aligned_words),
        "aligned_words": aligned_words
    }


def deep_align_lyrics_to_bars(audio_path, bars, lyrics_text, is_vocal_stem=False, progress_callback=None):
    """
    Global whole-song MMS_FA forced alignment that ignores all LRC timestamps.
    - When is_vocal_stem=True (isolated vocals.opus), applies lightweight RMS silence gating
      so single words can't latch onto empty intros or long instrumental drops.
    - Anchors each line using its word cluster rather than trusting an outlier first word.
    - Reuses slot_words_into_bars() and unloads MMS_FA after completion.
    """
    entries = parse_lrc_lines(lyrics_text)
    if entries:
        lines = [e["text"] for e in entries]
    else:
        cleaned = sanitize_lyrics_text(lyrics_text)
        lines = [ln.strip() for ln in cleaned.splitlines() if ln.strip()]

    if not lines or not bars:
        raise ValueError("No lyric lines or musical bars available for alignment.")

    if progress_callback:
        progress_callback({"phase": "audio", "pct": 8, "message": "Decoding audio to 16kHz..."})

    audio_np = load_audio_mono_16k(audio_path)
    wav = torch.from_numpy(audio_np).unsqueeze(0)

    if progress_callback:
        progress_callback({"phase": "model", "pct": 18, "message": "Loading MMS_FA model..."})

    model, tokenizer, aligner = get_mms_bundle()

    all_words = []
    display_words = []
    line_word_ranges = []
    for ln in lines:
        s0 = len(all_words)
        for w in ln.split():
            cw = clean_word_for_tokenizer(w)
            if cw:
                all_words.append(cw)
                display_words.append(w)
        line_word_ranges.append((s0, len(all_words)))

    if not all_words:
        unload_mms_bundle()
        raise ValueError("No alignable words found in lyrics.")

    chunk_len = 30 * 16000
    n_chunks = max(1, (wav.size(1) + chunk_len - 1) // chunk_len)
    em_chunks = []
    with torch.inference_mode():
        for idx, off in enumerate(range(0, wav.size(1), chunk_len)):
            seg = wav[:, off:off + chunk_len]
            if seg.size(1) < 1600:
                break
            em, _ = model(seg)
            em_chunks.append(em)
            if progress_callback:
                pct = 22 + int(((idx + 1) / n_chunks) * 62)
                progress_callback({
                    "phase": "emission",
                    "pct": pct,
                    "message": f"Analyzing audio ({idx + 1}/{n_chunks})...",
                })

    emission = torch.cat(em_chunks, dim=1)
    n_frames = emission.size(1)
    ratio = (wav.size(1) / n_frames) / 16000.0

    # Silence/energy gating on isolated vocal stems to prevent words jumping across EDM drops/intros
    if is_vocal_stem and n_frames > 0:
        frame_samples = max(1, int(round(ratio * 16000)))
        usable = n_frames * frame_samples
        if usable <= len(audio_np):
            frames = audio_np[:usable].reshape(n_frames, frame_samples)
        else:
            pad = np.zeros(usable - len(audio_np), dtype=audio_np.dtype)
            frames = np.concatenate([audio_np, pad]).reshape(n_frames, frame_samples)
        rms = np.sqrt(np.mean(frames ** 2, axis=1) + 1e-12)
        p95 = float(np.percentile(rms, 95))
        if p95 > 1e-5:
            silent = rms < (p95 * 0.04)
            em_gated = emission[0].clone()
            em_gated[silent, 0] += 6.0
            emission_for_align = em_gated
        else:
            emission_for_align = emission[0]
    else:
        emission_for_align = emission[0]

    if progress_callback:
        progress_callback({"phase": "align", "pct": 88, "message": "Running global monotonic alignment..."})

    tokens = tokenizer(all_words)
    token_spans = aligner(emission_for_align, tokens)

    aligned_words = []
    for wi, dw in enumerate(display_words):
        if wi >= len(token_spans) or not token_spans[wi]:
            continue
        ws = token_spans[wi][0].start * ratio
        we = token_spans[wi][-1].end * ratio
        aligned_words.append({"word": dw, "start": round(ws, 3), "end": round(we, 3)})

    # Build fresh LRC using word-cluster line start (avoids a single outlier first word)
    new_lrc_lines = []
    for ln, (wi0, wi1) in zip(lines, line_word_ranges):
        if wi0 >= wi1 or wi0 >= len(token_spans):
            continue
        w_starts = [
            token_spans[wi][0].start * ratio
            for wi in range(wi0, min(wi1, len(token_spans)))
            if token_spans[wi]
        ]
        if not w_starts:
            continue
        line_start = w_starts[0]
        if len(w_starts) >= 2 and (w_starts[1] - w_starts[0]) > 2.5:
            line_start = max(0.0, w_starts[1] - 0.35)
        new_lrc_lines.append(f"{format_lrc_timestamp(line_start)} {ln}")

    if progress_callback:
        progress_callback({"phase": "slotting", "pct": 95, "message": "Snapping words to chords & bars..."})

    updated_bars = slot_words_into_bars(aligned_words, bars)
    full_transcript = "\n".join(lines)

    model = tokenizer = aligner = wav = emission = em_chunks = None
    unload_mms_bundle()

    if progress_callback:
        progress_callback({"phase": "done", "pct": 100, "message": "Deep alignment complete!"})

    return {
        "bars": updated_bars,
        "full_transcript": full_transcript,
        "words_count": len(aligned_words),
        "aligned_words": aligned_words,
        "lrc_lyrics": "\n".join(new_lrc_lines),
        "used_vocal_stem": bool(is_vocal_stem),
    }
