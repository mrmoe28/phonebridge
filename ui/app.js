/* UI logic. Talks to Python through window.webkit.messageHandlers.py and
   receives answers via window.pb.* calls made from the Python side. */

const S = {
  albums: [],
  current: null,
  kind: 'all',
  selected: new Set(),
  dest: '',
  device: null,
  busy: false,
};

const $ = (s) => document.querySelector(s);
const el = (t, c) => { const n = document.createElement(t); if (c) n.className = c; return n; };

let _seq = 0;
const _pending = new Map();

/** Call into Python. Returns a promise resolved by pb.resolve(). */
function call(method, params = {}) {
  const id = String(++_seq);
  return new Promise((resolve, reject) => {
    _pending.set(id, { resolve, reject });
    window.webkit.messageHandlers.py.postMessage(JSON.stringify({ id, method, params }));
  });
}

window.pb = {
  resolve(id, ok, payload) {
    const p = _pending.get(id);
    if (!p) return;
    _pending.delete(id);
    ok ? p.resolve(payload) : p.reject(new Error(payload));
  },
  /** Python pushes a finished thumbnail in as a data: URI. */
  thumb(key, dataUri) {
    const img = document.querySelector(`[data-key="${CSS.escape(key)}"] img`);
    if (!img || !dataUri) return;
    img.src = dataUri;
    img.onload = () => { img.classList.add('loaded'); const ph = img.parentElement.querySelector('.ph'); if (ph) ph.remove(); };
  },
  progress(done, total) {
    const bar = $('#bar');
    if (total <= 0) { bar.style.display = 'none'; return; }
    bar.style.display = 'block';
    bar.querySelector('i').style.width = `${Math.round((done / total) * 100)}%`;
  },
  toast, setDevice, reload: load,
};

function toast(msg, bad = false, action = null) {
  const t = $('#toast');
  t.textContent = '';
  const span = el('span'); span.textContent = msg;
  t.appendChild(span);
  if (action) {
    const b = el('button', 'toast-action');
    b.textContent = action.label;
    b.onclick = action.run;
    t.appendChild(b);
  }
  t.className = 'toast show' + (bad ? ' bad' : '');
  clearTimeout(t._t);
  // An actionable toast sticks around long enough to actually click it.
  t._t = setTimeout(() => { t.className = 'toast'; }, action ? 9000 : 3400);
}

function setDevice(d) {
  S.device = d;
  const dot = $('#device .dot');
  if (d) { dot.classList.remove('off'); $('#device-name').textContent = d.label; }
  else { dot.classList.add('off'); $('#device-name').textContent = 'No phone connected'; }
}

const fmtSize = (b) => b >= 1e9 ? (b / 1e9).toFixed(1) + ' GB'
  : b >= 1e6 ? (b / 1e6).toFixed(0) + ' MB'
  : Math.max(1, Math.round(b / 1e3)) + ' KB';

const fmtDur = (ms) => {
  if (!ms) return '';
  const s = Math.round(ms / 1000);
  return `${Math.floor(s / 60)}:${String(s % 60).padStart(2, '0')}`;
};

/* ---------- rendering ---------- */

function renderAlbums() {
  const box = $('#albums');
  box.innerHTML = '';
  for (const a of S.albums) {
    const b = el('button', 'album' + (a.name === S.current ? ' on' : ''));
    const n = el('span', 'n'); n.textContent = a.name;
    const c = el('span', 'c');
    const bits = [];
    if (a.photos) bits.push(`${a.photos} photo${a.photos > 1 ? 's' : ''}`);
    if (a.videos) bits.push(`${a.videos} video${a.videos > 1 ? 's' : ''}`);
    c.textContent = bits.join(' · ') + ' · ' + fmtSize(a.bytes);
    b.append(n, c);
    b.onclick = () => { S.current = a.name; S.selected.clear(); renderAlbums(); renderPane(); };
    box.appendChild(b);
  }
}

let io = null;
function observeTiles() {
  if (io) io.disconnect();
  io = new IntersectionObserver((entries) => {
    for (const e of entries) {
      if (!e.isIntersecting) continue;
      const t = e.target;
      io.unobserve(t);
      requestAnimationFrame(() => t.classList.add('in'));
      const key = t.dataset.key;
      if (key && !t._asked) { t._asked = true; call('thumb', { key }).catch(() => {}); }
    }
  }, { root: $('#pane'), rootMargin: '350px 0px' });
  document.querySelectorAll('.tile').forEach((t) => io.observe(t));
}

function visibleItems() {
  const a = S.albums.find((x) => x.name === S.current);
  if (!a) return [];
  return S.kind === 'all' ? a.items : a.items.filter((i) => i.kind === S.kind);
}

