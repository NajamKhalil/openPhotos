/*
 * OpenPhotos | Maintainer: OpenPhotos contributors | Updated: 2026-12-03
 * Photo library interface, navigation and viewer.
 */
'use strict';

const $ = (selector, root = document) => root.querySelector(selector);
const $$ = (selector, root = document) => Array.from(root.querySelectorAll(selector));
const icon = (name, cls = '') => `<svg class="icon ${cls}"><use href="#i-${name}"/></svg>`;
const esc = (value) => String(value ?? '').replace(/[&<>"']/g, (c) => ({
  '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;',
}[c]));

const PHOTO_VIEWS = new Set([
  'photos', 'memories', 'search', 'album', 'favorites', 'videos', 'documents', 'archive', 'trash',
]);
const TIMELINE_LEVELS = [
  ['years', 'year'], ['months', 'month'], ['dates', 'date'], ['times', 'time'],
];
const TIMELINE_KEY = Object.fromEntries(TIMELINE_LEVELS);

const state = {
  view: 'photos',
  viewLabel: '',
  q: '',
  sort: localStorage.getItem('op-sort') || 'newest',
  layout: localStorage.getItem('op-layout') || 'grid',
  gridSize: Number(localStorage.getItem('op-grid-size') || 210),
  theme: localStorage.getItem('op-theme') || 'light',
  albumId: null,
  albumName: '',
  fingerprint: null,
  fingerprintName: '',
  placeKey: null,
  placeName: '',
  items: [],
  total: 0,
  nextOffset: 0,
  loading: false,
  selected: new Set(),
  status: null,
  viewerItems: [],
  viewerIndex: 0,
  viewerInfo: false,
  viewerZoom: false,
  slideshow: null,
  scanTimer: null,
  timeline: { year: '', month: '', date: '', time: '' },
  dateRailVisible: localStorage.getItem('op-date-rail') !== '0',
  timelineToken: 0,
};

const els = {};

function cacheElements() {
  els.shell = $('.app-shell');
  els.sidebar = $('#sidebar');
  els.menuBtn = $('#menuBtn');
  els.nav = $('#nav');
  els.viewTitle = $('#viewTitle');
  els.viewHeader = $('#viewHeader');
  els.toolbar = $('#toolbar');
  els.grid = $('#grid');
  els.albumsGrid = $('#albumsGrid');
  els.placesView = $('#placesView');
  els.duplicatesView = $('#duplicatesView');
  els.empty = $('#empty');
  els.libraryView = $('#libraryView');
  els.setupView = $('#setupView');
  els.searchInput = $('#searchInput');
  els.searchClear = $('#searchClear');
  els.searchPanel = $('#searchPanel');
  els.searchShell = $('#searchShell');
  els.sortBtn = $('#sortBtn');
  els.sortMenu = $('#sortMenu');
  els.layoutBtn = $('#layoutBtn');
  els.themeBtn = $('#themeBtn');
  els.refreshBtn = $('#refreshBtn');
  els.progressBar = $('#progressBar');
  els.progressFill = $('#progressFill');
  els.selectionBar = $('#selectionBar');
  els.viewer = $('#viewer');
  els.modalLayer = $('#modalLayer');
  els.toast = $('#toast');
  els.sentinel = $('#sentinel');
  els.content = $('#content');
  els.libraryPath = $('#libraryPath');
  els.scanForm = $('#scanForm');
  els.pathInput = $('#pathInput');
  els.scanSubmit = $('#scanSubmit');
  els.setupStatus = $('#setupStatus');
  els.dateRail = $('#dateRail');
  els.dateRailOpen = $('#dateRailOpen');
  els.dateRailClose = $('#dateRailClose');
  els.dateRailClear = $('#dateRailClear');
}

function formatBytes(bytes) {
  const n = Number(bytes || 0);
  if (!n) return '0 B';
  const units = ['B', 'KB', 'MB', 'GB', 'TB'];
  const i = Math.min(units.length - 1, Math.floor(Math.log(n) / Math.log(1024)));
  return `${(n / Math.pow(1024, i)).toFixed(i ? 1 : 0)} ${units[i]}`;
}

function formatDate(ts, withTime = false) {
  if (!ts) return 'Unknown date';
  return new Date(ts * 1000).toLocaleDateString('en-US', {
    month: 'short', day: 'numeric', year: 'numeric',
    ...(withTime ? { hour: 'numeric', minute: '2-digit' } : {}),
  });
}

function monthLabel(ts) {
  if (!ts) return 'Undated items';
  return new Date(ts * 1000).toLocaleDateString('en-US', { month: 'long', year: 'numeric' });
}

function toast(message) {
  els.toast.textContent = message;
  els.toast.classList.remove('hidden');
  clearTimeout(toast._timer);
  toast._timer = setTimeout(() => els.toast.classList.add('hidden'), 2600);
}

async function api(path, options = {}) {
  const opts = { ...options, headers: { ...(options.headers || {}) } };
  if (options.body && typeof options.body !== 'string') {
    opts.body = JSON.stringify(options.body);
    opts.headers['Content-Type'] = 'application/json';
  }
  const response = await fetch(path, opts);
  let data = {};
  try { data = await response.json(); } catch (_) { /* empty response */ }
  if (!response.ok) throw new Error(data.error || `Request failed (${response.status})`);
  return data;
}

/* ---------------- Appearance and chrome ---------------- */

function applyTheme() {
  document.documentElement.dataset.theme = state.theme;
  els.themeBtn.innerHTML = icon(state.theme === 'dark' ? 'sun' : 'moon');
  localStorage.setItem('op-theme', state.theme);
}

function applyGridSettings() {
  document.documentElement.style.setProperty('--tile-size', `${state.gridSize}px`);
  els.grid.className = `photo-grid layout-${state.layout}`;
  els.layoutBtn.innerHTML = icon(state.layout === 'list' ? 'list' : 'grid');
  localStorage.setItem('op-grid-size', String(state.gridSize));
  localStorage.setItem('op-layout', state.layout);
  localStorage.setItem('op-sort', state.sort);
}

function updateChrome() {
  const counts = state.status?.counts || {};
  const map = {
    'count-photos': counts.photos, 'count-albums': state.albumCount,
    'count-places': counts.places, 'count-favorites': counts.favorites,
    'count-videos': counts.videos, 'count-documents': counts.documents,
    'count-archived': counts.archived, 'count-trashed': counts.trashed,
  };
  Object.entries(map).forEach(([id, value]) => {
    const node = document.getElementById(id);
    if (node) node.textContent = Number(value) ? Number(value).toLocaleString() : '';
  });
  els.libraryPath.textContent = state.status?.libraryPath || 'No folder selected';
  if (els.pathInput && state.status?.libraryPath && !els.pathInput.dataset.touched) {
    els.pathInput.value = state.status.libraryPath;
  }
}

