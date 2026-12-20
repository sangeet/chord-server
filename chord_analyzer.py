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


def _parse_chord_root_quality(chord_str):
    """Parse e.g. 'D#m7' -> (3, 'm7'). Returns (None, None) if unparseable."""
    if not chord_str or '/' in chord_str or chord_str in ('N', 'X', 'N.C.'):
        return None, None
    import re
    m = re.match(r'^([A-G]#?)(.*)$', chord_str)
    if not m or m.group(1) not in ROOT_LIST:
        return None, None
    return ROOT_LIST.index(m.group(1)), m.group(2)


def _chord_triad_pcs(root_idx, quality):
    """Return pitch-class set for the basic triad of a chord."""
    is_min = quality.startswith('m') and not quality.startswith('maj')
    if 'dim' in quality:
        return {root_idx, (root_idx + 3) % 12, (root_idx + 6) % 12}
    if 'aug' in quality:
        return {root_idx, (root_idx + 4) % 12, (root_idx + 8) % 12}
    if 'sus2' in quality:
        return {root_idx, (root_idx + 2) % 12, (root_idx + 7) % 12}
    if 'sus4' in quality:
        return {root_idx, (root_idx + 5) % 12, (root_idx + 7) % 12}
    third = 3 if is_min else 4
    return {root_idx, (root_idx + third) % 12, (root_idx + 7) % 12}


# Krumhansl-Schmuckler tonal key profiles (C major / C minor)
_KS_MAJOR = np.array([6.35, 2.23, 3.48, 2.33, 4.38, 4.09, 2.52, 5.19, 2.39, 3.66, 2.29, 2.88], dtype=float)
_KS_MINOR = np.array([6.33, 2.68, 3.52, 5.38, 2.60, 3.53, 2.54, 4.75, 3.98, 2.69, 3.34, 3.17], dtype=float)


def estimate_key_from_chords(raw_chords):
    """
    Estimate the musical key (major or minor root, e.g. 'Bm', 'D', 'Eb', 'Fm')
    from chord segments using Krumhansl-Schmuckler correlation over duration-weighted
    pitch classes, with a mild tonic bonus for the opening/closing chord.
    """
    if not raw_chords:
        return 'C'

    pc_hist = np.zeros(12, dtype=float)
    root_hist = np.zeros(12, dtype=float)
    parsed = []

    for c in raw_chords:
        cname = c.get('chord') or ''
        dur = max(0.0, float(c.get('end', 0)) - float(c.get('start', 0)))
        if dur <= 0:
            continue
        base = cname.split('/')[0]
        r_idx, q = _parse_chord_root_quality(base)
        if r_idx is None:
            continue
        is_min = q.startswith('m') and not q.startswith('maj')
        parsed.append((r_idx, is_min, dur))
        root_hist[r_idx] += dur
        pcs = _chord_triad_pcs(r_idx, q)
        for p in pcs:
            # Weight chord root slightly more than 3rd/5th
            pc_hist[p] += dur * (1.35 if p == r_idx else 0.9)
        if '7' in q:
            seventh = (r_idx + (11 if 'maj7' in q else 10)) % 12
            pc_hist[seventh] += dur * 0.55

    if pc_hist.sum() <= 0:
        return 'C'

    first_root, first_min = (parsed[0][0], parsed[0][1]) if parsed else (None, None)
    last_root, last_min = (parsed[-1][0], parsed[-1][1]) if parsed else (None, None)

    best_key = 'C'
    best_score = -1e9
    for tonic in range(12):
        maj_prof = np.roll(_KS_MAJOR, tonic)
        min_prof = np.roll(_KS_MINOR, tonic)

        maj_corr = float(np.corrcoef(pc_hist, maj_prof)[0, 1])
        min_corr = float(np.corrcoef(pc_hist, min_prof)[0, 1])

        # Gentle tonic-anchor tie-breaker for relative major/minor (e.g. Bm vs D)
        if tonic == first_root:
            if first_min:
                min_corr += 0.08
            else:
                maj_corr += 0.08
        if tonic == last_root:
            if last_min:
                min_corr += 0.06
            else:
                maj_corr += 0.06

        if maj_corr > best_score:
            best_score = maj_corr
            best_key = ROOT_LIST[tonic]
        if min_corr > best_score:
            best_score = min_corr
            best_key = f"{ROOT_LIST[tonic]}m"

    return best_key


