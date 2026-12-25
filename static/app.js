// App State
let currentSong = null;
let librarySongs = [];
let currentAccidentalMode = localStorage.getItem('accidental_mode') || 'flat';
let currentTranspose = 0;
let baseFontSize = 1.05;
let currentActiveView = 'interactive'; // 'interactive' (Canvas) is the default Editor!
let currentFilter = 'all';
let filterOnlyLyrics = false;
let filterOnlyNoLyrics = false;
let filterOnlyStems = false;

// Remote Audio State (declared at top to avoid TDZ when songs load early)
let remoteRole = sessionStorage.getItem('chord_remote_role') || 'off'; // 'off' | 'speaker' | 'remote'
let remoteWs = null;
let remoteReconnectTimer = null;
let remoteStateTimer = null;
let remoteSpeakerConnected = false;
let remoteCount = 0;
let remoteState = {
  song_id: null,
  playing: false,
  currentTime: 0,
  duration: 0,
  stemMode: 'full',
  muted: false,
  volume: 1,
};
let globalVolume = Math.max(0, Math.min(1, parseFloat(localStorage.getItem('chord_volume') ?? '1')));
if (Number.isNaN(globalVolume)) globalVolume = 1;

// Theme initialization
const savedTheme = localStorage.getItem('app_theme');
if (savedTheme === 'light') {
  document.body.classList.add('light-theme');
}

const SHARP_TO_FLAT = { 'C#': 'Db', 'D#': 'Eb', 'F#': 'Gb', 'G#': 'Ab', 'A#': 'Bb' };
const FLAT_TO_SHARP = { 'Db': 'C#', 'Eb': 'D#', 'Gb': 'F#', 'Ab': 'G#', 'Bb': 'A#' };
const SEMITONES_SHARP = ['C', 'C#', 'D', 'D#', 'E', 'F', 'F#', 'G', 'G#', 'A', 'A#', 'B'];
const SEMITONES_FLAT  = ['C', 'Db', 'D', 'Eb', 'E', 'F', 'Gb', 'G', 'Ab', 'A', 'Bb', 'B'];

function transposeChord(chord, semitones = currentTranspose, mode = currentAccidentalMode) {
  if (!chord || chord === '--') return chord;
  const parts = chord.split('/');
  const semitoneList = mode === 'flat' ? SEMITONES_FLAT : SEMITONES_SHARP;
  return parts.map(p => {
    const m = p.match(/^([A-G][b#]?)(.*)$/);
    if (!m) return p;
    let root = m[1];
    const quality = m[2];
    if (FLAT_TO_SHARP[root]) root = FLAT_TO_SHARP[root];
    const idx = SEMITONES_SHARP.indexOf(root);
    if (idx === -1) return p;
    let newIdx = (idx + semitones) % 12;
    if (newIdx < 0) newIdx += 12;
    return semitoneList[newIdx] + quality;
  }).join('/');
}

let simplifyChordsMode = localStorage.getItem('simplify_chords') === 'true';

function simplifyChordName(chord) {
  if (!chord || chord === '--') return chord;
  return chord.split('/').map((part, idx) => {
    if (idx > 0) return part; // preserve slash bass note (e.g. /G)
    const m = part.match(/^([A-G][b#]?)(.*)$/);
    if (!m) return part;
    const root = m[1];
    const q = m[2];
    // Preserve minor quality, strip color extensions (7, maj7, sus2, sus4, add9, 6, dim, aug, m7b5)
    const isMinor = q.startsWith('m') && !q.startsWith('maj');
    return isMinor ? `${root}m` : root;
  }).join('/');
}

function formatChordAccidental(chord, mode = currentAccidentalMode) {
  if (!chord || chord === '--') return chord;
  const out = transposeChord(chord, currentTranspose, mode);
  return simplifyChordsMode ? simplifyChordName(out) : out;
}

function updateAccidentalModeUI() {
  const isFlat = currentAccidentalMode === 'flat';
  const icon = isFlat ? '♭' : '♯';
  const label = isFlat ? 'Flats' : 'Sharps';

  const icon1 = document.getElementById('accidental-toggle-icon');
  const label1 = document.getElementById('accidental-toggle-label');
  if (icon1) icon1.textContent = icon;
  if (label1) label1.textContent = label;

  document.querySelectorAll('.accidental-icon-sync').forEach(el => el.textContent = icon);
  document.querySelectorAll('.accidental-label-sync').forEach(el => el.textContent = label);

  const btn1 = document.getElementById('btn-accidental-toggle');
  if (btn1) btn1.classList.toggle('active', isFlat);

  if (currentSong) {
    updateTransposeUI();
  }

  // Update sidebar key badges
  document.querySelectorAll('.sidebar-song-item').forEach(item => {
    const keyBadge = item.querySelector('.key-badge');
    const songId = item.dataset.songId;
    const song = librarySongs.find(s => s.song_id === songId);
    if (keyBadge && song) {
      keyBadge.textContent = formatChordAccidental(song.key || '--');
    }
  });
}

function toggleAccidentalMode() {
  currentAccidentalMode = currentAccidentalMode === 'flat' ? 'sharp' : 'flat';
  localStorage.setItem('accidental_mode', currentAccidentalMode);
  updateAccidentalModeUI();
}

// Elements
const dropZone = document.getElementById('drop-zone');
const fileInput = document.getElementById('audio-file-input');
const pathInput = document.getElementById('local-path-input');
const loadPathBtn = document.getElementById('load-path-btn');
const ytUrlInput = document.getElementById('yt-url-input');
const loadYtBtn = document.getElementById('load-yt-btn');
const ytBtnIcon = document.getElementById('yt-btn-icon');
const ytBtnText = document.getElementById('yt-btn-text');

// Metadata Modal Elements
const editMetadataModal = document.getElementById('edit-metadata-modal');
const btnEditMetadata = document.getElementById('btn-edit-metadata');
const closeMetadataModalBtn = document.getElementById('close-metadata-modal-btn');
const cancelMetadataModalBtn = document.getElementById('cancel-metadata-modal-btn');
const saveMetadataModalBtn = document.getElementById('save-metadata-modal-btn');
const editMetaTitle = document.getElementById('edit-meta-title');
const editMetaArtist = document.getElementById('edit-meta-artist');
const editMetaAlbum = document.getElementById('edit-meta-album');
const editMetaStatus = document.getElementById('edit-meta-status');

// Lyrics Search & Sync Modal Elements
const lyricsSearchModal = document.getElementById('lyrics-search-modal');
const closeSearchModalBtn = document.getElementById('close-search-modal-btn');
const cancelSearchModalBtn = document.getElementById('cancel-search-modal-btn');
const submitSearchLyricsBtn = document.getElementById('submit-search-lyrics-btn');
const searchLyricTitle = document.getElementById('search-lyric-title');
const searchLyricArtist = document.getElementById('search-lyric-artist');
const searchLyricQuery = document.getElementById('search-lyric-query');
const searchLyricStatus = document.getElementById('search-lyric-status');
const searchLyricPreview = document.getElementById('search-lyric-preview');
const searchSubmitIcon = document.getElementById('search-submit-icon');
const searchSubmitText = document.getElementById('search-submit-text');
const searchLyricTextarea = document.getElementById('search-lyric-textarea');
const searchLyricLineCount = document.getElementById('search-lyric-line-count');
const applySearchLyricsBtn = document.getElementById('apply-search-lyrics-btn');
const applyLyricsIcon = document.getElementById('apply-lyrics-icon');
const applyLyricsText = document.getElementById('apply-lyrics-text');
const statusBox = document.getElementById('status-box');
const statusText = document.getElementById('status-text');
const progressBar = document.getElementById('progress-bar');
const playerSection = document.getElementById('player-section');
const playPauseBtn = document.getElementById('play-pause-btn');
const timeDisplay = document.getElementById('time-display');
const seekSlider = document.getElementById('seek-slider');
const barsChart = document.getElementById('bars-chart');
const textOutput = document.getElementById('text-output');
const nativeAudio = document.getElementById('native-audio');
const songListEl = document.getElementById('song-list');
const searchLibraryInput = document.getElementById('search-library');
const libraryCount = document.getElementById('library-count');
const btnSaveLyrics = document.getElementById('btn-save-lyrics');
const saveStatus = document.getElementById('save-status');
const btnFetchSyncedlyrics = document.getElementById('btn-fetch-syncedlyrics');
const syncedlyricsIcon = document.getElementById('syncedlyrics-icon');
const syncedlyricsBtnText = document.getElementById('syncedlyrics-btn-text');
const btnNeuralAlign = document.getElementById('btn-neural-align');
const neuralAlignIcon = document.getElementById('neural-align-icon');
const neuralAlignBtnText = document.getElementById('neural-align-btn-text');

// Modal Elements
const lyricsAlignModal = document.getElementById('lyrics-align-modal');
const btnOpenAlignModal = document.getElementById('btn-open-align-modal');
const closeAlignModalBtn = document.getElementById('close-align-modal-btn');
const cancelAlignBtn = document.getElementById('cancel-align-btn');
const submitAlignBtn = document.getElementById('submit-align-btn');
const alignSubmitIcon = document.getElementById('align-submit-icon');
const alignSubmitText = document.getElementById('align-submit-text');
const officialLyricsInput = document.getElementById('official-lyrics-input');
const alignLangSelect = document.getElementById('align-lang-select');

// Init: Fetch LAN Info & Song Library
fetchLanInfo();
loadSongLibrary();

async function fetchLanInfo() {
  try {
    const res = await fetch('/api/lan_info');
    if (res.ok) {
      const data = await res.json();
      const btn = document.getElementById('copy-lan-btn');
      if (btn) {
        btn.dataset.url = data.tablet_url;
        btn.title = `Access on Tablet: ${data.tablet_url} (Click to copy)`;
      }
    }
  } catch (e) {
    console.error("Failed to load LAN info:", e);
  }
}

document.getElementById('copy-lan-btn')?.addEventListener('click', () => {
  const btn = document.getElementById('copy-lan-btn');
  const url = btn.dataset.url || window.location.origin;
  navigator.clipboard.writeText(url).then(() => {
    const orig = btn.innerHTML;
    btn.innerHTML = '✅ Copied!';
    setTimeout(() => { btn.innerHTML = orig; }, 1800);
  });
});

// Library Sidebar Toggle (Drawer on tablet/mobile, collapse on desktop)
const libraryPanel = document.getElementById('library-panel');
const mainBackdrop = document.getElementById('main-sidebar-backdrop');
const toggleLibraryBtn = document.getElementById('toggle-library-btn');
const closeLibraryDrawerBtn = document.getElementById('close-library-drawer');

function toggleSidebar() {
  const isMobile = window.innerWidth <= 899;
  if (isMobile) {
    libraryPanel.classList.toggle('open');
    if (mainBackdrop) mainBackdrop.classList.toggle('active', libraryPanel.classList.contains('open'));
  } else {
    libraryPanel.classList.toggle('collapsed');
  }
}

toggleLibraryBtn?.addEventListener('click', toggleSidebar);
closeLibraryDrawerBtn?.addEventListener('click', toggleSidebar);
mainBackdrop?.addEventListener('click', toggleSidebar);

// Omni Importer (Universal YouTube & File Path input)
const omniInput = document.getElementById('omni-import-input');
const omniBtn = document.getElementById('omni-import-btn');
const omniBtnIcon = document.getElementById('omni-btn-icon');
const omniBtnText = document.getElementById('omni-btn-text');

function triggerOmniImport() {
  const val = (omniInput?.value || '').trim();
  if (!val) return;
  if (/^https?:\/\/|youtu\.be|youtube\.com/i.test(val)) {
    importFromYouTube(val);
  } else {
    analyzeByPath(val);
  }
}

omniBtn?.addEventListener('click', triggerOmniImport);
omniInput?.addEventListener('keydown', (e) => {
  if (e.key === 'Enter') triggerOmniImport();
});

// Drag & Drop
window.addEventListener('dragover', (e) => { e.preventDefault(); });
window.addEventListener('drop', (e) => {
  e.preventDefault();
  if (e.dataTransfer && e.dataTransfer.files.length > 0) {
    analyzeUploadedFile(e.dataTransfer.files[0]);
  }
});
fileInput?.addEventListener('change', (e) => {
  if (e.target.files.length > 0) analyzeUploadedFile(e.target.files[0]);
});

async function importFromYouTube(url) {
  statusBox.style.display = 'block';
  statusText.textContent = `Downloading audio from YouTube & analyzing chords...`;
  progressBar.style.width = '30%';
  progressBar.style.backgroundColor = '#e11d48';

  if (omniBtn) {
    omniBtn.disabled = true;
    if (omniBtnIcon) omniBtnIcon.textContent = '⏳';
    if (omniBtnText) omniBtnText.textContent = 'Importing...';
  }

  try {
    const res = await fetch('/api/import_youtube', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ url: url })
    });

    if (!res.ok) {
      const err = await res.json();
      throw new Error(err.error || err.detail || 'YouTube import failed');
    }

    progressBar.style.width = '100%';
    statusText.textContent = 'Ready!';
    const data = await res.json();
    await new Promise(r => setTimeout(r, 200));
    statusBox.style.display = 'none';

    if (omniInput) omniInput.value = '';
    loadSongIntoWorkspace(data);
    loadSongLibrary();
  } catch (err) {
    console.error(err);
    statusText.textContent = 'Error: ' + err.message;
    progressBar.style.backgroundColor = '#ef4444';
  } finally {
    if (omniBtn) {
      omniBtn.disabled = false;
      if (omniBtnIcon) omniBtnIcon.textContent = '▶';
      if (omniBtnText) omniBtnText.textContent = 'Import';
    }
  }
}

// Analyze Uploaded File
async function analyzeUploadedFile(file) {
  statusBox.style.display = 'block';
  statusText.textContent = `Processing ${file.name}... Checking cache...`;
  progressBar.style.width = '25%';

  try {
    const formData = new FormData();
    formData.append('audio', file);

    const res = await fetch('/api/analyze', {
      method: 'POST',
      body: formData
    });

    if (!res.ok) {
      const err = await res.json();
      throw new Error(err.error || err.detail || 'Analysis failed');
    }

    progressBar.style.width = '100%';
    statusText.textContent = 'Ready!';
    const data = await res.json();
    await new Promise(r => setTimeout(r, 200));
    statusBox.style.display = 'none';

    loadSongIntoWorkspace(data);
    loadSongLibrary(); // refresh saved list
  } catch (err) {
    console.error(err);
    statusText.textContent = 'Error: ' + err.message;
    progressBar.style.backgroundColor = '#ef4444';
  }
}

// Analyze By Local Absolute Path
async function analyzeByPath(path) {
  statusBox.style.display = 'block';
  statusText.textContent = `Checking path ${path}...`;
  progressBar.style.width = '25%';

  try {
    const res = await fetch('/api/analyze_path', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ path: path })
    });

    if (!res.ok) {
      const err = await res.json();
      throw new Error(err.error || err.detail || 'Analysis failed');
    }

    progressBar.style.width = '100%';
    statusText.textContent = 'Loaded!';
    const data = await res.json();
    await new Promise(r => setTimeout(r, 200));
    statusBox.style.display = 'none';

    loadSongIntoWorkspace(data);
    loadSongLibrary();
  } catch (err) {
    console.error(err);
    statusText.textContent = 'Error: ' + err.message;
    progressBar.style.backgroundColor = '#ef4444';
  }
}

// Update filter counts badge numbers
function updateFilterCounts() {
  const favs = librarySongs.filter(s => s.is_favorite).length;
  const all = librarySongs.length;
  const yt = librarySongs.filter(s => s.is_youtube).length;

  const favCountEl = document.getElementById('fav-count');
  const allCountEl = document.getElementById('all-count');
  const ytCountEl = document.getElementById('yt-count');

  if (favCountEl) favCountEl.textContent = favs;
  if (allCountEl) allCountEl.textContent = all;
  if (ytCountEl) ytCountEl.textContent = yt;

  // Second-order toggle counts within the current Level 1 main group
  let groupSongs = librarySongs;
  if (currentFilter === 'favorites') {
    groupSongs = librarySongs.filter(s => s.is_favorite);
  } else if (currentFilter === 'youtube') {
    groupSongs = librarySongs.filter(s => s.is_youtube);
  }

  const subLyrics = groupSongs.filter(s => s.has_lyrics).length;
  const subNoLyrics = groupSongs.length - subLyrics;
  const subStems = groupSongs.filter(s => s.has_stems).length;

  const elSubLrc = document.getElementById('sub-lyrics-count');
  if (elSubLrc) elSubLrc.textContent = subLyrics;
  const elSubNoLrc = document.getElementById('sub-nolyrics-count');
  if (elSubNoLrc) elSubNoLrc.textContent = subNoLyrics;
  const elSubStems = document.getElementById('sub-stems-count');
  if (elSubStems) elSubStems.textContent = subStems;
}

// Level 1: Primary filter chips click listener
document.querySelectorAll('#library-filter-tabs .filter-chip').forEach(tab => {
  tab.addEventListener('click', () => {
    document.querySelectorAll('#library-filter-tabs .filter-chip').forEach(t => t.classList.remove('active'));
    tab.classList.add('active');
    currentFilter = tab.dataset.filter;
    updateFilterCounts();
    applyLibraryFilters();
  });
});

// Level 2: Toggle chips (Lyrics / No Lyrics mutually exclusive, Stems independent)
document.getElementById('subtab-lyrics')?.addEventListener('click', (e) => {
  filterOnlyLyrics = !filterOnlyLyrics;
  if (filterOnlyLyrics) {
    filterOnlyNoLyrics = false;
    const noBtn = document.getElementById('subtab-nolyrics');
    if (noBtn) { noBtn.classList.remove('active'); noBtn.setAttribute('aria-pressed', 'false'); }
  }
  e.currentTarget.classList.toggle('active', filterOnlyLyrics);
  e.currentTarget.setAttribute('aria-pressed', String(filterOnlyLyrics));
  applyLibraryFilters();
});
document.getElementById('subtab-nolyrics')?.addEventListener('click', (e) => {
  filterOnlyNoLyrics = !filterOnlyNoLyrics;
  if (filterOnlyNoLyrics) {
    filterOnlyLyrics = false;
    const yesBtn = document.getElementById('subtab-lyrics');
    if (yesBtn) { yesBtn.classList.remove('active'); yesBtn.setAttribute('aria-pressed', 'false'); }
  }
  e.currentTarget.classList.toggle('active', filterOnlyNoLyrics);
  e.currentTarget.setAttribute('aria-pressed', String(filterOnlyNoLyrics));
  applyLibraryFilters();
});
document.getElementById('subtab-stems')?.addEventListener('click', (e) => {
  filterOnlyStems = !filterOnlyStems;
  e.currentTarget.classList.toggle('active', filterOnlyStems);
  e.currentTarget.setAttribute('aria-pressed', String(filterOnlyStems));
  applyLibraryFilters();
});

// Load Song Library from API
async function loadSongLibrary() {
  try {
    const res = await fetch('/api/songs');
    if (!res.ok) return;
    librarySongs = await res.json();
    if (libraryCount) libraryCount.textContent = librarySongs.length;
    updateFilterCounts();
    applyLibraryFilters();

    // Check if URL specifies a song ID e.g. /songs/<song_id>/canvas or /songs/<song_id>/chart
    const pathSegments = window.location.pathname.split('/').filter(Boolean);
    if (pathSegments.length >= 2 && pathSegments[0] === 'songs') {
      const targetId = pathSegments[1];
      const targetView = pathSegments[2]; // 'chart', 'sheet', or 'canvas'
      const initialMode = (targetView === 'chart' || targetView === 'sheet') ? 'sheet' : 'interactive';
      switchMainView(initialMode, false);
      loadCachedSongById(targetId);
    } else if (librarySongs.length > 0) {
      // Default on "/" -> Load first favorite (or first song) in Canvas (Editor) mode
      switchMainView('interactive', false);
      const firstFav = librarySongs.find(s => s.is_favorite) || librarySongs[0];
      loadCachedSongById(firstFav.song_id);
    }
  } catch (e) {
    console.error("Failed to load library:", e);
  }
}

// Handle browser Back / Forward navigation
window.addEventListener('popstate', (e) => {
  const segments = window.location.pathname.split('/').filter(Boolean);
  if (segments.length >= 2 && segments[0] === 'songs') {
    const view = (segments[2] === 'chart' || segments[2] === 'sheet') ? 'sheet' : 'interactive';
    switchMainView(view, false);
    loadCachedSongById(segments[1]);
  }
});

function applyLibraryFilters() {
  const query = (searchLibraryInput ? searchLibraryInput.value : '').toLowerCase().trim();

  let filtered = librarySongs;

  // Level 1: Main Group
  if (currentFilter === 'favorites') {
    filtered = filtered.filter(s => s.is_favorite);
  } else if (currentFilter === 'youtube') {
    filtered = filtered.filter(s => s.is_youtube);
  }

  // Level 2: Independent toggle filters (ANDed together when enabled)
  if (filterOnlyLyrics) {
    filtered = filtered.filter(s => s.has_lyrics);
  } else if (filterOnlyNoLyrics) {
    filtered = filtered.filter(s => !s.has_lyrics);
  }
  if (filterOnlyStems) {
    filtered = filtered.filter(s => s.has_stems);
  }

  // Text search on Title, Artist, Album, Filename
  if (query) {
    filtered = filtered.filter(s => {
      return (s.title && s.title.toLowerCase().includes(query)) ||
             (s.artist && s.artist.toLowerCase().includes(query)) ||
             (s.album && s.album.toLowerCase().includes(query)) ||
             (s.filename && s.filename.toLowerCase().includes(query));
    });
  }

  renderSongList(filtered);
}

function renderSongList(songs) {
  songListEl.innerHTML = '';
  if (!songs.length) {
    if (currentFilter === 'favorites') {
      songListEl.innerHTML = `
        <div style="text-align: center; color: var(--text-muted); font-size: 0.85rem; padding: 2.5rem 1rem; line-height: 1.5;">
          <div style="font-size: 1.6rem; margin-bottom: 0.5rem;">⭐</div>
          No favorite songs matching filter.<br>
          Click <b>☆</b> on any song or switch to <b>All</b> to pick songs!
        </div>`;
    } else if (currentFilter === 'youtube') {
      songListEl.innerHTML = `
        <div style="text-align: center; color: var(--text-muted); font-size: 0.85rem; padding: 2.5rem 1rem; line-height: 1.5;">
          <div style="font-size: 1.6rem; margin-bottom: 0.5rem;">▶️</div>
          No YouTube songs matching filter.<br>
          Paste a YouTube URL above to import any song!
        </div>`;
    } else {
      songListEl.innerHTML = '<div style="text-align: center; color: var(--text-muted); font-size: 0.85rem; padding: 2rem 0;">No matching songs found.</div>';
    }
    return;
  }

  songs.forEach(s => {
    const item = document.createElement('div');
    item.className = 'sidebar-song-item' + (currentSong && currentSong.song_id === s.song_id ? ' active' : '');
    item.dataset.songId = s.song_id;

    item.innerHTML = `
      <div style="display: flex; justify-content: space-between; align-items: flex-start; gap: 0.35rem;">
        <div class="song-item-t" title="${escapeHtml(s.title || s.filename)}">
          ${s.is_favorite ? '<span class="title-star">★</span> ' : ''}${escapeHtml(s.title || s.filename)}
        </div>
        <div style="display: flex; gap: 0.25rem; align-items: center; flex-shrink: 0;">
          <button class="star-btn ${s.is_favorite ? 'favorited' : ''}" data-song-id="${s.song_id}" title="${s.is_favorite ? 'Remove Favorite' : 'Mark as Favorite'}" style="background:none; border:none; cursor:pointer; font-size: 1.1rem; line-height: 1; color: ${s.is_favorite ? '#f59e0b' : 'var(--text-muted)'}; padding: 0 3px;">
            ${s.is_favorite ? '★' : '☆'}
          </button>
        </div>
      </div>
      <div class="song-item-a">${escapeHtml(s.artist || 'Unknown Artist')}</div>
      <div class="song-item-m">
        <span class="song-badge key-badge">${formatChordAccidental(s.key || '--')}</span>
        ${s.is_youtube ? '<span class="song-badge" style="color:#f87171;">▶ YT</span>' : ''}
        ${s.lyrics_align_method === 'global_mms_vocals' ? '<span class="song-badge" title="Deep aligned (separated vocals)">Deep</span>'
          : s.lyrics_align_method === 'global_mms' ? '<span class="song-badge" title="Deep aligned (full mix)">Deep</span>'
          : (s.lyrics_align_method || '').includes('qwen_asr') ? '<span class="song-badge" title="Offline transcribed + aligned">ASR</span>'
          : s.lyrics_neural_aligned ? '<span class="song-badge" title="Lyrics aligned to music">Aligned</span>'
          : s.lyrics_aligned ? '<span class="song-badge" style="color:#fbbf24;" title="Heuristic LRC timestamps only">♪ LRC</span>'
          : s.has_lyrics ? '<span class="song-badge" style="color:#94a3b8;" title="Unaligned lyrics">♪ Text</span>'
          : ''}
        ${s.has_stems ? '<span class="song-badge" style="color:#38bdf8;" title="Vocals & BG stems ready">🎚️</span>' : ''}
        <span style="margin-left: auto; font-size: 0.72rem; color: var(--text-muted); font-family: var(--font-mono);">${formatTime(s.duration)}</span>
      </div>
    `;

    const starBtn = item.querySelector('.star-btn');
    starBtn.addEventListener('click', async (e) => {
      e.stopPropagation();
      await toggleSongFavorite(s.song_id);
    });

    item.addEventListener('click', () => {
      loadCachedSongById(s.song_id);
      if (window.innerWidth <= 899 && libraryPanel.classList.contains('open')) {
        toggleSidebar();
      }
    });

    songListEl.appendChild(item);
  });
}

// Search Filter in Library
searchLibraryInput.addEventListener('input', () => {
  applyLibraryFilters();
});

// Toggle Favorite API Helper
async function toggleSongFavorite(songId) {
  try {
    const res = await fetch(`/api/songs/${songId}/favorite`, { method: 'POST' });
    if (!res.ok) return;
    const data = await res.json();

    const s = librarySongs.find(item => item.song_id === songId);
    if (s) {
      s.is_favorite = data.is_favorite;
    }

    if (currentSong && currentSong.song_id === songId) {
      currentSong.is_favorite = data.is_favorite;
      updateHeaderFavButton(data.is_favorite);
    }

    updateFilterCounts();
    applyLibraryFilters();
  } catch (err) {
    console.error("Error toggling favorite:", err);
  }
}

function updateHeaderFavButton(isFav) {
  const favBtn = document.getElementById('header-fav-btn');
  const favIcon = document.getElementById('header-fav-icon');
  const favText = document.getElementById('header-fav-text');
  if (!favBtn) return;
  favBtn.classList.toggle('active', Boolean(isFav));
  if (isFav) {
    if (favIcon) favIcon.textContent = '★';
    if (favText) favText.textContent = 'Fav';
    favBtn.style.color = '#fbbf24';
    favBtn.style.borderColor = '#f59e0b';
    favBtn.style.background = 'rgba(245, 158, 11, 0.22)';
  } else {
    if (favIcon) favIcon.textContent = '☆';
    if (favText) favText.textContent = 'Fav';
    favBtn.style.color = 'var(--text-muted)';
    favBtn.style.borderColor = 'var(--card-border)';
    favBtn.style.background = 'rgba(255, 255, 255, 0.05)';
  }
}

// Header Favorite Button Event
document.getElementById('header-fav-btn')?.addEventListener('click', async () => {
  if (!currentSong || !currentSong.song_id) return;
  await toggleSongFavorite(currentSong.song_id);
});

// Load Cached Song by ID
async function loadCachedSongById(songId) {
  statusBox.style.display = 'block';
  statusText.textContent = `Loading cached chords for song...`;
  progressBar.style.width = '60%';

  try {
    const res = await fetch(`/api/songs/${songId}`);
    if (!res.ok) throw new Error("Could not load song");
    const data = await res.json();
    progressBar.style.width = '100%';
    await new Promise(r => setTimeout(r, 150));
    statusBox.style.display = 'none';

    loadSongIntoWorkspace(data);
  } catch (e) {
    statusText.textContent = 'Error loading song: ' + e.message;
    progressBar.style.backgroundColor = '#ef4444';
  }
}

function updateHeaderAlignButton(songData) {
  if (!songData) return;
  if (songData.lyrics_align_method === 'global_mms_vocals' || songData.lyrics_align_method === 'global_mms') {
    if (neuralAlignBtnText) neuralAlignBtnText.textContent = "Deep ✓";
    if (neuralAlignIcon) neuralAlignIcon.textContent = "✨";
    if (btnNeuralAlign) btnNeuralAlign.title = songData.lyrics_align_method === 'global_mms_vocals'
      ? "Globally aligned via MMS_FA using isolated vocals stem"
      : "Globally aligned via MMS_FA using full mix";
  } else if (songData.lyrics_neural_aligned) {
    if (neuralAlignBtnText) neuralAlignBtnText.textContent = "Lyrics Align ✓";
    if (neuralAlignIcon) neuralAlignIcon.textContent = "🧠";
    if (btnNeuralAlign) btnNeuralAlign.title = "Neurally aligned (LRC-anchored MMS_FA)";
  } else if (songData.lyrics_aligned) {
    if (neuralAlignBtnText) neuralAlignBtnText.textContent = "LRC";
    if (neuralAlignIcon) neuralAlignIcon.textContent = "♪";
    if (btnNeuralAlign) btnNeuralAlign.title = "Heuristic LRC timestamps only — click to run MMS alignment";
  } else {
    if (neuralAlignBtnText) neuralAlignBtnText.textContent = "Align";
    if (neuralAlignIcon) neuralAlignIcon.textContent = "🧠";
    if (btnNeuralAlign) btnNeuralAlign.title = "Neural Acoustic Word Alignment";
  }
}