const VIEW_META = {
  photos: ['Photos', 'Your memories, arranged by date.'],
  memories: ['On this day', 'Rediscover photos and videos taken on this date in previous years.'],
  search: ['Search', 'Find photos by name, date, place, camera and more.'],
  albums: ['Albums', 'Keep the moments that belong together.'],
  album: ['Album', 'A hand-picked collection of your memories.'],
  favorites: ['Favorites', 'The photos you love most.'],
  videos: ['Videos', 'Every clip in your library.'],
  documents: ['Documents', 'PDFs, raw files and other documents.'],
  archive: ['Archive', 'Hidden from your timeline, but never deleted.'],
  trash: ['Trash', 'Recently removed items. Restore them any time.'],
  places: ['Places', 'See where your photos were taken.'],
  duplicates: ['Duplicates', 'Similar files grouped together for a quick cleanup.'],
};

function renderHeader() {
  let [title, subtitle] = VIEW_META[state.view] || ['Photos', ''];
  if (state.view === 'album' && state.albumName) title = state.albumName;
  if (state.view === 'search' && state.q) subtitle = `Results for “${state.q}”`;
  if (state.placeName) { title = state.placeName; subtitle = 'Photos from this location.'; }
  if (state.fingerprintName) { title = state.fingerprintName; subtitle = 'Files that appear to be the same photo.'; }
  const dateFilter = Object.values(state.timeline).filter(Boolean).join(' / ');
  if (dateFilter) subtitle += `${subtitle ? ' · ' : ''}${dateFilter}`;
  els.viewTitle.textContent = title;
  els.viewHeader.innerHTML = `<h2>${esc(title)}</h2><p>${esc(subtitle)}</p>`;
  $$('.nav-item').forEach((button) => {
    const active = button.dataset.view === state.view || (state.view === 'album' && button.dataset.view === 'albums');
    button.classList.toggle('active', active);
  });
}

function showSource(source) {
  els.grid.classList.toggle('hidden', source !== 'grid');
  els.albumsGrid.classList.toggle('hidden', source !== 'albums');
  els.placesView.classList.toggle('hidden', source !== 'places');
  els.duplicatesView.classList.toggle('hidden', source !== 'duplicates');
  els.empty.classList.toggle('hidden', source === 'loading' || source === 'overlays');
  els.sentinel.classList.toggle('hidden', source !== 'grid');
  els.toolbar.classList.toggle('hidden', source !== 'grid' && source !== 'albums');
  const railEligible = PHOTO_VIEWS.has(state.view)
    && (source === 'grid' || source === 'empty')
    && Boolean(state.status?.hasLibrary);
  const railVisible = railEligible && state.dateRailVisible;
  els.dateRail.classList.toggle('hidden', !railVisible);
  els.dateRailOpen.classList.toggle('hidden', !railEligible || state.dateRailVisible);
  document.body.classList.toggle('date-rail-on', railVisible);
}

function renderToolbar() {
  const slider = `<label title="Thumbnail size">Size <input type="range" id="sizeRange" min="120" max="360" step="10" value="${state.gridSize}"></label>`;
  const create = state.view === 'albums' ? '<button class="ghost-btn" id="createAlbumBtn">＋ New album</button>' : '';
  els.toolbar.innerHTML = `
    <span class="toolbar-count"><strong>${state.total.toLocaleString()}</strong> item${state.total === 1 ? '' : 's'}${state.q ? ` matching “${esc(state.q)}”` : ''}</span>
    ${create}
    ${slider}
  `;
  const range = $('#sizeRange', els.toolbar);
  if (range) range.addEventListener('input', (event) => {
    state.gridSize = Number(event.target.value);
    applyGridSettings();
  });
  const createBtn = $('#createAlbumBtn', els.toolbar);
  if (createBtn) createBtn.addEventListener('click', () => openAlbumModal());
}

/* ---------------- Date timeline rail ---------------- */

function photoParams(includeTimeline = true) {
  const params = new URLSearchParams({ view: state.view, sort: state.sort });
  if (state.q) params.set('q', state.q);
  if (state.view === 'album' && state.albumId) params.set('album_id', String(state.albumId));
  if (state.fingerprint) params.set('fingerprint', state.fingerprint);
  if (state.placeKey) params.set('place_key', state.placeKey);
  if (includeTimeline) {
    Object.entries(state.timeline).forEach(([key, value]) => {
      if (value) params.set(key, value);
    });
  }
  return params;
}

function resetTimeline() {
  state.timeline = { year: '', month: '', date: '', time: '' };
}

async function loadTimeline() {
  if (!PHOTO_VIEWS.has(state.view) || !state.dateRailVisible) return;
  const token = ++state.timelineToken;
  const base = photoParams();
  try {
    const responses = await Promise.all(TIMELINE_LEVELS.map(([level]) => {
      const params = new URLSearchParams(base);
      params.set('level', level);
      return api(`/api/timeline?${params.toString()}`);
    }));
    if (token !== state.timelineToken) return;
    const data = {};
    TIMELINE_LEVELS.forEach(([level], index) => { data[level] = responses[index].items || []; });
    renderTimeline(data);
  } catch (_) {
    if (token === state.timelineToken) renderTimeline({});
  }
}

function renderTimeline(data) {
  $$('.rail-list', els.dateRail).forEach((list) => {
    const level = list.dataset.level;
    const key = TIMELINE_KEY[level];
    const items = data[level] || [];
    if (!items.length) {
      list.innerHTML = '<div class="rail-empty">—</div>';
      return;
    }
    list.innerHTML = items.map((item) => {
      const label = level === 'months' && !state.timeline.year
        ? `${item.label} ’${String(item.value).slice(2, 4)}`
        : item.label;
      const suffix = `${item.count} item${item.count === 1 ? '' : 's'}`;
      const active = state.timeline[key] === item.value ? ' active' : '';
      return `<button type="button" class="rail-item${active}" data-level="${level}" data-value="${esc(item.value)}" title="${esc(item.value)} · ${suffix}">${esc(label)}</button>`;
    }).join('');
  });
}

function chooseTimeline(level, value) {
  const key = TIMELINE_KEY[level];
  if (!key) return;
  state.timeline[key] = state.timeline[key] === value ? '' : value;
  const order = ['year', 'month', 'date', 'time'];
  const index = order.indexOf(key);
  for (let i = index + 1; i < order.length; i += 1) state.timeline[order[i]] = '';
  renderHeader();
  clearSelection();
  loadPhotos(true);
}

function clearTimeline() {
  resetTimeline();
  renderHeader();
  clearSelection();
  loadPhotos(true);
}

function setDateRailVisible(visible) {
  state.dateRailVisible = visible;
  localStorage.setItem('op-date-rail', visible ? '1' : '0');
  showSource(state.items.length ? 'grid' : 'empty');
  if (visible) loadTimeline();
}

/* ---------------- Navigation and loading ---------------- */