def smooth_raw_chords(raw_chords, min_flicker_sec=0.85, same_root_sec=0.95):
    """
    Merge consecutive identical chords and remove short BTC flicker artifacts:
    - Sandwiched flickers: A -> B -> A where B < min_flicker_sec collapses to A
    - Brief same-root quality flickers: e.g. F (0.5s) -> F7 (2.0s) keeps F7
    """
    if not raw_chords:
        return []

    def _merge(seq):
        out = []
        for c in seq:
            if not c.get('chord'):
                continue
            if out and out[-1]['chord'] == c['chord']:
                out[-1]['end'] = round(max(out[-1]['end'], c['end']), 2)
            else:
                out.append(dict(c))
        return out

    chords = _merge(raw_chords)

    # Pass 1: collapse A -> B -> A where B is brief
    changed = True
    while changed and len(chords) >= 3:
        changed = False
        new_list = [chords[0]]
        i = 1
        while i < len(chords) - 1:
            prev_c = new_list[-1]
            cur_c = chords[i]
            next_c = chords[i + 1]
            dur_cur = cur_c['end'] - cur_c['start']
            if prev_c['chord'] == next_c['chord'] and dur_cur < min_flicker_sec:
                prev_c['end'] = round(next_c['end'], 2)
                i += 2
                changed = True
                continue
            # Same root brief prefix flicker (e.g. D# (0.4s) -> D#7 (2.0s) or G (0.6s) -> Gm (0.7s))
            r_cur, _ = _parse_chord_root_quality(cur_c['chord'])
            r_next, _ = _parse_chord_root_quality(next_c['chord'])
            if r_cur is not None and r_cur == r_next and dur_cur < same_root_sec and (next_c['end'] - next_c['start']) >= dur_cur * 0.9:
                next_c = dict(next_c)
                next_c['start'] = cur_c['start']
                chords[i + 1] = next_c
                i += 1
                changed = True
                continue
            new_list.append(cur_c)
            i += 1
        if i < len(chords):
            new_list.append(chords[-1])
        chords = _merge(new_list)

    return chords


