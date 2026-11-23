"""
Offline Chord and BPM Analysis Engine using BTC (Bi-directional Transformer for Chord Recognition)
and Librosa beat tracking.
"""

import os
import sys
import tempfile
import numpy as np
import torch
import librosa

# Add btc_engine to path
ENGINE_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'btc_engine')
if ENGINE_DIR not in sys.path:
    sys.path.insert(0, ENGINE_DIR)

from btc_model import BTC_model
from utils.hparams import HParams

# Chords vocabulary definitions
IDX2CHORD_25 = [
    'C', 'C:min', 'C#', 'C#:min', 'D', 'D:min', 'D#', 'D#:min',
    'E', 'E:min', 'F', 'F:min', 'F#', 'F#:min', 'G', 'G:min',
    'G#', 'G#:min', 'A', 'A:min', 'A#', 'A#:min', 'B', 'B:min', 'N'
]

ROOT_LIST = ['C', 'C#', 'D', 'D#', 'E', 'F', 'F#', 'G', 'G#', 'A', 'A#', 'B']
QUALITY_LIST = ['min', 'maj', 'dim', 'aug', 'min6', 'maj6', 'min7', 'minmaj7', 'maj7', '7', 'dim7', 'hdim7', 'sus2', 'sus4']

def build_large_voca_map():
    mapping = {169: 'N', 168: 'X'}
    for i in range(168):
        root = ROOT_LIST[i // 14]
        quality = QUALITY_LIST[i % 14]
        if quality == 'maj':
            chord = root
        elif quality == 'min':
            chord = f"{root}m"
        else:
            chord = f"{root}:{quality}"
        mapping[i] = chord
    return mapping

IDX2CHORD_170 = build_large_voca_map()

# Format chord names for friendly Ultimate Guitar presentation
def friendly_chord_name(chord_str):
    if not chord_str or chord_str in ('N', 'X', 'N.C.'):
        return ''
    # Replace standard suffixes with popular guitar notation
    res = chord_str.replace(':min', 'm').replace(':maj', '').replace(':dim7', 'dim7').replace(':dim', 'dim')
    res = res.replace(':aug', 'aug').replace(':sus4', 'sus4').replace(':sus2', 'sus2')
    res = res.replace(':7', '7').replace(':maj7', 'maj7').replace(':min7', 'm7')
    res = res.replace(':min6', 'm6').replace(':maj6', '6').replace(':hdim7', 'm7b5')
    return res

def load_audio_file(audio_path, target_sr=22050):
    """
    Robust audio loader supporting MP3, WAV, FLAC, M4A, AAC, OGG, OPUS, WebM, etc.
    Tries librosa/soundfile first, falls back to PyAV (FFmpeg-based).
    """
    try:
        y, sr = librosa.load(audio_path, sr=target_sr, mono=True)
        return y, sr
    except Exception as e_librosa:
        try:
            import av
            container = av.open(audio_path)
            resampler = av.AudioResampler(format='fltp', layout='mono', rate=target_sr)
            frames = []
            for frame in container.decode(audio=0):
                for resampled in resampler.resample(frame):
                    frames.append(resampled.to_ndarray()[0])
            for resampled in resampler.resample(None):
                frames.append(resampled.to_ndarray()[0])
            container.close()
            if frames:
                y = np.concatenate(frames)
                return y, target_sr
            raise ValueError("No audio frames decoded")
        except Exception as e_av:
            raise RuntimeError(f"Failed to decode audio file ({os.path.basename(audio_path)}). Librosa: {e_librosa} | AV: {e_av}")

class ChordAnalyzer:
    def __init__(self, use_large_voca=True):
        self.device = torch.device('cuda' if torch.cuda.is_available() else 'cpu')
        self.use_large_voca = use_large_voca
        self.config_path = os.path.join(ENGINE_DIR, 'run_config.yaml')
        self.config = HParams.load(self.config_path)

        if use_large_voca:
            self.config.feature['large_voca'] = True
            self.config.model['num_chords'] = 170
            model_file = os.path.join(ENGINE_DIR, 'test', 'btc_model_large_voca.pt')
            self.vocab = IDX2CHORD_170
        else:
            self.config.feature['large_voca'] = False
            self.config.model['num_chords'] = 25
            model_file = os.path.join(ENGINE_DIR, 'test', 'btc_model.pt')
            self.vocab = {i: friendly_chord_name(c) for i, c in enumerate(IDX2CHORD_25)}

        print(f"Loading BTC model from {model_file} on {self.device}...")
        self.model = BTC_model(config=self.config.model).to(self.device)
        checkpoint = torch.load(model_file, map_location=self.device, weights_only=False)
        self.mean = float(checkpoint['mean'])
        self.std = float(checkpoint['std'])
        self.model.load_state_dict(checkpoint['model'])
        self.model.eval()
        print("BTC Model initialized successfully.")

    def analyze(self, audio_path):
        # 1. Load audio with robust multi-format loader (MP3, M4A, WAV, FLAC, AAC, etc.)
        target_sr = self.config.mp3['song_hz'] # 22050 Hz
        y, sr = load_audio_file(audio_path, target_sr=target_sr)
        duration = float(len(y) / sr)

        # 2. Extract BPM & Beat Timestamps
        tempo, beat_frames = librosa.beat.beat_track(y=y, sr=sr)
        bpm = round(float(np.atleast_1d(tempo)[0]))
        beat_times = librosa.frames_to_time(beat_frames, sr=sr).tolist()

        sec_per_beat = 60.0 / max(60, min(240, bpm or 120))
        # Ensure beat grid extends back to 0.0s
        if beat_times and beat_times[0] > 0.15:
            first_beat = beat_times[0]
            lead_in_beats = [0.0]
            t = first_beat - sec_per_beat
            while t > 0.15:
                lead_in_beats.append(round(t, 3))
                t -= sec_per_beat
            beat_times = sorted(lead_in_beats + beat_times)
        elif not beat_times:
            beat_times = list(np.arange(0, duration, sec_per_beat))

        # 3. Compute CQT features for BTC model
        cqt = librosa.cqt(
            y,
            sr=sr,
            n_bins=self.config.feature['n_bins'],
            bins_per_octave=self.config.feature['bins_per_octave'],
            hop_length=self.config.feature['hop_length']
        )
        feature = np.log(np.abs(cqt) + 1e-6).T
        feature = (feature - self.mean) / self.std

        time_unit = self.config.mp3['inst_len'] / self.config.model['timestep'] # ~0.0926s
        n_timestep = self.config.model['timestep']
        num_pad = n_timestep - (feature.shape[0] % n_timestep)
        feature = np.pad(feature, ((0, num_pad), (0, 0)), mode='constant', constant_values=0)
        num_instance = feature.shape[0] // n_timestep

        raw_chords = []
        start_time = 0.0

        # 4. Neural Transformer Inference
        with torch.no_grad():
            feat_tensor = torch.tensor(feature, dtype=torch.float32).unsqueeze(0).to(self.device)
            for t in range(num_instance):
                out, _ = self.model.self_attn_layers(feat_tensor[:, n_timestep * t : n_timestep * (t + 1), :])
                pred, _ = self.model.output_layer(out)
                pred = pred.view(-1)

                for i in range(n_timestep):
                    chord_idx = pred[i].item()
                    if t == 0 and i == 0:
                        prev_chord = chord_idx
                        continue

                    if chord_idx != prev_chord:
                        end_time = time_unit * (n_timestep * t + i)
                        chord_name = friendly_chord_name(self.vocab.get(prev_chord, ''))
                        if chord_name:
                            raw_chords.append({
                                'start': round(start_time, 2),
                                'end': round(end_time, 2),
                                'chord': chord_name
                            })
                        start_time = end_time
                        prev_chord = chord_idx

                    if t == num_instance - 1 and i + num_pad == n_timestep:
                        end_time = time_unit * (n_timestep * t + i)
                        chord_name = friendly_chord_name(self.vocab.get(prev_chord, ''))
                        if chord_name:
                            raw_chords.append({
                                'start': round(start_time, 2),
                                'end': round(end_time, 2),
                                'chord': chord_name
                            })
                        break

        # 5. Quantize chords into 4-beat musical measures (bars)
        # Suppress redundant cross-bar repetitions (only display actual harmonic changes)
        bars = []
        BEATS_PER_BAR = 4
        chord_freq = {}
        last_held_chord = None

        for b in range(0, len(beat_times) - 1, BEATS_PER_BAR):
            bar_start = beat_times[b]
            bar_end = beat_times[b + BEATS_PER_BAR] if (b + BEATS_PER_BAR < len(beat_times)) else duration

            bar_duration = max(0.1, bar_end - bar_start)
            active_chords = []
            bar_raw_sequence = []

            overlaps = []
            for c in raw_chords:
                overlap_start = max(bar_start, c['start'])
                overlap_end = min(bar_end, c['end'])
                overlap = max(0.0, overlap_end - overlap_start)
                # Keep chords that occupy at least 25% of the bar or > 0.4s
                if overlap >= 0.25 * bar_duration or overlap >= 0.35:
                    chord_name = c['chord']
                    if chord_name:
                        chord_freq[chord_name] = chord_freq.get(chord_name, 0) + overlap
                        if not bar_raw_sequence or bar_raw_sequence[-1] != chord_name:
                            bar_raw_sequence.append(chord_name)
                        if overlaps and overlaps[-1]['chord'] == chord_name:
                            overlaps[-1]['end'] = round(overlap_end, 2)
                            overlaps[-1]['real_end'] = round(c['end'], 2)
                        else:
                            overlaps.append({
                                'chord': chord_name,
                                'start': round(overlap_start, 2),
                                'end': round(overlap_end, 2),
                                'real_start': round(c['start'], 2),
                                'real_end': round(c['end'], 2)
                            })

            # Deduplicate across bar boundaries:
            # If the first chord of this bar is identical to the chord held from the previous bar,
            # omit repeating it at the bar boundary unless it's the ONLY chord in the song intro.
            changes = []
            for seg in overlaps:
                if seg['chord'] != last_held_chord:
                    changes.append(seg)
                    active_chords.append(seg['chord'])
                    last_held_chord = seg['chord']
                else:
                    # Still held from previous bar
                    pass

            # Capture precise chord change events with exact timestamps for this bar
            bar_chord_events = []
            if active_chords:
                ch_idx = 0
                for seg in changes:
                    if ch_idx < len(active_chords) and seg['chord'] == active_chords[ch_idx]:
                        bar_chord_events.append(seg)
                        ch_idx += 1
                if len(bar_chord_events) < len(active_chords):
                    for chord in active_chords[len(bar_chord_events):]:
                        cand = next((seg for seg in overlaps if seg['chord'] == chord), None)
                        if cand and cand not in bar_chord_events:
                            bar_chord_events.append(cand)
                        else:
                            bar_chord_events.append({
                                'chord': chord,
                                'start': round(bar_start, 2),
                                'end': round(bar_end, 2),
                                'real_start': round(bar_start, 2),
                                'real_end': round(bar_end, 2)
                            })

            # If no chord change happened in this bar, leave active_chords empty (held sustained chord)
            bars.append({
                'index': len(bars) + 1,
                'start': round(bar_start, 2),
                'end': round(bar_end, 2),
                'chords': active_chords,
                'chord_events': bar_chord_events,
                'lyrics': ''
            })

        # 6. Estimate key
        estimated_key = max(chord_freq, key=chord_freq.get) if chord_freq else 'C'

        return {
            'bpm': bpm,
            'key': estimated_key,
            'duration': round(duration, 2),
            'bars': bars,
            'raw_chords': raw_chords
        }

if __name__ == '__main__':
    analyzer = ChordAnalyzer(use_large_voca=True)
    res = analyzer.analyze('test_progression_c_g_am_f.wav')
    print("BPM:", res['bpm'])
    print("Key:", res['key'])
    print("Bars count:", len(res['bars']))
    for b in res['bars']:
        print(f"Bar {b['index']} [{b['start']}s - {b['end']}s]: {b['chords']}")