function setView(view, options = {}) {
  stopSlideshow();
  closeViewer();
  clearSelection();
  state.view = view;
  state.albumId = options.albumId || null;
  state.albumName = options.albumName || '';
  state.fingerprint = options.fingerprint || null;
  state.fingerprintName = options.fingerprintName || '';
  state.placeKey = options.placeKey || null;
  state.placeName = options.placeName || '';
  resetTimeline();
  if (options.q !== undefined) state.q = options.q;
  if (view !== 'search' && !options.keepQuery) state.q = '';
  els.searchInput.value = state.q;
  els.items = [];
  state.total = 0;
  state.nextOffset = 0;
  renderHeader();

  if (!state.status?.hasLibrary) { showSetup(); return; }
  els.setupView.classList.add('hidden');
  els.libraryView.classList.remove('hidden');

  if (view === 'albums') { loadAlbums(); return; }
  if (view === 'places') { loadPlaces(); return; }
  if (view === 'duplicates') { loadDuplicates(); return; }
  if (view === 'settings') { openSettingsModal(); return; }
  loadPhotos(true);
}

async function loadPhotos(reset = true) {
  if (state.loading) return;
  state.loading = true;
  if (reset) state.nextOffset = 0;
  showSource('loading');
  try {
    const params = photoParams();
    params.set('offset', String(state.nextOffset));
    params.set('limit', '150');
    const data = await api(`/api/photos?${params.toString()}`);
    if (reset) state.items = data.items;
    else state.items = state.items.concat(data.items);
    state.total = data.total;
    state.nextOffset = data.nextOffset;
    renderGrid(reset);
    renderToolbar();
    loadTimeline();
  } catch (error) {
    toast(error.message);
    if (reset) { state.items = []; renderGrid(true); }
  } finally {
    state.loading = false;
  }
}

function tileMarkup(photo) {
  const isSelected = state.selected.has(photo.id);
  let media;
  if (photo.kind === 'video') {
    media = `<video src="${esc(photo.file)}#t=0.1" muted playsinline preload="metadata" loading="lazy"></video>
      <span class="tile-play"><span>${icon('play')}</span></span>`;
  } else if (photo.kind === 'document') {
    media = `<div class="doc-tile">${icon('file')}<span>${esc((photo.ext || 'FILE').replace('.', '').toUpperCase())}</span></div>`;
  } else {
    media = `<img src="${esc(photo.thumb)}?size=${state.gridSize * 2}" alt="${esc(photo.title)}" loading="lazy">`;
  }
  const listMeta = state.layout === 'list' ? `
    <div class="list-meta">
      <strong>${esc(photo.filename)}</strong>
      <span>${formatDate(photo.takenAt)} · ${formatBytes(photo.size)} · ${photo.kind}</span>
    </div>` : '';
  return `<article class="tile ${isSelected ? 'selected' : ''}" data-id="${photo.id}" tabindex="0" aria-label="${esc(photo.filename)}">
    ${media}
    <button class="tile-check" data-action="select" title="Select">${icon('check')}</button>
    <button class="tile-fav ${photo.favorite ? 'on' : ''}" data-action="favorite" title="Favorite">${icon('star')}</button>
    <button class="tile-info-btn" data-action="info" title="Details">${icon('info')}</button>
    <span class="tile-badge">${icon(photo.kind === 'video' ? 'video' : 'calendar')}${formatDate(photo.takenAt)}</span>
    ${listMeta}
  </article>`;
}

function renderGrid(reset = true) {
  applyGridSettings();
  if (reset) {
    els.grid.innerHTML = '';
    delete els.grid.dataset.lastMonth;
  }
  let lastMonth = els.grid.dataset.lastMonth || null;
  state.items.forEach((photo, index) => {
    const label = monthLabel(photo.takenAt);
    if (label !== lastMonth) {
      const header = document.createElement('div');
      header.className = 'month-header';
      header.innerHTML = `<strong>${esc(label)}</strong><span>${new Date(photo.takenAt * 1000).getFullYear() || ''}</span>`;
      els.grid.appendChild(header);
      lastMonth = label;
    }
    const wrapper = document.createElement('div');
    wrapper.innerHTML = tileMarkup(photo);
    const tile = wrapper.firstElementChild;
    tile.dataset.index = String(index);
    els.grid.appendChild(tile);
  });
  els.grid.dataset.lastMonth = lastMonth || '';
  showSource(state.items.length ? 'grid' : 'empty');
  if (!state.items.length) {
    if (state.view === 'memories') {
      els.empty.innerHTML = `<div class="empty-icon">${icon('calendar')}</div>
        <h3>No memories for this day</h3>
        <p>Photos and videos from this date in previous years appear here. Check back another day${Object.values(state.timeline).some(Boolean) ? ', or clear the date filter' : ''}.</p>`;
      return;
    }
    const iconName = state.view === 'search' ? 'search' : state.view === 'trash' ? 'trash' : 'photos';
    els.empty.innerHTML = `<div class="empty-icon">${icon(iconName)}</div>
      <h3>${state.q ? 'No matches found' : 'Nothing here yet'}</h3>
      <p>${state.q ? 'Try a filename, a year like 2025, type:video, favorite:true, or a folder name.' : 'Try scanning a folder, adding favorites, or creating an album.'}</p>`;
  }
}

/* ---------------- Selection and bulk actions ---------------- */

function updateTileSelection(id) {
  const tile = els.grid.querySelector(`.tile[data-id="${id}"]`);
  if (tile) tile.classList.toggle('selected', state.selected.has(id));
}

function toggleSelect(id) {
  if (state.selected.has(id)) state.selected.delete(id);
  else state.selected.add(id);
  updateTileSelection(id);
  renderSelectionBar();
}

function clearSelection() {
  state.selected.clear();
  $$('.tile.selected', els.grid).forEach((tile) => tile.classList.remove('selected'));
  renderSelectionBar();
}

function renderSelectionBar() {
  const count = state.selected.size;
  if (!count) { els.selectionBar.classList.add('hidden'); return; }
  els.selectionBar.classList.remove('hidden');
  const inTrash = state.view === 'trash';
  const inArchive = state.view === 'archive';
  els.selectionBar.innerHTML = `
    <span class="sel-count">${count} selected</span>
    <button data-action="favorite" title="Add to favorites">${icon('star')}</button>
    <button class="text-btn" data-action="album">${icon('albums')} Album</button>
    <button data-action="download" title="Download originals">${icon('download')}</button>
    ${inTrash
      ? `<button class="text-btn" data-action="restore">${icon('refresh')} Restore</button><button class="text-btn" data-action="remove">${icon('trash')} Delete forever</button>`
      : inArchive
        ? `<button class="text-btn" data-action="unarchive">${icon('archive')} Unarchive</button>`
        : `<button data-action="archive" title="Archive">${icon('archive')}</button><button data-action="trash" title="Move to trash">${icon('trash')}</button>`}
    <button data-action="clear" title="Clear selection">${icon('x')}</button>
  `;
}

async function bulkAction(action, albumId = null) {
  const ids = Array.from(state.selected);
  if (!ids.length) return;
  try {
    await api('/api/photos/bulk', { method: 'POST', body: { ids, action, albumId } });
    const messages = {
      favorite: 'Added to favorites', archive: 'Moved to archive', trash: 'Moved to trash',
      restore: 'Restored to your library', remove: 'Removed from the library',
      add_to_album: 'Added to album', unarchive: 'Restored from archive',
    };
    toast(messages[action] || 'Done');
    clearSelection();
    refreshCounts();
    loadPhotos(true);
  } catch (error) { toast(error.message); }
}

