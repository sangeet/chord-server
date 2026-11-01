"""
Lyrics Transcriber & Timestamp Aligner using faster-whisper.
Runs 100% offline on CPU using INT8 quantization.
Extracts word-level timestamps and slots lyrics into musical bars.
"""

import os
import re
import numpy as np
import av

_whisper_model = None
_current_model_size = None

def get_whisper_model(model_size="base"):
    """Lazy load Whisper model in INT8 mode for fast CPU inference."""
    global _whisper_model, _current_model_size
    if _whisper_model is None or _current_model_size != model_size:
        from faster_whisper import WhisperModel
        print(f"Loading faster-whisper '{model_size}' model on CPU (int8)...")
        _whisper_model = WhisperModel(model_size, device="cpu", compute_type="int8")
        _current_model_size = model_size
        print(f"Whisper '{model_size}' model loaded successfully.")
    return _whisper_model

def load_audio_mono_16k(path):
    """Decode any audio format directly to 16kHz mono float32 numpy array."""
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

def clean_word(word_str):
    """Clean whisper word artifacts."""
    return word_str.strip()

def transcribe_and_align_lyrics(audio_path, bars, model_size="base", language=None, vad_filter=False):
    """
    Transcribes audio with word-level timestamps and maps words to musical bars.
    Returns:
        updated_bars: list of bars with lyrics populated
        full_transcript: str
        detected_language: str
    """
    model = get_whisper_model(model_size)

    # 1. Decode to 16kHz float32 array
    audio_arr = load_audio_mono_16k(audio_path)

    # 2. Transcribe with word timestamps enabled
    # For music vocals, vad_filter=False avoids clipping sung vowel extensions
    segments, info = model.transcribe(
        audio_arr,
        word_timestamps=True,
        vad_filter=vad_filter,
        language=language
    )

    words = []
    full_text_parts = []

    for segment in segments:
        text = segment.text.strip()
        if text:
            full_text_parts.append(text)
        if segment.words:
            for w in segment.words:
                w_text = clean_word(w.word)
                if w_text:
                    words.append({
                        "word": w_text,
                        "start": w.start,
                        "end": w.end
                    })

    full_transcript = " ".join(full_text_parts)
    print(f"🎤 Transcribed {len(words)} words (Language: {info.language}, prob: {info.language_probability:.2f})")

    # 3. Map words to musical bars
    bar_words = {b['index']: [] for b in bars}

    for w in words:
        w_mid = (w['start'] + w['end']) / 2.0
        matched = False
        for b in bars:
            if b['start'] <= w_mid < b['end']:
                bar_words[b['index']].append(w['word'])
                matched = True
                break

        # If slightly outside boundary, match to closest bar
        if not matched and bars:
            closest_bar = min(bars, key=lambda b: min(abs(b['start'] - w_mid), abs(b['end'] - w_mid)))
            bar_words[closest_bar['index']].append(w['word'])

    # 4. Update bars with transcribed lyrics
    for b in bars:
        joined_lyrics = " ".join(bar_words.get(b['index'], []))
        if joined_lyrics:
            b['lyrics'] = joined_lyrics

    return {
        "bars": bars,
        "full_transcript": full_transcript,
        "detected_language": info.language,
        "language_prob": round(info.language_probability, 2),
        "words_count": len(words)
    }

_stable_whisper_model = None

def get_stable_whisper_model(model_size="base"):
    """Lazy-load PyTorch Whisper model for forced alignment."""
    global _stable_whisper_model
    if _stable_whisper_model is None:
        import stable_whisper
        print(f"Loading stable-whisper '{model_size}' model for forced alignment on CPU...")
        _stable_whisper_model = stable_whisper.load_model(model_size, device="cpu")
        print("stable-whisper model ready.")
    return _stable_whisper_model

def sanitize_lyrics_text(text):
    """
    Strips structural non-lyric markers like 'Verse 1', '[Chorus]', '(Bridge)',
    'Outro:', 'Hook', etc., which otherwise confuse speech forced alignment.
    """
    if not text:
        return ""
    # Matches lines like: Verse, [Verse 1], (Chorus), Chorus:, [Bridge], Intro:, Outro, Pre-Chorus
    pattern = re.compile(
        r'^\s*(?:\[|\()?\s*(?:verse|chorus|bridge|intro|outro|hook|pre-chorus|post-chorus|interlude|instrumental|solo)\b[^\]\)\n]*(?:\]|\))?\s*:?\s*$',
        re.IGNORECASE | re.MULTILINE
    )
    cleaned = pattern.sub('', text)
    # Remove lines that are just brackets or symbols like [] or ()
    cleaned = re.sub(r'^\s*[\[\(][\s\w\d_-]*[\]\)]\s*$', '', cleaned, flags=re.MULTILINE)
    # Collapse multiple consecutive blank lines
    cleaned = re.sub(r'\n{3,}', '\n\n', cleaned).strip()
    return cleaned

def force_align_official_lyrics(audio_path, bars, official_lyrics_text, language=None, model_size="base"):
    """
    Takes official user lyrics, runs acoustic forced alignment against audio,
    and slots each official word into the exact musical bar.
    """
    if not official_lyrics_text or not official_lyrics_text.strip():
        raise ValueError("Official lyrics text is empty.")

    # 1. Clean out structural tags (Verse, Chorus, etc.)
    cleaned_text = sanitize_lyrics_text(official_lyrics_text)
    if not cleaned_text:
        cleaned_text = official_lyrics_text.strip()

    model = get_stable_whisper_model(model_size)

    # 2. Decode audio to 16kHz float32 NumPy array (bypassing ffmpeg binary)
    audio_arr = load_audio_mono_16k(audio_path)

    print(f"🎯 Running forced alignment on {len(cleaned_text.split())} official words...")
    res = model.align(audio_arr, cleaned_text, language=language)

    aligned_words = []
    for segment in res.segments:
        if segment.words:
            for w in segment.words:
                w_text = clean_word(w.word)
                if w_text:
                    aligned_words.append({
                        "word": w_text,
                        "start": w.start,
                        "end": w.end
                    })

    print(f"✅ Successfully aligned {len(aligned_words)} words to audio timeline.")

    # 2. Map aligned words to bars
    bar_words = {b['index']: [] for b in bars}
    for w in aligned_words:
        w_mid = (w['start'] + w['end']) / 2.0
        matched = False
        for b in bars:
            if b['start'] <= w_mid < b['end']:
                bar_words[b['index']].append(w['word'])
                matched = True
                break

        if not matched and bars:
            closest_bar = min(bars, key=lambda b: min(abs(b['start'] - w_mid), abs(b['end'] - w_mid)))
            bar_words[closest_bar['index']].append(w['word'])

    for b in bars:
        joined = " ".join(bar_words.get(b['index'], []))
        if joined:
            b['lyrics'] = joined

    return {
        "bars": bars,
        "full_transcript": cleaned_text,
        "words_count": len(aligned_words),
        "aligned_words": aligned_words
    }