// Load Song into Workspace
function loadSongIntoWorkspace(songData) {
  currentSong = songData;
  currentTranspose = 0;

  // Set audio source (LAN streamable URL) — stay silent on tablet when Remote Control mode is active
  if (songData.audio_url) {
    if (typeof remoteRole !== 'undefined' && remoteRole === 'remote') {
      nativeAudio.pause();
      if (!songData._fromRemoteSync && typeof sendRemoteCommand === 'function' && songData.song_id) {
        sendRemoteCommand({ action: 'load_song', song_id: songData.song_id });
      }
    } else {
      nativeAudio.src = songData.audio_url;
    }
  }
  if (typeof refreshStemStatus === 'function' && songData.song_id) {
    currentStemMode = 'full';
    refreshStemStatus(songData.song_id);
  }
  if (typeof broadcastRemoteState === 'function' && remoteRole === 'speaker') {
    broadcastRemoteState();
  }

  // Populate Modern Header & Metadata (Fully null-safe!)
  const meta = songData.metadata || {};
  const elTitle = document.getElementById('meta-title');
  if (elTitle) elTitle.textContent = meta.title || songData.filename || 'Untitled';

  const elArtist = document.getElementById('meta-artist');
  if (elArtist) elArtist.textContent = meta.artist || 'Unknown Artist';

  const elKey = document.getElementById('meta-key');
  if (elKey) elKey.textContent = formatChordAccidental(songData.key || '--');

  if (typeof setMetronomeFromSong === 'function') {
    setMetronomeFromSong(songData);
  }

  const transLabel = document.getElementById('transpose-label');
  if (transLabel) transLabel.textContent = `Key: ${formatChordAccidental(songData.key || '--')} (0)`;

  const albumEl = document.getElementById('meta-album');
  const dotEl = document.getElementById('meta-album-dot');
  if (albumEl) {
    if (meta.album && meta.album !== 'Unknown Album') {
      albumEl.textContent = meta.album;
      albumEl.style.display = 'inline';
      if (dotEl) dotEl.style.display = 'inline';
    } else {
      albumEl.style.display = 'none';
      if (dotEl) dotEl.style.display = 'none';
    }
  }

  const metaDur = document.getElementById('meta-duration');
  if (metaDur) metaDur.textContent = formatTime(songData.duration);

  const metaFormat = document.getElementById('meta-format');
  if (metaFormat) {
    if (songData.has_opus) {
      metaFormat.textContent = `Opus 96k (${meta.format || 'Lossless'} Master)`;
    } else {
      metaFormat.textContent = `${meta.format || 'AUDIO'}${meta.bitrate ? ' (' + meta.bitrate + ')' : ''}`;
    }
  }

  const metaSize = document.getElementById('meta-size');
  if (metaSize) {
    if (songData.has_opus) {
      metaSize.textContent = songData.opus_size_mb ? `${songData.opus_size_mb} MB (Opus)` : '--';
    } else {
      metaSize.textContent = meta.file_size_mb ? `${meta.file_size_mb} MB` : '--';
    }
  }

  // Update Favorite Header Button
  updateHeaderFavButton(Boolean(songData.is_favorite));

  updateHeaderAlignButton(songData);

  const saveInd = document.getElementById('save-indicator');
  if (saveInd) {
    saveInd.textContent = "✓ Saved";
    saveInd.className = "save-indicator saved";
  }
  const saveStat = document.getElementById('save-status');
  if (saveStat) {
    saveStat.textContent = "✓ All changes saved to disk";
  }

  if (timeDisplay) timeDisplay.textContent = `0:00 / ${formatTime(songData.duration)}`;
  if (seekSlider) { seekSlider.value = 0; seekSlider.style.setProperty('--seek-pct', '0%'); }

  // Update browser URL and title: keep user in their current view (Canvas / Sheet)
  const targetSub = currentActiveView === 'sheet' ? 'chart' : 'canvas';
  const newUrl = targetSub === 'chart' ? `/songs/${songData.song_id}/chart` : `/songs/${songData.song_id}/canvas`;
  if (window.location.pathname !== newUrl && window.location.pathname !== `/songs/${songData.song_id}`) {
    history.pushState({ song_id: songData.song_id, view: targetSub }, '', newUrl);
  }
  document.title = `${meta.title || songData.filename || 'Untitled'} - Chords`;

  // Render Bars & Outputs
  if (playerSection) playerSection.style.display = 'block';
  renderInteractiveChart();
  updateTextOutputs();

  // Highlight active in sidebar
  document.querySelectorAll('.sidebar-song-item').forEach(el => {
    el.classList.toggle('active', el.dataset.songId === songData.song_id);
  });
}

// Debounced Auto-Save for Lyrics
let autoSaveTimer = null;
function triggerAutoSave() {
  if (!currentSong || !currentSong.song_id) return;
  const saveInd = document.getElementById('save-indicator');
  const saveStat = document.getElementById('save-status');
  if (saveInd) {
    saveInd.textContent = "⏳ Saving...";
    saveInd.className = "save-indicator saving";
  }
  if (saveStat) saveStat.textContent = "Saving changes...";

  clearTimeout(autoSaveTimer);
  autoSaveTimer = setTimeout(async () => {
    try {
      await fetch(`/api/songs/${currentSong.song_id}/update`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ bars: currentSong.bars })
      });
      if (saveInd) {
        saveInd.textContent = "✓ Saved to disk";
        saveInd.className = "save-indicator saved";
      }
      if (saveStat) saveStat.textContent = "✓ All changes saved to disk";
    } catch(e) {
      if (saveInd) {
        saveInd.textContent = "⚠ Save error";
        saveInd.className = "save-indicator saving";
      }
    }
  }, 500);
}

// Editor Mode State ('drag' is now the default)
let editorMode = 'drag';

const modeTextBtn = document.getElementById('mode-text-btn');
const modeDragBtn = document.getElementById('mode-drag-btn');
const modeInstruction = document.getElementById('mode-instruction');

if (modeInstruction) {
  modeInstruction.textContent = "✋ Word Shift Mode: Drag any word to move it and subsequent words. Double-click any bar to replay from it.";
}

if (modeTextBtn && modeDragBtn) {
  modeTextBtn.addEventListener('click', () => {
    editorMode = 'text';
    modeTextBtn.classList.add('active');
    modeDragBtn.classList.remove('active');
    if (modeInstruction) {
      modeInstruction.textContent = "💡 Text Mode: Click and edit lyrics directly inline as text.";
    }
    renderInteractiveChart();
  });

  modeDragBtn.addEventListener('click', () => {
    editorMode = 'drag';
    modeDragBtn.classList.add('active');
    modeTextBtn.classList.remove('active');
    if (modeInstruction) {
      modeInstruction.textContent = "✋ Word Shift Mode: Drag any word to move it and all subsequent words in that phrase to another bar.";
    }
    renderInteractiveChart();
  });
}

// Global Drag State for Word Shift
let currentDragState = null;

// Helper: Builds compacted display units that collapse redundant/empty intermediate bars
function getDisplayUnits() {
  const bars = currentSong?.bars || [];
  if (!bars.length) return [];

  const displayUnits = [];
  let currentGroup = null;
  let lastHeldChord = null;

  bars.forEach((bar, bIdx) => {
    // Determine if this bar introduces any new/distinct chord
    const barChords = bar.chords || [];
    const newChords = [];
    barChords.forEach(c => {
      if (c && c !== lastHeldChord) {
        newChords.push(c);
        lastHeldChord = c;
      }
    });

    const hasNewChord = newChords.length > 0;
    const hasLyrics = Boolean(bar.lyrics && bar.lyrics.trim());

    // Start a new display group if:
    // 1. It's the very first bar
    // 2. Or this bar introduces a new chord change
    // 3. Or this bar has its own lyrics
    if (!currentGroup || hasNewChord || hasLyrics) {
      if (currentGroup) {
        displayUnits.push(currentGroup);
      }
      currentGroup = {
        primaryBarIdx: bIdx,
        start: bar.start,
        end: bar.end,
        chords: newChords,
        chordEvents: bar.chord_events ? [...bar.chord_events] : [],
        lyrics: bar.lyrics || '',
        coveredBarIndices: [bIdx]
      };
    } else {
      // Sustained continuation of previous chord with no new lyrics:
      // Merge silently into the current group!
      currentGroup.end = bar.end;
      currentGroup.coveredBarIndices.push(bIdx);
      if (bar.chord_events && bar.chord_events.length) {
        currentGroup.chordEvents = (currentGroup.chordEvents || []).concat(bar.chord_events);
      }
    }
  });

  if (currentGroup) {
    displayUnits.push(currentGroup);
  }

  return displayUnits;
}

// Helper: Extracts or synthesizes precise chord events for a display unit
function getUnitChordEvents(unitData) {
  if (unitData.chordEvents && unitData.chordEvents.length) {
    return unitData.chordEvents;
  }
  if (!unitData.chords || !unitData.chords.length) return [];
  const dur = Math.max(0.1, unitData.end - unitData.start);
  const step = dur / unitData.chords.length;
  return unitData.chords.map((chord, idx) => ({
    chord: chord,
    start: Number((unitData.start + idx * step).toFixed(2)),
    end: Number((unitData.start + (idx + 1) * step).toFixed(2)),
    real_start: Number((unitData.start + idx * step).toFixed(2)),
    real_end: Number((unitData.start + (idx + 1) * step).toFixed(2))
  }));
}

// Helper: Creates an interactive, timestamped chord pill
function createChordPill(cEvent) {
  const pill = document.createElement('span');
  pill.className = 'ug-chord-pill';
  const displayChord = formatChordAccidental(cEvent.chord);
  pill.textContent = displayChord;
  const rStart = cEvent.real_start !== undefined ? cEvent.real_start : cEvent.start;
  const rEnd = cEvent.real_end !== undefined ? cEvent.real_end : cEvent.end;
  pill.dataset.realStart = rStart;
  pill.dataset.realEnd = rEnd;
  pill.title = `${displayChord} (${formatTime(rStart)}) • Click to seek`;
  pill.addEventListener('click', (e) => {
    e.stopPropagation();
    seekTo(rStart);
  });
  return pill;
}

function chunkUnitsIntoPhrases(units, lineInfo) {
  const barLineId = lineInfo?.barLineId || {};
  const hasLineMap = Object.keys(barLineId).length > 0;
  if (!hasLineMap) {
    return chunkUnitsIntoPhrasesHeuristic(units);
  }
  const phrases = [];
  let currentPhrase = [];
  let currentLineId = null;

  const flush = () => {
    if (currentPhrase.length) {
      phrases.push({ units: currentPhrase });
      currentPhrase = [];
    }
    currentLineId = null;
  };

  for (let i = 0; i < units.length; i++) {
    const u = units[i];
    const hasLyric = Boolean((u.lyrics || '').trim());
    if (hasLyric) {
      const lineId = barLineId[u.primaryBarIdx];
      if (lineId !== undefined) {
        if (currentPhrase.length && currentLineId !== null && currentLineId !== lineId) flush();
        if (currentPhrase.length && currentLineId === null) flush();
        currentLineId = lineId;
        currentPhrase.push(u);
        continue;
      }
    }
    // Chord-only unit or unmapped lyric unit: use compact grouping
    if (hasLyric) {
      if (currentPhrase.length && currentLineId === null) {
        // continue heuristic group
      } else if (currentPhrase.length) {
        flush();
      }
      currentPhrase.push(u);
      const nextHasLyric = (i + 1 < units.length) && Boolean((units[i + 1].lyrics || '').trim());
      const totalLen = currentPhrase.reduce((acc, unit) => acc + (unit.lyrics || '').trim().length, 0);
      if (currentPhrase.length >= 3 || totalLen >= 40 || /[.!?,;:]$/.test((u.lyrics || '').trim()) || !nextHasLyric) {
        flush();
      }
      continue;
    }
    if (currentLineId !== null) flush();
    currentPhrase.push(u);
    const nextHasLyric = (i + 1 < units.length) && Boolean((units[i + 1].lyrics || '').trim());
    if (currentPhrase.length >= 4 || nextHasLyric) flush();
  }
  flush();
  return phrases;
}

function chunkUnitsIntoPhrasesHeuristic(units) {
  const phrases = [];
  let currentPhrase = [];

  for (let i = 0; i < units.length; i++) {
    const u = units[i];
    const lyric = (u.lyrics || '').trim();
    const hasLyric = Boolean(lyric);

    currentPhrase.push(u);

    let shouldBreak = false;
    if (!hasLyric) {
      const nextHasLyric = (i + 1 < units.length) && Boolean((units[i + 1].lyrics || '').trim());
      if (currentPhrase.length >= 4 || nextHasLyric) shouldBreak = true;
    } else {
      const totalLen = currentPhrase.reduce((acc, unit) => acc + (unit.lyrics || '').trim().length, 0);
      const lastText = lyric;
      const nextHasLyric = (i + 1 < units.length) && Boolean((units[i + 1].lyrics || '').trim());
      if (currentPhrase.length >= 3 || totalLen >= 40 || /[.!?,;:]$/.test(lastText) || !nextHasLyric) {
        shouldBreak = true;
      }
    }

    if (shouldBreak) {
      phrases.push({ units: currentPhrase });
      currentPhrase = [];
    }
  }

  if (currentPhrase.length) {
    phrases.push({ units: currentPhrase });
  }

  return phrases;
}

function renderInteractiveChart() {
  barsChart.innerHTML = '';
  const bars = currentSong.bars || [];
  const meta = currentSong.metadata || {};

  const units = getDisplayUnits();
  if (!units.length) return;

  const lineInfo = buildLyricLineGroups(bars, currentSong);
  const phrases = chunkUnitsIntoPhrases(units, lineInfo);
  let prevPhrase = null;

  phrases.forEach((phrase, pIdx) => {
    const chunkUnits = phrase.units;

    // Skip chunk if completely devoid of both chords and lyrics
    const hasLyrics = chunkUnits.some(u => (u.lyrics || '').trim().length > 0);
    const hasChords = chunkUnits.some(u => u.chords && u.chords.length > 0);
    if (!hasLyrics && !hasChords) return;

    // Natural lyrical paragraph / timing gap matching Sheet mode
    if (prevPhrase) {
      const prevHasLyrics = prevPhrase.units.some(u => (u.lyrics || '').trim().length > 0);
      const prevEnd = prevPhrase.units[prevPhrase.units.length - 1].end || 0;
      const currStart = chunkUnits[0].start || 0;
      const prevBarIdx = prevPhrase.units[prevPhrase.units.length - 1].primaryBarIdx || 0;
      const currBarIdx = chunkUnits[0].primaryBarIdx || 0;

      const isTypeChange = (prevHasLyrics !== hasLyrics);
      const isGap = (currBarIdx - prevBarIdx > 1) || (currStart - prevEnd >= 2.5);
      if (isTypeChange || isGap) {
        const gapEl = document.createElement('div');
        gapEl.className = 'ug-phrase-gap';
        barsChart.appendChild(gapEl);
      }
    }

    const phraseBlock = document.createElement('div');
    phraseBlock.className = 'ug-phrase-block';
    phraseBlock.id = `line-${pIdx}`;
    phraseBlock.dataset.start = chunkUnits[0].start;
    phraseBlock.dataset.end = chunkUnits[chunkUnits.length - 1].end;

    const unitsRow = document.createElement('div');
    unitsRow.className = 'ug-units-row';

    chunkUnits.forEach((unitData, uLocalIdx) => {
      const unit = document.createElement('div');
      unit.className = 'ug-unit';
      const primaryBarIdx = unitData.primaryBarIdx;
      unit.id = `unit-${primaryBarIdx}`;
      unit.dataset.primaryBarIdx = primaryBarIdx;
      unit.dataset.coveredBars = JSON.stringify(unitData.coveredBarIndices);
      unit.dataset.time = unitData.start;
      unit.dataset.endTime = unitData.end;

      let chordEvents = getUnitChordEvents(unitData);
      const words = (unitData.lyrics || '').trim().split(/\s+/).filter(Boolean);
      // Show the chord still ringing at the start of a lyric line when the first bar has no new chord
      if ((!chordEvents || !chordEvents.length) && words.length && uLocalIdx === 0) {
        let heldChord = null;
        for (let bi = primaryBarIdx - 1; bi >= 0; bi--) {
          const bc = bars[bi] && bars[bi].chords;
          if (bc && bc.length) {
            heldChord = bc[bc.length - 1];
            break;
          }
        }
        if (heldChord) {
          chordEvents = [{
            chord: heldChord,
            start: unitData.start,
            end: unitData.end,
            real_start: unitData.start,
            real_end: unitData.end,
          }];
        }
      }

      // --- RENDER LYRICS: TEXT MODE VS DRAG / SHIFT MODE ---
      if (editorMode === 'text') {
        // Mode 1: Classic Text Input
        const chordLine = document.createElement('div');
        chordLine.className = 'ug-chord-line';
        if (chordEvents.length > 0) {
          chordEvents.forEach(ce => {
            chordLine.appendChild(createChordPill(ce));
          });
        }
        unit.appendChild(chordLine);

        const lyricInput = document.createElement('input');
        lyricInput.type = 'text';
        lyricInput.className = 'ug-lyric-input';
        lyricInput.placeholder = '...';
        lyricInput.value = unitData.lyrics || '';
        lyricInput.dataset.barIdx = primaryBarIdx;

        const updateInputWidth = () => {
          const textLen = (lyricInput.value || lyricInput.placeholder || '').length;
          const chordLen = (unitData.chords || []).join('   ').length;
          const charWidth = Math.max(textLen, chordLen, 3);
          lyricInput.style.width = `${charWidth + 2}ch`;
        };
        updateInputWidth();

        lyricInput.addEventListener('input', (e) => {
          bars[primaryBarIdx].lyrics = e.target.value;
          unitData.lyrics = e.target.value;
          updateInputWidth();
          updateTextOutputs();
          triggerAutoSave();
        });

        unit.appendChild(lyricInput);

        unit.addEventListener('click', (e) => {
          if (e.target !== lyricInput && !e.target.closest('.ug-chord-pill')) {
            seekTo(unitData.start);
          }
        });

      } else {
        // Mode 2: Word Chip / Shift Mode (drag a word & its trailing tail)
        if (words.length === 0) {
          // If no words in unit: render chord line above empty dropzone
          if (chordEvents.length > 0) {
            const chordLine = document.createElement('div');
            chordLine.className = 'ug-chord-line';
            chordEvents.forEach(ce => {
              chordLine.appendChild(createChordPill(ce));
            });
            unit.appendChild(chordLine);
          }

          const wordsWrapper = document.createElement('div');
          wordsWrapper.className = 'ug-words-wrapper';
          const emptyPlaceholder = document.createElement('span');
          emptyPlaceholder.className = 'ug-empty-dropzone';
          emptyPlaceholder.textContent = 'drop here';
          wordsWrapper.appendChild(emptyPlaceholder);
          unit.appendChild(wordsWrapper);
        } else {
          // Has words! Map chord events to word columns
          const wordsWrapper = document.createElement('div');
          wordsWrapper.className = 'ug-words-wrapper';

          // Map each chord event to the word index it coincides with
          const wordChordMap = {};
          if (chordEvents.length > 0) {
            const unitDur = Math.max(0.1, unitData.end - unitData.start);
            chordEvents.forEach(cEvent => {
              const cTime = cEvent.real_start !== undefined ? cEvent.real_start : cEvent.start;
              const relTime = Math.max(0, cTime - unitData.start);
              const frac = Math.min(0.999, relTime / unitDur);
              const targetWordIdx = Math.floor(frac * words.length);
              if (!wordChordMap[targetWordIdx]) {
                wordChordMap[targetWordIdx] = [];
              }
              wordChordMap[targetWordIdx].push(cEvent);
            });
          }

          words.forEach((word, wordIndex) => {
            const wordCol = document.createElement('div');
            wordCol.className = 'ug-word-col';

            // Only add chord slot if this unit has any chords
            if (chordEvents.length > 0) {
              const chordSlot = document.createElement('div');
              chordSlot.className = 'ug-chord-slot';
              const assignedChords = wordChordMap[wordIndex];
              if (assignedChords && assignedChords.length > 0) {
                assignedChords.forEach(ce => {
                  chordSlot.appendChild(createChordPill(ce));
                });
              }
              wordCol.appendChild(chordSlot);
            }

            const wordEl = document.createElement('span');
            wordEl.className = 'ug-word-pill';
            wordEl.draggable = true;
            wordEl.textContent = word;
            wordEl.title = `Drag to move "${word}" and trailing words. Double-click to replay bar.`;

            // Drag Start
            wordEl.addEventListener('dragstart', (e) => {
              currentDragState = {
                sourceBarIndex: primaryBarIdx,
                wordIndex: wordIndex,
                movingWords: words.slice(wordIndex)
              };

              wordEl.classList.add('dragging-lead');
              // Highlight trailing words in this unit
              const parentUnit = wordEl.closest('.ug-unit');
              if (parentUnit) {
                const pills = parentUnit.querySelectorAll('.ug-word-pill');
                pills.forEach((p, idx) => {
                  if (idx > wordIndex) p.classList.add('dragging-tail');
                });
              }

              e.dataTransfer.effectAllowed = 'move';
              e.dataTransfer.setData('text/plain', currentDragState.movingWords.join(' '));
            });

            // Drag End
            wordEl.addEventListener('dragend', () => {
              document.querySelectorAll('.ug-word-pill').forEach(p => {
                p.classList.remove('dragging-lead', 'dragging-tail', 'drop-before', 'drop-after');
              });
              document.querySelectorAll('.ug-unit').forEach(u => {
                u.classList.remove('drop-target');
              });
              currentDragState = null;
            });

            // Target word dragover to allow insertion before or after specific word
            wordEl.addEventListener('dragover', (e) => {
              if (!currentDragState) return;
              e.preventDefault();
              e.stopPropagation();
              e.dataTransfer.dropEffect = 'move';

              const rect = wordEl.getBoundingClientRect();
              const isLeftHalf = (e.clientX - rect.left) < (rect.width / 2);
              if (isLeftHalf) {
                wordEl.classList.add('drop-before');
                wordEl.classList.remove('drop-after');
              } else {
                wordEl.classList.add('drop-after');
                wordEl.classList.remove('drop-before');
              }
            });

            wordEl.addEventListener('dragleave', () => {
              wordEl.classList.remove('drop-before', 'drop-after');
            });

            // Drop directly on or between words
            wordEl.addEventListener('drop', (e) => {
              if (!currentDragState) return;
              e.preventDefault();
              e.stopPropagation();

              const rect = wordEl.getBoundingClientRect();
              const insertBefore = (e.clientX - rect.left) < (rect.width / 2);
              wordEl.classList.remove('drop-before', 'drop-after');

              const sourceIdx = currentDragState.sourceBarIndex;
              const targetIdx = primaryBarIdx;
              const movingWords = currentDragState.movingWords;
              const sourceWordIdx = currentDragState.wordIndex;

              const sourceBar = bars[sourceIdx];
              const targetBar = bars[targetIdx];
              if (!sourceBar || !targetBar) return;

              let insertIdx = insertBefore ? wordIndex : wordIndex + 1;

              // If moving within the exact same unit
              if (sourceIdx === targetIdx) {
                const curWords = (sourceBar.lyrics || '').trim().split(/\s+/).filter(Boolean);
                if (insertIdx > sourceWordIdx) {
                  insertIdx = Math.max(0, insertIdx - movingWords.length);
                }
                const remainingWords = curWords.filter((_, idx) => idx < sourceWordIdx);
                remainingWords.splice(insertIdx, 0, ...movingWords);
                sourceBar.lyrics = remainingWords.join(' ');
              } else {
                // Moving across different units
                const sWords = (sourceBar.lyrics || '').trim().split(/\s+/).filter(Boolean);
                sourceBar.lyrics = sWords.slice(0, sourceWordIdx).join(' ');

                const tWords = (targetBar.lyrics || '').trim().split(/\s+/).filter(Boolean);
                tWords.splice(insertIdx, 0, ...movingWords);
                targetBar.lyrics = tWords.join(' ');
              }

              renderInteractiveChart();
              updateTextOutputs();
              triggerAutoSave();
            });

            wordCol.appendChild(wordEl);
            wordsWrapper.appendChild(wordCol);
          });

          unit.appendChild(wordsWrapper);
        }

        // Allow Unit background / dropzone to receive drop (appends to end)
        unit.addEventListener('dragover', (e) => {
          if (!currentDragState) return;
          e.preventDefault();
          e.dataTransfer.dropEffect = 'move';
          unit.classList.add('drop-target');
        });

        unit.addEventListener('dragleave', (e) => {
          if (!unit.contains(e.relatedTarget)) {
            unit.classList.remove('drop-target');
          }
        });

        unit.addEventListener('drop', (e) => {
          e.preventDefault();
          unit.classList.remove('drop-target');
          if (!currentDragState) return;

          const sourceIdx = currentDragState.sourceBarIndex;
          const targetIdx = primaryBarIdx;
          const movingWords = currentDragState.movingWords;

          if (sourceIdx === targetIdx) return;

          const sourceBar = bars[sourceIdx];
          const targetBar = bars[targetIdx];
          if (!sourceBar || !targetBar) return;

          const sourceWords = (sourceBar.lyrics || '').trim().split(/\s+/).filter(Boolean);
          sourceBar.lyrics = sourceWords.slice(0, currentDragState.wordIndex).join(' ');

          const targetWords = (targetBar.lyrics || '').trim().split(/\s+/).filter(Boolean);
          targetBar.lyrics = targetWords.concat(movingWords).join(' ');

          renderInteractiveChart();
          updateTextOutputs();
          triggerAutoSave();
        });

        // Click to seek in Drag mode too
        unit.addEventListener('click', (e) => {
          if (!e.target.closest('.ug-chord-pill')) {
            seekTo(unitData.start);
          }
        });
      }

      // Universal Double-click listener: Replay instantly from this unit!
      unit.addEventListener('dblclick', (e) => {
        e.preventDefault();
        playFromTime(unitData.start);
      });

      unitsRow.appendChild(unit);
    });

    phraseBlock.appendChild(unitsRow);
    barsChart.appendChild(phraseBlock);
    prevPhrase = phrase;
  });
}

function autoResizeTextarea(el) {
  if (!el) return;
  el.style.height = 'auto';
  el.style.height = Math.max(450, el.scrollHeight + 30) + 'px';
}

// ==========================================
// Lyric-line grouping for Sheet / PDF / Canvas
// ==========================================
function _cleanLyricLineForDisplay(raw) {
  let s = String(raw || '').trim();
  if (!s) return '';
  if (/^\[[A-Za-z]+:.*\]$/.test(s)) return '';
  s = s.replace(/^\[\d+:\d+(?:\.\d+)?\]\s*/, '');
  s = s.replace(/<\d+:\d+(?:\.\d+)?>/g, '');
  s = s.replace(/^[vV]\d+:\s*/, '');
  return s.trim();
}

function _splitLyricDisplayWords(text) {
  return String(text || '').trim().split(/\s+/).filter(Boolean);
}

function _normalizeLyricToken(word) {
  return String(word || '').toLowerCase().replace(/[^\p{L}\p{N}]+/gu, '');
}

function _getLrcTimedLines(song) {
  const entries = [];
  String((song && song.lrc_lyrics) || '').split(/\r?\n/).forEach(raw => {
    const m = raw.trim().match(/^\[(\d+):(\d+(?:\.\d+)?)\](.*)$/);
    if (!m) return;
    const text = _cleanLyricLineForDisplay(m[3]);
    if (!text) return;
    entries.push({
      time: parseInt(m[1], 10) * 60 + parseFloat(m[2]),
      norm: _normalizeLyricToken(text),
    });
  });
  return entries;
}

function _getTranscriptLineCandidates(song) {
  const result = [];
  const seen = new Set();
  const lrcTimedLines = _getLrcTimedLines(song);
  const sources = [song && song.full_transcript, song && song.lrc_lyrics];
  for (const src of sources) {
    if (!src || !String(src).trim() || seen.has(src)) continue;
    seen.add(src);
    const lines = [];
    String(src).split(/\r?\n/).forEach(raw => {
      const tm = raw.trim().match(/^\[(\d+):(\d+(?:\.\d+)?)\]/);
      const text = _cleanLyricLineForDisplay(raw);
      if (!text) return;
      const words = _splitLyricDisplayWords(text);
      if (words.length) {
        lines.push({
          text,
          words,
          time: tm ? parseInt(tm[1], 10) * 60 + parseFloat(tm[2]) : null,
        });
      }
    });
    // full_transcript has no timestamps; match its lines to LRC timestamps in order
    let lrcCursor = 0;
    lines.forEach(ln => {
      if (ln.time !== null || !lrcTimedLines.length) return;
      const norm = _normalizeLyricToken(ln.text);
      if (!norm) return;
      for (let j = lrcCursor; j < lrcTimedLines.length; j++) {
        if (lrcTimedLines[j].norm === norm) {
          ln.time = lrcTimedLines[j].time;
          lrcCursor = j + 1;
          break;
        }
      }
    });
    if (lines.length) result.push(lines);
  }
  return result;
}

function _chordEventTime(ev) {
  return ev.real_start !== undefined ? ev.real_start : ev.start;
}

function getBarChordEvents(b) {
  const chords = (b && b.chords) || [];
  if (!chords.length) return [];
  const bStart = b.start || 0;
  const bEnd = b.end || (bStart + 2.0);
  const step = Math.max(0.1, bEnd - bStart) / chords.length;
  const events = Array.isArray(b.chord_events) && b.chord_events.length === chords.length
    ? [...b.chord_events].sort((a, b) => _chordEventTime(a) - _chordEventTime(b))
    : null;
  return chords.map((c, idx) => {
    const ev = events ? events[idx] : null;
    return {
      chord: (ev && ev.chord) || c,
      start: Number((ev ? _chordEventTime(ev) : (bStart + idx * step)).toFixed(2)),
      end: Number((ev
        ? (ev.real_end !== undefined ? ev.real_end : ev.end)
        : (bStart + (idx + 1) * step)).toFixed(2)),
    };
  });
}

function buildLyricLineGroups(bars, song) {
  const result = { groups: [], barLineId: {} };
  if (!Array.isArray(bars) || !bars.length) return result;
  const barTokens = [];
  bars.forEach((bar, bIdx) => {
    _splitLyricDisplayWords(bar.lyrics).forEach(word => {
      barTokens.push({ barIndex: bIdx, word, norm: _normalizeLyricToken(word) });
    });
  });
  if (!barTokens.length) return result;

  for (const lines of _getTranscriptLineCandidates(song)) {
    const flat = [];
    lines.forEach((ln, li) => ln.words.forEach(w => flat.push({ norm: _normalizeLyricToken(w), lineIndex: li })));
    if (flat.length !== barTokens.length) continue;
    let same = 0;
    for (let i = 0; i < flat.length; i++) {
      if (flat[i].norm && flat[i].norm === barTokens[i].norm) same++;
    }
    if (same / Math.max(1, flat.length) < 0.6) continue;

    const groups = [];
    let pos = 0;
    lines.forEach((ln, li) => {
      const take = barTokens.slice(pos, pos + ln.words.length);
      pos += ln.words.length;
      if (!take.length) return;
      const fragments = [];
      let cur = null;
      take.forEach(tok => {
        if (!cur || cur.barIndex !== tok.barIndex) {
          cur = { barIndex: tok.barIndex, words: [], lineIndex: li };
          fragments.push(cur);
        }
        cur.words.push(tok.word);
      });
      fragments.forEach(f => { f.text = f.words.join(' '); });
      groups.push({
        lineIndex: li,
        fragments,
        start: bars[fragments[0].barIndex].start || 0,
        end: bars[fragments[fragments.length - 1].barIndex].end || 0,
        lineStart: Number.isFinite(ln.time) ? ln.time : null,
      });
    });
    const barLineId = {};
    groups.forEach(g => g.fragments.forEach(f => {
      if (barLineId[f.barIndex] === undefined) barLineId[f.barIndex] = g.lineIndex;
    }));
    result.groups = groups;
    result.barLineId = barLineId;
    return result;
  }
  return result;
}

