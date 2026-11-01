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