function downloadSelected() {
  Array.from(state.selected).forEach((id, index) => {
    const photo = state.items.find((item) => item.id === id);
    if (!photo) return;
    setTimeout(() => {
      const link = document.createElement('a');
      link.href = `${photo.file}?download=1`;
      link.download = photo.filename;
      document.body.appendChild(link);
      link.click();
      link.remove();
    }, index * 180);
  });
}

/* ---------------- Albums, places, duplicates ---------------- */

async function loadAlbums() {
  showSource('loading');
  try {
    const data = await api('/api/albums');
    state.albumCount = data.items.length;
    updateChrome();
    renderToolbar();
    const albums = data.items;
    if (!albums.length) {
      showSource('empty');
      els.empty.innerHTML = `<div class="empty-icon">${icon('albums')}</div><h3>No albums yet</h3>
        <p>Create an album to keep a trip, a person or a special day together.</p>`;
      return;
    }
    showSource('albums');
    els.albumsGrid.innerHTML = albums.map((album) => {
      const covers = album.covers.length
        ? `${album.covers.slice(0, 4).map((src, i) => `<img class="${i === 0 ? 'main-cover' : ''}" src="${esc(src)}" alt="">`).join('')}`
        : `<div class="empty-cover" style="grid-column:1/-1">${icon('photos')}</div>`;
      const date = album.endAt ? formatDate(album.endAt) : 'Empty album';
      return `<article class="album-card" data-id="${album.id}" tabindex="0">
        <div class="album-cover">${covers}</div>
        <div class="album-meta"><div><strong>${esc(album.name)}</strong><small>${album.count} items · ${esc(date)}</small></div>
        <button class="album-menu" data-action="menu" title="Album options">${icon('more')}</button></div>
      </article>`;
    }).join('');
    els.albumsGrid.onclick = (event) => {
      const card = event.target.closest('.album-card');
      if (!card) return;
      const album = albums.find((item) => item.id === Number(card.dataset.id));
      if (!album) return;
      if (event.target.closest('[data-action="menu"]')) openAlbumModal(album);
      else setView('album', { albumId: album.id, albumName: album.name });
    };
  } catch (error) { toast(error.message); }
}

async function loadPlaces() {
  showSource('loading');
  try {
    const data = await api('/api/places');
    if (!data.total) {
      showSource('empty');
      els.empty.innerHTML = `<div class="empty-icon">${icon('places')}</div><h3>No locations found</h3>
        <p>Photos with GPS information in their EXIF data will appear on this map.</p>`;
      return;
    }
    showSource('places');
    const pins = data.points.slice(0, 400).map((point) => {
      const x = Math.max(2, Math.min(98, ((point.lon + 180) / 360) * 100));
      const y = Math.max(3, Math.min(99, ((90 - point.lat) / 180) * 100));
      return `<button class="map-pin" style="left:${x}%;top:${y}%" data-key="${Math.round(point.lat * 100) / 100}|${Math.round(point.lon * 100) / 100}" title="${esc(point.title)}"><span>·</span></button>`;
    }).join('');
    const cards = data.clusters.map((cluster) => `<article class="place-card" data-key="${esc(cluster.key)}">
      <img src="${esc(cluster.cover)}" alt=""><div><strong>${esc(cluster.label)}</strong><small>${cluster.count} photo${cluster.count === 1 ? '' : 's'} · ${formatDate(cluster.latest)}</small></div>
    </article>`).join('');
    els.placesView.innerHTML = `
      <div class="map-panel">${pins}</div>
      <h3 class="section-title">Locations · ${data.total.toLocaleString()} geotagged photos</h3>
      <div class="place-cards">${cards}</div>`;
    els.placesView.onclick = (event) => {
      const target = event.target.closest('[data-key]');
      if (!target) return;
      const key = target.dataset.key;
      setView('photos', { placeKey: key, placeName: `Photos at ${key.replace('|', ', ')}` });
    };
  } catch (error) { toast(error.message); }
}

async function loadDuplicates() {
  showSource('loading');
  try {
    const data = await api('/api/duplicates');
    if (!data.items.length) {
      showSource('empty');
      els.empty.innerHTML = `<div class="empty-icon">${icon('copy')}</div><h3>No duplicates found</h3>
        <p>OpenPhotos compares file size and content samples to find likely duplicates.</p>`;
      return;
    }
    showSource('duplicates');
    els.duplicatesView.innerHTML = `<h3 class="section-title">${data.items.length} groups · review before removing anything</h3>` +
      data.items.map((group) => `<article class="dup-row" data-fingerprint="${esc(group.fingerprint)}" data-name="${esc(group.name)}">
        <img src="${esc(group.cover)}" alt=""><div class="dup-meta"><strong>${esc(group.name)}</strong>
        <small>${formatBytes(group.size)} each</small></div>
        <span class="dup-count">${group.count} copies</span>
      </article>`).join('');
    els.duplicatesView.onclick = (event) => {
      const row = event.target.closest('.dup-row');
      if (!row) return;
      setView('photos', {
        fingerprint: row.dataset.fingerprint,
        fingerprintName: `Similar to ${row.dataset.name}`,
      });
    };
  } catch (error) { toast(error.message); }
}

/* ---------------- Modals ---------------- */

function closeModal() {
  els.modalLayer.classList.add('hidden');
  els.modalLayer.innerHTML = '';
}

function openModal(html, wide = false, extraClass = '') {
  els.modalLayer.innerHTML = `<div class="modal ${wide ? 'wide' : ''} ${extraClass}">${html}</div>`;
  els.modalLayer.classList.remove('hidden');
  $$('[data-close]', els.modalLayer).forEach((button) => button.addEventListener('click', closeModal));
}

