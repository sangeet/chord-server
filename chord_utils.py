"""Shared chord spelling, transposition, and simplification helpers."""

import re

ROOT_LIST = ['C', 'C#', 'D', 'D#', 'E', 'F', 'F#', 'G', 'G#', 'A', 'A#', 'B']
SEMITONES_SHARP = ROOT_LIST
SEMITONES_FLAT = ['C', 'Db', 'D', 'Eb', 'E', 'F', 'Gb', 'G', 'Ab', 'A', 'Bb', 'B']
SHARP_TO_FLAT = {'C#': 'Db', 'D#': 'Eb', 'F#': 'Gb', 'G#': 'Ab', 'A#': 'Bb'}
FLAT_TO_SHARP = {v: k for k, v in SHARP_TO_FLAT.items()}

_CHORD_RE = re.compile(r'^([A-G][b#]?)(.*)$')


def normalize_chord_root(root: str) -> str:
    return FLAT_TO_SHARP.get(root, root)


def transpose_chord(chord: str, semitones: int = 0, mode: str = 'flat') -> str:
    """Transpose a chord like 'Em7', 'G/B', or 'F#m' by N semitones within a spelling mode."""
    if not chord:
        return chord
    scale = SEMITONES_FLAT if mode == 'flat' else SEMITONES_SHARP
    out = []
    for part in chord.split('/'):
        m = _CHORD_RE.match(part.strip())
        if not m:
            out.append(part)
            continue
        root = normalize_chord_root(m.group(1))
        if root not in SEMITONES_SHARP:
            out.append(part)
            continue
        new_idx = (SEMITONES_SHARP.index(root) + semitones) % 12
        out.append(scale[new_idx] + m.group(2))
    return '/'.join(out)


def convert_chord_accidental(chord: str, mode: str = 'flat') -> str:
    """Rewrite a chord's root/slash-bass accidental in flat or sharp spelling."""
    return transpose_chord(chord, 0, mode)


def simplify_chord(chord: str) -> str:
    """Keep only root, minor/major quality, and slash bass (e.g. Cmaj7 -> C, Am7 -> Am)."""
    if not chord or chord == '--':
        return chord
    out = []
    for idx, part in enumerate(chord.split('/')):
        if idx > 0:
            out.append(part)
            continue
        m = _CHORD_RE.match(part)
        if not m:
            out.append(part)
            continue
        root, quality = m.group(1), m.group(2)
        is_minor = quality.startswith('m') and not quality.startswith('maj')
        out.append(f"{root}m" if is_minor else root)
    return '/'.join(out)


def format_chord(chord: str, transpose: int = 0, mode: str = 'flat', simplify: bool = False) -> str:
    if not chord or chord == '--':
        return chord or ''
    res = transpose_chord(chord, transpose, mode)
    return simplify_chord(res) if simplify else res