function _buildFallbackSheetRows(bars) {
  const rows = [];
  const chordBuf = [];
  const flushChords = () => {
    if (!chordBuf.length) return;
    for (let i = 0; i < chordBuf.length; i += 6) {
      const slice = chordBuf.slice(i, i + 6);
      rows.push({
        type: 'chords',
        bars: slice.map(item => item.bar),
        start: slice[0].bar.start || 0,
        end: slice[slice.length - 1].bar.end || 0,
        firstBarIdx: slice[0].idx,
        lastBarIdx: slice[slice.length - 1].idx,
      });
    }
    chordBuf.length = 0;
  };
  const flushLyric = () => { if (curRow) { rows.push(curRow); curRow = null; } };
  let curRow = null;
  for (let idx = 0; idx < bars.length; idx++) {
    const bar = bars[idx];
    const lyricText = (bar.lyrics || '').trim();
    const hasLyrics = Boolean(lyricText);
    const hasChords = Boolean(bar.chords && bar.chords.length);
    if (!hasLyrics && !hasChords) continue;
    if (!hasLyrics) {
      flushLyric();
      chordBuf.push({ bar, idx });
      continue;
    }
    flushChords();
    const gap = curRow ? (Number(bar.start || 0) - Number(curRow.end || 0)) : Infinity;
    const prevText = curRow ? curRow.fragments.map(f => f.text).join(' ') : '';
    const tooLong = prevText.length + 1 + lyricText.length > 60;
    const boundary = !curRow || gap >= 1.0 || /[.!?]["')\]]?$/.test(prevText.trim()) || tooLong || (idx - curRow.lastBarIdx > 1);
    if (boundary) {
      flushLyric();
      curRow = {
        type: 'lyric',
        fragments: [],
        start: bar.start || 0,
        end: bar.end || 0,
        firstBarIdx: idx,
        lastBarIdx: idx,
      };
    }
    curRow.fragments.push({
      barIndex: idx,
      bar,
      text: lyricText,
      lineIndex: null,
      useBarChords: hasChords,
      heldChord: null,
    });
    curRow.end = bar.end || curRow.end;
    curRow.lastBarIdx = idx;
  }
  flushLyric();
  flushChords();
  return rows;
}

function buildSheetDisplayRows(bars, song) {
  const lineInfo = buildLyricLineGroups(bars, song);
  if (!lineInfo.groups.length) return _buildFallbackSheetRows(bars);

  const heldThroughBar = [];
  let held = null;
  bars.forEach((bar, idx) => {
    const events = getBarChordEvents(bar);
    if (events.length) {
      const last = events[events.length - 1];
      held = { chord: last.chord, start: last.start, end: last.end };
    }
    heldThroughBar[idx] = held;
  });

  const claimed = new Set();
  const lineRows = [];
  const rowByLine = new Map();
  lineInfo.groups.forEach(group => {
    const row = {
      type: 'lyric',
      lineIndex: group.lineIndex,
      fragments: [],
      start: group.start,
      end: group.end,
      lineStart: group.lineStart,
      firstBarIdx: group.fragments[0].barIndex,
      lastBarIdx: group.fragments[group.fragments.length - 1].barIndex,
    };
    group.fragments.forEach(f => {
      const bar = bars[f.barIndex];
      const frag = {
        barIndex: f.barIndex,
        bar,
        text: f.text,
        lineIndex: group.lineIndex,
        useBarChords: false,
        heldChord: null,
      };
      if (!claimed.has(f.barIndex) && bar.chords && bar.chords.length) {
        claimed.add(f.barIndex);
        frag.useBarChords = true;
      }
      row.fragments.push(frag);
    });
    const firstFrag = row.fragments[0];
    if (firstFrag && !firstFrag.useBarChords) {
      const hc = heldThroughBar[firstFrag.barIndex];
      if (hc) {
        firstFrag.heldChord = hc.chord;
        // Anchor a held marker to the start of the lyric line it is drawn on,
        // so clicking it seeks to that line and highlighting stays in visual order.
        const lineStart = Number.isFinite(row.lineStart) ? row.lineStart : (firstFrag.bar.start || 0);
        firstFrag.heldChordStart = Number(Math.max(hc.start, lineStart).toFixed(2));
        firstFrag.heldChordEnd = hc.end;
      }
    }
    lineRows.push(row);
    rowByLine.set(group.lineIndex, row);
  });

  // Chord-only bars strictly inside a lyric line span become chord fragments on that line
  const barHasFrag = new Set();
  lineRows.forEach(row => row.fragments.forEach(f => barHasFrag.add(f.barIndex)));
  lineRows.forEach(row => {
    for (let bi = row.firstBarIdx + 1; bi < row.lastBarIdx; bi++) {
      if (barHasFrag.has(bi)) continue;
      const bar = bars[bi];
      if (!bar || (bar.lyrics || '').trim()) continue;
      if (!(bar.chords && bar.chords.length)) continue;
      row.fragments.push({
        barIndex: bi,
        bar,
        text: '',
        lineIndex: row.lineIndex,
        useBarChords: true,
        heldChord: null,
      });
      barHasFrag.add(bi);
      claimed.add(bi);
    }
    row.fragments.sort((a, b) => a.barIndex - b.barIndex);
  });

  const fragmentsByBar = new Map();
  lineRows.forEach(row => row.fragments.forEach(frag => {
    if (!fragmentsByBar.has(frag.barIndex)) fragmentsByBar.set(frag.barIndex, []);
    fragmentsByBar.get(frag.barIndex).push(frag);
  }));

  const rows = [];
  const chordBuf = [];
  const flushChords = () => {
    if (!chordBuf.length) return;
    for (let i = 0; i < chordBuf.length; i += 6) {
      const slice = chordBuf.slice(i, i + 6);
      rows.push({
        type: 'chords',
        bars: slice.map(item => item.bar),
        start: slice[0].bar.start || 0,
        end: slice[slice.length - 1].bar.end || 0,
        firstBarIdx: slice[0].idx,
        lastBarIdx: slice[slice.length - 1].idx,
      });
    }
    chordBuf.length = 0;
  };
  const emittedLines = new Set();
  let activeLine = null;
  for (let idx = 0; idx < bars.length; idx++) {
    const bar = bars[idx];
    const frags = fragmentsByBar.get(idx) || [];
    if (frags.length) {
      for (const frag of frags) {
        const li = frag.lineIndex;
        if (li === activeLine) continue;
        flushChords();
        const row = rowByLine.get(li);
        if (row && !emittedLines.has(li)) {
          rows.push(row);
          emittedLines.add(li);
        }
        activeLine = li;
      }
    } else if (bar.chords && bar.chords.length && !(bar.lyrics || '').trim()) {
      chordBuf.push({ bar, idx });
    }
  }
  flushChords();
  return rows;
}

function chunkBarsForUG(bars) {
  const phrases = [];
  let currentPhrase = [];

  for (let i = 0; i < bars.length; i++) {
    const bar = bars[i];
    const lyric = (bar.lyrics || '').trim();
    const hasLyric = Boolean(lyric);

    currentPhrase.push(bar);

    let shouldBreak = false;
    if (!hasLyric) {
      const nextHasLyric = (i + 1 < bars.length) && Boolean((bars[i + 1].lyrics || '').trim());
      if (currentPhrase.length >= 4 || nextHasLyric) shouldBreak = true;
    } else {
      const totalLen = currentPhrase.reduce((acc, b) => acc + (b.lyrics || '').trim().length, 0);
      const lastText = lyric;
      // Natural phrase break: 2 bars, or ~42 characters, or sentence punctuation
      if (currentPhrase.length >= 2 || totalLen >= 42 || /[.!?,;:]$/.test(lastText)) {
        shouldBreak = true;
      }
    }

    if (shouldBreak) {
      phrases.push({ bars: currentPhrase });
      currentPhrase = [];
    }
  }

  if (currentPhrase.length) {
    phrases.push({ bars: currentPhrase });
  }

  return phrases;
}

function updateTextOutputs() {
  if (!currentSong) return;
  const bars = currentSong.bars || [];
  const meta = currentSong.metadata || {};
  const songTitle = meta.title || currentSong.filename || 'Untitled';
  const songArtist = meta.artist || 'Unknown Artist';

  // Update Clean View Link URLs
  const cleanUrl = `/songs/${currentSong.song_id}/chart`;
  const btnClean1 = document.getElementById('btn-open-clean-sheet');
  const btnClean2 = document.getElementById('btn-open-clean-sheet-header');
  const btnClean3 = document.getElementById('btn-open-clean-sheet-action');
  if (btnClean1) btnClean1.href = cleanUrl;
  if (btnClean2) btnClean2.href = cleanUrl;
  if (btnClean3) btnClean3.href = cleanUrl;

  // 1. Authentic Ultimate Guitar Plain Text Format (with natural 2-bar line wrapping)
  const displayKey = formatChordAccidental(currentSong.key || 'D');
  let ugText = `${songTitle} - Chords\nby ${songArtist}\nKey: ${displayKey}\n\n`;

  // Group bars using reconstructed original lyric lines (from full_transcript/LRC)
  // so multiple short bars form one readable lyric line with inline chord changes.
  const sheetRows = buildSheetDisplayRows(bars, currentSong);
  const renderedRows = [];

  // Detect chorus/verse transitions from repeated LRC lines (pure formatting)
  const sectionBreakTimes = (() => {
    const lrc = currentSong.lrc_lyrics || '';
    const tsRe = /^\[(\d+):(\d+(?:\.\d+)?)\](.*)$/;
    const entries = [];
    lrc.split('\n').forEach(ln => {
      const m = ln.trim().match(tsRe);
      if (!m) return;
      const t = parseInt(m[1], 10) * 60 + parseFloat(m[2]);
      const txt = (m[3] || '').trim();
      if (!txt || /^(ar|ti|al|by|length):/i.test(txt)) return;
      const norm = txt.toLowerCase().replace(/[^a-z0-9\s]+/g, '').trim();
      if (norm.split(/\s+/).length >= 3) entries.push([t, norm]);
    });
    if (entries.length < 6) return [];
    const freq = {};
    entries.forEach(([, n]) => { freq[n] = (freq[n] || 0) + 1; });
    const isRep = entries.map(([, n]) => freq[n] >= 2);
    const out = [];
    for (let i = 1; i < entries.length; i++) {
      if (isRep[i] !== isRep[i - 1]) out.push(entries[i][0]);
    }
    return out;
  })();
  const usedSectionBreaks = new Set();

  function getBarChordPillsHtml(b) {
    const events = getBarChordEvents(b);
    if (!events.length) return '&nbsp;';
    return events.map(ev => {
      const chordName = ev.chord;
      const formatted = formatChordAccidental(chordName);
      const cStart = ev.start;
      const cEnd = ev.end;
      return `<span class="sheet-chord-pill" data-real-start="${cStart}" data-real-end="${cEnd}" data-orig-chord="${escapeHtml(chordName)}" title="${escapeHtml(formatted)} (${formatTime(cStart)}) • Click to seek">${escapeHtml(formatted)}</span>`;
    }).join('');
  }

  function getHeldChordPillHtml(chordName, b, startOverride, endOverride) {
    const formatted = formatChordAccidental(chordName);
    const cStart = Number((startOverride !== undefined && startOverride !== null
      ? startOverride : (b.start || 0)).toFixed(2));
    const cEnd = Number((endOverride !== undefined && endOverride !== null
      ? endOverride : (b.end || ((b.start || 0) + 2.0))).toFixed(2));
    return `<span class="sheet-chord-pill" data-real-start="${cStart}" data-real-end="${cEnd}" data-orig-chord="${escapeHtml(chordName)}" title="${escapeHtml(formatted)} (${formatTime(cStart)}) • Click to seek">${escapeHtml(formatted)}</span>`;
  }

  let prevRow = null;
  for (const row of sheetRows) {
    const rowHasLyrics = row.type === 'lyric';
    if (prevRow) {
      const prevHasLyrics = prevRow.type === 'lyric';
      const prevEnd = prevRow.end || 0;
      const currStart = row.start || 0;
      const prevBarIdx = prevRow.lastBarIdx ?? 0;
      const currBarIdx = row.firstBarIdx ?? 0;
      const isTypeChange = (prevHasLyrics !== rowHasLyrics);
      const isGap = (currBarIdx - prevBarIdx > 1) || (currStart - prevEnd >= 2.5);
      const currEnd = row.end || currStart;
      let isSectionBreak = false;
      if (rowHasLyrics) {
        for (let bi = 0; bi < sectionBreakTimes.length; bi++) {
          const bt = sectionBreakTimes[bi];
          if (!usedSectionBreaks.has(bi) && bt >= currStart - 1.5 && bt <= currEnd + 0.5) {
            usedSectionBreaks.add(bi);
            isSectionBreak = true;
            break;
          }
        }
      }
      if (isTypeChange || isGap || isSectionBreak) {
        ugText += '\n';
        renderedRows.push('<div class="rendered-phrase-gap"></div>');
      }
    }

    if (!rowHasLyrics) {
      const chList = row.bars.filter(b => b.chords && b.chords.length).map(b => b.chords.map(c => formatChordAccidental(c)).join(' '));
      if (chList.length) {
        ugText += chList.join('  ') + '\n';
        const chordItems = [];
        for (const b of row.bars) {
          if (!b.chords || !b.chords.length) continue;
          const pillsHtml = getBarChordPillsHtml(b);
          const firstEvent = getBarChordEvents(b)[0];
          chordItems.push(`
            <div class="rendered-chord-word rendered-chord-only-item" data-start="${firstEvent ? firstEvent.start : (b.start || 0)}" data-end="${b.end || 0}" title="Bar ${(b.index ?? '')} • Click to seek">
              <div class="rendered-chord-slot">${pillsHtml}</div>
              <div class="rendered-lyric-slot">&nbsp;</div>
            </div>
          `);
        }
        if (chordItems.length) {
          renderedRows.push(`<div class="rendered-phrase-line rendered-chord-only-line">${chordItems.join('')}</div>`);
        }
      }
    } else {
      const chordChars = [];
      const lyricChars = [];
      const wordPairs = [];

      for (const frag of row.fragments) {
        const b = frag.bar;
        const ly = frag.text || '';
        let chordLabels = [];
        let pillsHtml = '&nbsp;';
        let pairStart = b.start || 0;
        if (frag.useBarChords) {
          const barEvents = getBarChordEvents(b);
          chordLabels = barEvents.map(ev => formatChordAccidental(ev.chord));
          if (barEvents.length) pairStart = barEvents[0].start;
          pillsHtml = getBarChordPillsHtml(b);
        } else if (frag.heldChord) {
          chordLabels = [formatChordAccidental(frag.heldChord)];
          if (frag.heldChordStart !== undefined) pairStart = frag.heldChordStart;
          pillsHtml = getHeldChordPillHtml(frag.heldChord, b, frag.heldChordStart, frag.heldChordEnd);
        }
        const ch = chordLabels.join(' ');

        let startCol = lyricChars.length;
        if (startCol > 0 && lyricChars[lyricChars.length - 1] !== ' ') {
          lyricChars.push(' ');
          startCol++;
        }

        while (chordChars.length < startCol) {
          chordChars.push(' ');
        }

        if (ch) {
          for (const c of ch) chordChars.push(c);
        }
        for (const c of ly) lyricChars.push(c);

        // HTML word pair that wraps together naturally with individual acoustic chord pills
        const lyHtml = ly ? escapeHtml(ly) : '&nbsp;';
        wordPairs.push(`
          <div class="rendered-chord-word" data-start="${pairStart}" data-end="${b.end || 0}">
            <div class="rendered-chord-slot">${pillsHtml}</div>
            <div class="rendered-lyric-slot">${lyHtml}</div>
          </div>
        `);
      }

      const chordStr = chordChars.join('').trimEnd();
      const lyricStr = lyricChars.join('').trimEnd();
      if (chordStr) ugText += chordStr + '\n';
      if (lyricStr) ugText += lyricStr + '\n';

      renderedRows.push(`<div class="rendered-phrase-line">${wordPairs.join('')}</div>`);
    }

    prevRow = row;
  }

  // Populate Rendered Sheet
  const sheetRendered = document.getElementById('sheet-preview-rendered');
  if (sheetRendered) {
    sheetRendered.innerHTML = `
      <div style="border-bottom: 1px solid var(--border); padding-bottom: 1rem; margin-bottom: 1.5rem;">
        <h2 style="margin: 0 0 0.35rem; font-size: 1.6rem; color: var(--text);">${escapeHtml(songTitle)}</h2>
        <div style="color: var(--text-muted); font-size: 1rem; margin-bottom: 0.75rem;">by ${escapeHtml(songArtist)}</div>
        <div style="display: flex; gap: 0.5rem; flex-wrap: wrap;">
          <span class="badge-mini key-badge" style="cursor: pointer;" title="Click to toggle Flats (♭) / Sharps (♯)">Key: ${escapeHtml(formatChordAccidental(currentSong.key || '--'))}</span>
        </div>
      </div>
      <div>${renderedRows.join('')}</div>
    `;

    // Click on key badge toggles flats / sharps
    const sheetKeyBadge = sheetRendered.querySelector('.key-badge');
    if (sheetKeyBadge) {
      sheetKeyBadge.addEventListener('click', toggleAccidentalMode);
    }

    // Click on any word pair seeks audio & plays
    sheetRendered.querySelectorAll('.rendered-chord-word').forEach(pair => {
      pair.addEventListener('click', () => {
        const st = parseFloat(pair.dataset.start);
        if (!isNaN(st)) {
          playFromTime(st);
        }
      });
    });

    // Click directly on individual chord pill seeks to that specific chord!
    sheetRendered.querySelectorAll('.sheet-chord-pill').forEach(pill => {
      pill.addEventListener('click', (e) => {
        e.stopPropagation();
        const st = parseFloat(pill.dataset.realStart);
        if (!isNaN(st)) {
          playFromTime(st);
        }
      });
    });
  }

  // 2. ChordPro Format
  let chordProText = `{title: ${meta.title || currentSong.filename || 'Song'}}\n{key: ${formatChordAccidental(currentSong.key || '')}}\n{tempo: ${currentSong.bpm || ''}}\n\n`;
  for (const bar of bars) {
    const chordTag = bar.chords && bar.chords.length ? bar.chords.map(c => `[${formatChordAccidental(c)}]`).join(' ') : '';
    const lyricStr = bar.lyrics ? bar.lyrics.trim() : '';
    if (chordTag || lyricStr) {
      chordProText += `${chordTag} ${lyricStr} `;
    }
    if (bar.index % 4 === 0 && (chordTag || lyricStr)) {
      chordProText += '\n';
    }
  }

  textOutput.dataset.ug = ugText.trim();
  textOutput.dataset.chordpro = chordProText.trim();
  textOutput.value = textOutput.dataset.ug || '';

  const chordProOutput = document.getElementById('chordpro-output');
  if (chordProOutput) {
    chordProOutput.value = textOutput.dataset.chordpro || '';
    autoResizeTextarea(chordProOutput);
  }
  autoResizeTextarea(textOutput);
}

// Save Now buttons
btnSaveLyrics?.addEventListener('click', () => {
  if (!currentSong || !currentSong.song_id) return;
  triggerAutoSave();
});
document.getElementById('btn-save-lyrics-header')?.addEventListener('click', () => {
  if (!currentSong || !currentSong.song_id) return;
  triggerAutoSave();
});

// --- Metadata Editing ---
btnEditMetadata?.addEventListener('click', () => {
  if (!currentSong || !currentSong.song_id) return;
  const meta = currentSong.metadata || {};
  editMetaTitle.value = meta.title || currentSong.filename || '';
  editMetaArtist.value = (meta.artist && meta.artist !== 'Unknown Artist') ? meta.artist : '';
  editMetaAlbum.value = (meta.album && meta.album !== 'Unknown Album') ? meta.album : '';
  editMetaStatus.style.display = 'none';
  editMetadataModal.style.display = 'flex';
  editMetaTitle.focus();
});

document.getElementById('meta-title')?.addEventListener('click', () => btnEditMetadata?.click());
document.getElementById('meta-artist')?.addEventListener('click', () => btnEditMetadata?.click());

closeMetadataModalBtn?.addEventListener('click', () => {
  editMetadataModal.style.display = 'none';
});

cancelMetadataModalBtn?.addEventListener('click', () => {
  editMetadataModal.style.display = 'none';
});

saveMetadataModalBtn?.addEventListener('click', async () => {
  if (!currentSong || !currentSong.song_id) return;

  const newTitle = editMetaTitle.value.trim() || currentSong.filename || 'Untitled';
  const newArtist = editMetaArtist.value.trim() || 'Unknown Artist';
  const newAlbum = editMetaAlbum.value.trim();

  saveMetadataModalBtn.disabled = true;
  saveMetadataModalBtn.innerHTML = '<span>⏳</span> <span>Saving...</span>';

  try {
    const res = await fetch(`/api/songs/${currentSong.song_id}/update_metadata`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ title: newTitle, artist: newArtist, album: newAlbum })
    });

    if (!res.ok) {
      const err = await res.json();
      throw new Error(err.detail || err.error || 'Failed to update metadata');
    }

    const updated = await res.json();
    currentSong.metadata = updated.metadata || {};
    if (!currentSong.metadata.title) currentSong.metadata.title = newTitle;
    if (!currentSong.metadata.artist) currentSong.metadata.artist = newArtist;
    if (newAlbum) currentSong.metadata.album = newAlbum;

    // Update Header DOM
    document.getElementById('meta-title').textContent = newTitle;
    document.getElementById('meta-artist').textContent = newArtist;
    const albumEl = document.getElementById('meta-album');
    const dotEl = document.getElementById('meta-album-dot');
    if (newAlbum) {
      albumEl.textContent = newAlbum;
      albumEl.style.display = 'inline';
      if (dotEl) dotEl.style.display = 'inline';
    } else {
      albumEl.style.display = 'none';
      if (dotEl) dotEl.style.display = 'none';
    }

    // Update Library Songs list
    const libItem = librarySongs.find(s => s.song_id === currentSong.song_id);
    if (libItem) {
      libItem.title = newTitle;
      libItem.artist = newArtist;
      libItem.album = newAlbum;
      applyLibraryFilters();
    }

    const saveInd = document.getElementById('save-indicator');
    if (saveInd) {
      saveInd.textContent = "✓ Song info updated";
      saveInd.className = "save-indicator saved";
    }

    editMetadataModal.style.display = 'none';
  } catch (err) {
    console.error('Metadata update error:', err);
    editMetaStatus.style.display = 'block';
    editMetaStatus.style.background = 'rgba(239, 68, 68, 0.15)';
    editMetaStatus.style.color = '#fca5a5';
    editMetaStatus.textContent = '⚠ ' + err.message;
  } finally {
    saveMetadataModalBtn.disabled = false;
    saveMetadataModalBtn.innerHTML = '<span>💾</span> <span>Save Information</span>';
  }
});

// --- Lyrics Search & Sync / Manual Editor ---
function updateLyricsLineCount() {
  if (!searchLyricTextarea || !searchLyricLineCount) return;
  const val = searchLyricTextarea.value.trim();
  if (!val) {
    searchLyricLineCount.textContent = '0 lines';
    return;
  }
  const lines = val.split('\n').filter(l => l.trim().length > 0);
  searchLyricLineCount.textContent = `${lines.length} lines`;
}

searchLyricTextarea?.addEventListener('input', updateLyricsLineCount);

// Open Search & Edit Lyrics Modal
btnFetchSyncedlyrics.addEventListener('click', () => {
  if (!currentSong || !currentSong.song_id) return;
  const meta = currentSong.metadata || {};
  searchLyricTitle.value = meta.title || currentSong.filename || '';
  searchLyricArtist.value = (meta.artist && meta.artist !== 'Unknown Artist') ? meta.artist : '';
  searchLyricQuery.value = '';
  searchLyricStatus.style.display = 'none';

  // Pre-fill existing lyrics if any
  const existingLyrics = currentSong.lrc_lyrics || currentSong.full_transcript || '';
  searchLyricTextarea.value = existingLyrics;
  updateLyricsLineCount();

  lyricsSearchModal.style.display = 'flex';
  searchLyricTitle.focus();
});

closeSearchModalBtn?.addEventListener('click', () => {
  lyricsSearchModal.style.display = 'none';
});

cancelSearchModalBtn?.addEventListener('click', () => {
  lyricsSearchModal.style.display = 'none';
});

// Search Online (without auto-closing or mutating until user clicks Apply)
submitSearchLyricsBtn?.addEventListener('click', async () => {
  if (!currentSong || !currentSong.song_id) return;

  const title = searchLyricTitle.value.trim();
  const artist = searchLyricArtist.value.trim();
  const query = searchLyricQuery.value.trim();

  submitSearchLyricsBtn.disabled = true;
  searchSubmitIcon.textContent = '⏳';
  searchSubmitText.textContent = 'Searching...';
  searchLyricStatus.style.display = 'block';
  searchLyricStatus.style.background = 'rgba(59, 130, 246, 0.15)';
  searchLyricStatus.style.color = '#93c5fd';
  searchLyricStatus.textContent = '⏳ Querying LRCLIB, NetEase, Musixmatch...';

  try {
    const res = await fetch(`/api/songs/${currentSong.song_id}/search_lyrics`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ title, artist, query })
    });

    if (!res.ok) {
      const err = await res.json();
      throw new Error(err.detail || err.error || 'Failed to find lyrics');
    }

    const resData = await res.json();
    searchLyricTextarea.value = resData.lyrics || '';
    updateLyricsLineCount();
    if (typeof detectModalLyricsFormat === 'function') detectModalLyricsFormat();

    searchLyricStatus.style.background = 'rgba(16, 185, 129, 0.15)';
    searchLyricStatus.style.color = '#6ee7b7';
    searchLyricStatus.innerHTML = `✓ Found <strong>${resData.total_lines}</strong> synced lines! You can review or edit below, then click <strong>"Apply & Sync to Music"</strong>.`;
  } catch (err) {
    console.error('Fetch synced lyrics failed:', err);
    searchLyricStatus.style.background = 'rgba(239, 68, 68, 0.15)';
    searchLyricStatus.style.color = '#fca5a5';
    searchLyricStatus.textContent = '⚠ ' + err.message;
  } finally {
    submitSearchLyricsBtn.disabled = false;
    searchSubmitIcon.textContent = '🔍';
    searchSubmitText.textContent = 'Search Online';
  }
});

// Apply & Sync to Music (from textarea: synced LRC or manual demo lyrics)
applySearchLyricsBtn?.addEventListener('click', async () => {
  if (!currentSong || !currentSong.song_id) return;

  const text = searchLyricTextarea.value.trim();
  if (!text) {
    searchLyricStatus.style.display = 'block';
    searchLyricStatus.style.background = 'rgba(245, 158, 11, 0.15)';
    searchLyricStatus.style.color = '#fcd34d';
    searchLyricStatus.textContent = '⚠ Please search online or enter lyrics in the box before applying.';
    return;
  }

  applySearchLyricsBtn.disabled = true;
  applyLyricsIcon.textContent = '⏳';
  applyLyricsText.textContent = 'Syncing...';
  searchLyricStatus.style.display = 'block';
  searchLyricStatus.style.background = 'rgba(59, 130, 246, 0.15)';
  searchLyricStatus.style.color = '#93c5fd';
  searchLyricStatus.textContent = '⏳ Slotting lyrics into musical bars...';

  const saveInd = document.getElementById('save-indicator');
  if (saveInd) {
    saveInd.textContent = "⏳ Syncing lyrics...";
    saveInd.className = "save-indicator saving";
  }

  try {
    const res = await fetch(`/api/songs/${currentSong.song_id}/apply_lyrics`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ lyrics: text, source: 'editor' })
    });

    if (!res.ok) {
      const err = await res.json();
      throw new Error(err.detail || err.error || 'Failed to apply lyrics');
    }

    const resData = await res.json();
    const updatedSong = resData.song;
    currentSong.bars = updatedSong.bars;
    currentSong.lrc_lyrics = updatedSong.lrc_lyrics;
    currentSong.full_transcript = updatedSong.full_transcript;
    currentSong.lyrics_source = updatedSong.lyrics_source;

    // Refresh display
    renderInteractiveChart();
    updateTextOutputs();

    if (saveInd) {
      saveInd.textContent = `✓ Lyrics synced (${resData.total_bars_with_lyrics || 0} bars)`;
      saveInd.className = "save-indicator saved";
    }
    const saveStat = document.getElementById('save-status');
    if (saveStat) {
      saveStat.textContent = `✓ Lyrics synced across ${resData.total_bars_with_lyrics || 0} bars`;
    }

    // Update library item badge if needed
    const libItem = librarySongs.find(s => s.song_id === currentSong.song_id);
    if (libItem) {
      libItem.has_lyrics = true;
      applyLibraryFilters();
    }

    lyricsSearchModal.style.display = 'none';
  } catch (err) {
    console.error('Apply lyrics failed:', err);
    searchLyricStatus.style.background = 'rgba(239, 68, 68, 0.15)';
    searchLyricStatus.style.color = '#fca5a5';
    searchLyricStatus.textContent = '⚠ ' + err.message;
    if (saveInd) {
      saveInd.textContent = "⚠ Lyrics sync failed";
      saveInd.className = "save-indicator saving";
    }
  } finally {
    applySearchLyricsBtn.disabled = false;
    applyLyricsIcon.textContent = '💾';
    applyLyricsText.textContent = 'Apply & Sync to Music';
  }
});

