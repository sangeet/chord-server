# Future Roadmap & Expansion Ideas

## 1. AI Multitrack Stem Separation (Accompaniment vs. Vocals Practice)
- **Goal**: Allow musicians to split loaded audio files into isolated stems (e.g., Vocals, Drums, Bass, Other/Accompaniment).
- **Core Use Cases**:
  - **Accompaniment Practice Mode**: Mute the original vocal track while keeping guitar, bass, and drums playing. Musicians can sing and strum along with the actual studio backing band.
  - **Lead / Solo Practice Mode**: Mute the lead guitar or accompaniment track while keeping vocals and rhythm section playing, allowing guitarists to practice rhythm or solos.
  - **A Cappella & Ear Training**: Solo the vocal stem to focus on pitch and lyrical phrasing.
- **Implementation Approach**:
  - Integrate an offline audio stem separation model such as **Demucs v4** (`htdemucs` - Hybrid Transformer Demucs) or **Spleeter**.
  - Cache separated stems in `library/stems/<song_id>/` as Opus/OGG tracks (`vocals.opus`, `accompaniment.opus`).
  - Add an audio stem mixer control in the top toolbar with:
    - Independent volume sliders for Vocals vs Accompaniment.
    - Quick "Karaoke / Backing Track" toggle button.

---

## 2. Multimodal LLM Audio-Lyric Alignment (Gemma Multimodal / Whisper)
- **Goal**: Multimodal auditory alignment that "listens" to difficult tracks with non-standard intros, ads, or banter and aligns lyrics by ear.
- **Core Use Cases**:
  - Handling YouTube uploads with introductory banter, "subscribe" shoutouts, or unexpected live solos.
  - Robust multilingual alignment for non-standard Hindi/Devanagari, Urdu, and Hinglish tracks.
