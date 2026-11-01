## Engine: BTC (Bi-directional Transformer for Chord Recognition)
- **Deep Neural Network**: Uses the ISMIR 2019 BTC architecture with bidirectional multi-head self-attention.
- **Large Vocabulary**: Recognizes 170 chord variations (Maj, Min, 7ths, Maj7, Min7, Dim, Aug, Sus2, Sus4, etc.).
- **Tempo & Beat Grid**: Extracts BPM and beat timestamps using Librosa.
- **Bar Quantization**: Automatically groups chords into 4-beat measures with start and end timestamps.
- **100% Offline**: Runs on your CPU with zero external API calls or network access.

## How to Run

1. Start the local server:
   ```bash
   cd /home/khatri/.gemini/antigravity/scratch/offline-chord-finder
   python3 server.py
   ```
2. Open your browser at [http://localhost:8080](http://localhost:8080).
3. Drag and drop any `.mp3`, `.wav`, or `.flac` song.
4. The BTC model will transcribe the chords and measures, then present them in the interactive Ultimate Guitar chart where you can listen, click to seek, and type lyrics!

### Option 2: Open directly in your browser
Open `index.html` directly in Chrome, Firefox, Edge, or Brave:
```bash
google-chrome /home/khatri/.gemini/antigravity/scratch/offline-chord-finder/index.html
```

## Quick Test File Included
A sample progression `test_progression_c_g_am_f.wav` (C - G - Am - F at 120 BPM) is generated in this folder. You can drag and drop it into the web app to immediately verify the chord recognition, BPM detection, and interactive lyric editing!