// --- Timing Nudge & Snap to Playhead ---
function shiftLyricsTiming(seconds) {
  if (!searchLyricTextarea) return;
  const text = searchLyricTextarea.value;
  if (!text) return;

  const lrcRegex = /\[(\d{1,2}):(\d{2})(?:\.(\d{1,3}))?\]/g;
  let matchesCount = 0;

  const shifted = text.replace(lrcRegex, (match, minStr, secStr, fracStr) => {
    matchesCount++;
    const m = parseInt(minStr, 10);
    const s = parseInt(secStr, 10);
    const ms = fracStr ? parseFloat('0.' + fracStr) : 0;
    let totalSec = m * 60 + s + ms + seconds;
    if (totalSec < 0) totalSec = 0;

    const newM = Math.floor(totalSec / 60);
    const remSec = totalSec - newM * 60;
    const newS = Math.floor(remSec);
    const newFrac = Math.round((remSec - newS) * 100);

    const padM = String(newM).padStart(2, '0');
    const padS = String(newS).padStart(2, '0');
    const padFrac = String(newFrac).padStart(2, '0');

    return `[${padM}:${padS}.${padFrac}]`;
  });

  if (matchesCount === 0) {
    searchLyricStatus.style.display = 'block';
    searchLyricStatus.style.background = 'rgba(245, 158, 11, 0.15)';
    searchLyricStatus.style.color = '#fcd34d';
    searchLyricStatus.textContent = 'ℹ Timing shift applies to timestamped [mm:ss.xx] lines.';
    return;
  }

  searchLyricTextarea.value = shifted;
  searchLyricStatus.style.display = 'block';
  searchLyricStatus.style.background = 'rgba(59, 130, 246, 0.15)';
  searchLyricStatus.style.color = '#93c5fd';
  const sign = seconds > 0 ? `+${seconds.toFixed(2)}s` : `${seconds.toFixed(2)}s`;
  searchLyricStatus.textContent = `⏱️ Shifted ${matchesCount} timestamps by ${sign}. Click "Apply & Sync to Music" to update the chart.`;
}

document.getElementById('shift-lyrics-minus-2')?.addEventListener('click', () => shiftLyricsTiming(-2.0));
document.getElementById('shift-lyrics-minus-half')?.addEventListener('click', () => shiftLyricsTiming(-0.5));
document.getElementById('shift-lyrics-plus-half')?.addEventListener('click', () => shiftLyricsTiming(0.5));
document.getElementById('shift-lyrics-plus-2')?.addEventListener('click', () => shiftLyricsTiming(2.0));

document.getElementById('btn-snap-playhead')?.addEventListener('click', () => {
  if (!nativeAudio || !searchLyricTextarea) return;
  const text = searchLyricTextarea.value;
  if (!text) return;

  const match = /\[(\d{1,2}):(\d{2})(?:\.(\d{1,3}))?\]/.exec(text);
  if (!match) {
    searchLyricStatus.style.display = 'block';
    searchLyricStatus.style.background = 'rgba(245, 158, 11, 0.15)';
    searchLyricStatus.style.color = '#fcd34d';
    searchLyricStatus.textContent = 'ℹ No [mm:ss.xx] timestamp found to snap.';
    return;
  }

  const m = parseInt(match[1], 10);
  const s = parseInt(match[2], 10);
  const ms = match[3] ? parseFloat('0.' + match[3]) : 0;
  const firstTimestamp = m * 60 + s + ms;

  const currentPlayTime = nativeAudio.currentTime || 0;
  const delta = currentPlayTime - firstTimestamp;

  shiftLyricsTiming(delta);
  searchLyricStatus.innerHTML = `🎯 Snapped line 1 to playhead <strong>(${formatTime(currentPlayTime)})</strong>! All lines shifted by <strong>${delta > 0 ? '+' : ''}${delta.toFixed(2)}s</strong>. Click "Apply & Sync to Music" to update.`;
});

function appConfirm({ title = 'Confirm', message = '', okText = 'Continue', cancelText = 'Cancel', danger = false } = {}) {
  return new Promise((resolve) => {
    const modal = document.getElementById('app-confirm-modal');
    const titleEl = document.getElementById('app-confirm-title');
    const msgEl = document.getElementById('app-confirm-message');
    const okBtn = document.getElementById('app-confirm-ok');
    const cancelBtn = document.getElementById('app-confirm-cancel');
    if (!modal || !titleEl || !msgEl || !okBtn || !cancelBtn) {
      resolve(true);
      return;
    }
    titleEl.textContent = title;
    msgEl.textContent = message;
    okBtn.textContent = okText;
    cancelBtn.textContent = cancelText;
    okBtn.classList.toggle('is-danger', Boolean(danger));
    modal.style.display = 'flex';
    okBtn.focus();

    const cleanup = (result) => {
      modal.style.display = 'none';
      okBtn.removeEventListener('click', onOk);
      cancelBtn.removeEventListener('click', onCancel);
      modal.removeEventListener('click', onBackdrop);
      document.removeEventListener('keydown', onKey);
      resolve(result);
    };
    const onOk = () => cleanup(true);
    const onCancel = () => cleanup(false);
    const onBackdrop = (e) => { if (e.target === modal) cleanup(false); };
    const onKey = (e) => {
      if (e.key === 'Escape') { e.preventDefault(); cleanup(false); }
      else if (e.key === 'Enter') { e.preventDefault(); cleanup(true); }
    };
    okBtn.addEventListener('click', onOk);
    cancelBtn.addEventListener('click', onCancel);
    modal.addEventListener('click', onBackdrop);
    document.addEventListener('keydown', onKey);
  });
}

// --- Delete Song Functionality ---
async function deleteSong(songId, songTitle) {
  if (!songId) return;
  const s = librarySongs.find(x => x.song_id === songId);
  const name = songTitle || (s ? (s.title || s.filename) : 'this song');

  const ok = await appConfirm({
    title: 'Delete Song',
    message: `Permanently delete "${name}" from your library?\n\nThis will remove the chord analysis and audio file from disk.`,
    okText: 'Delete',
    danger: true,
  });
  if (!ok) return;

  try {
    const res = await fetch(`/api/songs/${songId}`, { method: 'DELETE' });
    if (!res.ok) {
      const err = await res.json();
      throw new Error(err.detail || 'Delete failed');
    }

    // Remove from in-memory array
    librarySongs = librarySongs.filter(x => x.song_id !== songId);
    updateFilterCounts();
    applyLibraryFilters();

    // If currently open song was deleted:
    if (currentSong && currentSong.song_id === songId) {
      if (librarySongs.length > 0) {
        loadCachedSongById(librarySongs[0].song_id);
      } else {
        playerSection.style.display = 'none';
        currentSong = null;
      }
    }

    const saveInd = document.getElementById('save-indicator');
    if (saveInd) {
      saveInd.textContent = "✓ Song deleted";
      saveInd.className = "save-indicator saved";
      setTimeout(() => {
        saveInd.textContent = "✓ Saved to disk";
      }, 3000);
    }
  } catch (err) {
    alert(`Failed to delete song: ${err.message}`);
  }
}

document.getElementById('btn-delete-song')?.addEventListener('click', () => {
  if (!currentSong || !currentSong.song_id) return;
  deleteSong(currentSong.song_id, currentSong.metadata?.title || currentSong.filename);
});

// Neural Acoustic Alignment with MMS_FA (tap-friendly popover on tablets & desktop)
async function runLrcAnchoredNeuralAlign() {
  if (!currentSong || !currentSong.song_id) return;

  const originalIcon = neuralAlignIcon.textContent;
  const originalText = neuralAlignBtnText.textContent;
  btnNeuralAlign.disabled = true;
  neuralAlignIcon.textContent = '⏳';
  neuralAlignBtnText.textContent = 'Aligning...';

  const saveInd = document.getElementById('save-indicator');
  const saveStat = document.getElementById('save-status');

  try {
    const res = await fetch(`/api/songs/${currentSong.song_id}/neural_align?stream=true`, {
      method: 'POST'
    });
    if (!res.ok) {
      const err = await res.json();
      throw new Error(err.detail || err.error || 'Failed to neurally align lyrics');
    }

    const reader = res.body.getReader();
    const decoder = new TextDecoder();
    let buffer = '';
    let updatedSong = null;

    while (true) {
      const { done, value } = await reader.read();
      if (done) break;
      buffer += decoder.decode(value, { stream: true });
      const lines = buffer.split('\n');
      buffer = lines.pop();

      for (const line of lines) {
        if (!line.trim()) continue;
        try {
          const item = JSON.parse(line);
          if (item.phase === 'model' || item.phase === 'audio') {
            if (saveInd) {
              saveInd.textContent = `⏳ ${item.message}`;
              saveInd.className = "save-indicator saving";
            }
            neuralAlignBtnText.textContent = item.phase === 'model' ? 'Loading AI...' : 'Decoding...';
            showTaskBanner(item.message || (item.phase === 'model' ? 'Loading MMS_FA model…' : 'Decoding audio…'), item.phase === 'model' ? 10 : 20, 'progress');
          } else if (item.phase === 'aligning') {
            const shortLine = item.line.length > 36 ? item.line.substring(0, 36) + '…' : item.line;
            if (saveInd) {
              saveInd.textContent = `⏳ ${item.pct}% [${item.current}/${item.total}]: "${shortLine}"`;
              saveInd.className = "save-indicator saving";
            }
            if (saveStat) {
              saveStat.textContent = `Aligning line ${item.current}/${item.total} (${item.pct}%)`;
            }
            neuralAlignBtnText.textContent = `${item.pct}% (${item.current}/${item.total})`;
            showTaskBanner(`Aligning lyrics — ${item.pct}% (${item.current}/${item.total}): "${shortLine}"`, item.pct, 'progress');
          } else if (item.phase === 'slotting') {
            if (saveInd) {
              saveInd.textContent = `⏳ ${item.message}`;
            }
            neuralAlignBtnText.textContent = 'Snapping...';
            showTaskBanner(item.message || 'Snapping words into chord bars…', 95, 'progress');
          } else if (item.phase === 'done') {
            updatedSong = item.song;
            showTaskBanner('✓ LRC alignment complete!', 100, 'ready');
            setTimeout(() => {
              if (!currentStemStatus?.in_progress) hideTaskBanner();
            }, 3500);
          } else if (item.phase === 'error') {
            showTaskBanner(`Alignment failed: ${item.error || 'Alignment error'}`, 100, 'error');
            throw new Error(item.error || 'Alignment error');
          }
        } catch (e) {
          if (e.message && e.message.includes('Alignment error')) throw e;
        }
      }
    }

    if (updatedSong) {
      currentSong = updatedSong;
      renderInteractiveChart();
      updateTextOutputs();
      updateHeaderAlignButton(updatedSong);
      updateAlignStatusDetail();
    }

    if (saveInd) {
      saveInd.textContent = "✓ Neural alignment saved";
      saveInd.className = "save-indicator saved";
    }
    const saveStatEl = document.getElementById('save-status');
    if (saveStatEl) {
      saveStatEl.textContent = "✓ Acoustic forced alignment complete (MMS AI)";
    }

    neuralAlignIcon.textContent = '✅';
    neuralAlignBtnText.textContent = 'Aligned!';
    setTimeout(() => {
      updateHeaderAlignButton(currentSong);
      btnNeuralAlign.disabled = false;
    }, 2000);
  } catch (err) {
    console.error('Neural alignment error:', err);
    alert('Neural alignment error: ' + err.message);
    if (saveInd) {
      saveInd.textContent = "⚠ Alignment failed";
      saveInd.className = "save-indicator saving";
    }
    neuralAlignIcon.textContent = originalIcon;
    neuralAlignBtnText.textContent = originalText;
    btnNeuralAlign.disabled = false;
  }
}

const alignMenuDropdown = document.getElementById('align-menu-dropdown');
const alignStatusDetail = document.getElementById('align-status-detail');

function _inferActiveLyricVersion(song) {
  if (!song) return 'heuristic';
  if (['lrc', 'deep', 'asr_0.6b', 'asr_1.7b', 'asr'].includes(song.active_lyric_version)) {
    return song.active_lyric_version;
  }
  const m = String(song.lyrics_align_method || '');
  if (m.includes('1.7b')) return 'asr_1.7b';
  if (m.includes('0.6b')) return 'asr_0.6b';
  if (m.includes('asr') || m.includes('qwen')) return 'asr_0.6b';
  if (m.includes('global_mms') || m.includes('deep')) return 'deep';
  if (m.includes('lrc_heuristic') || m.includes('heuristic')) return 'heuristic';
  if (m.includes('lrc_mms')) return 'lrc';
  if (song.lyrics_neural_aligned) return 'lrc';
  return 'heuristic';
}

function _lyricVersionLabel(key) {
  return {
    lrc: 'LRC-Anchored Align',
    deep: 'Deep Align (Ignore LRC)',
    'asr_0.6b': 'Offline Transcribe (0.6B) + Align',
    'asr_1.7b': 'Offline Transcribe (1.7B) + Align',
    asr: 'Offline Transcribe + Align',
  }[key] || key;
}

async function switchLyricVersion(versionKey) {
  if (!currentSong?.song_id) return;
  try {
    const res = await fetch(`/api/songs/${encodeURIComponent(currentSong.song_id)}/switch_lyric_version`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ version: versionKey }),
    });
    if (!res.ok) {
      const err = await res.json().catch(() => ({}));
      throw new Error(err.detail || 'Could not switch lyric version');
    }
    const updated = await res.json();
    currentSong = updated;
    if (typeof renderInteractiveChart === 'function') renderInteractiveChart();
    if (typeof updateTextOutputs === 'function') updateTextOutputs();
    updateHeaderAlignButton(updated);
    updateAlignStatusDetail();
    showTaskBanner(`✓ Switched to ${_lyricVersionLabel(versionKey)}`, 100, 'ready');
    setTimeout(() => { if (!currentStemStatus?.in_progress) hideTaskBanner(); }, 2500);
  } catch (err) {
    showTaskBanner(`Switch failed: ${err.message}`, 100, 'error');
  }
}

function startAsrAndAlignJob(modelKey) {
  if (!currentSong?.song_id) return;
  const sel = document.getElementById('asr-model-select');
  if (sel) sel.value = modelKey;
  if (typeof triggerBackgroundAsr === 'function') {
    triggerBackgroundAsr(modelKey);
  }
}

function updateAlignStatusDetail() {
  if (!alignStatusDetail || !currentSong) return;
  const method = String(currentSong.lyrics_align_method || '');
  const hasVox = Boolean(currentStemStatus && currentStemStatus.available);
  const hasLyrics = songHasAnyLyrics(currentSong);
  const activeVer = hasLyrics ? _inferActiveLyricVersion(currentSong) : null;
  const versions = currentSong.lyric_versions || {};

  let statusLine = 'No lyrics aligned yet';
  if (method.includes('1.7b')) statusLine = 'Offline Transcribe (1.7B) + Align';
  else if (method.includes('0.6b') || method.includes('qwen')) statusLine = 'Offline Transcribe (0.6B) + Align';
  else if (method === 'global_mms_vocals') statusLine = '🎯 Deep Align (MMS_FA · vocals stem)';
  else if (method === 'global_mms') statusLine = '🎯 Deep Align (MMS_FA · full mix)';
  else if (currentSong.lyrics_neural_aligned) statusLine = '🧠 LRC-Anchored Align (MMS_FA)';
  else if (currentSong.lyrics_aligned) statusLine = '♪ Heuristic LRC timestamps (MMS not run)';
  const stemLine = hasVox ? 'Stems: Ready (vocals.opus)' : 'Stems: Not separated (using full mix)';
  alignStatusDetail.innerHTML = `<strong style="color: var(--text-main);">${statusLine}</strong><br>${stemLine}`;

  const listEl = document.getElementById('align-versions-list');
  if (!listEl) return;

  const primaryDefs = [
    {
      key: 'lrc',
      title: '🧠 LRC-Anchored Align',
      desc: 'Best when online/embedded LRC timestamps are mostly in sync. Runs Meta MMS_FA to tighten every word to the music.',
      run: () => runLrcAnchoredNeuralAlign(),
    },
    {
      key: 'deep',
      title: '🎯 Deep Align (Ignore LRC)',
      desc: 'Ignores LRC timestamps completely. Use when lyrics are shifted, off-beat, or have missing gaps. Saved separately so you can compare.',
      run: () => document.getElementById('btn-deep-realign')?.click(),
    },
  ];

  listEl.innerHTML = '';
  primaryDefs.forEach(def => {
    const isActive = activeVer === def.key;
    const isSaved = isActive || Boolean(versions[def.key]);
    const card = document.createElement('div');
    card.className = 'align-ver-card' + (isActive ? ' is-active' : '');
    const badgeClass = isActive ? 'align-ver-badge is-active' : (isSaved ? 'align-ver-badge is-saved' : 'align-ver-badge');
    const badgeText = isActive ? '✓ Active' : (isSaved ? '✓ Saved' : 'Run');
    card.innerHTML = `
      <div class="align-ver-top">
        <span class="align-ver-title">${def.title}</span>
        <span class="align-ver-actions">
          <span class="${badgeClass}">${badgeText}</span>
        </span>
      </div>
      <div class="align-ver-desc">${def.desc}</div>
    `;
    card.addEventListener('click', (e) => {
      e.stopPropagation();
      alignMenuDropdown?.classList.remove('open');
      if (!isSaved) def.run();
      else if (!isActive) switchLyricVersion(def.key);
    });
    listEl.appendChild(card);
  });

  // 3rd card: Offline Transcribe + Auto-Align with 0.6B / 1.7B submenu
  const asr06Active = activeVer === 'asr_0.6b';
  const asr17Active = activeVer === 'asr_1.7b';
  const asr06Saved = asr06Active || Boolean(versions['asr_0.6b']);
  const asr17Saved = asr17Active || Boolean(versions['asr_1.7b']);
  const anyAsrActive = asr06Active || asr17Active;

  const asrCard = document.createElement('div');
  asrCard.className = 'align-ver-card' + (anyAsrActive ? ' is-active' : '');
  asrCard.style.cursor = 'default';
  asrCard.innerHTML = `
    <div class="align-ver-top">
      <span class="align-ver-title">Offline Transcribe + Align</span>
    </div>
    <div class="align-ver-desc">Runs Qwen3-ASR on isolated vocals in the background, romanizes Hindi to Hinglish, and auto-aligns to chords.</div>
    <div class="align-sub-row">
      <button type="button" class="align-sub-btn ${asr06Active ? 'is-active' : (asr06Saved ? 'is-saved' : '')}" data-asr-model="0.6b">
        <span>0.6B</span>
        <span>${asr06Active ? '✓ Active' : (asr06Saved ? '✓ Saved' : 'Run')}</span>
      </button>
      <button type="button" class="align-sub-btn ${asr17Active ? 'is-active' : (asr17Saved ? 'is-saved' : '')}" data-asr-model="1.7b">
        <span>1.7B</span>
        <span>${asr17Active ? '✓ Active' : (asr17Saved ? '✓ Saved' : 'Run')}</span>
      </button>
    </div>
  `;
  asrCard.querySelectorAll('.align-sub-btn').forEach(btn => {
    btn.addEventListener('click', (e) => {
      e.stopPropagation();
      const mk = btn.dataset.asrModel;
      const vkey = `asr_${mk}`;
      const isAct = activeVer === vkey;
      const isSav = isAct || Boolean(versions[vkey]);
      alignMenuDropdown?.classList.remove('open');
      if (isAct) return;
      if (isSav) switchLyricVersion(vkey);
      else startAsrAndAlignJob(mk);
    });
  });
  listEl.appendChild(asrCard);
}

btnNeuralAlign?.addEventListener('click', (e) => {
  e.stopPropagation();
  if (!currentSong) return;
  updateAlignStatusDetail();
  moreMenuDropdown?.classList.remove('open');
  alignMenuDropdown?.classList.toggle('open');
});
alignMenuDropdown?.addEventListener('click', (e) => {
  if (e.target.closest('.more-menu-item')) {
    alignMenuDropdown.classList.remove('open');
  }
});
document.addEventListener('click', (e) => {
  if (alignMenuDropdown?.classList.contains('open') && !e.target.closest('#align-menu-wrap')) {
    alignMenuDropdown.classList.remove('open');
  }
});
document.getElementById('btn-run-lrc-align')?.addEventListener('click', runLrcAnchoredNeuralAlign);
document.getElementById('btn-run-deep-align-from-pop')?.addEventListener('click', () => {
  document.getElementById('btn-deep-realign')?.click();
});
document.getElementById('btn-open-shift-from-pop')?.addEventListener('click', () => {
  document.getElementById('btn-shift-lyrics-open')?.click();
});

// Modal Open & Close Listeners
btnOpenAlignModal?.addEventListener('click', () => {
  if (!currentSong || !currentSong.song_id) return;
  // Pre-fill existing transcript if present
  if (currentSong.official_lyrics) {
    officialLyricsInput.value = currentSong.official_lyrics;
  }
  lyricsAlignModal.style.display = 'flex';
  officialLyricsInput.focus();
});

closeAlignModalBtn.addEventListener('click', () => {
  lyricsAlignModal.style.display = 'none';
});

cancelAlignBtn.addEventListener('click', () => {
  lyricsAlignModal.style.display = 'none';
});

// Submit Forced Alignment on Official Lyrics
let alignTimerInterval = null;
submitAlignBtn.addEventListener('click', async () => {
  if (!currentSong || !currentSong.song_id) return;

  const lyricsText = officialLyricsInput.value.trim();
  if (!lyricsText) {
    alert("Please enter or paste your lyrics first.");
    return;
  }

  const selectedLang = alignLangSelect.value === 'auto' ? null : alignLangSelect.value;
  submitAlignBtn.disabled = true;
  alignSubmitIcon.textContent = '⏳';
  alignSubmitText.textContent = 'Aligning to audio...';

  // Show live progress indicator
  const progressBox = document.getElementById('align-progress-box');
  const progressBar = document.getElementById('align-progress-bar');
  const timerDisplay = document.getElementById('align-timer-display');
  const statusTitle = document.getElementById('align-status-title');
  const statusDetail = document.getElementById('align-status-detail');

  progressBox.style.display = 'block';
  progressBar.style.width = '10%';
  let elapsed = 0;
  timerDisplay.textContent = '0s';

  clearInterval(alignTimerInterval);
  alignTimerInterval = setInterval(() => {
    elapsed += 1;
    timerDisplay.textContent = `${elapsed}s`;
  }, 1000);

  const saveInd = document.getElementById('save-indicator');
  if (saveInd) {
    saveInd.textContent = "⏳ Aligning lyrics...";
    saveInd.className = "save-indicator saving";
  }

  try {
    const res = await fetch(`/api/songs/${currentSong.song_id}/align_lyrics?stream=true`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        lyrics: lyricsText,
        language: selectedLang
      })
    });

    if (!res.ok) {
      const err = await res.json();
      throw new Error(err.detail || err.error || 'Forced alignment failed');
    }

    const reader = res.body.getReader();
    const decoder = new TextDecoder();
    let buffer = '';
    let updatedSong = null;

    while (true) {
      const { done, value } = await reader.read();
      if (done) break;
      buffer += decoder.decode(value, { stream: true });
      const lines = buffer.split('\n');
      buffer = lines.pop();

      for (const line of lines) {
        if (!line.trim()) continue;
        try {
          const item = JSON.parse(line);
          if (item.phase === 'model' || item.phase === 'audio') {
            statusTitle.textContent = item.message;
            statusDetail.textContent = "Initializing offline neural speech models...";
            progressBar.style.width = '12%';
          } else if (item.phase === 'aligning') {
            statusTitle.textContent = `Matching: Line ${item.current} of ${item.total} (${item.pct}%)`;
            statusDetail.textContent = `"${item.line}"`;
            progressBar.style.width = `${Math.max(12, item.pct)}%`;
          } else if (item.phase === 'slotting') {
            statusTitle.textContent = "✨ Snapping words to chord bars...";
            statusDetail.textContent = item.message;
            progressBar.style.width = '96%';
          } else if (item.phase === 'done') {
            updatedSong = item.song;
          } else if (item.phase === 'error') {
            throw new Error(item.error || 'Alignment error');
          }
        } catch (e) {
          if (e.message && e.message.includes('Alignment error')) throw e;
        }
      }
    }

    progressBar.style.width = '100%';
    statusTitle.textContent = "✅ Complete!";
    statusDetail.textContent = "Lyrics successfully aligned and saved.";

    if (updatedSong) {
      currentSong = updatedSong;
      renderInteractiveChart();
      updateTextOutputs();
    }

    setTimeout(() => {
      lyricsAlignModal.style.display = 'none';
      progressBox.style.display = 'none';
    }, 600);

    if (saveInd) {
      saveInd.textContent = "✓ Official lyrics aligned";
      saveInd.className = "save-indicator saved";
    }
    const saveStat = document.getElementById('save-status');
    if (saveStat) {
      saveStat.textContent = `✓ Official lyrics synchronized (${elapsed}s)`;
    }
  } catch (err) {
    console.error('Alignment failed:', err);
    alert('Forced alignment error: ' + err.message);
    if (saveInd) {
      saveInd.textContent = "⚠ Alignment failed";
      saveInd.className = "save-indicator saving";
    }
    progressBox.style.display = 'none';
  } finally {
    clearInterval(alignTimerInterval);
    submitAlignBtn.disabled = false;
    alignSubmitIcon.textContent = '🎯';
    alignSubmitText.textContent = 'Align to Music';
  }
});

// Unified 4-View Switcher (Canvas is Editor, Sheet is Viewer)
function switchMainView(mode, updateUrl = true) {
  currentActiveView = mode;
  ['tab-interactive', 'tab-sheet', 'tab-ug-text', 'tab-chordpro'].forEach(id => {
    document.getElementById(id)?.classList.remove('active');
  });
  ['view-interactive', 'view-sheet', 'view-text', 'view-chordpro'].forEach(id => {
    const el = document.getElementById(id);
    if (el) el.style.display = 'none';
  });

  const editorGroup = document.getElementById('editor-actions-group');
  const viewerGroup = document.getElementById('viewer-actions-group');
  const canvasActionRow = document.getElementById('canvas-action-row');
  if (canvasActionRow) canvasActionRow.style.display = (mode === 'interactive') ? 'flex' : 'none';

  if (mode === 'interactive') {
    document.getElementById('tab-interactive')?.classList.add('active');
    const v = document.getElementById('view-interactive');
    if (v) v.style.display = 'block';
    if (editorGroup) editorGroup.style.display = 'inline-flex';
    if (viewerGroup) viewerGroup.style.display = 'none';

    if (updateUrl && currentSong?.song_id) {
      history.pushState({ song_id: currentSong.song_id, view: 'canvas' }, '', `/songs/${currentSong.song_id}/canvas`);
    }
  } else if (mode === 'sheet') {
    document.getElementById('tab-sheet')?.classList.add('active');
    const v = document.getElementById('view-sheet');
    if (v) v.style.display = 'block';
    if (editorGroup) editorGroup.style.display = 'none';
    if (viewerGroup) viewerGroup.style.display = 'inline-flex';

    if (updateUrl && currentSong?.song_id) {
      history.pushState({ song_id: currentSong.song_id, view: 'chart' }, '', `/songs/${currentSong.song_id}/chart`);
    }
  } else if (mode === 'plain') {
    document.getElementById('tab-ug-text')?.classList.add('active');
    const v = document.getElementById('view-text');
    if (v) {
      v.style.display = 'block';
      textOutput.value = textOutput.dataset.ug || '';
      autoResizeTextarea(textOutput);
    }
    if (editorGroup) editorGroup.style.display = 'none';
    if (viewerGroup) viewerGroup.style.display = 'inline-flex';
  } else if (mode === 'chordpro') {
    document.getElementById('tab-chordpro')?.classList.add('active');
    const v = document.getElementById('view-chordpro');
    if (v) {
      v.style.display = 'block';
      const cpOut = document.getElementById('chordpro-output');
      if (cpOut) {
        cpOut.value = textOutput.dataset.chordpro || '';
        autoResizeTextarea(cpOut);
      }
    }
    if (editorGroup) editorGroup.style.display = 'none';
    if (viewerGroup) viewerGroup.style.display = 'inline-flex';
  }
}

document.getElementById('tab-interactive')?.addEventListener('click', () => switchMainView('interactive'));
document.getElementById('tab-sheet')?.addEventListener('click', () => switchMainView('sheet'));
document.getElementById('tab-ug-text')?.addEventListener('click', () => switchMainView('plain'));
document.getElementById('tab-chordpro')?.addEventListener('click', () => switchMainView('chordpro'));

// Transpose Controls
function updateTransposeUI() {
  const baseKey = currentSong?.key || '--';
  const newKey = transposeChord(baseKey, currentTranspose, currentAccidentalMode);
  const sign = currentTranspose > 0 ? '+' + currentTranspose : (currentTranspose < 0 ? currentTranspose : '0');
  const transLabel = document.getElementById('transpose-label');
  if (transLabel) transLabel.textContent = `Key: ${newKey} (${sign})`;
  const metaKey = document.getElementById('meta-key');
  if (metaKey) metaKey.textContent = newKey;
  updateTextOutputs();
  renderInteractiveChart();
}

document.getElementById('btn-transpose-up')?.addEventListener('click', () => {
  currentTranspose += 1;
  updateTransposeUI();
});
document.getElementById('btn-transpose-down')?.addEventListener('click', () => {
  currentTranspose -= 1;
  updateTransposeUI();
});
document.getElementById('btn-transpose-reset')?.addEventListener('click', () => {
  currentTranspose = 0;
  updateTransposeUI();
});

// Single-click 12-key Transpose Dropdown Picker
const keyPickerBtn = document.getElementById('transpose-label');
const keyPickerDropdown = document.getElementById('key-picker-dropdown');