def detect_slash_chords(raw_chords, y, sr, hop_length=512):
    """
    Conservative walking-bass / first-inversion slash-chord post-processor.
    Specifically targets the classic BTC failure mode where a short passing chord
    with a stepwise bass line (e.g. Ab -> [Eb/G] -> Fm7) gets misclassified as the
    bass note's own chord (Gm or G).

    Rewrites ONLY when ALL conditions hold:
      1. The segment is a passing chord (0.45s <= dur <= 1.85s) whose root B is
         the detected bass note.
      2. B moves stepwise between the previous chord root and next chord root
         (descending or ascending by 1-2 semitones to/from neighbors).
      3. A chord P from the recent progression (within last 4 chords) has B as its
         major or minor 3rd (first inversion, e.g. Eb -> G), and upper chroma
         supports P at least competitively with BTC's root chord.
    """
    if not raw_chords or len(raw_chords) < 3 or len(y) < sr:
        return raw_chords

    bass_cqt = np.abs(librosa.cqt(
        y, sr=sr, fmin=librosa.note_to_hz('C1'), n_bins=24, bins_per_octave=12, hop_length=hop_length
    ))
    bass_chroma = bass_cqt.reshape(2, 12, -1).max(axis=0)

    upper_cqt = np.abs(librosa.cqt(
        y, sr=sr, fmin=librosa.note_to_hz('C3'), n_bins=36, bins_per_octave=12, hop_length=hop_length
    ))
    upper_chroma = upper_cqt.reshape(3, 12, -1).mean(axis=0)

    n_frames = bass_chroma.shape[1]
    frame_sec = hop_length / float(sr)

    def _pc_dist_mod12(a, b):
        d = (a - b) % 12
        return min(d, 12 - d)

    def _triad_score(vec, pcs):
        in_sum = sum(vec[p] for p in pcs) / max(1, len(pcs))
        out_pcs = [p for p in range(12) if p not in pcs]
        out_sum = sum(vec[p] for p in out_pcs) / max(1, len(out_pcs))
        return in_sum - 0.85 * out_sum

    refined = [dict(c) for c in raw_chords]
    for idx in range(1, len(raw_chords) - 1):
        seg = raw_chords[idx]
        dur = seg['end'] - seg['start']
        if dur < 0.45 or dur > 1.85:
            continue

        root_idx, quality = _parse_chord_root_quality(seg['chord'])
        if root_idx is None:
            continue

        prev_r, _ = _parse_chord_root_quality(raw_chords[idx - 1]['chord'].split('/')[0])
        next_r, _ = _parse_chord_root_quality(raw_chords[idx + 1]['chord'].split('/')[0])
        if prev_r is None or next_r is None:
            continue

        # Stepwise bass-line check (e.g. Ab(8) -> G(7) -> F(5), or F(5) -> G(7) -> Ab(8))
        d_prev = (root_idx - prev_r) % 12
        d_next = (next_r - root_idx) % 12
        descending = d_prev in (10, 11) and d_next in (10, 11)  # down 1-2 each step
        ascending = d_prev in (1, 2) and d_next in (1, 2)       # up 1-2 each step
        if not (descending or ascending):
            continue

        f0 = max(0, min(n_frames - 1, int(seg['start'] / frame_sec)))
        f1 = max(f0 + 1, min(n_frames, int(seg['end'] / frame_sec)))
        b_vec = bass_chroma[:, f0:f1].mean(axis=1)
        u_vec = upper_chroma[:, f0:f1].mean(axis=1)

        # Confirm the bass note is genuinely near root_idx (not a stray misread)
        bass_pc = int(np.argmax(b_vec))
        if bass_pc != root_idx and _pc_dist_mod12(bass_pc, root_idx) > 0:
            continue

        # Search recent chords (last 4) for a major/minor triad whose 3rd == root_idx
        best_alt = None
        best_score = -1e9
        cur_score = _triad_score(u_vec, _chord_triad_pcs(root_idx, quality))

        for back in range(max(0, idx - 4), idx):
            pr, pq = _parse_chord_root_quality(raw_chords[back]['chord'].split('/')[0])
            if pr is None or pr == root_idx:
                continue
            is_min = pq.startswith('m') and not pq.startswith('maj')
            third_pc = (pr + (3 if is_min else 4)) % 12
            if third_pc == root_idx:
                base_name = f"{ROOT_LIST[pr]}{'m' if is_min else ''}"
                sc = _triad_score(u_vec, _chord_triad_pcs(pr, 'm' if is_min else ''))
                if sc > best_score:
                    best_score = sc
                    best_alt = base_name

        if best_alt is not None and best_score >= cur_score - 0.12:
            refined[idx]['chord'] = f"{best_alt}/{ROOT_LIST[root_idx]}"

    return refined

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

        # 4b. Smooth short BTC flickers & detect bass-note slash-chord inversions
        raw_chords = smooth_raw_chords(raw_chords)
        try:
            raw_chords = detect_slash_chords(raw_chords, y, sr)
        except Exception as e:
            print(f"⚠️ Slash-chord post-processing skipped: {e}")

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

            if bar_chord_events:
                bar_chord_events.sort(key=lambda e: (e.get('real_start', e.get('start', 0)), e.get('start', 0)))
                active_chords = [e['chord'] for e in bar_chord_events]

            # If no chord change happened in this bar, leave active_chords empty (held sustained chord)
            bars.append({
                'index': len(bars) + 1,
                'start': round(bar_start, 2),
                'end': round(bar_end, 2),
                'chords': active_chords,
                'chord_events': bar_chord_events,
                'lyrics': ''
            })

        # 6. Estimate musical key using Krumhansl-Schmuckler chord-tone profile matching
        estimated_key = estimate_key_from_chords(raw_chords)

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
