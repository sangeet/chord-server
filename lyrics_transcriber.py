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
    """
    if not lrc_text:
        return []
    entries = []
    pattern = re.compile(r'\[(\d+):(\d+(?:\.\d+)?)\](.*)')
    for line in lrc_text.splitlines():
        line = line.strip()
        m = pattern.match(line)
        if m:
            mins = int(m.group(1))
            secs = float(m.group(2))
            timestamp = mins * 60.0 + secs
            text = m.group(3).strip()
            # Ignore filler markers like '...' or metadata headers
            if text and text != '...' and not text.startswith(('id:', 'ar:', 'ti:', 'al:', 'by:', 'length:')):
                entries.append({'time': timestamp, 'text': text})
    return sorted(entries, key=lambda x: x['time'])

def sanitize_lyrics_text(text):
    """
    Strips structural non-lyric markers like 'Verse 1', '[Chorus]', '(Bridge)',
    'Outro:', 'Hook', etc., which confuse speech forced alignment.
    """
    if not text:
        return ""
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
    'ए': 'e', 'ऐ': 'ai', 'ओ': 'o', 'औ': 'au', 'अं': 'am', 'अः': 'ah',
    'क': 'k', 'ख': 'kh', 'ग': 'g', 'घ': 'gh', 'ङ': 'ng',
    'च': 'ch', 'छ': 'chh', 'ज': 'j', 'झ': 'jh', 'ञ': 'ny',
    'ट': 't', 'ठ': 'th', 'ड': 'd', 'ढ': 'dh', 'ण': 'n',
    'त': 't', 'थ': 'th', 'द': 'd', 'ध': 'dh', 'न': 'n',
    'प': 'p', 'फ': 'ph', 'ब': 'b', 'भ': 'bh', 'म': 'm',
    'य': 'y', 'र': 'r', 'ल': 'l', 'व': 'v', 'श': 'sh', 'ष': 'sh', 'स': 's', 'ह': 'h',
    'ा': 'a', 'ि': 'i', 'ी': 'ee', 'ु': 'u', 'ू': 'oo', 'ृ': 'ri',
    'े': 'e', 'ै': 'ai', 'ो': 'o', 'ौ': 'au', 'ं': 'm', 'ँ': 'm', '्': '',
    'क़': 'q', 'ख़': 'kh', 'ग़': 'gh', 'ज़': 'z', 'ड़': 'd', 'ढ़': 'dh', 'फ़': 'f'
}

def devanagari_to_latin(text):
    """Transliterate Devanagari script to Latin phonemes for CTC tokenization."""
    res = []
    consonants = set('कखगघङचछजझञटठडढणतथदधनपफबभमयरलवशषसहक़ख़ग़ज़ड़ढ़फ़')
    matras = set('ािीुूृेैोौ्ंँ')
    chars = list(text)
    for i, c in enumerate(chars):
        if c in DEVA_MAP:
            mapped = DEVA_MAP[c]
            res.append(mapped)
            if c in consonants:
                if i + 1 < len(chars):
                    next_c = chars[i+1]
                    if next_c not in matras and next_c != '्':
                        res.append('a')
                else:
                    res.append('a')
        else:
            res.append(c)
    return ''.join(res)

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