function getRootIndex(chordStr) {
  if (!chordStr || chordStr === '--') return -1;
  const m = chordStr.match(/^([A-G][b#]?)/);
  if (!m) return -1;
  let r = m[1];
  if (FLAT_TO_SHARP[r]) r = FLAT_TO_SHARP[r];
  return SEMITONES_SHARP.indexOf(r);
}

function renderKeyPickerGrid() {
  if (!keyPickerDropdown) return;
  const baseKey = currentSong?.key || 'C';
  const origIdx = getRootIndex(baseKey);
  const scale = currentAccidentalMode === 'flat' ? SEMITONES_FLAT : SEMITONES_SHARP;
  const curIdx = origIdx >= 0 ? (origIdx + currentTranspose + 120) % 12 : -1;

  keyPickerDropdown.innerHTML = scale.map((note, idx) => {
    const isOrig = idx === origIdx;
    const isActive = idx === curIdx;
    const title = isOrig ? `${note} (Original key)` : `Transpose to ${note}`;
    return `<button type="button" class="key-pick-btn${isActive ? ' active' : ''}${isOrig ? ' is-orig' : ''}" data-key-idx="${idx}" title="${title}">${note}</button>`;
  }).join('');

  keyPickerDropdown.querySelectorAll('.key-pick-btn').forEach(btn => {
    btn.addEventListener('click', (e) => {
      e.stopPropagation();
      const targetIdx = parseInt(btn.getAttribute('data-key-idx'), 10);
      if (origIdx < 0 || isNaN(targetIdx)) return;
      let diff = (targetIdx - origIdx + 12) % 12;
      if (diff > 6) diff -= 12; // shortest shift (-5..+6)
      currentTranspose = diff;
      updateTransposeUI();
      keyPickerDropdown.classList.remove('open');
    });
  });
}

keyPickerBtn?.addEventListener('click', (e) => {
  e.stopPropagation();
  if (!currentSong) return;
  renderKeyPickerGrid();
  moreMenuDropdown?.classList.remove('open');
  alignMenuDropdown?.classList.remove('open');
  keyPickerDropdown?.classList.toggle('open');
});
document.addEventListener('click', (e) => {
  if (keyPickerDropdown?.classList.contains('open') && !e.target.closest('#key-picker-wrap')) {
    keyPickerDropdown.classList.remove('open');
  }
});

// Font Sizing Controls (actually scales Sheet lyrics & chord pills smoothly via CSS vars)
let sheetLyricRem = parseFloat(localStorage.getItem('sheet_lyric_rem')) || 1.02;
function applySheetFontSize() {
  sheetLyricRem = Math.max(0.7, Math.min(1.65, Number(sheetLyricRem.toFixed(2))));
  const chordRem = Math.max(0.62, Number((sheetLyricRem * 0.86).toFixed(2)));
  document.querySelectorAll('.sheet-preview-rendered').forEach(el => {
    el.style.setProperty('--sheet-lyric-size', `${sheetLyricRem}rem`);
    el.style.setProperty('--sheet-chord-size', `${chordRem}rem`);
  });
  localStorage.setItem('sheet_lyric_rem', String(sheetLyricRem));
}
document.getElementById('btn-font-up')?.addEventListener('click', () => {
  sheetLyricRem += 0.1;
  applySheetFontSize();
});
document.getElementById('btn-font-down')?.addEventListener('click', () => {
  sheetLyricRem -= 0.1;
  applySheetFontSize();
});
applySheetFontSize();

// Mute Playback Button (silences audio while playback & auto-scroll continue)
let globalMuted = false;
const mutePlaybackBtn = document.getElementById('btn-mute-playback');
function updateMuteUI() {
  if (!mutePlaybackBtn) return;
  mutePlaybackBtn.classList.toggle('active', globalMuted);
  mutePlaybackBtn.textContent = globalMuted ? '🔇 Muted' : '🔊 Mute';
  if (typeof applyStemMuteState === 'function') applyStemMuteState();
}
mutePlaybackBtn?.addEventListener('click', () => {
  globalMuted = !globalMuted;
  updateMuteUI();
  if (typeof remoteRole !== 'undefined' && remoteRole === 'remote') {
    sendRemoteCommand({ action: 'muted', muted: globalMuted });
  } else if (typeof broadcastRemoteState === 'function' && remoteRole === 'speaker') {
    broadcastRemoteState();
  }
});

// Hands-Free Auto Scroll
let scrollInterval = null;
const autoScrollBtn = document.getElementById('btn-autoscroll');
const simplifyChordsBtn = document.getElementById('btn-simplify-chords');
function updateSimplifyUI() {
  if (!simplifyChordsBtn) return;
  simplifyChordsBtn.classList.toggle('active', simplifyChordsMode);
  simplifyChordsBtn.textContent = simplifyChordsMode ? '✦ Simple' : '✦ Simplify';
}
updateSimplifyUI();
simplifyChordsBtn?.addEventListener('click', () => {
  simplifyChordsMode = !simplifyChordsMode;
  localStorage.setItem('simplify_chords', String(simplifyChordsMode));
  updateSimplifyUI();
  if (typeof renderInteractiveChart === 'function') renderInteractiveChart();
  if (typeof updateTextOutputs === 'function') updateTextOutputs();
  if (typeof renderSheetView === 'function' && currentSong) renderSheetView();
});
autoScrollBtn?.addEventListener('click', () => {
  if (scrollInterval) {
    clearInterval(scrollInterval);
    scrollInterval = null;
    autoScrollBtn.classList.remove('active');
    autoScrollBtn.textContent = '📜 Scroll';
  } else {
    autoScrollBtn.classList.add('active');
    autoScrollBtn.textContent = '⏸ Pause';
    scrollInterval = setInterval(() => {
      window.scrollBy({ top: 1, behavior: 'auto' });
      if ((window.innerHeight + window.scrollY) >= document.body.offsetHeight) {
        clearInterval(scrollInterval);
        scrollInterval = null;
        autoScrollBtn.classList.remove('active');
        autoScrollBtn.textContent = '📜 Scroll';
      }
    }, 40);
  }
});

// Copy in Header
document.getElementById('btn-copy-header')?.addEventListener('click', () => {
  let textToCopy = '';
  if (currentActiveView === 'chordpro') {
    textToCopy = document.getElementById('chordpro-output')?.value || '';
  } else {
    textToCopy = textOutput.value || textOutput.dataset.ug || '';
  }
  navigator.clipboard.writeText(textToCopy).then(() => {
    const btn = document.getElementById('btn-copy-header');
    if (!btn) return;
    const orig = btn.innerHTML;
    btn.textContent = '✅ Copied!';
    setTimeout(() => { btn.innerHTML = orig; }, 1800);
  });
});

// Print & Save as PDF (clean chord-sheet-only view)
function triggerCleanPrint() {
  const prevTitle = document.title;
  const t = currentSong?.metadata?.title || currentSong?.filename || 'Chord Sheet';
  const a = currentSong?.metadata?.artist;
  document.title = a && a !== 'Unknown Artist' ? `${t} - ${a}` : t;
  window.print();
  setTimeout(() => { document.title = prevTitle; }, 500);
}
document.getElementById('btn-print')?.addEventListener('click', triggerCleanPrint);
document.getElementById('btn-download-pdf')?.addEventListener('click', () => {
  if (!currentSong || !currentSong.song_id) return;
  const params = new URLSearchParams({
    transpose: String(currentTranspose || 0),
    mode: currentAccidentalMode === 'sharp' ? 'sharp' : 'flat',
    simplify: String(Boolean(simplifyChordsMode)),
  });
  const url = `/api/songs/${encodeURIComponent(currentSong.song_id)}/pdf?${params.toString()}`;
  const a = document.createElement('a');
  a.href = url;
  const t = currentSong?.metadata?.title || currentSong?.filename || 'chord-sheet';
  const ar = currentSong?.metadata?.artist;
  a.download = `${ar && ar !== 'Unknown Artist' ? `${t} - ${ar}` : t}.pdf`;
  document.body.appendChild(a);
  a.click();
  a.remove();
});

// Theme Toggle
document.getElementById('btn-theme')?.addEventListener('click', () => {
  document.body.classList.toggle('light-theme');
  const isLight = document.body.classList.contains('light-theme');
  localStorage.setItem('app_theme', isLight ? 'light' : 'dark');
});

// Audio Playback Sync & Non-Intrusive Middle-of-Page Scrolling
let currentPlayingPhraseEl = null;
let currentPlayingSheetLineEl = null;
let userScrolledRecentlyUntil = 0;

window.addEventListener('wheel', () => { userScrolledRecentlyUntil = Date.now() + 3500; }, { passive: true });
window.addEventListener('touchmove', () => { userScrolledRecentlyUntil = Date.now() + 3500; }, { passive: true });

function scrollElementToViewportMiddle(el) {
  if (!el) return;
  el.scrollIntoView({
    behavior: 'smooth',
    block: 'center',
    inline: 'nearest'
  });
}

function playFromTime(targetTime) {
  if (typeof remoteRole !== 'undefined' && remoteRole === 'remote') {
    remoteState.currentTime = targetTime;
    remoteState.playing = true;
    sendRemoteCommand({
      action: 'play_at',
      song_id: currentSong?.song_id || null,
      time: targetTime
    });
    syncPlaybackUI(targetTime, remoteState.duration || currentSong?.duration || 1);
    playPauseBtn.textContent = '⏸ Pause';
    syncFloatingPlayFab();
    return;
  }
  nativeAudio.currentTime = targetTime;
  nativeAudio.play().then(() => {
    playPauseBtn.textContent = '⏸ Pause';
  }).catch(err => console.error("Playback error:", err));
}

playPauseBtn.addEventListener('click', () => {
  if (typeof remoteRole !== 'undefined' && remoteRole === 'remote') {
    const nextPlaying = !remoteState.playing;
    remoteState.playing = nextPlaying;
    sendRemoteCommand({
      action: nextPlaying ? 'play' : 'pause',
      song_id: currentSong?.song_id || null
    });
    playPauseBtn.textContent = nextPlaying ? '⏸ Pause' : '▶ Play';
    syncFloatingPlayFab();
    return;
  }
  if (nativeAudio.paused) {
    nativeAudio.play().then(() => {
      playPauseBtn.textContent = '⏸ Pause';
    }).catch(err => {
      console.error("Audio playback error:", err);
      playPauseBtn.textContent = '▶ Play';
      alert("Browser playback error: " + err.message);
    });
  } else {
    nativeAudio.pause();
    playPauseBtn.textContent = '▶ Play';
  }
});

function syncPlaybackUI(current, total) {
  const safeTotal = (total && total > 0) ? total : (currentSong?.duration || nativeAudio.duration || 1);
  timeDisplay.textContent = `${formatTime(current)} / ${formatTime(safeTotal)}`;
  const _seekPct = Math.max(0, Math.min(100, (current / safeTotal) * 100));
  seekSlider.value = _seekPct;
  seekSlider.style.setProperty('--seek-pct', `${_seekPct}%`);

  // 1. Highlight active chord/word pair in Formatted Sheet view, highlight active line & scroll to middle
  let activeSheetLine = null;
  document.querySelectorAll('.rendered-chord-word').forEach(w => {
    const st = parseFloat(w.dataset.start);
    const en = parseFloat(w.dataset.end);
    const isActive = !isNaN(st) && !isNaN(en) && en > st && current >= st && current < en;
    w.classList.toggle('active-playing', isActive);
    if (isActive) {
      const lineEl = w.closest('.rendered-phrase-line');
      if (lineEl) activeSheetLine = lineEl;
    }
  });

  document.querySelectorAll('.rendered-phrase-line').forEach(line => {
    line.classList.toggle('playing', line === activeSheetLine);
  });

  if (activeSheetLine && activeSheetLine !== currentPlayingSheetLineEl) {
    currentPlayingSheetLineEl = activeSheetLine;
    if (Date.now() > userScrolledRecentlyUntil) {
      scrollElementToViewportMiddle(activeSheetLine);
    }
  }

  // 2. Highlight active visual unit and phrase in Canvas and scroll to middle
  const units = document.querySelectorAll('.ug-unit');
  units.forEach(u => {
    const start = parseFloat(u.dataset.time || 0);
    const end = parseFloat(u.dataset.endTime || 0);
    const lineEl = u.closest('.ug-phrase-block');

    if (current >= start && current < end) {
      u.classList.add('active-beat');
      if (lineEl) {
        lineEl.classList.add('playing');
        if (lineEl !== currentPlayingPhraseEl) {
          currentPlayingPhraseEl = lineEl;
          if (Date.now() > userScrolledRecentlyUntil) {
            scrollElementToViewportMiddle(lineEl);
          }
        }
      }
    } else {
      u.classList.remove('active-beat');
      if (lineEl) {
        const lineStart = parseFloat(lineEl.dataset.start || 0);
        const lineEnd = parseFloat(lineEl.dataset.end || 0);
        if (current < lineStart || current >= lineEnd) {
          lineEl.classList.remove('playing');
        }
      }
    }
  });

  // Highlight active chord pill — hold the most recent chord until the next chord begins (no blank gap!)
  ['.sheet-chord-pill', '.ug-chord-pill'].forEach(sel => {
    const pills = Array.from(document.querySelectorAll(sel));
    let activePill = null;
    let bestStart = -Infinity;
    for (const pill of pills) {
      const cStart = parseFloat(pill.dataset.realStart);
      if (!isNaN(cStart) && cStart <= current && cStart >= bestStart) {
        bestStart = cStart;
        activePill = pill;
      }
    }
    for (const pill of pills) {
      pill.classList.toggle('active-chord', pill === activePill);
    }
    // In Sheet view, also keep the held chord's line highlighted when between lyric phrases
    if (sel === '.sheet-chord-pill' && activePill && !activeSheetLine) {
      const heldLine = activePill.closest('.rendered-phrase-line');
      if (heldLine) {
        heldLine.classList.add('playing');
        if (heldLine !== currentPlayingSheetLineEl) {
          currentPlayingSheetLineEl = heldLine;
          if (Date.now() > userScrolledRecentlyUntil) {
            scrollElementToViewportMiddle(heldLine);
          }
        }
      }
    }
  });
}

nativeAudio.addEventListener('timeupdate', () => {
  if (typeof remoteRole !== 'undefined' && remoteRole === 'remote') return;
  syncPlaybackUI(nativeAudio.currentTime, currentSong?.duration || nativeAudio.duration || 1);
});

nativeAudio.addEventListener('ended', () => {
  playPauseBtn.textContent = '▶ Play';
  currentPlayingPhraseEl = null;
  currentPlayingSheetLineEl = null;
  document.querySelectorAll('.rendered-chord-word.active-playing, .chord-word-pair.active-playing, .ug-unit.active-beat, .ug-chord-pill.active-chord, .sheet-chord-pill.active-chord').forEach(el => {
    el.classList.remove('active-playing', 'active-beat', 'active-chord');
  });
  document.querySelectorAll('.rendered-phrase-line.playing, .ug-phrase-block.playing').forEach(el => el.classList.remove('playing'));
});

seekSlider.addEventListener('input', (e) => {
  const total = currentSong?.duration || nativeAudio.duration || 1;
  seekTo((e.target.value / 100) * total);
});

function seekTo(targetTime) {
  if (typeof remoteRole !== 'undefined' && remoteRole === 'remote') {
    remoteState.currentTime = targetTime;
    sendRemoteCommand({ action: 'seek', time: targetTime });
    syncPlaybackUI(targetTime, remoteState.duration || currentSong?.duration || 1);
    return;
  }
  nativeAudio.currentTime = targetTime;
}

function formatTime(sec) {
  const m = Math.floor(sec / 60);
  const s = Math.floor(sec % 60);
  return `${m}:${s < 10 ? '0' : ''}${s}`;
}

function escapeHtml(str) {
  return (str || '').replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;').replace(/"/g, '&quot;');
}

// Copy Chart
document.getElementById('btn-copy')?.addEventListener('click', () => {
  const text = textOutput.value || textOutput.dataset.ug;
  navigator.clipboard.writeText(text).then(() => {
    const orig = document.getElementById('btn-copy')?.textContent || '📋 Copy';
    if (document.getElementById('btn-copy')) document.getElementById('btn-copy').textContent = '✅ Copied!';
    setTimeout(() => { if (document.getElementById('btn-copy')) document.getElementById('btn-copy').textContent = orig; }, 1800);
  });
});

// JSON Export
document.getElementById('btn-export-json')?.addEventListener('click', () => {
  if (!currentSong) return;
  const blob = new Blob([JSON.stringify(currentSong, null, 2)], { type: 'application/json' });
  const url = URL.createObjectURL(blob);
  const a = document.createElement('a');
  a.href = url;
  a.download = `${currentSong.metadata?.title || 'chords'}.json`;
  a.click();
  URL.revokeObjectURL(url);
});

// Accidental Enharmonic Toggle Listeners
document.getElementById('btn-accidental-toggle')?.addEventListener('click', toggleAccidentalMode);
document.getElementById('btn-accidental-toggle-tab')?.addEventListener('click', toggleAccidentalMode);
document.getElementById('btn-accidental-toggle-sheet')?.addEventListener('click', toggleAccidentalMode);
document.getElementById('meta-key')?.addEventListener('click', toggleAccidentalMode);
document.getElementById('meta-key-pill')?.addEventListener('click', toggleAccidentalMode);

// Initialize Accidental UI
updateAccidentalModeUI();

// ==========================================
// Vocal / Background Stem Playback & Separation
// ==========================================
let currentStemMode = 'full';
let currentStemStatus = null;
let stemPollTimer = null;

let stemWasInProgress = false;

function formatElapsed(sec) {
  if (sec == null || !isFinite(sec)) return '';
  const s = Math.max(0, Math.round(sec));
  const m = Math.floor(s / 60);
  const r = s % 60;
  return `${m}:${String(r).padStart(2, '0')}`;
}

function setStemButtonsUI(status) {
  currentStemStatus = status;
  const btnFull = document.getElementById('stem-btn-full');
  const btnVox = document.getElementById('stem-btn-vocals');
  const btnBg = document.getElementById('stem-btn-instrumental');
  const btnSep = document.getElementById('btn-separate-stems');
  const sepIcon = document.getElementById('stems-icon');
  const sepText = document.getElementById('stems-btn-text');
  const statusBox = document.getElementById('status-box');
  const statusText = document.getElementById('status-text');
  const progressBar = document.getElementById('progress-bar');

  const ready = Boolean(status && status.available);
  const busy = Boolean(status && status.in_progress);
  const pct = typeof status?.progress === 'number' ? Math.max(0, Math.min(100, status.progress)) : 0;
  const stage = status?.stage || 'Separating stems...';
  const eta = status?.eta ? ` · ETA ${status.eta}` : '';
  const elapsed = status?.elapsed_sec != null ? ` · ${formatElapsed(status.elapsed_sec)} elapsed` : '';

  if (btnVox) {
    btnVox.disabled = !ready;
    btnVox.title = ready ? 'Play Vocals only' : 'Vocals only (click Stems to separate)';
  }
  if (btnBg) {
    btnBg.disabled = !ready;
    btnBg.title = ready ? 'Play Background / Instrumental only' : 'Background only (click Stems to separate)';
  }
  if (btnSep) {
    btnSep.disabled = busy;
    if (busy) {
      if (sepIcon) sepIcon.textContent = '⏳';
      if (sepText) sepText.textContent = pct > 0 ? `${pct}%` : 'Starting...';
      btnSep.title = `${stage} — ${pct}%${eta}`;
    } else if (ready) {
      if (sepIcon) sepIcon.textContent = '✅';
      if (sepText) sepText.textContent = 'Stems';
      btnSep.title = 'Stems ready (click to re-separate)';
    } else {
      if (sepIcon) sepIcon.textContent = '🎚️';
      if (sepText) sepText.textContent = 'Stems';
      btnSep.title = 'Separate Vocals & Background (MDX-Net ONNX)';
    }
  }

  // Stem progress is rendered exclusively by #stem-progress-banner (no duplicate #status-box)
  if (busy) {
    stemWasInProgress = true;
  } else if (!busy && (ready || status?.error)) {
    stemWasInProgress = false;
  }

  [btnFull, btnVox, btnBg].forEach(b => {
    if (!b) return;
    b.classList.toggle('active', b.dataset.stem === currentStemMode);
  });

  // Sync floating quick-switch stem FABs
  const fabVox = document.getElementById('fab-stem-vocals');
  const fabBg = document.getElementById('fab-stem-instrumental');
  if (fabVox) {
    fabVox.disabled = !ready;
    fabVox.classList.toggle('active', ready && currentStemMode === 'vocals');
    fabVox.title = ready
      ? (currentStemMode === 'vocals' ? 'Playing Vocals (tap for Full Mix)' : 'Switch to Vocals only')
      : 'Vocals only (separate stems first)';
  }
  if (fabBg) {
    fabBg.disabled = !ready;
    fabBg.classList.toggle('active', ready && currentStemMode === 'instrumental');
    fabBg.title = ready
      ? (currentStemMode === 'instrumental' ? 'Playing Instruments (tap for Full Mix)' : 'Switch to Instruments only')
      : 'Instruments only (separate stems first)';
  }
}

function stopStemPolling() {
  if (stemPollTimer) {
    clearTimeout(stemPollTimer);
    stemPollTimer = null;
  }
}

const _stemBannerDismissedFor = new Set();
let _stemWasInProgressFor = null;

function songHasAnyLyrics(song) {
  if (!song) return false;
  if (song.has_lyrics) return true;
  if (song.lrc_lyrics && song.lrc_lyrics.trim()) return true;
  if (Array.isArray(song.bars) && song.bars.some(b => b.lyrics && b.lyrics.trim())) return true;
  return false;
}

function showTaskBanner(message, pct = 0, variant = 'progress') {
  const banner = document.getElementById('stem-progress-banner');
  const textEl = document.getElementById('stem-banner-text');
  const barWrap = document.getElementById('stem-banner-bar-wrap');
  const barEl = document.getElementById('stem-banner-bar');
  const actionsEl = document.getElementById('stem-banner-actions');
  const dismissBtn = document.getElementById('stem-banner-dismiss');
  if (!banner || !textEl) return;

  banner.style.display = 'block';
  banner.classList.toggle('is-ready', variant === 'ready');
  banner.classList.toggle('is-error', variant === 'error');
  textEl.textContent = message;
  if (actionsEl) actionsEl.style.display = 'none';
  if (dismissBtn) dismissBtn.style.display = (variant === 'ready' || variant === 'error') ? 'inline-block' : 'none';
  if (barWrap) barWrap.style.display = (variant === 'progress') ? 'block' : 'none';
  if (barEl) {
    barEl.style.backgroundColor = variant === 'error' ? '#ef4444' : '';
    barEl.style.width = `${Math.max(4, Math.min(100, Number(pct || 0)))}%`;
  }
}

function hideTaskBanner() {
  const banner = document.getElementById('stem-progress-banner');
  if (banner) banner.style.display = 'none';
}

function updateStemProgressBanner(songId, status) {
  const banner = document.getElementById('stem-progress-banner');
  const textEl = document.getElementById('stem-banner-text');
  const barWrap = document.getElementById('stem-banner-bar-wrap');
  const barEl = document.getElementById('stem-banner-bar');
  const actionsEl = document.getElementById('stem-banner-actions');
  const dismissBtn = document.getElementById('stem-banner-dismiss');
  if (!banner || !textEl) return;

  if (!status || !songId) {
    banner.style.display = 'none';
    return;
  }

  if (status.in_progress) {
    _stemWasInProgressFor = songId;
    banner.classList.remove('is-ready');
    banner.style.display = 'block';
    const pct = Math.max(0, Math.min(100, Number(status.progress || status.pct || 0)));
    const stage = status.stage || 'Separating vocals & background';
    const eta = status.eta ? ` · ETA ${status.eta}` : '';
    const elapsed = status.elapsed ? ` · ${status.elapsed} elapsed` : '';
    textEl.textContent = `${stage} — ${Math.round(pct)}%${eta}${elapsed} · chords & playback remain usable.`;
    if (barWrap) barWrap.style.display = 'block';
    if (barEl) barEl.style.width = `${Math.max(4, pct)}%`;
    if (actionsEl) actionsEl.style.display = 'none';
    if (dismissBtn) dismissBtn.style.display = 'none';
    return;
  }

  if (status.available && _stemWasInProgressFor === songId && !songHasAnyLyrics(currentSong) && !_stemBannerDismissedFor.has(songId)) {
    banner.classList.add('is-ready');
    banner.style.display = 'block';
    textEl.textContent = 'Vocals separated! Add lyrics now:';
    if (barWrap) barWrap.style.display = 'none';
    if (actionsEl) actionsEl.style.display = 'inline-flex';
    if (dismissBtn) dismissBtn.style.display = 'inline-block';
    return;
  }

  banner.style.display = 'none';
}

document.getElementById('stem-banner-dismiss')?.addEventListener('click', () => {
  if (currentSong?.song_id) _stemBannerDismissedFor.add(currentSong.song_id);
  const banner = document.getElementById('stem-progress-banner');
  if (banner) banner.style.display = 'none';
});
document.getElementById('stem-banner-fetch-btn')?.addEventListener('click', () => {
  document.getElementById('btn-fetch-syncedlyrics')?.click();
  setTimeout(() => document.getElementById('submit-search-lyrics-btn')?.click(), 180);
});
document.getElementById('stem-banner-asr-btn')?.addEventListener('click', () => {
  document.getElementById('btn-fetch-syncedlyrics')?.click();
  setTimeout(() => document.getElementById('offline-asr-panel')?.scrollIntoView({ behavior: 'smooth', block: 'center' }), 150);
});

async function refreshStemStatus(songId) {
  stopStemPolling();
  if (!songId) return;
  try {
    const res = await fetch(`/api/songs/${encodeURIComponent(songId)}/stems`);
    if (!res.ok) return;
    const status = await res.json();
    if (!currentSong || currentSong.song_id !== songId) return;
    setStemButtonsUI(status);
    updateStemProgressBanner(songId, status);
    if (status.available) {
      preloadHiddenStems(songId, status);
    } else {
      unloadHiddenStems();
    }
    if (status.in_progress) {
      stemPollTimer = setTimeout(() => refreshStemStatus(songId), 1500);
    }
  } catch (e) {
    console.warn('Stem status fetch failed:', e);
  }
}

const stemVoxAudio = document.getElementById('stem-audio-vox');
const stemBgAudio = document.getElementById('stem-audio-bg');
let stemsPreloadedForSongId = null;

function applyStemMuteState() {
  if (typeof globalMuted !== 'undefined' && globalMuted) {
    nativeAudio.muted = true;
    if (stemVoxAudio) stemVoxAudio.muted = true;
    if (stemBgAudio) stemBgAudio.muted = true;
    return;
  }
  const ready = Boolean(currentStemStatus && currentStemStatus.available && stemsPreloadedForSongId === currentSong?.song_id);
  if (!ready || currentStemMode === 'full') {
    nativeAudio.muted = false;
    if (stemVoxAudio) stemVoxAudio.muted = true;
    if (stemBgAudio) stemBgAudio.muted = true;
  } else if (currentStemMode === 'vocals') {
    nativeAudio.muted = true;
    if (stemVoxAudio) stemVoxAudio.muted = false;
    if (stemBgAudio) stemBgAudio.muted = true;
  } else {
    nativeAudio.muted = true;
    if (stemVoxAudio) stemVoxAudio.muted = true;
    if (stemBgAudio) stemBgAudio.muted = false;
  }
}

function unloadHiddenStems() {
  stemsPreloadedForSongId = null;
  [stemVoxAudio, stemBgAudio].forEach(el => {
    if (!el) return;
    el.pause();
    el.muted = true;
    el.removeAttribute('src');
    el.load();
  });
  nativeAudio.muted = false;
}

function preloadHiddenStems(songId, status) {
  if (typeof remoteRole !== 'undefined' && remoteRole === 'remote') {
    unloadHiddenStems();
    return;
  }
  if (!songId || !status?.available || !stemVoxAudio || !stemBgAudio) {
    unloadHiddenStems();
    return;
  }
  if (stemsPreloadedForSongId === songId) return;
  stemsPreloadedForSongId = songId;
  stemVoxAudio.muted = true;
  stemBgAudio.muted = true;
  stemVoxAudio.src = status.vocals_url;
  stemBgAudio.src = status.instrumental_url;
  stemVoxAudio.playbackRate = nativeAudio.playbackRate || 1;
  stemBgAudio.playbackRate = nativeAudio.playbackRate || 1;
  stemVoxAudio.load();
  stemBgAudio.load();
  const syncNow = () => {
    const t = nativeAudio.currentTime || 0;
    try { stemVoxAudio.currentTime = t; } catch (_) {}
    try { stemBgAudio.currentTime = t; } catch (_) {}
    if (!nativeAudio.paused && !nativeAudio.ended) {
      stemVoxAudio.play().catch(() => {});
      stemBgAudio.play().catch(() => {});
    }
  };
  stemVoxAudio.addEventListener('loadedmetadata', syncNow, { once: true });
  stemBgAudio.addEventListener('loadedmetadata', syncNow, { once: true });
  applyStemMuteState();
}

function syncHiddenStems(forceSeek = false) {
  if (!stemsPreloadedForSongId || stemsPreloadedForSongId !== currentSong?.song_id) return;
  const t = nativeAudio.currentTime || 0;
  [stemVoxAudio, stemBgAudio].forEach(el => {
    if (!el || el.readyState < 1) return;
    if (el.playbackRate !== nativeAudio.playbackRate) {
      el.playbackRate = nativeAudio.playbackRate;
    }
    if (forceSeek) {
      try { el.currentTime = t; } catch (_) {}
    }
    if (nativeAudio.paused || nativeAudio.ended) {
      if (!el.paused) el.pause();
    } else if (el.paused) {
      el.play().catch(() => {});
    }
  });
}

nativeAudio.addEventListener('play', () => syncHiddenStems(true));
nativeAudio.addEventListener('pause', () => syncHiddenStems(false));
nativeAudio.addEventListener('ended', () => syncHiddenStems(false));
nativeAudio.addEventListener('seeked', () => syncHiddenStems(true));
nativeAudio.addEventListener('ratechange', () => syncHiddenStems(false));

function switchStemMode(mode) {
  if (!currentSong || !currentSong.audio_url) return;
  if (mode === currentStemMode) return;
  if (mode !== 'full' && (!currentStemStatus || !currentStemStatus.available)) return;

  currentStemMode = mode;
  setStemButtonsUI(currentStemStatus);

  if (typeof remoteRole !== 'undefined' && remoteRole === 'remote') {
    sendRemoteCommand({ action: 'stem_mode', mode, song_id: currentSong.song_id });
    return;
  }

  // Instant 0ms mute/unmute switch when stems are preloaded
  if (stemsPreloadedForSongId === currentSong.song_id) {
    syncHiddenStems(false);
    applyStemMuteState();
    if (typeof broadcastRemoteState === 'function' && remoteRole === 'speaker') broadcastRemoteState();
    return;
  }

  // Fallback if stems aren't preloaded yet
  if (currentStemStatus?.available) {
    preloadHiddenStems(currentSong.song_id, currentStemStatus);
    applyStemMuteState();
  }
  if (typeof broadcastRemoteState === 'function' && remoteRole === 'speaker') broadcastRemoteState();
}

['stem-btn-full', 'stem-btn-vocals', 'stem-btn-instrumental'].forEach(id => {
  const el = document.getElementById(id);
  el?.addEventListener('click', () => switchStemMode(el.dataset.stem));
});
['fab-stem-vocals', 'fab-stem-instrumental'].forEach(id => {
  const el = document.getElementById(id);
  el?.addEventListener('click', () => {
    const stem = el.dataset.stem;
    // Tap again to toggle back to Full Mix
    switchStemMode(currentStemMode === stem ? 'full' : stem);
  });
});

document.getElementById('btn-separate-stems')?.addEventListener('click', async () => {
  if (!currentSong || !currentSong.song_id) return;
  const songId = currentSong.song_id;
  const force = Boolean(
    currentStemStatus &&
    currentStemStatus.available &&
    await appConfirm({
      title: 'Re-separate Stems',
      message: 'Stems already exist for this song. Re-separate them now?',
      okText: 'Re-separate',
    })
  );
  if (currentStemStatus && currentStemStatus.available && !force) return;

  setStemButtonsUI({ ...(currentStemStatus || {}), in_progress: true });
  try {
    const res = await fetch(`/api/songs/${encodeURIComponent(songId)}/stems/separate`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ force }),
    });
    if (!res.ok) {
      const err = await res.text();
      throw new Error(err || 'Failed to start separation');
    }
    const status = await res.json();
    setStemButtonsUI(status);
    if (status.available) {
      preloadHiddenStems(songId, status);
    } else {
      unloadHiddenStems();
    }
    if (status.in_progress) {
      stemPollTimer = setTimeout(() => refreshStemStatus(songId), 1500);
    }
  } catch (e) {
    alert('Stem separation failed: ' + e.message);
    refreshStemStatus(songId);
  }
});