async function openFolderPicker(initialPath = '', onSelect = null) {
  let currentPath = initialPath || state.status?.libraryPath || '';
  let data = null;

  async function navigate(path) {
    try {
      data = await api(`/api/folders?path=${encodeURIComponent(path || '')}`);
      draw();
    } catch (error) { toast(error.message); }
  }

  function draw() {
    const folderRows = data.entries.length
      ? data.entries.map((entry) => `<button class="fp-row" data-path="${esc(entry.path)}" title="${esc(entry.path)}">
          ${icon('folder')}<span>${esc(entry.name)}</span></button>`).join('')
      : `<div class="fp-empty">${data.path ? 'No subfolders here.' : 'Choose a drive or a shortcut below.'}</div>`;
    const driveChips = data.drives.map((drive) =>
      `<button class="fp-chip" data-path="${esc(drive)}">${esc(drive)}</button>`).join('');
    const quickChips = data.quick.map((item) =>
      `<button class="fp-chip" data-path="${esc(item.path)}">${esc(item.name)}</button>`).join('');

    openModal(`
      <div class="modal-head"><h3>Choose photos folder</h3><button data-close>${icon('x')}</button></div>
      <div class="fp-toolbar">
        <button class="fp-up" id="fpUp" ${data.parent ? '' : 'disabled'}>↑ Up</button>
        <input class="fp-path" id="fpPath" type="text" spellcheck="false" value="${esc(data.path)}" placeholder="This PC — paste a path or pick a drive">
        <button class="fp-go" id="fpGo">Go</button>
      </div>
      <div class="fp-chips">${driveChips}${quickChips}</div>
      <div class="fp-list">${folderRows}</div>
      <p class="fp-note">${esc(data.path || 'This PC')}${data.truncated ? ' · showing the first 1,000 folders' : ''} · Click a folder to open it.</p>
      <div class="modal-actions">
        <button data-close>Cancel</button>
        <button class="primary" id="fpSelect" ${data.path ? '' : 'disabled style="opacity:.5"'}>
          ${icon('check')} Select this folder
        </button>
      </div>
    `, false, 'folder-picker');

    $('#fpUp').addEventListener('click', () => { if (data.parent) navigate(data.parent); });
    $('#fpGo').addEventListener('click', () => navigate($('#fpPath').value.trim()));
    $('#fpPath').addEventListener('keydown', (event) => {
      if (event.key === 'Enter') navigate($('#fpPath').value.trim());
    });
    $$('[data-path]', els.modalLayer).forEach((node) => {
      node.addEventListener('click', () => navigate(node.dataset.path));
    });
    $('#fpSelect').addEventListener('click', () => {
      if (!data.path) return;
      if (onSelect) onSelect(data.path);
      closeModal();
    });
  }

  await navigate(currentPath);
}

async function openAlbumModal(album = null) {
  const ids = Array.from(state.selected);
  let albumList = [];
  if (!album && ids.length) {
    try { albumList = (await api('/api/albums')).items; } catch (_) { /* optional */ }
  }
  openModal(`
    <div class="modal-head"><h3>${album ? 'Edit album' : 'New album'}</h3><button data-close>${icon('x')}</button></div>
    <label for="albumName">Album name</label>
    <input id="albumName" type="text" maxlength="120" value="${esc(album?.name || '')}" placeholder="Summer 2026">
    <label for="albumDesc">Description (optional)</label>
    <textarea id="albumDesc" rows="2" maxlength="500" placeholder="A few words about this album">${esc(album?.description || '')}</textarea>
    ${albumList.length ? `<label>Or add ${ids.length} selected item${ids.length === 1 ? '' : 's'} to an existing album</label>
      <div>${albumList.map((item) => `<div class="album-option" data-album-id="${item.id}">${icon('albums')} ${esc(item.name)} <span style="margin-left:auto;color:var(--muted)">${item.count}</span></div>`).join('')}</div>` : ''}
    <div class="modal-actions">
      ${album ? `<button class="danger" id="deleteAlbum">Delete album</button>` : ''}
      <button data-close>Cancel</button>
      <button class="primary" id="saveAlbum">${album ? 'Save changes' : 'Create album'}</button>
    </div>
  `);
  $('#saveAlbum').addEventListener('click', async () => {
    const name = $('#albumName').value.trim();
    if (!name) { toast('Give the album a name'); return; }
    try {
      const payload = { name, description: $('#albumDesc').value.trim() };
      if (album) {
        await api(`/api/albums/${album.id}`, { method: 'PATCH', body: payload });
        toast('Album updated');
      } else {
        await api('/api/albums', { method: 'POST', body: { ...payload, photoIds: ids } });
        toast('Album created');
      }
      closeModal();
      clearSelection();
      setView('albums');
    } catch (error) { toast(error.message); }
  });
  const deleteBtn = $('#deleteAlbum');
  if (deleteBtn) deleteBtn.addEventListener('click', async () => {
    if (!confirm(`Delete the album “${album.name}”? Photos will stay in your library.`)) return;
    await api(`/api/albums/${album.id}`, { method: 'DELETE' });
    closeModal();
    toast('Album deleted');
    setView('albums');
  });
  $$('.album-option', els.modalLayer).forEach((option) => option.addEventListener('click', async () => {
    await bulkAction('add_to_album', Number(option.dataset.albumId));
    closeModal();
  }));
}

async function openSettingsModal(draft = null) {
  const settings = await api('/api/settings');
  const counts = state.status?.counts || {};
  const chosenPath = draft?.path ?? (settings.library_path || '');
  const chosenLayout = draft?.layout ?? state.layout;
  const chosenSort = draft?.sort ?? state.sort;
  openModal(`
    <div class="modal-head"><h3>Settings</h3><button data-close>${icon('x')}</button></div>
    <label>Photo library folder</label>
    <div class="path-row">
      <input id="settingsPath" type="text" value="${esc(chosenPath)}" placeholder="Choose your photos folder">
      <button type="button" class="browse-btn" id="settingsBrowseBtn">Browse…</button>
    </div>
    <label>Last scan</label>
    <input type="text" value="${settings.last_scan ? formatDate(Number(settings.last_scan), true) : 'Never'}" readonly>
    <label>Layout</label>
    <select id="settingsLayout">
      <option value="grid" ${chosenLayout === 'grid' ? 'selected' : ''}>Square grid</option>
      <option value="mosaic" ${chosenLayout === 'mosaic' ? 'selected' : ''}>Mosaic</option>
      <option value="list" ${chosenLayout === 'list' ? 'selected' : ''}>List</option>
    </select>
    <label>Sort order</label>
    <select id="settingsSort">
      <option value="newest" ${chosenSort === 'newest' ? 'selected' : ''}>Newest first</option>
      <option value="oldest" ${chosenSort === 'oldest' ? 'selected' : ''}>Oldest first</option>
      <option value="name" ${chosenSort === 'name' ? 'selected' : ''}>File name</option>
      <option value="size" ${chosenSort === 'size' ? 'selected' : ''}>Largest first</option>
      <option value="recent" ${chosenSort === 'recent' ? 'selected' : ''}>Recently added</option>
    </select>
    <div style="margin-top:18px;padding:12px;border-radius:10px;background:var(--surface);font-size:11.5px;color:var(--muted);line-height:1.7">
      <strong style="color:var(--text)">Library</strong><br>
      ${counts.photos || 0} photos · ${counts.videos || 0} videos · ${counts.documents || 0} documents<br>
      ${counts.places || 0} geotagged · ${counts.favorites || 0} favorites<br>
      Thumbnail engine: ${state.status?.pillow ? 'Pillow' : 'Browser native'}
    </div>
    <p style="text-align:center;color:var(--faint);font-size:10.5px;margin-top:18px">OpenPhotos · Your memories stay local</p>
    <div class="modal-actions"><button data-close>Close</button><button class="primary" id="settingsSave">Save & rescan</button></div>
  `, true);
  $('#settingsBrowseBtn').addEventListener('click', () => {
    const current = {
      path: $('#settingsPath').value.trim(),
      layout: $('#settingsLayout').value,
      sort: $('#settingsSort').value,
    };
    openFolderPicker(current.path, (path) => {
      openSettingsModal({ ...current, path }).catch((error) => toast(error.message));
    });
  });
  $('#settingsSave').addEventListener('click', async () => {
    const path = $('#settingsPath').value.trim();
    state.layout = $('#settingsLayout').value;
    state.sort = $('#settingsSort').value;
    applyGridSettings();
    // Let /api/scan own library_path so a failed scan cannot leave a stale path.
    await api('/api/settings', {
      method: 'POST', body: { layout: state.layout, sort: state.sort },
    });
    closeModal();
    startScan(path, true, false);
  });
}