function renderPane() {
  const pane = $('#pane');
  const a = S.albums.find((x) => x.name === S.current);
  pane.innerHTML = '';
  if (!a) {
    pane.innerHTML = '<div class="empty"><h3>Nothing to show</h3><p>No albums came back from the phone.</p></div>';
    return;
  }

  const head = el('div', 'pane-head');
  const h = el('h2'); h.textContent = a.name;
  const sub = el('div', 'sub');
  const items = visibleItems();
  sub.textContent = `${items.length} item${items.length === 1 ? '' : 's'} · ${fmtSize(items.reduce((s, i) => s + i.size, 0))}`;
  const dest = el('div', 'dest');
  const lbl = el('span'); lbl.textContent = 'Saves to';
  const code = el('code'); code.id = 'dest-path'; code.textContent = S.dest || '…';
  dest.append(lbl, code);
  head.append(h, sub, dest);
  pane.appendChild(head);

  if (!items.length) {
    const e = el('div', 'empty');
    e.innerHTML = '<h3>Nothing here</h3><p>This album has no items matching the current filter.</p>';
    pane.appendChild(e);
    return;
  }

  const grid = el('div', 'grid');
  for (const it of items) {
    const t = el('div', 'tile' + (S.selected.has(it.key) ? ' sel' : ''));
    t.dataset.key = it.key;

    const ph = el('div', 'ph'); ph.textContent = it.kind === 'video' ? '▶' : '◧';
    const img = el('img'); img.alt = it.name; img.draggable = false;
    // Only videos get a badge -- labelling 1,000 photos "PHOTO" is noise.
    const badge = it.kind === 'video' ? el('div', 'badge') : null;
    if (badge) badge.textContent = fmtDur(it.duration) || 'VIDEO';
    const check = el('div', 'check'); check.textContent = '✓';
    const meta = el('div', 'meta');
    const nm = el('span', 'nm'); nm.textContent = it.name;
    const sz = el('span'); sz.textContent = fmtSize(it.size);
    meta.append(nm, sz);

    t.append(ph, img, check, meta);
    if (badge) t.appendChild(badge);
    t.onclick = () => {
      S.selected.has(it.key) ? S.selected.delete(it.key) : S.selected.add(it.key);
      t.classList.toggle('sel');
      syncActions();
    };
    grid.appendChild(t);
  }
  pane.appendChild(grid);
  observeTiles();
  syncActions();
}

function syncActions() {
  const n = S.selected.size;
  $('#sel-count').textContent = String(n);
  $('#actions').classList.toggle('up', n > 0 && !S.busy || S.busy);
  $('#btn-save').disabled = S.busy || n === 0;
  $('#btn-save').textContent = S.busy ? 'Saving…' : `Save ${n || ''} to desktop`.replace('  ', ' ');
}

/* ---------- actions ---------- */

$('#btn-clear').onclick = () => {
  S.selected.clear();
  document.querySelectorAll('.tile.sel').forEach((t) => t.classList.remove('sel'));
  syncActions();
};

$('#btn-folder').onclick = async () => {
  try {
    const p = await call('choose_folder', { album: S.current });
    if (p) { S.dest = p; const c = $('#dest-path'); if (c) c.textContent = p; toast('Folder set for ' + S.current); }
  } catch (e) { toast(String(e.message || e), true); }
};

$('#btn-save').onclick = async () => {
  if (!S.selected.size || S.busy) return;
  S.busy = true; syncActions();
  try {
    const r = await call('save', { album: S.current, keys: [...S.selected] });
    const msg = r.failed ? `Saved ${r.saved}, ${r.failed} failed` : `Saved ${r.saved} to ${r.dir_display || r.dir}`;
    const openIt = r.saved
      ? { label: 'Open folder', run: () => call('open_folder', { path: r.dir }).catch((e) => toast(String(e.message || e), true)) }
      : null;
    toast(msg, !!r.failed, openIt);
    S.selected.clear();
    document.querySelectorAll('.tile.sel').forEach((t) => t.classList.remove('sel'));
  } catch (e) {
    toast(String(e.message || e), true);
  } finally {
    S.busy = false; window.pb.progress(0, 0); syncActions();
  }
};

document.querySelectorAll('.chip').forEach((c) => {
  c.onclick = () => {
    document.querySelectorAll('.chip').forEach((x) => x.classList.remove('on'));
    c.classList.add('on');
    S.kind = c.dataset.kind;
    S.selected.clear();
    renderPane();
  };
});

document.addEventListener('keydown', (e) => {
  if (e.key === 'Escape') $('#btn-clear').click();
  if ((e.ctrlKey || e.metaKey) && e.key === 'a') {
    e.preventDefault();
    visibleItems().forEach((i) => S.selected.add(i.key));
    document.querySelectorAll('.tile').forEach((t) => t.classList.add('sel'));
    syncActions();
  }
});

/* ---------- boot ---------- */

async function load() {
  try {
    const data = await call('scan');
    setDevice(data.device);
    S.albums = data.albums;
    if (!S.albums.length) {
      $('#pane').innerHTML = '<div class="empty"><h3>No media found</h3><p>The phone answered, but no photos or videos came back.</p></div>';
      return;
    }
    S.current = S.albums.find((a) => a.name === S.current) ? S.current : S.albums[0].name;
    S.dest = await call('dest', { album: S.current });
    renderAlbums();
    renderPane();
  } catch (e) {
    setDevice(null);
    $('#pane').innerHTML =
      `<div class="empty"><h3>No phone connected</h3><p>${String(e.message || e)}</p></div>`;
  }
}

/* Keep the destination label honest when the album changes. */
const _renderPane = renderPane;
renderPane = function () {
  _renderPane();
  if (S.current) call('dest', { album: S.current }).then((p) => {
    S.dest = p; const c = $('#dest-path'); if (c) c.textContent = p;
  }).catch(() => {});
};

load();