// ==========================================
// ⋮ Overflow Menu
// ==========================================
const moreMenuBtn = document.getElementById('btn-more-menu');
const moreMenuDropdown = document.getElementById('more-menu-dropdown');

moreMenuBtn?.addEventListener('click', (e) => {
  e.stopPropagation();
  moreMenuDropdown?.classList.toggle('open');
});
moreMenuDropdown?.addEventListener('click', (e) => {
  if (e.target.closest('.more-menu-item')) {
    moreMenuDropdown.classList.remove('open');
  }
});
document.addEventListener('click', (e) => {
  if (moreMenuDropdown?.classList.contains('open') && !e.target.closest('#more-menu-wrap')) {
    moreMenuDropdown.classList.remove('open');
  }
});

// ==========================================
// Floating Yellow Play/Pause FAB (after DOM element exists)
// ==========================================
const PLAY_SVG = '<svg viewBox="0 0 24 24" width="24" height="24" fill="currentColor" style="display: block;" aria-hidden="true"><path d="M8.3 5v14l11.4-7z"/></svg>';
const PAUSE_SVG = '<svg viewBox="0 0 24 24" width="24" height="24" fill="currentColor" style="display: block;" aria-hidden="true"><path d="M6 5h4v14H6zm8 0h4v14h-4z"/></svg>';

const floatingPlayFab = document.getElementById('floating-play-fab');
function isPlaybackPlaying() {
  if (typeof remoteRole !== 'undefined' && remoteRole === 'remote') {
    return Boolean(remoteState && remoteState.playing);
  }
  const audioEl = document.getElementById('native-audio');
  return Boolean(audioEl && !audioEl.paused && !audioEl.ended);
}

function syncFloatingPlayFab() {
  if (!floatingPlayFab) return;
  const playing = isPlaybackPlaying();
  floatingPlayFab.innerHTML = playing ? PAUSE_SVG : PLAY_SVG;
  floatingPlayFab.classList.toggle('is-playing', playing);
  floatingPlayFab.setAttribute('aria-label', playing ? 'Pause audio' : 'Play audio');
}
floatingPlayFab?.addEventListener('click', () => {
  document.getElementById('play-pause-btn')?.click();
});
const _fabAudio = document.getElementById('native-audio');
_fabAudio?.addEventListener('play', syncFloatingPlayFab);
_fabAudio?.addEventListener('playing', syncFloatingPlayFab);
_fabAudio?.addEventListener('pause', syncFloatingPlayFab);
_fabAudio?.addEventListener('ended', syncFloatingPlayFab);
syncFloatingPlayFab();

// ==========================================
// Floating Metronome FAB + Web Audio Engine
// ==========================================
const metroFabWrap = document.getElementById('metro-fab-wrap');
const metroFab = document.getElementById('floating-metronome-fab');
const metroQuickToggle = document.getElementById('floating-metro-toggle');
const metroFabDotsEl = document.getElementById('metro-fab-dots');
const metroPopup = document.getElementById('metronome-popup');
const metroCloseBtn = document.getElementById('metro-close-btn');
const metroModeToggle = document.getElementById('metro-mode-toggle');
const metroSyncInfoEl = document.getElementById('metro-sync-info');
const metroSyncRateGroup = document.getElementById('metro-sync-rate-group');
const metroSyncOffsetGroup = document.getElementById('metro-sync-offset-group');
const metroOffsetPrev = document.getElementById('metro-offset-prev');
const metroOffsetNext = document.getElementById('metro-offset-next');
const metroOffsetVal = document.getElementById('metro-offset-val');
const metroTimingGroup = document.getElementById('metro-timing-group');
const metroDelayMinus = document.getElementById('metro-delay-minus');
const metroDelayPlus = document.getElementById('metro-delay-plus');
const metroDelaySlider = document.getElementById('metro-delay-slider');
const metroDelayVal = document.getElementById('metro-delay-val');
const metroSongBpmLabel = document.getElementById('metro-song-bpm');
const metroBeatsEl = document.getElementById('metro-beats');
const metroBpmInput = document.getElementById('metro-bpm-input');
const metroBpmSlider = document.getElementById('metro-bpm-slider');
const metroBpmDown = document.getElementById('metro-bpm-down');
const metroBpmUp = document.getElementById('metro-bpm-up');
const metroHalfBtn = document.getElementById('metro-half-btn');
const metroDoubleBtn = document.getElementById('metro-double-btn');
const metroTapBtn = document.getElementById('metro-tap-btn');
const metroSigGroup = document.getElementById('metro-sig-group');
const metroVolSlider = document.getElementById('metro-vol-slider');
const metroStartBtn = document.getElementById('metro-start-btn');
const metroSaveBtn = document.getElementById('metro-save-btn');
const metroStatusEl = document.getElementById('metro-status');

const METRO_MIN_BPM = 30;
const METRO_MAX_BPM = 260;
const METRO_PREFS_KEY = 'chord_finder_metro_prefs_v1';

function loadAllMetroPrefs() {
  try {
    const raw = localStorage.getItem(METRO_PREFS_KEY);
    const parsed = raw ? JSON.parse(raw) : {};
    return (parsed && typeof parsed === 'object') ? parsed : {};
  } catch (_) {
    return {};
  }
}

function saveAllMetroPrefs(prefs) {
  try {
    localStorage.setItem(METRO_PREFS_KEY, JSON.stringify(prefs));
  } catch (_) {}
}

function saveCurrentMetroPrefs({ includeIndepBpm = false } = {}) {
  const prefs = loadAllMetroPrefs();
  prefs._global = {
    ...(prefs._global || {}),
    volume: metroState.volume,
    delayMs: metroState.delayMs,
    unifiedClockMigrated: true,
  };
  const songId = currentSong && currentSong.song_id;
  if (songId) {
    const prev = (prefs.songs && prefs.songs[songId]) || {};
    const next = {
      ...prev,
      mode: metroState.mode,
      syncRate: metroState.syncRate,
      syncOffset: metroState.syncOffset,
      beatsPerBar: metroState.beatsPerBar,
    };
    if (includeIndepBpm) {
      next.indepBpm = metroState.bpm;
    }
    prefs.songs = prefs.songs || {};
    prefs.songs[songId] = next;
  }
  saveAllMetroPrefs(prefs);
}

const _initialMetroPrefs = loadAllMetroPrefs();
const _initialMetroVol = _initialMetroPrefs._global && Number.isFinite(_initialMetroPrefs._global.volume)
  ? Math.max(0, Math.min(1, _initialMetroPrefs._global.volume))
  : 0.75;
// One-time reset of the old pre-unified <audio> vs Web Audio latency workaround (-150ms)
// while preserving all per-song settings (mode, rate, shift, beats, volume).
let _initialMetroDelayMs = 0;
if (_initialMetroPrefs._global && _initialMetroPrefs._global.unifiedClockMigrated) {
  if (Number.isFinite(_initialMetroPrefs._global.delayMs)) {
    _initialMetroDelayMs = Math.max(-250, Math.min(250, Math.round(_initialMetroPrefs._global.delayMs)));
  }
} else if (_initialMetroPrefs._global) {
  _initialMetroPrefs._global.delayMs = 0;
  _initialMetroPrefs._global.unifiedClockMigrated = true;
  saveAllMetroPrefs(_initialMetroPrefs);
}

// Measured median librosa beat bias across songs: bar.start sits ~20ms after percussive attack peak
const METRO_TRANSIENT_BIAS_SEC = -0.020;

const metroState = {
  mode: 'sync', // 'sync' (align to song bars) | 'independent' (free-running)
  syncRate: 1,  // 0.5 (half rate) | 1 (normal) | 2 (double rate)
  syncOffset: 0, // beat-phase shift (0 .. beatsPerBar-1) for aligning beat 1
  delayMs: _initialMetroDelayMs, // global device latency offset (-250 .. +250 ms)
  bpm: 100,
  beatsPerBar: 4,
  volume: _initialMetroVol,
  running: false,       // true when independent loop OR sync mode is armed
  audioCtx: null,
  timerId: null,
  nextNoteTime: 0,
  currentBeat: 0,
  tapTimes: [],
  songInitialBpm: null,
  statusTimer: null,
  pulseTimer: null,
  scheduledKeys: new Set(),
  activeNodes: [],
  syncBars: [],
  medianBarDur: 2.0,
  lastBarNumber: null,
  // Smoothed audio-clock anchor to eliminate coarse <audio>.currentTime stepping
  clockAnchorSong: null,
  clockAnchorCtx: null,
};

function clampMetroBpm(val) {
  const n = Math.round(Number(val));
  if (!Number.isFinite(n)) return metroState.bpm;
  return Math.max(METRO_MIN_BPM, Math.min(METRO_MAX_BPM, n));
}

function setMetroStatus(msg, clearAfterMs = 2600) {
  if (!metroStatusEl) return;
  metroStatusEl.textContent = msg || '';
  if (metroState.statusTimer) clearTimeout(metroState.statusTimer);
  if (msg && clearAfterMs > 0) {
    metroState.statusTimer = setTimeout(() => {
      if (metroStatusEl) metroStatusEl.textContent = '';
    }, clearAfterMs);
  }
}

function computeSongSyncBars(songData) {
  const rawBars = Array.isArray(songData?.bars) ? songData.bars : [];
  const clean = rawBars
    .map((b, i) => ({
      barNumber: Number(b.bar_number ?? b.index ?? (i + 1)),
      start: Number(b.start),
      end: Number(b.end),
    }))
    .filter(b => Number.isFinite(b.start) && Number.isFinite(b.end) && b.end > b.start)
    .sort((a, b) => a.start - b.start);

  const durs = clean
    .map(b => b.end - b.start)
    .filter(d => d >= 0.4 && d <= 8.0)
    .sort((a, b) => a - b);
  const medianDur = durs.length > 0 ? durs[Math.floor(durs.length / 2)] : 2.0;

  // Avoid stretching Bar 1 across leading silence padded from 0.00s
  if (clean.length >= 2 && clean[0].start === 0) {
    const firstDur = clean[0].end - clean[0].start;
    if (firstDur > medianDur * 1.08) {
      clean[0] = {
        ...clean[0],
        start: Math.max(0, clean[0].end - medianDur),
      };
    }
  }

  return { bars: clean, medianDur };
}

function getMetroAudioEl() {
  return document.getElementById('native-audio');
}

function isSongAudioPlaying() {
  const el = getMetroAudioEl();
  return Boolean(el && !el.paused && !el.ended);
}

function renderMetroBeatDots() {
  if (metroBeatsEl) {
    metroBeatsEl.innerHTML = '';
    for (let i = 0; i < metroState.beatsPerBar; i++) {
      const dot = document.createElement('span');
      dot.className = 'metro-beat-dot';
      dot.dataset.beat = String(i);
      metroBeatsEl.appendChild(dot);
    }
  }
  if (metroFabDotsEl) {
    metroFabDotsEl.dataset.count = String(metroState.beatsPerBar);
    metroFabDotsEl.innerHTML = '';
    for (let i = 0; i < metroState.beatsPerBar; i++) {
      const dot = document.createElement('span');
      dot.className = 'metro-fab-dot';
      dot.dataset.beat = String(i);
      metroFabDotsEl.appendChild(dot);
    }
  }
}

function updateMetroSyncInfoText() {
  if (!metroSyncInfoEl) return;
  if (metroState.mode !== 'sync') {
    metroSyncInfoEl.style.display = 'none';
    if (metroSyncRateGroup) metroSyncRateGroup.style.display = 'none';
    if (metroSyncOffsetGroup) metroSyncOffsetGroup.style.display = 'none';
    if (metroTimingGroup) metroTimingGroup.style.display = 'none';
    return;
  }
  metroSyncInfoEl.style.display = 'block';
  if (metroSyncRateGroup) metroSyncRateGroup.style.display = 'flex';
  if (metroSyncOffsetGroup) metroSyncOffsetGroup.style.display = 'flex';
  if (metroTimingGroup) metroTimingGroup.style.display = 'flex';
  if (metroOffsetVal) {
    metroOffsetVal.textContent = metroState.syncOffset === 0 ? '0' : `+${metroState.syncOffset}`;
  }
  if (metroDelaySlider) metroDelaySlider.value = String(metroState.delayMs);
  if (metroDelayVal) {
    metroDelayVal.textContent = metroState.delayMs === 0 ? '0ms' : `${metroState.delayMs > 0 ? '+' : ''}${metroState.delayMs}ms`;
  }
  const count = metroState.syncBars.length;
  if (count === 0) {
    metroSyncInfoEl.textContent = 'No bar data — switch to Independent';
    return;
  }
  const rateLabel = metroState.syncRate === 0.5 ? '½×' : (metroState.syncRate === 2 ? '2×' : '1×');
  const barImpliedBpm = Math.round(((60 * metroState.beatsPerBar) / Math.max(0.4, metroState.medianBarDur)) * metroState.syncRate);
  if (!metroState.running) {
    metroSyncInfoEl.textContent = `Bar-synced · ${count} bars (~${barImpliedBpm} BPM · ${rateLabel})`;
  } else if (isSongAudioPlaying()) {
    const barTxt = metroState.lastBarNumber != null ? `Bar ${metroState.lastBarNumber}` : 'Listening…';
    metroSyncInfoEl.textContent = `Synced · ${barTxt} (~${barImpliedBpm} BPM · ${rateLabel})`;
  } else {
    metroSyncInfoEl.textContent = `Armed (${rateLabel}) — waiting for play`;
  }
}

function syncMetroUI() {
  const isSync = metroState.mode === 'sync';
  const songPlaying = isSongAudioPlaying();
  const activelyTicking = metroState.running && (!isSync || (songPlaying && metroState.syncBars.length > 0));
  const armedWaiting = metroState.running && isSync && !songPlaying;

  if (metroPopup) {
    metroPopup.classList.toggle('mode-sync', isSync);
  }
  if (metroModeToggle) {
    metroModeToggle.querySelectorAll('[data-metro-mode]').forEach(btn => {
      const active = btn.dataset.metroMode === metroState.mode;
      btn.classList.toggle('active', active);
      btn.setAttribute('aria-selected', active ? 'true' : 'false');
    });
  }
  if (metroBpmInput) metroBpmInput.value = String(metroState.bpm);
  if (metroBpmSlider) {
    metroBpmSlider.value = String(Math.max(40, Math.min(220, metroState.bpm)));
  }
  if (metroSigGroup) {
    metroSigGroup.querySelectorAll('[data-metro-beats]').forEach(btn => {
      btn.classList.toggle('active', Number(btn.dataset.metroBeats) === metroState.beatsPerBar);
    });
  }
  if (metroSyncRateGroup) {
    metroSyncRateGroup.querySelectorAll('[data-metro-sync-rate]').forEach(btn => {
      btn.classList.toggle('active', Number(btn.dataset.metroSyncRate) === metroState.syncRate);
    });
  }
  if (metroStartBtn) {
    if (isSync) {
      metroStartBtn.textContent = metroState.running ? '■ Stop Sync' : '▶ Enable Sync';
      metroStartBtn.disabled = metroState.syncBars.length === 0;
    } else {
      metroStartBtn.textContent = metroState.running ? '■ Stop' : '▶ Start';
      metroStartBtn.disabled = false;
    }
    metroStartBtn.classList.toggle('is-running', activelyTicking);
  }
  if (metroFabWrap) {
    metroFabWrap.classList.toggle('is-running', activelyTicking);
    metroFabWrap.classList.toggle('is-armed', armedWaiting);
  }
  if (metroFab) {
    metroFab.classList.toggle('is-running', activelyTicking);
    metroFab.classList.toggle('is-armed', armedWaiting);
    if (activelyTicking) {
      metroFab.title = isSync ? 'Metronome synced to song' : `Metronome running (${metroState.bpm} BPM)`;
    } else if (armedWaiting) {
      metroFab.title = 'Metronome armed (waiting for song play)';
    } else {
      metroFab.title = isSync ? 'Metronome (Sync Song)' : `Metronome (${metroState.bpm} BPM)`;
    }
  }
  if (metroQuickToggle) {
    const disabled = isSync && metroState.syncBars.length === 0;
    metroQuickToggle.disabled = disabled;
    metroQuickToggle.classList.toggle('is-running', activelyTicking);
    metroQuickToggle.classList.toggle('is-armed', armedWaiting);
    metroQuickToggle.textContent = metroState.running ? '■' : '▶';
    if (disabled) {
      metroQuickToggle.title = 'No bar data — switch to Independent mode';
    } else if (isSync) {
      metroQuickToggle.title = metroState.running ? 'Disable song sync' : 'Enable song sync';
    } else {
      metroQuickToggle.title = metroState.running ? 'Stop metronome' : 'Start metronome';
    }
    metroQuickToggle.setAttribute('aria-label', metroQuickToggle.title);
  }
  if (metroSongBpmLabel) {
    metroSongBpmLabel.textContent = metroState.songInitialBpm ? `Song: ${metroState.songInitialBpm}` : '';
  }
  if (metroSaveBtn) {
    const hasSong = Boolean(currentSong && currentSong.song_id);
    const changed = hasSong && metroState.bpm !== metroState.songInitialBpm;
    metroSaveBtn.disabled = !changed;
  }
  updateMetroSyncInfoText();
}

function setMetronomeBpm(nextBpm, { persist = true } = {}) {
  metroState.bpm = clampMetroBpm(nextBpm);
  if (persist) saveCurrentMetroPrefs({ includeIndepBpm: true });
  syncMetroUI();
}

function setMetronomeFromSong(songData) {
  const { bars, medianDur } = computeSongSyncBars(songData);
  metroState.syncBars = bars;
  metroState.medianBarDur = medianDur;
  metroState.lastBarNumber = null;
  resetMetroSyncSchedule();

  const raw = songData && songData.bpm != null ? Number(songData.bpm) : NaN;
  const songBpm = Number.isFinite(raw) && raw > 0
    ? Math.max(METRO_MIN_BPM, Math.min(METRO_MAX_BPM, Math.round(raw)))
    : null;
  metroState.songInitialBpm = songBpm;

  // Restore remembered per-song settings (mode, syncRate, beatsPerBar, independent BPM)
  const prefs = loadAllMetroPrefs();
  const saved = (songData && songData.song_id && prefs.songs && prefs.songs[songData.song_id]) || null;
  if (saved) {
    if (saved.mode === 'sync' || saved.mode === 'independent') {
      metroState.mode = saved.mode;
    }
    if (saved.syncRate === 0.5 || saved.syncRate === 1 || saved.syncRate === 2) {
      metroState.syncRate = saved.syncRate;
    } else {
      metroState.syncRate = 1;
    }
    if ([2, 3, 4, 6].includes(Number(saved.beatsPerBar))) {
      metroState.beatsPerBar = Number(saved.beatsPerBar);
    } else {
      metroState.beatsPerBar = 4;
    }
    const rawOff = Number(saved.syncOffset);
    metroState.syncOffset = Number.isFinite(rawOff)
      ? ((Math.round(rawOff) % metroState.beatsPerBar) + metroState.beatsPerBar) % metroState.beatsPerBar
      : 0;
    if (Number.isFinite(saved.indepBpm) && saved.indepBpm > 0) {
      metroState.bpm = clampMetroBpm(saved.indepBpm);
    } else if (songBpm != null) {
      metroState.bpm = songBpm;
    }
  } else {
    metroState.syncRate = 1;
    metroState.syncOffset = 0;
    metroState.beatsPerBar = 4;
    if (songBpm != null) metroState.bpm = songBpm;
  }

  renderMetroBeatDots();
  clearMetroVisualBeat();
  syncMetroUI();
}

// Track media elements already wired into the unified AudioContext graph
const _attachedMediaEls = new WeakSet();

function attachMediaElementsToAudioCtx(ctx) {
  if (!ctx) return;
  const ids = ['native-audio', 'stem-audio-vox', 'stem-audio-bg'];
  for (const id of ids) {
    const el = document.getElementById(id);
    if (!el || _attachedMediaEls.has(el)) continue;
    try {
      const src = ctx.createMediaElementSource(el);
      src.connect(ctx.destination);
      _attachedMediaEls.add(el);
    } catch (_) {
      // Ignore if already attached or browser forbids routing
    }
  }
}

function ensureMetroAudioCtx() {
  if (!metroState.audioCtx) {
    const Ctx = window.AudioContext || window.webkitAudioContext;
    if (!Ctx) return null;
    try {
      metroState.audioCtx = new Ctx({ latencyHint: 'interactive' });
    } catch (_) {
      metroState.audioCtx = new Ctx();
    }
  }
  // Unify song audio, stems, and metronome inside one sample-locked Web Audio mixer
  attachMediaElementsToAudioCtx(metroState.audioCtx);
  if (metroState.audioCtx.state === 'suspended') {
    metroState.audioCtx.resume().catch(() => {});
  }
  return metroState.audioCtx;
}

function stopScheduledMetroNodes() {
  if (!metroState.activeNodes.length) return;
  for (const osc of metroState.activeNodes) {
    try { osc.stop(); } catch (_) {}
  }
  metroState.activeNodes = [];
}

function resetMetroSyncSchedule() {
  metroState.scheduledKeys.clear();
  metroState.clockAnchorSong = null;
  metroState.clockAnchorCtx = null;
  stopScheduledMetroNodes();
}

function getSmoothedSongTime(audioEl, ctx) {
  const rawSong = audioEl.currentTime;
  const nowCtx = ctx.currentTime;
  if (metroState.clockAnchorSong === null || metroState.clockAnchorCtx === null) {
    metroState.clockAnchorSong = rawSong;
    metroState.clockAnchorCtx = nowCtx;
    return rawSong;
  }
  const predicted = metroState.clockAnchorSong + (nowCtx - metroState.clockAnchorCtx);
  const drift = rawSong - predicted;
  // Re-anchor hard on seeks / stalls; otherwise gently pull toward audioEl.currentTime
  if (Math.abs(drift) > 0.08) {
    metroState.clockAnchorSong = rawSong;
    metroState.clockAnchorCtx = nowCtx;
    return rawSong;
  }
  const smoothed = predicted + drift * 0.15;
  metroState.clockAnchorSong = smoothed;
  metroState.clockAnchorCtx = nowCtx;
  return smoothed;
}

function clearMetroVisualBeat() {
  if (metroState.pulseTimer) {
    clearTimeout(metroState.pulseTimer);
    metroState.pulseTimer = null;
  }
  metroFab?.classList.remove('pulse-downbeat', 'pulse-beat');
  metroBeatsEl?.querySelectorAll('.metro-beat-dot').forEach(dot => {
    dot.classList.remove('active', 'downbeat');
  });
  metroFabDotsEl?.querySelectorAll('.metro-fab-dot').forEach(dot => {
    dot.classList.remove('filled', 'downbeat', 'current');
  });
}

function flashMetroBeat(beatIdx, barNumber = null) {
  const isDownbeat = beatIdx === 0;
  if (barNumber != null && barNumber !== metroState.lastBarNumber) {
    metroState.lastBarNumber = barNumber;
    updateMetroSyncInfoText();
  }
  if (metroBeatsEl) {
    metroBeatsEl.querySelectorAll('.metro-beat-dot').forEach(dot => {
      const match = Number(dot.dataset.beat) === beatIdx;
      dot.classList.toggle('active', match);
      dot.classList.toggle('downbeat', match && isDownbeat);
    });
  }
  // Fill floating button dots progressively (1..beatIdx+1) for clear closed-popup visibility
  if (metroFabDotsEl) {
    metroFabDotsEl.querySelectorAll('.metro-fab-dot').forEach(dot => {
      const idx = Number(dot.dataset.beat);
      const isFilled = idx <= beatIdx;
      const isCurrent = idx === beatIdx;
      dot.classList.toggle('filled', isFilled);
      dot.classList.toggle('downbeat', isFilled && idx === 0);
      dot.classList.toggle('current', isCurrent);
    });
  }
  if (metroFab) {
    metroFab.classList.remove('pulse-downbeat', 'pulse-beat');
    metroFabWrap?.classList.remove('pulse-downbeat');
    metroFab.classList.add(isDownbeat ? 'pulse-downbeat' : 'pulse-beat');
    if (isDownbeat) metroFabWrap?.classList.add('pulse-downbeat');
    if (metroState.pulseTimer) clearTimeout(metroState.pulseTimer);
    metroState.pulseTimer = setTimeout(() => {
      metroFab?.classList.remove('pulse-downbeat', 'pulse-beat');
      metroFabWrap?.classList.remove('pulse-downbeat');
    }, 110);
  }
}

function scheduleMetroClick(beatIdx, time, barNumber = null) {
  const ctx = metroState.audioCtx;
  if (!ctx) return;

  const isDownbeat = beatIdx === 0;
  const osc = ctx.createOscillator();
  const gain = ctx.createGain();
  osc.type = isDownbeat ? 'triangle' : 'sine';
  osc.frequency.setValueAtTime(isDownbeat ? 1100 : 780, time);

  const peak = Math.max(0.0001, metroState.volume * (isDownbeat ? 0.55 : 0.36));
  gain.gain.setValueAtTime(peak, time);
  gain.gain.exponentialRampToValueAtTime(0.0001, time + 0.055);

  osc.connect(gain);
  gain.connect(ctx.destination);
  osc.start(time);
  osc.stop(time + 0.06);

  metroState.activeNodes.push(osc);
  osc.onended = () => {
    const idx = metroState.activeNodes.indexOf(osc);
    if (idx !== -1) metroState.activeNodes.splice(idx, 1);
  };

  const delayMs = Math.max(0, (time - ctx.currentTime) * 1000);
  setTimeout(() => {
    if (metroState.running && (metroState.mode === 'independent' || isSongAudioPlaying())) {
      flashMetroBeat(beatIdx, barNumber);
    }
  }, delayMs);
}

function metroScheduler() {
  const ctx = metroState.audioCtx;
  if (!ctx || !metroState.running) return;

  if (metroState.mode === 'independent') {
    const lookaheadSec = 0.1;
    while (metroState.nextNoteTime < ctx.currentTime + lookaheadSec) {
      scheduleMetroClick(metroState.currentBeat, metroState.nextNoteTime);
      const secPerBeat = 60.0 / metroState.bpm;
      metroState.nextNoteTime += secPerBeat;
      metroState.currentBeat = (metroState.currentBeat + 1) % metroState.beatsPerBar;
    }
    return;
  }

  // Sync Song mode: align beat 1 to each bar.start and subdivide by beatsPerBar
  const audioEl = getMetroAudioEl();
  if (!audioEl || audioEl.paused || audioEl.ended || metroState.syncBars.length === 0) {
    return;
  }

  const nowSong = getSmoothedSongTime(audioEl, ctx);
  const timingShiftSec = METRO_TRANSIENT_BIAS_SEC + (metroState.delayMs / 1000);
  const lookaheadSec = 0.14;
  const winEnd = nowSong + lookaheadSec;
  const bars = metroState.syncBars;
  const nBeats = metroState.beatsPerBar;
  const rate = metroState.syncRate;
  const maxReasonableDur = metroState.medianBarDur * 2.2;

  for (let i = 0; i < bars.length; i++) {
    const bar = bars[i];
    if (bar.end + timingShiftSec < nowSong - 0.08) continue;
    if (bar.start + timingShiftSec > winEnd) break;

    const rawDur = bar.end - bar.start;
    const effDur = rawDur > maxReasonableDur ? metroState.medianBarDur : rawDur;

    if (rate === 0.5) {
      // Half rate: spread nBeats across every 2 consecutive bars so downbeat lands on even bars
      const groupStartIdx = i - (i % 2);
      const b0 = bars[groupStartIdx];
      const b1 = bars[groupStartIdx + 1];
      const rawPairDur = b1 ? (b1.end - b0.start) : effDur * 2;
      const effPairDur = rawPairDur > maxReasonableDur * 2 ? metroState.medianBarDur * 2 : rawPairDur;
      const step = effPairDur / nBeats;

      for (let b = 0; b < nBeats; b++) {
        const beatTime = b0.start + b * step + timingShiftSec;
        if (beatTime < nowSong - 0.02 || beatTime > winEnd) continue;
        const key = `h:${groupStartIdx}:${b}`;
        if (metroState.scheduledKeys.has(key)) continue;
        metroState.scheduledKeys.add(key);

        const beatIdx = (b + metroState.syncOffset) % nBeats;
        const whenCtx = ctx.currentTime + Math.max(0, beatTime - nowSong);
        scheduleMetroClick(beatIdx, whenCtx, bar.barNumber);
      }
      continue;
    }

    // 1× (1 cycle/bar) or 2× (2 cycles/bar), always aligned to bar.start
    const cycles = rate === 2 ? 2 : 1;
    const totalClicks = nBeats * cycles;
    const step = effDur / totalClicks;

    for (let c = 0; c < totalClicks; c++) {
      const beatTime = bar.start + c * step + timingShiftSec;
      if (beatTime < nowSong - 0.02 || beatTime > winEnd) continue;
      const key = `${rate}:${i}:${c}`;
      if (metroState.scheduledKeys.has(key)) continue;
      metroState.scheduledKeys.add(key);

      const beatIdx = (c + metroState.syncOffset) % nBeats;
      const whenCtx = ctx.currentTime + Math.max(0, beatTime - nowSong);
      scheduleMetroClick(beatIdx, whenCtx, bar.barNumber);
    }
  }
}