/* ---------------- Viewer ---------------- */

function viewerPhoto() { return state.viewerItems[state.viewerIndex]; }

function openViewer(index) {
  if (!state.items.length) return;
  state.viewerItems = state.items.slice();
  state.viewerIndex = index;
  state.viewerInfo = false;
  state.viewerZoom = false;
  renderViewer();
  els.viewer.classList.remove('hidden');
  document.body.style.overflow = 'hidden';
}

function closeViewer() {
  stopSlideshow();
  els.viewer.classList.add('hidden');
  els.viewer.innerHTML = '';
  document.body.style.overflow = '';
}

function renderViewer() {
  if (!viewerPhoto()) { closeViewer(); return; }
  const photo = viewerPhoto();
  const media = photo.kind === 'video'
    ? `<video src="${esc(photo.file)}" controls autoplay playsinline></video>`
    : photo.kind === 'document'
      ? `<div class="viewer-doc-preview">${icon('file')}<strong>${esc(photo.filename)}</strong>
         <a class="ghost-btn" href="${esc(photo.file)}?download=1" target="_blank">Open original</a></div>`
      : `<img class="${state.viewerZoom ? 'zoomed' : ''}" src="${esc(photo.file)}" alt="${esc(photo.title)}">`;
  const info = `
    <div class="info-row"><span>Name</span><span>${esc(photo.filename)}</span></div>
    <div class="info-row"><span>Date</span><span>${formatDate(photo.takenAt, true)}</span></div>
    <div class="info-row"><span>Location</span><span>${photo.latitude != null
      ? `<a href="https://www.openstreetmap.org/?mlat=${photo.latitude}&mlon=${photo.longitude}#map=14/${photo.latitude}/${photo.longitude}" target="_blank" rel="noreferrer">${esc(photo.location)}</a>`
      : 'Not available'}</span></div>
    <div class="info-row"><span>Folder</span><span>${esc(photo.folder)}</span></div>
    <div class="info-row"><span>Camera</span><span>${esc(photo.camera || 'Unknown')}</span></div>
    <div class="info-row"><span>Lens</span><span>${esc(photo.lens || '—')}</span></div>
    <div class="info-row"><span>Exposure</span><span>${[photo.aperture, photo.shutter, photo.iso ? `ISO ${photo.iso}` : '', photo.focal].filter(Boolean).join(' · ') || '—'}</span></div>
    <div class="info-row"><span>Dimensions</span><span>${photo.width ? `${photo.width} × ${photo.height}` : '—'}</span></div>
    <div class="info-row"><span>Size</span><span>${formatBytes(photo.size)}</span></div>
    <div class="info-row"><span>Type</span><span>${esc(photo.ext.replace('.', '').toUpperCase())}</span></div>
  `;
  const strip = state.viewerItems.slice(0, 120).map((item, index) => {
    const active = index === state.viewerIndex ? 'active' : '';
    const thumb = item.kind === 'document'
      ? `<div class="strip-doc">${icon('file')}</div>`
      : `<img class="${active}" src="${esc(item.thumb)}?size=150" data-index="${index}" alt="">`;
    return thumb;
  }).join('');

  els.viewer.innerHTML = `
    <div class="viewer-top">
      <button data-viewer-action="close" title="Close">${icon('x')}</button>
      <div class="viewer-title"><strong>${esc(photo.filename)}</strong><small>${state.viewerIndex + 1} of ${state.viewerItems.length} · ${formatDate(photo.takenAt)}</small></div>
      <button data-viewer-action="favorite" title="Favorite">${icon('star')}</button>
      <button data-viewer-action="slideshow" title="Slideshow">${icon(state.slideshow ? 'pause' : 'slideshow')}</button>
      <button data-viewer-action="download" title="Download">${icon('download')}</button>
      <button data-viewer-action="archive" title="Archive">${icon('archive')}</button>
      <button data-viewer-action="info" title="Details">${icon('info')}</button>
    </div>
    <div class="viewer-body">
      <div class="viewer-stage">
        <button class="viewer-nav prev" data-viewer-action="prev">${icon('chevron-left')}</button>
        ${media}
        <button class="viewer-nav next" data-viewer-action="next">${icon('chevron-right')}</button>
      </div>
      <div class="viewer-side ${state.viewerInfo ? '' : 'hidden'}"><h3>Photo details</h3>${info}</div>
    </div>
    <div class="viewer-strip">${strip}</div>
  `;
  $$('[data-viewer-action]', els.viewer).forEach((button) => button.addEventListener('click', (event) => {
    event.stopPropagation();
    viewerAction(button.dataset.viewerAction);
  }));
  $$('.viewer-strip img', els.viewer).forEach((image) => image.addEventListener('click', () => {
    state.viewerIndex = Number(image.dataset.index);
    state.viewerZoom = false;
    renderViewer();
  }));
  const stageImage = $('.viewer-stage img', els.viewer);
  if (stageImage) stageImage.addEventListener('click', () => {
    state.viewerZoom = !state.viewerZoom;
    stageImage.classList.toggle('zoomed', state.viewerZoom);
  });
}

async function viewerAction(action) {
  const photo = viewerPhoto();
  if (!photo) return;
  if (action === 'close') { closeViewer(); return; }
  if (action === 'prev') { state.viewerIndex = (state.viewerIndex - 1 + state.viewerItems.length) % state.viewerItems.length; state.viewerZoom = false; renderViewer(); return; }
  if (action === 'next') { state.viewerIndex = (state.viewerIndex + 1) % state.viewerItems.length; state.viewerZoom = false; renderViewer(); return; }
  if (action === 'info') { state.viewerInfo = !state.viewerInfo; renderViewer(); return; }
  if (action === 'download') { window.open(`${photo.file}?download=1`, '_blank'); return; }
  if (action === 'slideshow') { state.slideshow ? stopSlideshow() : startSlideshow(); renderViewer(); return; }
  if (action === 'favorite') {
    const updated = await api(`/api/photos/${photo.id}`, { method: 'PATCH', body: { favorite: !photo.favorite } });
    photo.favorite = updated.favorite;
    const gridItem = state.items.find((item) => item.id === photo.id);
    if (gridItem) gridItem.favorite = updated.favorite;
    const favButton = $('.tile-fav', els.grid.querySelector(`.tile[data-id="${photo.id}"]`) || document.createElement('div'));
    if (favButton) favButton.classList.toggle('on', updated.favorite);
    refreshCounts();
    return;
  }
  if (action === 'archive') {
    await api(`/api/photos/${photo.id}`, { method: 'PATCH', body: { archived: true } });
    closeViewer();
    toast('Moved to archive');
    refreshCounts();
    loadPhotos(true);
  }
}