function startMetronome() {
  const ctx = ensureMetroAudioCtx();
  if (!ctx) {
    setMetroStatus('Web Audio not supported in this browser.');
    return;
  }
  metroState.running = true;
  metroState.currentBeat = 0;
  metroState.nextNoteTime = ctx.currentTime + 0.04;
  resetMetroSyncSchedule();
  if (metroState.timerId) clearInterval(metroState.timerId);
  metroState.timerId = setInterval(metroScheduler, 20);
  metroScheduler();
  syncMetroUI();
}

function stopMetronome() {
  metroState.running = false;
  if (metroState.timerId) {
    clearInterval(metroState.timerId);
    metroState.timerId = null;
  }
  resetMetroSyncSchedule();
  clearMetroVisualBeat();
  syncMetroUI();
}

function setMetroMode(nextMode) {
  if (nextMode !== 'sync' && nextMode !== 'independent') return;
  if (metroState.mode === nextMode) return;
  metroState.mode = nextMode;
  saveCurrentMetroPrefs();
  resetMetroSyncSchedule();
  clearMetroVisualBeat();
  if (metroState.running) {
    const ctx = ensureMetroAudioCtx();
    if (ctx && nextMode === 'independent') {
      metroState.currentBeat = 0;
      metroState.nextNoteTime = ctx.currentTime + 0.04;
    }
    metroScheduler();
  }
  syncMetroUI();
}

function setMetroPopupOpen(open) {
  if (!metroPopup || !metroFab) return;
  metroPopup.classList.toggle('open', open);
  metroPopup.setAttribute('aria-hidden', open ? 'false' : 'true');
  metroFab.classList.toggle('is-open', open);
  metroFabWrap?.classList.toggle('is-open', open);
  metroFab.setAttribute('aria-expanded', open ? 'true' : 'false');
}

metroQuickToggle?.addEventListener('click', (e) => {
  e.stopPropagation();
  if (metroState.running) stopMetronome();
  else startMetronome();
});

metroFab?.addEventListener('click', (e) => {
  e.stopPropagation();
  const isOpen = metroPopup?.classList.contains('open');
  setMetroPopupOpen(!isOpen);
});
metroCloseBtn?.addEventListener('click', () => setMetroPopupOpen(false));
// Keep panel open while interacting with the app until the user presses the X button (or metronome icon).

metroModeToggle?.addEventListener('click', (e) => {
  const btn = e.target.closest('[data-metro-mode]');
  if (!btn) return;
  setMetroMode(btn.dataset.metroMode);
});

metroStartBtn?.addEventListener('click', () => {
  if (metroState.running) stopMetronome();
  else startMetronome();
});

metroBpmDown?.addEventListener('click', () => setMetronomeBpm(metroState.bpm - 1));
metroBpmUp?.addEventListener('click', () => setMetronomeBpm(metroState.bpm + 1));
metroBpmSlider?.addEventListener('input', (e) => setMetronomeBpm(e.target.value));
metroBpmInput?.addEventListener('change', (e) => setMetronomeBpm(e.target.value));
metroBpmInput?.addEventListener('keydown', (e) => {
  if (e.key === 'Enter') {
    setMetronomeBpm(e.target.value);
    metroBpmInput.blur();
  }
});

metroHalfBtn?.addEventListener('click', () => {
  setMetronomeBpm(metroState.bpm / 2);
  setMetroStatus(`Halved to ${metroState.bpm} BPM`);
});
metroDoubleBtn?.addEventListener('click', () => {
  setMetronomeBpm(metroState.bpm * 2);
  setMetroStatus(`Doubled to ${metroState.bpm} BPM`);
});

metroTapBtn?.addEventListener('click', () => {
  const now = performance.now();
  const taps = metroState.tapTimes;
  if (taps.length > 0 && now - taps[taps.length - 1] > 2200) {
    taps.length = 0;
  }
  taps.push(now);
  if (taps.length > 6) taps.shift();
  if (taps.length >= 2) {
    let sum = 0;
    for (let i = 1; i < taps.length; i++) sum += taps[i] - taps[i - 1];
    const avgMs = sum / (taps.length - 1);
    if (avgMs > 0) {
      setMetronomeBpm(60000 / avgMs);
      setMetroStatus(`Tapped: ${metroState.bpm} BPM`);
    }
  } else {
    setMetroStatus('Tap again…', 1500);
  }
});

metroSyncRateGroup?.addEventListener('click', (e) => {
  const btn = e.target.closest('[data-metro-sync-rate]');
  if (!btn) return;
  metroState.syncRate = Number(btn.dataset.metroSyncRate) || 1;
  saveCurrentMetroPrefs();
  resetMetroSyncSchedule();
  clearMetroVisualBeat();
  if (metroState.running && metroState.mode === 'sync' && isSongAudioPlaying()) {
    metroScheduler();
  }
  syncMetroUI();
});

function shiftMetroSyncOffset(delta) {
  const n = metroState.beatsPerBar || 4;
  metroState.syncOffset = ((metroState.syncOffset + delta) % n + n) % n;
  saveCurrentMetroPrefs();
  resetMetroSyncSchedule();
  clearMetroVisualBeat();
  if (metroState.running && metroState.mode === 'sync' && isSongAudioPlaying()) {
    metroScheduler();
  }
  syncMetroUI();
}
metroOffsetPrev?.addEventListener('click', () => shiftMetroSyncOffset(-1));
metroOffsetNext?.addEventListener('click', () => shiftMetroSyncOffset(1));

function setMetroDelayMs(nextMs) {
  const clamped = Math.max(-250, Math.min(250, Math.round(Number(nextMs) || 0)));
  metroState.delayMs = clamped;
  saveCurrentMetroPrefs();
  resetMetroSyncSchedule();
  if (metroState.running && metroState.mode === 'sync' && isSongAudioPlaying()) {
    metroScheduler();
  }
  syncMetroUI();
}
metroDelayMinus?.addEventListener('click', () => setMetroDelayMs(metroState.delayMs - 10));
metroDelayPlus?.addEventListener('click', () => setMetroDelayMs(metroState.delayMs + 10));
metroDelaySlider?.addEventListener('input', (e) => setMetroDelayMs(e.target.value));
metroDelayVal?.addEventListener('click', () => setMetroDelayMs(0));

metroSigGroup?.addEventListener('click', (e) => {
  const btn = e.target.closest('[data-metro-beats]');
  if (!btn) return;
  metroState.beatsPerBar = Number(btn.dataset.metroBeats) || 4;
  metroState.syncOffset = metroState.syncOffset % metroState.beatsPerBar;
  metroState.currentBeat = 0;
  saveCurrentMetroPrefs();
  resetMetroSyncSchedule();
  renderMetroBeatDots();
  syncMetroUI();
});

metroVolSlider?.addEventListener('input', (e) => {
  metroState.volume = Math.max(0, Math.min(1, Number(e.target.value) / 100));
  saveCurrentMetroPrefs();
});

metroSaveBtn?.addEventListener('click', async () => {
  if (!currentSong || !currentSong.song_id) return;
  const targetBpm = metroState.bpm;
  metroSaveBtn.disabled = true;
  try {
    const res = await fetch(`/api/songs/${encodeURIComponent(currentSong.song_id)}/update`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ bpm: targetBpm, bpm_source: 'manual' }),
    });
    if (!res.ok) throw new Error(`HTTP ${res.status}`);
    currentSong.bpm = targetBpm;
    currentSong.bpm_source = 'manual';
    metroState.songInitialBpm = targetBpm;
    if (typeof allSongsCache !== 'undefined' && Array.isArray(allSongsCache)) {
      const entry = allSongsCache.find(s => s.song_id === currentSong.song_id);
      if (entry) entry.bpm = targetBpm;
    }
    setMetroStatus(`Saved ${targetBpm} BPM to song`);
  } catch (err) {
    setMetroStatus(`Save failed: ${err.message}`, 3500);
  } finally {
    syncMetroUI();
  }
});

// Keep Sync Song mode tightly locked to master audio playback (Full, Vocals, or BG)
const _metroAudio = getMetroAudioEl();
_metroAudio?.addEventListener('play', () => {
  // Always ensure the unified AudioContext mixer is attached & resumed on playback
  ensureMetroAudioCtx();
  if (metroState.mode === 'sync' && metroState.running) {
    resetMetroSyncSchedule();
    metroScheduler();
  }
  syncMetroUI();
});
_metroAudio?.addEventListener('playing', () => {
  syncMetroUI();
});
_metroAudio?.addEventListener('pause', () => {
  if (metroState.mode === 'sync') {
    resetMetroSyncSchedule();
    clearMetroVisualBeat();
  }
  syncMetroUI();
});
_metroAudio?.addEventListener('ended', () => {
  if (metroState.mode === 'sync') {
    resetMetroSyncSchedule();
    clearMetroVisualBeat();
  }
  syncMetroUI();
});
_metroAudio?.addEventListener('seeked', () => {
  if (metroState.mode === 'sync') {
    resetMetroSyncSchedule();
    metroState.lastBarNumber = null;
    if (metroState.running && isSongAudioPlaying()) metroScheduler();
  }
  updateMetroSyncInfoText();
});

if (metroVolSlider) metroVolSlider.value = String(Math.round(metroState.volume * 100));
renderMetroBeatDots();
if (currentSong) {
  setMetronomeFromSong(currentSong);
} else {
  syncMetroUI();
}

// ==========================================
// Shift / Anchor All Lyrics Modal (after DOM element exists)
// ==========================================
const shiftModal = document.getElementById('shift-lyrics-modal');
const shiftInfoText = document.getElementById('shift-lyrics-info');
const shiftCustomInput = document.getElementById('shift-custom-input');
const shiftStatusMsg = document.getElementById('shift-lyrics-status');

function getFirstLrcTimeFromSong(song) {
  const lrc = song?.lrc_lyrics || '';
  const m = lrc.match(/\[(\d+):(\d+(?:\.\d+)?)\]/);
  if (!m) return null;
  return parseInt(m[1], 10) * 60 + parseFloat(m[2]);
}

function fmtSec(sec) {
  if (sec == null || !isFinite(sec)) return '--:--';
  const s = Math.max(0, sec);
  const m = Math.floor(s / 60);
  const r = Math.floor(s % 60);
  return `${m}:${String(r).padStart(2, '0')}`;
}

let currentShiftScope = 'all';

function updateShiftScopeUI() {
  document.querySelectorAll('[data-shift-scope]').forEach(b => {
    b.classList.toggle('active', b.getAttribute('data-shift-scope') === currentShiftScope);
  });
  const firstLrc = getFirstLrcTimeFromSong(currentSong);
  const curTime = nativeAudio.currentTime || 0;
  if (shiftInfoText) {
    if (firstLrc == null) {
      shiftInfoText.textContent = 'This song has no timestamped [mm:ss] LRC lyrics to shift.';
    } else if (currentShiftScope === 'after') {
      shiftInfoText.textContent = `Nudge/apply will shift lines at or after ${fmtSec(curTime)} (${curTime.toFixed(1)}s) onward.`;
    } else if (currentShiftScope === 'before') {
      shiftInfoText.textContent = `Nudge/apply will shift lines at or before ${fmtSec(curTime)} (${curTime.toFixed(1)}s).`;
    } else {
      const estDelta = (curTime - firstLrc).toFixed(1);
      shiftInfoText.textContent = `First lyric is at ${fmtSec(firstLrc)} (${firstLrc.toFixed(1)}s). Playhead is ${fmtSec(curTime)} → anchoring shifts all lines by ${estDelta > 0 ? '+' : ''}${estDelta}s.`;
    }
  }
}

document.querySelectorAll('[data-shift-scope]').forEach(btn => {
  btn.addEventListener('click', () => {
    currentShiftScope = btn.getAttribute('data-shift-scope') || 'all';
    updateShiftScopeUI();
  });
});

function openShiftModal() {
  if (!currentSong) return;
  updateShiftScopeUI();
  if (shiftStatusMsg) shiftStatusMsg.textContent = '';
  shiftModal?.classList.add('open');
}

async function applyLyricShift(payload) {
  if (!currentSong || !currentSong.song_id) return;
  if (shiftStatusMsg) {
    shiftStatusMsg.style.color = 'var(--accent)';
    shiftStatusMsg.textContent = 'Shifting lyrics...';
  }
  try {
    const res = await fetch(`/api/songs/${encodeURIComponent(currentSong.song_id)}/shift_lyrics`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    });
    const data = await res.json();
    if (!res.ok) throw new Error(data.detail || 'Shift failed');
    const savedTime = nativeAudio.currentTime || 0;
    const wasPlaying = !nativeAudio.paused && !nativeAudio.ended;
    loadSongIntoWorkspace(data.song);
    if (savedTime > 0) {
      try { nativeAudio.currentTime = savedTime; } catch (_) {}
    }
    if (wasPlaying) nativeAudio.play().catch(() => {});
    if (shiftStatusMsg) {
      shiftStatusMsg.style.color = '#34d399';
      shiftStatusMsg.textContent = `✅ Shifted by ${data.delta_sec >= 0 ? '+' : ''}${data.delta_sec}s!`;
    }
    const firstLrc = getFirstLrcTimeFromSong(data.song);
    if (shiftInfoText && firstLrc != null) {
      const curTime = nativeAudio.currentTime || 0;
      shiftInfoText.textContent = `First lyric is now at ${fmtSec(firstLrc)} (${firstLrc.toFixed(1)}s). Current playback is ${fmtSec(curTime)}.`;
    }
  } catch (e) {
    if (shiftStatusMsg) {
      shiftStatusMsg.style.color = '#ef4444';
      shiftStatusMsg.textContent = 'Error: ' + e.message;
    }
  }
}

document.getElementById('btn-shift-lyrics-open')?.addEventListener('click', openShiftModal);
document.getElementById('shift-modal-close')?.addEventListener('click', () => shiftModal?.classList.remove('open'));
shiftModal?.addEventListener('click', (e) => {
  if (e.target === shiftModal) shiftModal.classList.remove('open');
});
document.getElementById('btn-anchor-first-lyric')?.addEventListener('click', () => {
  applyLyricShift({ anchor_time: nativeAudio.currentTime || 0, scope: 'all' });
});
document.querySelectorAll('[data-shift-delta]').forEach(btn => {
  btn.addEventListener('click', () => {
    const delta = parseFloat(btn.getAttribute('data-shift-delta'));
    if (!isNaN(delta)) {
      applyLyricShift({ delta_sec: delta, scope: currentShiftScope, pivot_time: nativeAudio.currentTime || 0 });
    }
  });
});
document.getElementById('btn-shift-custom-apply')?.addEventListener('click', () => {
  const delta = parseFloat(shiftCustomInput?.value || '');
  if (isNaN(delta)) return;
  applyLyricShift({ delta_sec: delta, scope: currentShiftScope, pivot_time: nativeAudio.currentTime || 0 });
});

// ==========================================
// Deep Re-Align (Global MMS_FA, Ignore LRC)
// ==========================================
let deepAlignPollTimer = null;

function stopDeepAlignPolling() {
  if (deepAlignPollTimer) {
    clearTimeout(deepAlignPollTimer);
    deepAlignPollTimer = null;
  }
}

async function pollDeepAlignStatus(songId) {
  stopDeepAlignPolling();
  const statusBox = document.getElementById('status-box');
  const statusText = document.getElementById('status-text');
  const progressBar = document.getElementById('progress-bar');
  const btn = document.getElementById('btn-deep-realign');
  const icon = document.getElementById('deep-align-icon');
  const text = document.getElementById('deep-align-text');

  try {
    const res = await fetch(`/api/songs/${encodeURIComponent(songId)}/deep_align/status`);
    if (!res.ok) return;
    const st = await res.json();
    if (!currentSong || currentSong.song_id !== songId) return;

    if (st.in_progress) {
      if (btn) btn.disabled = true;
      if (icon) icon.textContent = '⏳';
      if (text) text.textContent = `Deep Align ${st.progress || 0}%`;
      showTaskBanner(`${st.message || 'Global aligning…'} — ${st.progress || 0}%`, st.progress || 0, 'progress');
      deepAlignPollTimer = setTimeout(() => pollDeepAlignStatus(songId), 1500);
    } else if (st.error) {
      if (btn) btn.disabled = false;
      if (icon) icon.textContent = '🎯';
      if (text) text.textContent = 'Deep Re-Align (Ignore LRC)';
      showTaskBanner(`Deep Re-Align failed: ${st.error}`, 100, 'error');
    } else if (st.done) {
      if (btn) btn.disabled = false;
      if (icon) icon.textContent = '🎯';
      if (text) text.textContent = 'Deep Re-Align (Ignore LRC)';
      showTaskBanner(`✓ ${st.message || 'Deep alignment complete!'}`, 100, 'ready');
      setTimeout(() => {
        if (!currentStemStatus?.in_progress) hideTaskBanner();
      }, 4000);
      // Reload song & sidebar badges
      const sRes = await fetch(`/api/songs/${encodeURIComponent(songId)}`);
      if (sRes.ok) {
        const updated = await sRes.json();
        loadSongIntoWorkspace(updated);
      }
      if (typeof loadLibraryList === 'function') loadLibraryList();
    }
  } catch (e) {
    console.warn('Deep align poll error:', e);
  }
}

document.getElementById('btn-deep-realign')?.addEventListener('click', async () => {
  if (!currentSong || !currentSong.song_id) return;
  const songId = currentSong.song_id;
  const usesVox = Boolean(currentStemStatus && currentStemStatus.available);
  const ok = await appConfirm({
    title: 'Deep Align (Ignore LRC)',
    message:
      `Run global MMS_FA alignment ignoring all LRC timestamps?\n\n` +
      `Audio source: ${usesVox ? 'Isolated vocals.opus stem (best accuracy)' : 'Full mix (separate stems first for best results)'}\n` +
      `Estimated time: ~50–80s on CPU.\n\n` +
      `Your existing alignment stays saved so you can switch back anytime.`,
    okText: 'Run Deep Align',
  });
  if (!ok) return;

  try {
    const res = await fetch(`/api/songs/${encodeURIComponent(songId)}/deep_align`, { method: 'POST' });
    const data = await res.json();
    if (!res.ok) throw new Error(data.detail || 'Failed to start deep alignment');
    pollDeepAlignStatus(songId);
  } catch (e) {
    alert('Deep Re-Align failed: ' + e.message);
  }
});

// ==========================================
// Smart Format Detection inside Fetch & Sync Modal
// ==========================================
const modalLrcOffsetBar = document.getElementById('lrc-offset-toolbar');
const modalFormatBanner = document.getElementById('lyrics-format-banner');
const modalDeepAlignBtn = document.getElementById('btn-modal-deep-align');
const modalDeepAlignText = document.getElementById('modal-deep-align-text');

function detectModalLyricsFormat() {
  if (!searchLyricTextarea) return;
  const raw = searchLyricTextarea.value || '';
  const nonEmpty = raw.split('\n').map(l => l.trim()).filter(Boolean);
  if (nonEmpty.length === 0) {
    if (modalFormatBanner) modalFormatBanner.style.display = 'none';
    if (modalLrcOffsetBar) modalLrcOffsetBar.style.display = 'flex';
    return;
  }

  const tsRegex = /\[(\d{1,2}):(\d{2}(?:\.\d+)?)\]/;
  const lrcMatches = nonEmpty.filter(l => tsRegex.test(l));
  const isLrc = lrcMatches.length >= Math.max(1, Math.floor(nonEmpty.length * 0.25));
  const hasVox = Boolean(currentStemStatus && currentStemStatus.available);
  const srcNote = hasVox ? 'using isolated <strong>vocals.opus</strong>' : 'using full mix <em>(separate stems first for best accuracy)</em>';

  if (modalFormatBanner) modalFormatBanner.style.display = 'block';

  if (isLrc) {
    if (modalLrcOffsetBar) modalLrcOffsetBar.style.display = 'flex';
    // Check if last timestamp exceeds song duration
    let maxTs = 0;
    lrcMatches.forEach(l => {
      const m = l.match(tsRegex);
      if (m) maxTs = Math.max(maxTs, parseInt(m[1], 10) * 60 + parseFloat(m[2]));
    });
    const dur = Number(currentSong?.duration || currentSong?.metadata?.duration || 0);
    const mismatch = dur > 0 && maxTs > dur + 8;

    if (mismatch) {
      modalFormatBanner.style.background = 'rgba(245, 158, 11, 0.14)';
      modalFormatBanner.style.borderColor = 'rgba(245, 158, 11, 0.4)';
      modalFormatBanner.style.color = '#fcd34d';
      modalFormatBanner.innerHTML =
        `⚠️ <strong>Timestamped LRC (${lrcMatches.length} lines)</strong> ends at <strong>${Math.round(maxTs)}s</strong>, past track end (<strong>${Math.round(dur)}s</strong>).<br>` +
        `Recommended: <strong>🎯 Deep Align (Ignore LRC)</strong> — ${srcNote}.`;
      if (modalDeepAlignBtn) modalDeepAlignBtn.style.boxShadow = '0 0 0 2px #a78bfa';
      if (applySearchLyricsBtn) applySearchLyricsBtn.style.boxShadow = '';
    } else {
      modalFormatBanner.style.background = 'rgba(16, 185, 129, 0.12)';
      modalFormatBanner.style.borderColor = 'rgba(16, 185, 129, 0.35)';
      modalFormatBanner.style.color = '#6ee7b7';
      modalFormatBanner.innerHTML =
        `🟢 <strong>Timestamped LRC detected (${lrcMatches.length} lines)</strong>.<br>` +
        `Recommended: <strong>💾 Apply & Sync LRC</strong> (instant), or use <strong>🎯 Deep Align</strong> if timings feel off.`;
      if (applySearchLyricsBtn) applySearchLyricsBtn.style.boxShadow = '0 0 0 2px #34d399';
      if (modalDeepAlignBtn) modalDeepAlignBtn.style.boxShadow = '';
    }
    if (applySearchLyricsBtn) applySearchLyricsBtn.style.display = 'flex';
    if (modalDeepAlignText) modalDeepAlignText.textContent = 'Deep Align (Ignore LRC)';
  } else {
    // Plain text lyrics (no timestamps)
    if (modalLrcOffsetBar) modalLrcOffsetBar.style.display = 'none';
    modalFormatBanner.style.background = 'rgba(139, 92, 246, 0.16)';
    modalFormatBanner.style.borderColor = 'rgba(139, 92, 246, 0.45)';
    modalFormatBanner.style.color = '#ddd6fe';
    modalFormatBanner.innerHTML =
      `🟣 <strong>Plain-text lyrics detected (${nonEmpty.length} lines, no timestamps)</strong>.<br>` +
      `Recommended: <strong>🎯 Deep Align with Audio</strong> — globally syncs every word ${srcNote} (~50–80s).`;
    if (applySearchLyricsBtn) applySearchLyricsBtn.style.display = 'none';
    if (modalDeepAlignBtn) modalDeepAlignBtn.style.boxShadow = '0 0 0 2px #a78bfa';
    if (modalDeepAlignText) modalDeepAlignText.textContent = hasVox ? 'Deep Align (vocals.opus)' : 'Deep Align with Audio';
  }
}

searchLyricTextarea?.addEventListener('input', detectModalLyricsFormat);
submitSearchLyricsBtn?.addEventListener('click', () => {
  setTimeout(detectModalLyricsFormat, 400);
});
// Also detect when modal opens
const _origOpenSearchModal = document.getElementById('btn-fetch-syncedlyrics');
_origOpenSearchModal?.addEventListener('click', () => setTimeout(detectModalLyricsFormat, 80));

modalDeepAlignBtn?.addEventListener('click', async () => {
  if (!currentSong || !currentSong.song_id) return;
  const text = (searchLyricTextarea?.value || '').trim();
  if (!text) {
    alert('Paste plain-text or LRC lyrics first, or click Search Online.');
    return;
  }
  const songId = currentSong.song_id;
  modalDeepAlignBtn.disabled = true;
  try {
    const res = await fetch(`/api/songs/${encodeURIComponent(songId)}/deep_align`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ lyrics_text: text, source: window._modalLyricsFromAsr ? 'asr' : 'deep' }),
    });
    window._modalLyricsFromAsr = false;
    const data = await res.json();
    if (!res.ok) throw new Error(data.detail || 'Failed to start deep alignment');
    if (lyricsSearchModal) lyricsSearchModal.style.display = 'none';
    pollDeepAlignStatus(songId);
  } catch (e) {
    alert('Deep Align failed: ' + e.message);
  } finally {
    modalDeepAlignBtn.disabled = false;
  }
});

// ==========================================
// Batch Stem Manager Modal
// ==========================================
const batchModal = document.getElementById('batch-stems-modal');
const batchSongList = document.getElementById('batch-song-list');
const batchSummaryStats = document.getElementById('batch-summary-stats');
const batchSearchInput = document.getElementById('batch-search-input');
const batchSelectedMeta = document.getElementById('batch-selected-meta');
const batchStartBtn = document.getElementById('btn-batch-start');
const batchProgressPanel = document.getElementById('batch-progress-panel');
const batchProgressTitle = document.getElementById('batch-progress-title');
const batchCurrentBar = document.getElementById('batch-current-bar');
const batchProgressMeta = document.getElementById('batch-progress-meta');

let batchFilter = 'no_stems';
let batchSelectedIds = new Set();
let batchStatus = null;
let batchPollTimer = null;

function fmtBatchDur(sec) {
  const s = Math.max(0, Math.round(Number(sec) || 0));
  const h = Math.floor(s / 3600);
  const m = Math.floor((s % 3600) / 60);
  const r = s % 60;
  if (h > 0) return `${h}h ${m}m`;
  return `${m}:${String(r).padStart(2, '0')}`;
}

function getBatchVisibleSongs() {
  const q = (batchSearchInput?.value || '').trim().toLowerCase();
  return (librarySongs || []).filter(s => {
    if (batchFilter === 'no_stems' && s.has_stems) return false;
    if (batchFilter === 'done' && !s.has_stems) return false;
    if (batchFilter === 'favorites' && !s.is_favorite) return false;
    if (q) {
      const hay = `${s.title || ''} ${s.artist || ''}`.toLowerCase();
      if (!hay.includes(q)) return false;
    }
    return true;
  });
}

function updateBatchSelectedMeta() {
  let estSec = 0;
  const byId = new Map((librarySongs || []).map(s => [s.song_id, s]));
  batchSelectedIds.forEach(id => {
    const s = byId.get(id);
    if (s) estSec += (Number(s.duration) || 240) * 1.15;
  });
  const count = batchSelectedIds.size;
  if (batchSelectedMeta) {
    batchSelectedMeta.textContent = count > 0
      ? `${count} selected · ~${fmtBatchDur(estSec)} est.`
      : '0 selected';
  }
  if (batchStartBtn) {
    batchStartBtn.disabled = count === 0;
    batchStartBtn.textContent = batchStatus?.running
      ? `➕ Add ${count} to Queue`
      : `🚀 Start Batch (${count})`;
  }
}

function renderBatchSongList() {
  if (!batchSongList) return;
  const total = (librarySongs || []).length;
  const withStems = (librarySongs || []).filter(s => s.has_stems).length;
  if (batchSummaryStats) {
    batchSummaryStats.textContent = `${withStems} / ${total} songs have stems · ${total - withStems} remaining`;
  }

  const runningId = batchStatus?.current_song_id;
  const queuedSet = new Set(batchStatus?.queued_ids || []);
  const failedMap = new Map((batchStatus?.failed || []).map(x => [x.song_id, x.error]));

  const visible = getBatchVisibleSongs();
  if (!visible.length) {
    batchSongList.innerHTML = '<div style="padding: 1.5rem; text-align: center; color: var(--text-muted); font-size: 0.85rem;">No songs match this filter.</div>';
    updateBatchSelectedMeta();
    return;
  }

  batchSongList.innerHTML = visible.map(s => {
    const checked = batchSelectedIds.has(s.song_id);
    const isRunning = runningId === s.song_id;
    const isQueued = queuedSet.has(s.song_id);
    const err = failedMap.get(s.song_id);
    let badge = '<span style="color: var(--text-muted);">No stems</span>';
    if (isRunning) badge = `<span style="color: #38bdf8; font-weight: 700;">⏳ ${batchStatus.current_progress || 0}%</span>`;
    else if (isQueued) badge = '<span style="color: #fbbf24;">🕒 Queued</span>';
    else if (s.has_stems) badge = '<span style="color: #34d399;">✅ Stems</span>';
    else if (err) badge = `<span style="color: #f87171;" title="${String(err).replace(/"/g, '&quot;')}">❌ Failed</span>`;

    const star = s.is_favorite ? '★ ' : '';
    const title = String(s.title || s.filename || s.song_id).replace(/</g, '&lt;');
    const artist = String(s.artist || '').replace(/</g, '&lt;');
    return `<label class="batch-song-row ${isRunning ? 'is-running' : ''}" data-batch-id="${s.song_id}">
      <input type="checkbox" ${checked ? 'checked' : ''} data-batch-cb="${s.song_id}" style="cursor: pointer;">
      <div style="min-width: 0;">
        <div style="white-space: nowrap; overflow: hidden; text-overflow: ellipsis; font-weight: 600;">${star}${title}</div>
        <div style="white-space: nowrap; overflow: hidden; text-overflow: ellipsis; font-size: 0.74rem; color: var(--text-muted);">${artist}</div>
      </div>
      <div style="text-align: right; font-family: var(--font-mono); font-size: 0.76rem; color: var(--text-muted);">${fmtBatchDur(s.duration)}</div>
      <div style="text-align: right; font-size: 0.74rem;">${badge}</div>
    </label>`;
  }).join('');

  batchSongList.querySelectorAll('[data-batch-cb]').forEach(cb => {
    cb.addEventListener('change', () => {
      const id = cb.getAttribute('data-batch-cb');
      if (cb.checked) batchSelectedIds.add(id);
      else batchSelectedIds.delete(id);
      updateBatchSelectedMeta();
    });
  });

  updateBatchSelectedMeta();
}

function updateBatchProgressUI(st) {
  batchStatus = st;
  if (!batchProgressPanel) return;
  if (st.running) {
    batchProgressPanel.style.display = 'block';
    const done = st.done_count || 0;
    const total = st.total || 0;
    const pct = st.current_progress || 0;
    const eta = st.current_eta ? ` · ETA ${st.current_eta}` : '';
    if (batchProgressTitle) {
      batchProgressTitle.textContent = `Running ${Math.min(done + 1, total)}/${total}: ${st.current_title || 'Preparing...'}`;
    }
    if (batchCurrentBar) {
      batchCurrentBar.style.backgroundColor = '';
      batchCurrentBar.style.width = `${Math.max(3, pct)}%`;
    }
    if (batchProgressMeta) {
      batchProgressMeta.textContent = `${st.current_stage || 'Separating...'} — ${pct}%${eta} · ${st.queued_ids?.length || 0} more queued${st.cancel_requested ? ' (stopping after current)' : ''}`;
    }
  } else if (st.total > 0 && st.done_count >= st.total) {
    batchProgressPanel.style.display = 'block';
    if (batchProgressTitle) {
      batchProgressTitle.textContent = `✅ Batch complete (${st.completed_ids?.length || 0} succeeded, ${st.failed?.length || 0} failed)`;
    }
    if (batchCurrentBar) {
      batchCurrentBar.style.backgroundColor = '#34d399';
      batchCurrentBar.style.width = '100%';
    }
    if (batchProgressMeta) batchProgressMeta.textContent = 'All queued songs finished.';
  } else {
    batchProgressPanel.style.display = 'none';
  }
}

async function pollBatchStatus() {
  if (batchPollTimer) { clearTimeout(batchPollTimer); batchPollTimer = null; }
  try {
    const res = await fetch('/api/stems/batch/status');
    if (!res.ok) return;
    const st = await res.json();
    const prevDone = batchStatus?.done_count ?? -1;
    updateBatchProgressUI(st);
    if (st.done_count !== prevDone && typeof loadLibraryList === 'function') {
      await loadLibraryList();
    }
    if (batchModal?.classList.contains('open')) {
      renderBatchSongList();
    }
    if (st.running) {
      batchPollTimer = setTimeout(pollBatchStatus, 2000);
    }
  } catch (e) {
    console.warn('Batch status poll failed:', e);
  }
}

document.getElementById('btn-open-batch-stems')?.addEventListener('click', async () => {
  batchModal?.classList.add('open');
  if (typeof loadLibraryList === 'function') await loadLibraryList();
  renderBatchSongList();
  pollBatchStatus();
});
['batch-modal-close', 'btn-batch-close-footer'].forEach(id => {
  document.getElementById(id)?.addEventListener('click', () => batchModal?.classList.remove('open'));
});
batchModal?.addEventListener('click', (e) => {
  if (e.target === batchModal) batchModal.classList.remove('open');
});
batchSearchInput?.addEventListener('input', renderBatchSongList);
document.querySelectorAll('[data-batch-filter]').forEach(btn => {
  btn.addEventListener('click', () => {
    batchFilter = btn.getAttribute('data-batch-filter') || 'no_stems';
    document.querySelectorAll('[data-batch-filter]').forEach(b => b.classList.toggle('active', b === btn));
    renderBatchSongList();
  });
});
document.getElementById('btn-batch-select-20')?.addEventListener('click', () => {
  batchSelectedIds.clear();
  getBatchVisibleSongs().slice(0, 20).forEach(s => batchSelectedIds.add(s.song_id));
  renderBatchSongList();
});
document.getElementById('btn-batch-select-40')?.addEventListener('click', () => {
  batchSelectedIds.clear();
  getBatchVisibleSongs().slice(0, 40).forEach(s => batchSelectedIds.add(s.song_id));
  renderBatchSongList();
});
document.getElementById('btn-batch-select-all')?.addEventListener('click', () => {
  getBatchVisibleSongs().forEach(s => batchSelectedIds.add(s.song_id));
  renderBatchSongList();
});
document.getElementById('btn-batch-clear')?.addEventListener('click', () => {
  batchSelectedIds.clear();
  renderBatchSongList();
});
batchStartBtn?.addEventListener('click', async () => {
  const ids = Array.from(batchSelectedIds);
  if (!ids.length) return;
  try {
    const res = await fetch('/api/stems/batch', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ song_ids: ids, force: false }),
    });
    const st = await res.json();
    if (!res.ok) throw new Error(st.detail || 'Failed to start batch');
    batchSelectedIds.clear();
    updateBatchProgressUI(st);
    renderBatchSongList();
    pollBatchStatus();
  } catch (e) {
    alert('Batch start failed: ' + e.message);
  }
});
document.getElementById('btn-batch-cancel')?.addEventListener('click', async () => {
  try {
    const res = await fetch('/api/stems/batch/cancel', { method: 'POST' });
    const st = await res.json();
    updateBatchProgressUI(st);
    renderBatchSongList();
  } catch (e) {
    console.warn('Batch cancel failed:', e);
  }
});

// ==========================================
// Keyboard Shortcuts: Space (Play/Pause), Ctrl+/ (Search), Arrows + Enter (Pick Song)
// ==========================================
let sidebarKbdIndex = -1;

function getSidebarItems() {
  return Array.from(document.querySelectorAll('#song-list .sidebar-song-item'));
}

function setSidebarKbdSelection(idx) {
  const items = getSidebarItems();
  items.forEach(el => el.classList.remove('kbd-selected'));
  if (!items.length) {
    sidebarKbdIndex = -1;
    return;
  }
  sidebarKbdIndex = Math.max(0, Math.min(items.length - 1, idx));
  const target = items[sidebarKbdIndex];
  target.classList.add('kbd-selected');
  target.scrollIntoView({ block: 'nearest' });
}

searchLibraryInput?.addEventListener('input', () => {
  sidebarKbdIndex = -1;
  getSidebarItems().forEach(el => el.classList.remove('kbd-selected'));
});

document.addEventListener('keydown', (e) => {
  const tag = (e.target?.tagName || '').toLowerCase();
  const isTyping = tag === 'input' || tag === 'textarea' || tag === 'select' || Boolean(e.target?.isContentEditable);

  // Ctrl + / -> jump straight to sidebar search (opening sidebar if collapsed)
  if ((e.ctrlKey || e.metaKey) && e.key === '/') {
    e.preventDefault();
    if (libraryPanel && libraryPanel.classList.contains('collapsed')) {
      toggleSidebar();
    } else if (window.innerWidth <= 899 && libraryPanel && !libraryPanel.classList.contains('open')) {
      toggleSidebar();
    }
    searchLibraryInput?.focus();
    searchLibraryInput?.select();
    return;
  }

  // Space -> Play / Pause when not typing
  if (e.code === 'Space' && !isTyping && !e.ctrlKey && !e.metaKey && !e.altKey) {
    e.preventDefault();
    if (currentSong) {
      document.getElementById('play-pause-btn')?.click();
    }
    return;
  }

  // ArrowDown / ArrowUp / Enter from sidebar search (or while navigating the list)
  const inSearch = e.target === searchLibraryInput;
  const navActive = inSearch || sidebarKbdIndex >= 0;
  if (navActive && (!isTyping || inSearch)) {
    if (e.key === 'ArrowDown') {
      const items = getSidebarItems();
      if (!items.length) return;
      e.preventDefault();
      setSidebarKbdSelection(sidebarKbdIndex < 0 ? 0 : sidebarKbdIndex + 1);
      if (inSearch) searchLibraryInput.blur();
    } else if (e.key === 'ArrowUp' && sidebarKbdIndex >= 0) {
      e.preventDefault();
      if (sidebarKbdIndex === 0) {
        getSidebarItems().forEach(el => el.classList.remove('kbd-selected'));
        sidebarKbdIndex = -1;
        searchLibraryInput?.focus();
      } else {
        setSidebarKbdSelection(sidebarKbdIndex - 1);
      }
    } else if (e.key === 'Enter' && sidebarKbdIndex >= 0) {
      const items = getSidebarItems();
      const target = items[sidebarKbdIndex];
      if (target) {
        e.preventDefault();
        target.click();
        target.classList.remove('kbd-selected');
        sidebarKbdIndex = -1;
      }
    } else if (e.key === 'Escape' && sidebarKbdIndex >= 0) {
      getSidebarItems().forEach(el => el.classList.remove('kbd-selected'));
      sidebarKbdIndex = -1;
    }
  }
});

// ==========================================
// Remote Audio Output (PC Speaker <-> Tablet Remote via /ws/remote)
// ==========================================
// (remoteRole/remoteState declared at top of file)

const remoteStatusPill = document.getElementById('remote-status-pill');
const btnRemoteSpeaker = document.getElementById('btn-remote-speaker');
const btnRemoteControl = document.getElementById('btn-remote-control');
const remoteSpeakerLabel = document.getElementById('remote-speaker-label');
const remoteControlLabel = document.getElementById('remote-control-label');

function updateRemoteUI() {
  if (remoteSpeakerLabel) {
    remoteSpeakerLabel.textContent = remoteRole === 'speaker' ? '✓ Acting as PC Speaker' : 'Use as PC Speaker';
  }
  if (remoteControlLabel) {
    remoteControlLabel.textContent = remoteRole === 'remote' ? '✓ Remote Controlling PC' : 'Remote Control PC';
  }
  if (!remoteStatusPill) return;
  if (remoteRole === 'off') {
    remoteStatusPill.style.display = 'none';
    remoteStatusPill.className = 'remote-status-pill';
    return;
  }
  remoteStatusPill.style.display = 'inline-flex';
  if (remoteRole === 'speaker') {
    remoteStatusPill.className = 'remote-status-pill is-speaker' + (remoteCount === 0 ? ' is-waiting' : '');
    const countText = remoteCount > 0 ? ` · ${remoteCount}` : '';
    remoteStatusPill.innerHTML = `<span class="remote-dot"></span><span>Speaker${countText}</span>`;
    remoteStatusPill.title = 'This tab plays audio on speakers. Click to turn off.';
  } else {
    remoteStatusPill.className = 'remote-status-pill is-remote' + (!remoteSpeakerConnected ? ' is-waiting' : '');
    remoteStatusPill.innerHTML = remoteSpeakerConnected
      ? `<span class="remote-dot"></span><span>→ PC</span>`
      : `<span class="remote-dot"></span><span>No PC</span>`;
    remoteStatusPill.title = remoteSpeakerConnected
      ? 'Controlling PC speakers (tablet silent). Click to disconnect.'
      : 'Open this app on your PC and enable "Use as PC Speaker" in ⋮ menu. Click to disconnect.';
  }
}

function sendRemoteCommand(cmd) {
  if (!remoteWs || remoteWs.readyState !== WebSocket.OPEN) {
    return;
  }
  try {
    remoteWs.send(JSON.stringify({ type: 'command', ...cmd }));
  } catch (_) {}
}

function broadcastRemoteState() {
  if (remoteRole !== 'speaker' || !remoteWs || remoteWs.readyState !== WebSocket.OPEN) return;
  const payload = {
    type: 'state',
    song_id: currentSong?.song_id || null,
    playing: Boolean(!nativeAudio.paused && !nativeAudio.ended),
    currentTime: nativeAudio.currentTime || 0,
    duration: currentSong?.duration || nativeAudio.duration || 0,
    stemMode: currentStemMode || 'full',
    muted: Boolean(globalMuted),
    volume: globalVolume,
  };
  try {
    remoteWs.send(JSON.stringify(payload));
  } catch (_) {}
}

function startSpeakerStateLoop() {
  if (remoteStateTimer) clearInterval(remoteStateTimer);
  remoteStateTimer = setInterval(() => {
    if (remoteRole === 'speaker' && !nativeAudio.paused && !nativeAudio.ended) {
      broadcastRemoteState();
    }
  }, 250);
}

function stopSpeakerStateLoop() {
  if (remoteStateTimer) {
    clearInterval(remoteStateTimer);
    remoteStateTimer = null;
  }
}

async function ensureSongLoadedById(songId, fromRemoteSync = false) {
  if (!songId || (currentSong && currentSong.song_id === songId)) return currentSong;
  try {
    const res = await fetch(`/api/songs/${encodeURIComponent(songId)}`);
    if (!res.ok) return null;
    const data = await res.json();
    if (fromRemoteSync) data._fromRemoteSync = true;
    loadSongIntoWorkspace(data);
    return data;
  } catch (_) {
    return null;
  }
}

async function handleSpeakerCommand(msg) {
  if (remoteRole !== 'speaker') return;
  const action = msg.action;
  if (action === 'load_song' && msg.song_id) {
    await ensureSongLoadedById(msg.song_id, false);
    broadcastRemoteState();
  } else if (action === 'play') {
    if (msg.song_id) await ensureSongLoadedById(msg.song_id, false);
    nativeAudio.play().then(() => {
      playPauseBtn.textContent = '⏸ Pause';
      syncFloatingPlayFab();
      broadcastRemoteState();
    }).catch(() => broadcastRemoteState());
  } else if (action === 'pause') {
    nativeAudio.pause();
    playPauseBtn.textContent = '▶ Play';
    syncFloatingPlayFab();
    broadcastRemoteState();
  } else if (action === 'play_at') {
    if (msg.song_id) await ensureSongLoadedById(msg.song_id, false);
    const t = Number(msg.time || 0);
    if (!Number.isNaN(t)) nativeAudio.currentTime = t;
    nativeAudio.play().then(() => {
      playPauseBtn.textContent = '⏸ Pause';
      syncFloatingPlayFab();
      broadcastRemoteState();
    }).catch(() => broadcastRemoteState());
  } else if (action === 'seek') {
    const t = Number(msg.time || 0);
    if (!Number.isNaN(t)) nativeAudio.currentTime = t;
    broadcastRemoteState();
  } else if (action === 'stem_mode' && msg.mode) {
    switchStemMode(msg.mode);
    broadcastRemoteState();
  } else if (action === 'muted') {
    globalMuted = Boolean(msg.muted);
    updateMuteUI();
    broadcastRemoteState();
  } else if (action === 'volume') {
    const v = Math.max(0, Math.min(1, Number(msg.volume)));
    if (!Number.isNaN(v)) {
      globalVolume = v;
      localStorage.setItem('chord_volume', String(v));
      applyVolumeUI();
    }
    broadcastRemoteState();
  }
}

function applyIncomingRemoteState(msg) {
  if (remoteRole !== 'remote') return;
  remoteState = {
    song_id: msg.song_id || null,
    playing: Boolean(msg.playing),
    currentTime: Number(msg.currentTime || 0),
    duration: Number(msg.duration || 0),
    stemMode: msg.stemMode || 'full',
    muted: Boolean(msg.muted),
    volume: (msg.volume !== undefined && !Number.isNaN(Number(msg.volume))) ? Math.max(0, Math.min(1, Number(msg.volume))) : globalVolume,
  };
  if (typeof globalMuted !== 'undefined' && globalMuted !== remoteState.muted) {
    globalMuted = remoteState.muted;
    updateMuteUI();
  }
  if (Math.abs(globalVolume - remoteState.volume) > 0.005) {
    globalVolume = remoteState.volume;
    applyVolumeUI(true);
  }
  if (remoteState.song_id && (!currentSong || currentSong.song_id !== remoteState.song_id)) {
    ensureSongLoadedById(remoteState.song_id, true);
  }
  if (remoteState.stemMode && currentStemMode !== remoteState.stemMode) {
    currentStemMode = remoteState.stemMode;
    setStemButtonsUI(currentStemStatus);
  }
  playPauseBtn.textContent = remoteState.playing ? '⏸ Pause' : '▶ Play';
  syncFloatingPlayFab();
  syncPlaybackUI(remoteState.currentTime, remoteState.duration || currentSong?.duration || 1);
}

function connectRemoteWs() {
  if (remoteReconnectTimer) {
    clearTimeout(remoteReconnectTimer);
    remoteReconnectTimer = null;
  }
  if (remoteRole === 'off') {
    if (remoteWs) {
      try { remoteWs.close(); } catch (_) {}
      remoteWs = null;
    }
    stopSpeakerStateLoop();
    updateRemoteUI();
    return;
  }
  const proto = window.location.protocol === 'https:' ? 'wss:' : 'ws:';
  const url = `${proto}//${window.location.host}/ws/remote`;
  if (remoteWs && (remoteWs.readyState === WebSocket.OPEN || remoteWs.readyState === WebSocket.CONNECTING)) {
    if (remoteWs.readyState === WebSocket.OPEN) {
      remoteWs.send(JSON.stringify({ type: 'register', role: remoteRole }));
    }
    return;
  }
  try {
    remoteWs = new WebSocket(url);
  } catch (_) {
    return;
  }
  remoteWs.addEventListener('open', () => {
    remoteWs.send(JSON.stringify({ type: 'register', role: remoteRole }));
    if (remoteRole === 'speaker') {
      startSpeakerStateLoop();
      broadcastRemoteState();
    }
  });
  remoteWs.addEventListener('message', (ev) => {
    let msg;
    try { msg = JSON.parse(ev.data); } catch (_) { return; }
    if (msg.type === 'status') {
      remoteSpeakerConnected = Boolean(msg.speaker_connected);
      remoteCount = Number(msg.remote_count || 0);
      updateRemoteUI();
      if (remoteRole === 'remote' && msg.state && msg.state.song_id) {
        applyIncomingRemoteState(msg.state);
      }
    } else if (msg.type === 'state') {
      applyIncomingRemoteState(msg);
    } else if (msg.type === 'command') {
      handleSpeakerCommand(msg);
    } else if (msg.type === 'demoted') {
      remoteRole = 'off';
      sessionStorage.setItem('chord_remote_role', 'off');
      stopSpeakerStateLoop();
      updateRemoteUI();
    } else if (msg.type === 'error' && msg.message) {
      console.warn('Remote audio:', msg.message);
      updateRemoteUI();
    }
  });
  remoteWs.addEventListener('close', () => {
    remoteWs = null;
    if (remoteRole !== 'off') {
      remoteReconnectTimer = setTimeout(connectRemoteWs, 2000);
    }
  });
}

function setRemoteRole(nextRole) {
  const target = (nextRole === remoteRole) ? 'off' : nextRole;
  remoteRole = target;
  sessionStorage.setItem('chord_remote_role', target);
  if (target === 'remote') {
    nativeAudio.pause();
    unloadHiddenStems();
    stopSpeakerStateLoop();
  } else if (target === 'speaker') {
    if (currentSong?.audio_url && !nativeAudio.src) {
      nativeAudio.src = currentSong.audio_url;
    }
    startSpeakerStateLoop();
  } else {
    stopSpeakerStateLoop();
    if (currentSong?.audio_url && !nativeAudio.getAttribute('src')) {
      nativeAudio.src = currentSong.audio_url;
    }
  }
  updateRemoteUI();
  connectRemoteWs();
}

btnRemoteSpeaker?.addEventListener('click', () => {
  setRemoteRole('speaker');
  document.getElementById('more-menu-dropdown')?.classList.remove('open');
});
btnRemoteControl?.addEventListener('click', () => {
  setRemoteRole('remote');
  document.getElementById('more-menu-dropdown')?.classList.remove('open');
});
remoteStatusPill?.addEventListener('click', () => setRemoteRole('off'));

['play', 'pause', 'ended', 'seeked', 'ratechange'].forEach(evt => {
  nativeAudio.addEventListener(evt, () => {
    if (remoteRole === 'speaker') broadcastRemoteState();
  });
});

updateRemoteUI();
if (remoteRole !== 'off') {
  connectRemoteWs();
}

// ==========================================
// App Volume Control (applies to master + hidden stems, syncs over Remote)
// ==========================================
const volumeSlider = document.getElementById('volume-slider');
const volumeIcon = document.getElementById('volume-icon');
let _remoteVolTimer = null;

function applyVolumeUI(skipAudioSet = false) {
  if (volumeSlider) volumeSlider.value = String(Math.round(globalVolume * 100));
  if (volumeIcon) {
    volumeIcon.textContent = (globalMuted || globalVolume === 0) ? '🔇' : (globalVolume < 0.4 ? '🔉' : '🔊');
  }
  if (!skipAudioSet) {
    if (nativeAudio) nativeAudio.volume = globalVolume;
    if (stemVoxAudio) stemVoxAudio.volume = globalVolume;
    if (stemBgAudio) stemBgAudio.volume = globalVolume;
  }
}

volumeSlider?.addEventListener('input', (e) => {
  const v = Math.max(0, Math.min(1, Number(e.target.value) / 100));
  globalVolume = v;
  if (remoteRole === 'remote') {
    applyVolumeUI(true);
    remoteState.volume = v;
    if (_remoteVolTimer) clearTimeout(_remoteVolTimer);
    _remoteVolTimer = setTimeout(() => {
      sendRemoteCommand({ action: 'volume', volume: v });
    }, 30);
  } else {
    localStorage.setItem('chord_volume', String(v));
    applyVolumeUI(false);
    if (remoteRole === 'speaker') broadcastRemoteState();
  }
});

volumeIcon?.addEventListener('click', () => {
  globalMuted = !globalMuted;
  updateMuteUI();
  applyVolumeUI(remoteRole === 'remote');
  if (remoteRole === 'remote') {
    sendRemoteCommand({ action: 'muted', muted: globalMuted });
  } else if (remoteRole === 'speaker') {
    broadcastRemoteState();
  }
});

applyVolumeUI(false);

// ==========================================
// Optional Offline Transcription (Qwen3-ASR) inside Lyrics Modal
// ==========================================
const asrModelSelect = document.getElementById('asr-model-select');
const asrTranscribeBtn = document.getElementById('btn-asr-transcribe');
const asrSeparateStemsBtn = document.getElementById('btn-asr-separate-stems');
const asrModelHint = document.getElementById('asr-model-hint');
let asrModelsCache = [];
let asrPollTimer = null;
let asrStemPollTimer = null;

async function refreshAsrModelsInfo() {
  if (!asrModelSelect) return;
  try {
    const res = await fetch('/api/asr/models');
    if (!res.ok) return;
    const data = await res.json();
    asrModelsCache = data.models || [];
    const prev = asrModelSelect.value || '0.6b';
    asrModelSelect.innerHTML = asrModelsCache.map(m => {
      const badge = m.cached ? 'cached' : `${m.size_label} download`;
      return `<option value="${m.key}">${m.label} · ${badge}</option>`;
    }).join('');
    if (asrModelsCache.some(m => m.key === prev)) asrModelSelect.value = prev;
    updateAsrHint();
  } catch (_) {}
}

function updateAsrHint() {
  if (!asrModelHint || !asrModelSelect) return;
  const modelKey = asrModelSelect.value || '0.6b';
  const info = asrModelsCache.find(m => m.key === modelKey);
  const hasStems = Boolean(currentStemStatus && currentStemStatus.available);
  if (asrSeparateStemsBtn) {
    if (hasStems) {
      asrSeparateStemsBtn.textContent = '✓ Vocals Ready';
      asrSeparateStemsBtn.disabled = true;
    } else if (!asrStemPollTimer) {
      asrSeparateStemsBtn.textContent = 'Separate Vocals';
      asrSeparateStemsBtn.disabled = false;
    }
  }
  if (asrTranscribeBtn) {
    const vkey = `asr_${modelKey}`;
    const activeVer = currentSong ? _inferActiveLyricVersion(currentSong) : null;
    const isAct = activeVer === vkey;
    const isSav = isAct || Boolean(currentSong?.lyric_versions && currentSong.lyric_versions[vkey]);
    if (isAct) {
      asrTranscribeBtn.textContent = '✓ Active';
      asrTranscribeBtn.disabled = true;
    } else if (isSav) {
      asrTranscribeBtn.textContent = '✓ Saved · Switch';
      asrTranscribeBtn.disabled = false;
    } else if (!asrPollTimer) {
      asrTranscribeBtn.textContent = 'Transcribe & Align';
      asrTranscribeBtn.disabled = false;
    }
  }
  const stemTip = hasStems
    ? 'Separated vocals are ready and will be used automatically.'
    : 'Separating vocals first significantly improves transcription and alignment accuracy.';
  if (!info) {
    asrModelHint.textContent = stemTip;
    return;
  }
  const dlNote = info.cached
    ? 'Model ready locally.'
    : `Not downloaded yet — ${info.size_label} one-time download.`;
  asrModelHint.textContent = `${dlNote} ${info.note} ${stemTip}`;
}

asrSeparateStemsBtn?.addEventListener('click', async () => {
  if (!currentSong?.song_id) return;
  const songId = currentSong.song_id;
  asrSeparateStemsBtn.disabled = true;
  asrSeparateStemsBtn.textContent = 'Starting...';
  const statusEl = document.getElementById('search-lyric-status');
  if (statusEl) {
    statusEl.style.display = 'block';
    statusEl.textContent = 'Starting vocal stem separation (improves transcription accuracy)...';
  }
  try {
    const res = await fetch(`/api/songs/${songId}/stems/separate`, { method: 'POST' });
    if (!res.ok) {
      const err = await res.json().catch(() => ({}));
      throw new Error(err.detail || 'Failed to start stem separation');
    }
    if (asrStemPollTimer) clearInterval(asrStemPollTimer);
    asrStemPollTimer = setInterval(async () => {
      try {
        const sRes = await fetch(`/api/songs/${songId}/stems`);
        const st = await sRes.json();
        if (st.available) {
          clearInterval(asrStemPollTimer);
          asrStemPollTimer = null;
          currentStemStatus = st;
          if (typeof setStemButtonsUI === 'function') setStemButtonsUI(st);
          updateAsrHint();
          if (statusEl) statusEl.textContent = 'Vocals stem ready! Click Transcribe Audio for better accuracy.';
        } else if (st.status === 'running') {
          const pct = typeof st.progress === 'number' ? ` ${Math.round(st.progress)}%` : '';
          asrSeparateStemsBtn.textContent = `Separating${pct}`;
          if (statusEl) statusEl.textContent = st.message || `Separating stems${pct}...`;
        } else if (st.status === 'error') {
          clearInterval(asrStemPollTimer);
          asrStemPollTimer = null;
          asrSeparateStemsBtn.disabled = false;
          asrSeparateStemsBtn.textContent = 'Separate Stems';
          if (statusEl) statusEl.textContent = `Stem separation error: ${st.error || 'Unknown error'}`;
        }
      } catch (_) {}
    }, 2000);
  } catch (err) {
    asrSeparateStemsBtn.disabled = false;
    asrSeparateStemsBtn.textContent = 'Separate Stems';
    if (statusEl) statusEl.textContent = `Error: ${err.message}`;
  }
});

asrModelSelect?.addEventListener('change', updateAsrHint);
document.getElementById('btn-fetch-syncedlyrics')?.addEventListener('click', refreshAsrModelsInfo);

async function triggerBackgroundAsr(overrideModelKey = null) {
  if (!currentSong?.song_id) return;
  const songId = currentSong.song_id;
  const hasStems = Boolean(currentStemStatus && currentStemStatus.available);
  if (!hasStems) {
    const okStems = await appConfirm({
      title: 'Separate Stems First',
      message: 'Offline transcription requires separated vocal stems for usable accuracy.\n\nSeparate stems for this song now?',
      okText: 'Separate Stems',
    });
    if (okStems) asrSeparateStemsBtn?.click();
    return;
  }
  const modelKey = overrideModelKey || asrModelSelect?.value || '0.6b';
  if (!asrModelsCache.length) await refreshAsrModelsInfo();
  const info = asrModelsCache.find(m => m.key === modelKey);
  const vkey = `asr_${modelKey}`;
  if (currentSong.lyric_versions && currentSong.lyric_versions[vkey]) {
    switchLyricVersion(vkey);
    return;
  }
  if (info && !info.cached) {
    const ok = await appConfirm({
      title: `Download ${info.label}`,
      message:
        `Download ${info.label} (${info.size_label}) for offline transcription?\n\n` +
        `This is a one-time download. After it finishes, transcription + auto-alignment runs fully offline on CPU.`,
      okText: 'Download & Transcribe',
    });
    if (!ok) return;
  }

  // Close the Lyrics modal immediately so the user never has to wait on it
  const searchModal = document.getElementById('lyrics-search-modal');
  if (searchModal) searchModal.style.display = 'none';

  if (asrTranscribeBtn) {
    asrTranscribeBtn.disabled = true;
    asrTranscribeBtn.textContent = 'Running…';
  }
  showTaskBanner(
    `Starting ${modelKey.toUpperCase()} offline transcription — alignment will start automatically afterwards…`,
    2,
    'progress'
  );

  try {
    const res = await fetch(`/api/songs/${encodeURIComponent(songId)}/transcribe_lyrics`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ model: modelKey, language: 'auto', auto_align: true })
    });
    if (!res.ok) {
      const err = await res.json().catch(() => ({}));
      throw new Error(err.detail || 'Failed to start transcription');
    }

    if (asrPollTimer) clearInterval(asrPollTimer);
    asrPollTimer = setInterval(async () => {
      try {
        const sRes = await fetch(`/api/songs/${encodeURIComponent(songId)}/transcribe_lyrics/status`);
        const st = await sRes.json();
        if (st.status === 'running' || st.status === 'done_transcribe') {
          const pct = Number(st.pct || 0);
          if (asrTranscribeBtn) asrTranscribeBtn.textContent = `${pct}%`;
          const suffix = st.phase === 'aligning' ? '' : ' (alignment starts automatically after)';
          showTaskBanner(`${st.message || 'Working…'} — ${pct}%${suffix}`, pct, 'progress');
        } else if (st.status === 'done') {
          clearInterval(asrPollTimer);
          asrPollTimer = null;
          if (asrTranscribeBtn) {
            asrTranscribeBtn.disabled = false;
            asrTranscribeBtn.textContent = 'Transcribe Audio';
          }
          showTaskBanner(`✓ ${st.message || 'Transcription & alignment complete!'}`, 100, 'ready');
          setTimeout(() => { if (!currentStemStatus?.in_progress) hideTaskBanner(); }, 4500);
          refreshAsrModelsInfo();
          if (currentSong && currentSong.song_id === songId && typeof loadCachedSongById === 'function') {
            await loadCachedSongById(songId);
            updateAlignStatusDetail();
          }
        } else if (st.status === 'error') {
          clearInterval(asrPollTimer);
          asrPollTimer = null;
          if (asrTranscribeBtn) {
            asrTranscribeBtn.disabled = false;
            asrTranscribeBtn.textContent = 'Transcribe Audio';
          }
          showTaskBanner(`Transcription error: ${st.error || 'Unknown error'}`, 100, 'error');
        }
      } catch (_) {}
    }, 1500);
  } catch (err) {
    if (asrTranscribeBtn) {
      asrTranscribeBtn.disabled = false;
      asrTranscribeBtn.textContent = 'Transcribe Audio';
    }
    showTaskBanner(`Transcription error: ${err.message}`, 100, 'error');
  }
}

asrTranscribeBtn?.addEventListener('click', () => triggerBackgroundAsr());