function startSlideshow() {
  stopSlideshow();
  state.slideshow = setInterval(() => {
    state.viewerIndex = (state.viewerIndex + 1) % state.viewerItems.length;
    state.viewerZoom = false;
    renderViewer();
  }, 3000);
}

function stopSlideshow() {
  if (state.slideshow) clearInterval(state.slideshow);
  state.slideshow = null;
}

/* ---------------- Scanning ---------------- */

function showSetup(message = '') {
  els.setupView.classList.remove('hidden');
  els.libraryView.classList.add('hidden');
  els.setupStatus.classList.remove('error');
  els.setupStatus.textContent = message;
}

async function startScan(path, recursive = true, includeHidden = false) {
  if (!path) { toast('Enter a folder path first'); return; }
  els.progressBar.classList.remove('hidden');
  els.progressFill.style.width = '4%';
  els.scanSubmit.disabled = true;
  els.scanSubmit.innerHTML = `${icon('refresh')} Scanning...`;
  els.setupStatus.textContent = 'Discovering photos and videos...';
  try {
    const result = await api('/api/scan', {
      method: 'POST', body: { path, recursive, includeHidden },
    });
    pollScan(result.taskId);
  } catch (error) {
    els.progressBar.classList.add('hidden');
    els.scanSubmit.disabled = false;
    els.scanSubmit.innerHTML = `${icon('refresh')} Scan folder`;
    els.setupStatus.classList.add('error');
    els.setupStatus.textContent = error.message;
  }
}

function pollScan(taskId) {
  clearTimeout(state.scanTimer);
  state.scanTimer = setTimeout(async () => {
    try {
      const { task } = await api(`/api/scan/status?id=${taskId}`);
      if (!task) return;
      const percent = task.total ? Math.min(100, Math.round((task.processed / task.total) * 100)) : 8;
      els.progressFill.style.width = `${Math.max(percent, 6)}%`;
      els.setupStatus.classList.remove('error');
      els.setupStatus.textContent = `${task.message || 'Scanning...'} · ${task.processed.toLocaleString()}/${task.total.toLocaleString()}`;
      if (task.status === 'running') { pollScan(taskId); return; }
      setTimeout(() => els.progressBar.classList.add('hidden'), 500);
      els.scanSubmit.disabled = false;
      els.scanSubmit.innerHTML = `${icon('refresh')} Scan folder`;
      if (task.status === 'error') {
        els.setupStatus.classList.add('error');
        els.setupStatus.textContent = task.message;
        return;
      }
      toast(`Library ready · ${task.added} new, ${task.updated} updated`);
      await refreshCounts();
      els.setupView.classList.add('hidden');
      els.libraryView.classList.remove('hidden');
      setView(state.view === 'settings' ? 'photos' : state.view);
    } catch (error) { toast(error.message); }
  }, 450);
}

async function refreshCounts() {
  state.status = await api('/api/status');
  updateChrome();
}

/* ---------------- Events ---------------- */

function bindEvents() {
  els.menuBtn.addEventListener('click', () => {
    if (window.innerWidth <= 700) els.shell.classList.toggle('sidebar-open');
    else els.shell.classList.toggle('sidebar-collapsed');
  });
  els.nav.addEventListener('click', (event) => {
    const button = event.target.closest('.nav-item');
    if (button) setView(button.dataset.view);
  });
  const settingsNav = $('.sidebar-footer .nav-item[data-view="settings"]');
  if (settingsNav) settingsNav.addEventListener('click', () => openSettingsModal());
  $('#scanFolderBtn').addEventListener('click', () => {
    showSetup(state.status?.libraryPath ? 'Choose a new folder to scan.' : '');
    els.pathInput.focus();
    els.pathInput.select();
  });
  $('#browseBtn').addEventListener('click', () => {
    openFolderPicker(els.pathInput.value.trim(), (path) => {
      els.pathInput.value = path;
      els.pathInput.dataset.touched = '1';
    });
  });
  els.scanForm.addEventListener('submit', (event) => {
    event.preventDefault();
    startScan(
      els.pathInput.value.trim(),
      $('#recursiveCheck').checked,
      $('#hiddenCheck').checked,
    );
  });
  els.pathInput.addEventListener('input', () => { els.pathInput.dataset.touched = '1'; });
  els.refreshBtn.addEventListener('click', () => {
    if (!state.status?.libraryPath) { showSetup('Choose a folder first.'); return; }
    startScan(state.status.libraryPath, true, false);
  });
  els.themeBtn.addEventListener('click', () => {
    state.theme = state.theme === 'dark' ? 'light' : 'dark';
    applyTheme();
    api('/api/settings', { method: 'POST', body: { theme: state.theme } }).catch(() => {});
  });
  els.layoutBtn.addEventListener('click', () => {
    const options = ['grid', 'mosaic', 'list'];
    state.layout = options[(options.indexOf(state.layout) + 1) % options.length];
    applyGridSettings();
    toast(`${state.layout[0].toUpperCase()}${state.layout.slice(1)} layout`);
  });

  els.sortBtn.addEventListener('click', () => {
    const options = [
      ['newest', 'Newest first'], ['oldest', 'Oldest first'], ['name', 'File name'],
      ['size', 'Largest first'], ['recent', 'Recently added'],
    ];
    els.sortMenu.innerHTML = options.map(([value, label]) =>
      `<button data-sort="${value}" class="${state.sort === value ? 'selected' : ''}">${label}</button>`).join('');
    els.sortMenu.classList.toggle('hidden');
  });
  els.sortMenu.addEventListener('click', (event) => {
    const button = event.target.closest('[data-sort]');
    if (!button) return;
    state.sort = button.dataset.sort;
    localStorage.setItem('op-sort', state.sort);
    els.sortMenu.classList.add('hidden');
    loadPhotos(true);
  });
  document.addEventListener('click', (event) => {
    if (!event.target.closest('.popover-anchor')) els.sortMenu.classList.add('hidden');
    if (!event.target.closest('#searchShell')) els.searchPanel.classList.add('hidden');
  });

  els.searchInput.addEventListener('focus', () => renderSearchPanel());
  els.searchInput.addEventListener('input', () => renderSearchPanel());
  els.searchInput.addEventListener('keydown', (event) => {
    if (event.key === 'Enter') {
      state.q = els.searchInput.value.trim();
      setView('search', { q: state.q });
      els.searchPanel.classList.add('hidden');
      els.searchInput.blur();
    }
    if (event.key === 'Escape') {
      els.searchInput.value = '';
      state.q = '';
      els.searchPanel.classList.add('hidden');
      if (state.view === 'search') setView('photos', { q: '' });
    }
  });
  els.searchClear.addEventListener('click', () => {
    els.searchInput.value = '';
    state.q = '';
    if (state.view === 'search') setView('photos', { q: '' });
    else loadPhotos(true);
  });
  els.searchPanel.addEventListener('mousedown', (event) => {
    const chip = event.target.closest('[data-chip]');
    if (!chip) return;
    event.preventDefault();
    const value = chip.dataset.chip;
    if (value.endsWith(':')) {
      els.searchInput.value += value;
      els.searchInput.focus();
      renderSearchPanel();
    } else {
      els.searchInput.value = value;
      state.q = value;
      setView('search', { q: value });
      els.searchPanel.classList.add('hidden');
    }
  });

  els.dateRail.addEventListener('click', (event) => {
    const item = event.target.closest('.rail-item');
    if (item) chooseTimeline(item.dataset.level, item.dataset.value);
  });
  els.dateRailClear.addEventListener('click', clearTimeline);
  els.dateRailClose.addEventListener('click', () => setDateRailVisible(false));
  els.dateRailOpen.addEventListener('click', () => setDateRailVisible(true));

  els.grid.addEventListener('click', (event) => {
    const tile = event.target.closest('.tile');
    if (!tile) return;
    const id = Number(tile.dataset.id);
    const action = event.target.closest('[data-action]')?.dataset.action;
    if (action === 'select') { toggleSelect(id); return; }
    if (action === 'favorite') {
      const photo = state.items.find((item) => item.id === id);
      if (!photo) return;
      api(`/api/photos/${id}`, { method: 'PATCH', body: { favorite: !photo.favorite } })
        .then((updated) => {
          photo.favorite = updated.favorite;
          const button = tile.querySelector('.tile-fav');
          if (button) button.classList.toggle('on', updated.favorite);
          refreshCounts();
        }).catch((error) => toast(error.message));
      return;
    }
    if (action === 'info') { showInfoModal(id); return; }
    if (state.selected.size) { toggleSelect(id); return; }
    openViewer(Number(tile.dataset.index));
  });
  els.grid.addEventListener('dblclick', (event) => {
    const tile = event.target.closest('.tile');
    if (tile) openViewer(Number(tile.dataset.index));
  });
  els.grid.addEventListener('keydown', (event) => {
    if (event.key !== 'Enter') return;
    const tile = event.target.closest('.tile');
    if (tile) openViewer(Number(tile.dataset.index));
  });

  els.selectionBar.addEventListener('click', (event) => {
    const button = event.target.closest('[data-action]');
    if (!button) return;
    const action = button.dataset.action;
    if (action === 'clear') clearSelection();
    else if (action === 'download') downloadSelected();
    else if (action === 'album') openAlbumModal();
    else bulkAction(action);
  });
  els.modalLayer.addEventListener('click', (event) => {
    if (event.target === els.modalLayer) closeModal();
  });
  els.viewer.addEventListener('click', (event) => {
    if (event.target === els.viewer) closeViewer();
  });

  document.addEventListener('keydown', (event) => {
    if (event.target instanceof Element && event.target.matches('input, textarea, select')) return;
    if (!els.viewer.classList.contains('hidden')) {
      if (event.key === 'ArrowRight') viewerAction('next');
      if (event.key === 'ArrowLeft') viewerAction('prev');
      if (event.key === 'Escape') closeViewer();
      if (event.key.toLowerCase() === 'i') viewerAction('info');
      if (event.key.toLowerCase() === 'f') viewerAction('favorite');
      if (event.key === ' ') { event.preventDefault(); viewerAction('slideshow'); }
      return;
    }
    if (!els.modalLayer.classList.contains('hidden')) {
      if (event.key === 'Escape') closeModal();
      return;
    }
    if (event.key === '/') { event.preventDefault(); els.searchInput.focus(); }
    if (event.key === 'Escape') {
      if (state.selected.size) clearSelection();
      els.searchPanel.classList.add('hidden');
    }
  });

  if ('IntersectionObserver' in window) {
    const observer = new IntersectionObserver((entries) => {
      if (entries.some((entry) => entry.isIntersecting) && !state.loading && state.nextOffset != null) {
        loadPhotos(false);
      }
    }, { root: els.content, rootMargin: '300px' });
    observer.observe(els.sentinel);
  }
}

function renderSearchPanel() {
  const chips = [
    'type:video', 'favorite:true', 'year:2026', 'type:photo',
    'ext:jpg', 'camera:', 'folder:', 'place:', 'before:2025-01-01',
  ];
  els.searchPanel.innerHTML = `<h4>Try a smart search</h4><div class="chip-row">${chips.map((chip) =>
    `<button class="chip" data-chip="${esc(chip)}">${esc(chip)}</button>`).join('')}</div>
    <h4 style="margin-top:14px">Shortcuts</h4><div class="chip-row">
    <button class="chip" data-chip="Screenshots">Screenshots</button>
    <button class="chip" data-chip="IMG">IMG files</button>
    <button class="chip" data-chip="2025">2025</button></div>`;
  els.searchPanel.classList.remove('hidden');
}

async function showInfoModal(id) {
  try {
    const info = await api(`/api/photos/${id}/info`);
    openModal(`
      <div class="modal-head"><h3>Details</h3><button data-close>${icon('x')}</button></div>
      <div style="display:flex;gap:14px;margin-bottom:10px">
        <img src="${esc(info.thumb)}?size=260" style="width:110px;height:110px;object-fit:cover;border-radius:10px" alt="">
        <div style="min-width:0"><strong style="font-size:14px;word-break:break-all">${esc(info.filename)}</strong>
        <p style="color:var(--muted);font-size:11.5px;margin:6px 0">${formatDate(info.takenAt, true)}<br>${formatBytes(info.size)}<br>${esc(info.folder)}</p></div>
      </div>
      <div class="info-row" style="grid-template-columns:110px 1fr;color:var(--text)"><span>Camera</span><span>${esc(info.camera || '—')}</span></div>
      <div class="info-row" style="grid-template-columns:110px 1fr;color:var(--text)"><span>Lens</span><span>${esc(info.lens || '—')}</span></div>
      <div class="info-row" style="grid-template-columns:110px 1fr;color:var(--text)"><span>Exposure</span><span>${[info.aperture, info.shutter, info.iso ? `ISO ${info.iso}` : '', info.focal].filter(Boolean).join(' · ') || '—'}</span></div>
      <div class="info-row" style="grid-template-columns:110px 1fr;color:var(--text)"><span>Dimensions</span><span>${info.width ? `${info.width} × ${info.height}` : '—'}</span></div>
      ${info.duplicates ? `<p style="font-size:12px;color:var(--accent)">${info.duplicates} possible duplicate${info.duplicates === 1 ? '' : 's'} found.</p>` : ''}
      <div class="modal-actions"><button data-close>Close</button><button class="primary" id="modalOpen">Open original</button></div>
    `, true);
    $('#modalOpen').addEventListener('click', () => window.open(`${info.file}?download=1`, '_blank'));
  } catch (error) { toast(error.message); }
}

/* ---------------- Boot ---------------- */

async function init() {
  cacheElements();
  applyTheme();
  applyGridSettings();
  bindEvents();
  try {
    state.status = await api('/api/status');
    state.albumCount = (await api('/api/albums')).items.length;
    updateChrome();
    if (!state.status.hasLibrary) showSetup();
    else setView('photos');
  } catch (error) {
    showSetup(`Unable to contact the local server: ${error.message}`);
  }
}

document.addEventListener('DOMContentLoaded', init);
