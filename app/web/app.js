'use strict';

/* ============================================================
   多线程下载器 · 单页工作台
   左=爬取 / 中=播放阅读 / 右=投屏
   ============================================================ */

const $ = (s, r = document) => r.querySelector(s);
const $$ = (s, r = document) => Array.from(r.querySelectorAll(s));

const S = {
  root: '',
  lan: '',
  lanUrl: '',
  cast: null,
  tv: { devices: [], current: null, loadedAt: 0 },
  tree: [],
  treeCollapsed: new Set(),
  current: null,
  kind: 'empty',
  vjs: null,
  vEl: null,
  ap: null,
  aEl: null,
  book: null,
  rendition: null,
  mediaEl: null,
  activeTask: null,
  lastSettled: null,
  fontSize: 17,
};

const VIDEO_EXT = new Set(['.mp4', '.webm', '.ogv', '.mkv', '.mov', '.m4v', '.flv', '.ts', '.avi', '.3gp']);
const AUDIO_EXT = new Set(['.mp3', '.m4a', '.aac', '.flac', '.opus', '.ogg', '.wav', '.wma']);
const BOOK_EXT = new Set(['.epub', '.txt', '.md', '.pdf']);
const VIEWS = { empty: 'viewEmpty', video: 'viewVideo', audio: 'viewAudio', book: 'viewBook' };

/* ---------------------------------------------------------- 小工具 */
function esc(s) {
  return String(s == null ? '' : s).replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
}

function extOf(name) {
  const m = /\.[a-z0-9]+$/i.exec(name || '');
  return m ? m[0].toLowerCase() : '';
}

function fmtSize(n) {
  if (!n) return '0 B';
  const u = ['B', 'KB', 'MB', 'GB', 'TB'];
  let i = 0, v = n;
  while (v >= 1024 && i < u.length - 1) { v /= 1024; i += 1; }
  return (i === 0 ? v : v.toFixed(v < 10 ? 1 : 0)) + ' ' + u[i];
}

function iconOf(kind) {
  return { video: '🎬', audio: '🎵', book: '📖', image: '🖼', other: '📄' }[kind] || '📄';
}

const nextFrame = () => new Promise(r => requestAnimationFrame(() => r()));

function mimeOf(name) {
  const map = {
    '.mp4': 'video/mp4', '.m4v': 'video/mp4', '.mov': 'video/mp4', '.webm': 'video/webm',
    '.ogv': 'video/ogg', '.mkv': 'video/x-matroska', '.ts': 'video/mp2t', '.flv': 'video/x-flv',
    '.mp3': 'audio/mpeg', '.m4a': 'audio/mp4', '.aac': 'audio/aac', '.flac': 'audio/flac',
    '.opus': 'audio/ogg', '.ogg': 'audio/ogg', '.wav': 'audio/wav',
  };
  return map[extOf(name)] || 'application/octet-stream';
}

function toast(msg, type = '') {
  let host = $('#toastHost');
  if (!host) {
    host = document.createElement('div');
    host.id = 'toastHost';
    document.body.appendChild(host);
  }
  const el = document.createElement('div');
  el.className = 'toast ' + type;
  el.textContent = msg;
  host.appendChild(el);
  setTimeout(() => {
    el.style.transition = 'opacity .25s, transform .25s';
    el.style.opacity = '0';
    el.style.transform = 'translateY(6px)';
    setTimeout(() => el.remove(), 280);
  }, 2800);
}

async function api(path, body) {
  const opt = body === undefined ? {} : {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(body),
  };
  const r = await fetch(path, opt);
  let data = null;
  try { data = await r.json(); } catch (e) { data = null; }
  if (!r.ok) throw new Error((data && (data.error || data.message)) || ('请求失败 ' + r.status));
  return data;
}

/* ---------------------------------------------------------- 播放器初始化 */
function initPlayers() {
  const vEl = $('#vjs');
  S.vEl = vEl;

  if (window.videojs) {
    S.vjs = videojs('vjs', {
      controls: true,
      preload: 'auto',
      fluid: false,
      playbackRates: [0.5, 0.75, 1, 1.25, 1.5, 2],
      controlBar: { pictureInPictureToggle: true },
    });
  } else {
    vEl.setAttribute('controls', 'controls');
    vEl.classList.remove('video-js');
    vEl.style.width = '100%';
    vEl.style.height = '100%';
    vEl.style.background = '#000';
    S.vjs = {
      src(o) { vEl.src = o.src; },
      play() { return vEl.play(); },
      pause() { try { vEl.pause(); } catch (e) {} },
      reset() { vEl.removeAttribute('src'); vEl.load(); },
      el() { return vEl; },
    };
    console.warn('[mtdl] Video.js 未加载，使用原生 video 兜底');
  }

  vEl.addEventListener('error', () => {
    const w = $('#videoWarn');
    if (!w) return;
    w.hidden = false;
    w.innerHTML = '<span>这个格式浏览器解码不了（常见于 MKV / AVI）。可点右下「定位文件」用系统播放器打开，或重新爬取成 MP4。</span>';
  });

  if (window.APlayer) {
    S.ap = new APlayer({
      container: $('#aplayer'),
      audio: [],
      listFolded: false,
      listMaxHeight: '150px',
      theme: '#4f9cf9',
      preload: 'auto',
      mutex: true,
      lrcType: 0,
    });
    hookAudioCinema(S.ap); // APlayer 的 audio 不挂在 DOM 上，必须走实例事件
  } else {
    const a = document.createElement('audio');
    a.controls = true;
    a.style.width = '100%';
    $('#aplayer').appendChild(a);
    S.aEl = a;
    console.warn('[mtdl] APlayer 未加载，使用原生 audio 兜底');
  }
  if (window.MTDL_FX) MTDL_FX.init();
}

/* ---------------------------------------------------------- 视图切换（互斥） */
function showViewer(kind) {
  S.kind = kind;
  Object.keys(VIEWS).forEach(k => {
    const el = $('#' + VIEWS[k]);
    if (el) el.classList.toggle('active', k === kind);
  });
  if (kind !== 'video') {
    try { if (S.vjs) S.vjs.pause(); } catch (e) {}
  }
  if (kind !== 'audio') {
    try {
      if (S.ap) S.ap.pause();
      else if (S.aEl) S.aEl.pause();
    } catch (e) {}
  }
}

/* ---------------------------------------------------------- 打开文件 */
function openVideo(node, url) {
  showViewer('video');
  const w = $('#videoWarn');
  const e = extOf(node.name);
  if (['.mkv', '.avi', '.flv'].includes(e)) {
    w.hidden = false;
    w.innerHTML = '<span>MKV / AVI 常因编码不被浏览器支持而无法播放，若黑屏请点右下「定位文件」用系统播放器。</span>';
  } else {
    w.hidden = true;
  }
  if (S.vjs && S.vjs.src) S.vjs.src({ src: url, type: mimeOf(node.name) });
  else S.vEl.src = url;
  S.mediaEl = S.vEl;
  if (window.MTDL_FX) MTDL_FX.onOpen('video', node);
  const p = S.vjs.play();
  if (p && p.catch) {
    p.catch(() => warnAutoplay());
  }
}

function warnAutoplay() {
  if (S.warnedAutoplay) return;
  S.warnedAutoplay = true;
  toast('浏览器拦截了自动播放，点一下播放键即可开始');
}

function openAudio(node, url) {
  showViewer('audio');
  const title = node.name.replace(/\.[^.]+$/, '');
  $('#audioTitle').textContent = node.name;
  $('#audioArt').innerHTML = '<span>♪</span>';
  if (S.ap) {
    S.ap.list.clear();
    S.ap.list.add([{
      name: title,
      artist: '本地文件 · ' + extOf(node.name).replace('.', '').toUpperCase(),
      url: url,
      cover: '',
    }]);
    S.ap.play();
    S.mediaEl = S.ap.audio;
  } else {
    S.aEl.src = url;
    S.aEl.play().catch(() => warnAutoplay());
    S.mediaEl = S.aEl;
  }
  if (window.MTDL_FX) MTDL_FX.onOpen('audio', node);
}

async function openBook(node, url) {
  showViewer('book');
  $('#bookName').textContent = node.name;
  const host = $('#reader');
  host.innerHTML = '';
  host.style.height = '100%';

  if (S.book && S.book.destroy) {
    try { S.book.destroy(); } catch (e) {}
  }
  S.book = null;
  S.rendition = null;

  const e = extOf(node.name);

  if (e === '.epub' && window.ePub) {
    // 等容器完成布局（刚切到 active 时尺寸还是 0），否则 epub.js 会算错页面宽度
    await nextFrame();
    await nextFrame();
    const w = Math.max(240, host.clientWidth);
    const h = Math.max(240, host.clientHeight);
    try {
      const b = window.ePub(url);
      const r = b.renderTo(host, {
        width: w,
        height: h,
        flow: 'paginated',
        spread: 'none',
        allowScriptedContent: false,
      });
      await r.display();
      r.themes.fontSize(S.fontSize + 'px');
      S.book = b;
      S.rendition = r;
      return;
    } catch (err) {
      host.innerHTML = '<div class="empty-hint">epub 打开失败：' + esc(err.message) + '（可换成 txt 再读）</div>';
      return;
    }
  }

  if (e === '.txt' || e === '.md') {
    try {
      const d = await api('/api/text?path=' + encodeURIComponent(node.path));
      const pre = document.createElement('div');
      pre.className = 'txt';
      pre.textContent = d.text || '';
      pre.style.fontSize = S.fontSize + 'px';
      host.appendChild(pre);
      host.scrollTop = 0;
    } catch (err) {
      host.innerHTML = '<div class="empty-hint">读取失败：' + esc(err.message) + '</div>';
    }
    return;
  }

  if (e === '.pdf') {
    const f = document.createElement('iframe');
    f.src = url;
    host.appendChild(f);
    return;
  }

  if (e === '.epub' && !window.ePub) {
    host.innerHTML = '<div class="empty-hint">epub.js 未加载（CDN 不可用），暂时无法渲染排版。可先导出为 txt。</div>';
    return;
  }

  host.innerHTML = '<div class="empty-hint">暂不支持在线预览该格式，可点右下「定位文件」用本地程序打开。</div>';
}

function markSelected(node) {
  $$('.node').forEach(el => el.classList.remove('sel'));
  $$('.node').forEach(el => {
    if (!el.classList.contains('dir') && el.dataset.path === node.path) el.classList.add('sel');
  });
}

function openFile(node) {
  S.current = node;
  markSelected(node);
  const url = '/api/stream?path=' + encodeURIComponent(node.path);
  const e = extOf(node.name);
  $('#nowText').textContent = node.name + ' · ' + fmtSize(node.size);
  $('#castNow').textContent = node.name;
  $('#castNowSub').textContent = node.path;
  setLanTarget(node.path);
  if (CINEMA.on) closeDrawers(); // 影院模式下从抽屉里选了文件，自动收起让出画面

  if (VIDEO_EXT.has(e)) return openVideo(node, url);
  if (AUDIO_EXT.has(e)) return openAudio(node, url);
  if (BOOK_EXT.has(e)) return openBook(node, url);
  window.open(url, '_blank');
}

/* ---------------------------------------------------------- 文件树 */
function buildNodes(nodes, depth) {
  const frag = document.createDocumentFragment();
  (nodes || []).forEach(n => {
    const row = document.createElement('div');
    row.className = 'node' + (n.dir ? ' dir' : '') + (n._root ? ' root-dir' : '');
    row.dataset.path = n.path;
    row.style.paddingLeft = (6 + depth * 13) + 'px';

    const ico = document.createElement('span');
    ico.className = 'ico';
    if (!n.dir) ico.textContent = iconOf(n.kind);

    const nm = document.createElement('span');
    nm.className = 'nm';
    nm.textContent = n.name;
    nm.title = n.path;

    row.append(ico, nm);

    if (!n.dir) {
      const sz = document.createElement('span');
      sz.className = 'sz';
      sz.textContent = fmtSize(n.size);
      row.appendChild(sz);

      // 定位：展开所有上级文件夹并滚动到该文件
      const loc = document.createElement('button');
      loc.type = 'button';
      loc.className = 'act loc';
      loc.title = '打开所在文件夹并定位到该文件';
      loc.textContent = '◎';
      loc.addEventListener('click', ev => {
        ev.stopPropagation();
        revealInTree(n.path);
      });
      row.appendChild(loc);

      // 彻底删除按钮（悬停显示；点击后先弹「是否删除？」确认）
      const del = document.createElement('button');
      del.type = 'button';
      del.className = 'del';
      del.title = '彻底删除';
      del.textContent = '✕';
      del.addEventListener('click', ev => {
        ev.stopPropagation();
        askDelete(n);
      });
      row.appendChild(del);
    } else {
      // 上级目录只用于展示层级（不在下载目录内，不提供新建/删除）
      if (!n._anc) {
        const add = document.createElement('button');
        add.type = 'button';
        add.className = 'act dir-add';
        add.title = '在此文件夹内新建子文件夹';
        add.textContent = '＋';
        add.addEventListener('click', ev => {
          ev.stopPropagation();
          askMkdir(n.path);
        });
        row.appendChild(add);
      }
      if (!n._root && !n._anc) { // 下载根目录本身、上级目录都不提供删除
        const delDir = document.createElement('button');
        delDir.type = 'button';
        delDir.className = 'act dir-rm';
        delDir.title = '删除这个文件夹（连同其中内容）';
        delDir.textContent = '✕';
        delDir.addEventListener('click', ev => {
          ev.stopPropagation();
          askDelete(n);
        });
        row.appendChild(delDir);
      }
    }

    frag.appendChild(row);

    if (n.dir) {
      const kids = document.createElement('div');
      kids.className = 'kids';
      kids.appendChild(buildNodes(n.children || [], depth + 1));
      const collapsed = S.treeCollapsed.has(n.path);
      kids.hidden = collapsed;
      row.classList.toggle('closed', collapsed);
      frag.appendChild(kids);
      row.addEventListener('click', () => {
        kids.hidden = !kids.hidden;
        row.classList.toggle('closed', kids.hidden);
        if (kids.hidden) S.treeCollapsed.add(n.path);
        else S.treeCollapsed.delete(n.path);
      });
    } else {
      row.addEventListener('click', () => openFile(n));
    }
  });
  return frag;
}

/* 目录树展开/定位工具 */
// 把绝对路径拆成上级链：C:\ → C:\Users → C:\Users\<用户名> → …
function splitAncestors(abs) {
  const parts = String(abs || '').replace(/\//g, '\\').split('\\').filter(Boolean);
  const out = [];
  let cur = '';
  parts.forEach((seg, i) => {
    if (i === 0) cur = seg.endsWith(':') ? seg + '\\' : seg;
    else cur = cur.endsWith('\\') ? cur + seg : cur + '\\' + seg;
    out.push({ seg, path: cur });
  });
  return out;
}
// 生成「此电脑 → 磁盘 → 上级目录 → 下载目录 → 文件」整棵树
function buildAncestorTree() {
  const chain = splitAncestors(S.root);
  if (!chain.length) return null;
  let child = { name: S.root, dir: true, path: '', children: S.tree, _root: true };
  for (let i = chain.length - 2; i >= 0; i--) {
    const a = chain[i];
    const label = i === 0 ? ((S.drives && S.drives[a.path]) || a.seg) : a.seg;
    child = { name: label, dir: true, path: a.path, _anc: true, children: [child] };
  }
  return { name: '此电脑', dir: true, path: '__pc__', _anc: true, children: [child] };
}
function ancestorKeys() {
  const keys = ['__pc__', ''];
  splitAncestors(S.root).slice(0, -1).forEach(a => keys.push(a.path));
  return keys;
}
function expandAncestors(rel) {
  S.treeCollapsed.delete('');      // 下载根目录（树顶文件夹）保持打开
  ancestorKeys().forEach(p => S.treeCollapsed.delete(p));
  const parts = String(rel || '').split('/');
  parts.pop();
  let acc = '';
  parts.forEach(p => {
    acc = acc ? acc + '/' + p : p;
    S.treeCollapsed.delete(acc);
  });
}
function revealInTree(rel) {
  if (!rel) return false;
  expandAncestors(rel);
  renderTree();
  const row = $$('#tree .node').find(el => el.dataset.path === rel);
  if (!row) return false;
  try { row.scrollIntoView({ block: 'center', behavior: 'smooth' }); } catch (e) {}
  row.classList.add('flash');
  setTimeout(() => row.classList.remove('flash'), 1500);
  return true;
}
function collectDirPaths(nodes, out) {
  (nodes || []).forEach(n => {
    if (n.dir) { out.push(n.path); collectDirPaths(n.children, out); }
  });
  return out;
}
function expandAllDirs() { S.treeCollapsed.clear(); renderTree(); }
function collapseAllDirs() {
  collectDirPaths(S.tree, []).forEach(p => S.treeCollapsed.add(p));
  ancestorKeys().forEach(p => S.treeCollapsed.add(p));
  renderTree();
}

function renderTree() {
  const host = $('#tree');
  host.innerHTML = '';
  // 整棵树：此电脑 → 磁盘 → … → 下载目录 → 子文件夹 / 文件（默认全部展开）
  const top = buildAncestorTree();
  if (!top) {
    host.innerHTML = '<div class="empty-hint">目录还是空的。左侧粘贴网址点「爬取」，文件会落在这里。</div>';
    return;
  }
  host.appendChild(buildNodes([top], 0));
  if (!S.tree.length) {
    const hint = document.createElement('div');
    hint.className = 'empty-hint';
    hint.style.paddingLeft = '44px';
    hint.textContent = '目录还是空的。左侧粘贴网址点「爬取」，文件会落在这里。';
    host.appendChild(hint);
  }
}

function findNode(rel, nodes) {
  const list = nodes || S.tree;
  for (const n of list) {
    if (n.path === rel) return n;
    if (n.dir && n.children) {
      const hit = findNode(rel, n.children);
      if (hit) return hit;
    }
  }
  return null;
}

async function loadTree() {
  try {
    const d = await api('/api/files');
    S.root = d.root;
    S.tree = d.tree || [];
    try {
      const ds = await api('/api/fs');   // 只取磁盘卷标名，例如 Windows-SSD (C:)
      const m = {};
      (ds.dirs || []).forEach(x => { if (x.path) m[x.path] = x.name; });
      S.drives = m;
    } catch (e) { /* 读不到卷标时显示 C:\ 本身 */ }
    renderTree();
    $('#rootLine').textContent = d.root;
    $('#rootChip').textContent = d.root;
    $('#rootChip').title = d.root;
  } catch (e) {
    $('#tree').innerHTML = '<div class="empty-hint">读取目录失败：' + esc(e.message) + '</div>';
  }
}

/* ---------------------------------------------------------- 进度 */
function setProgress(pct, msg, status) {
  const p = Math.max(0, Math.min(100, Number(pct) || 0));
  $('#fill').style.width = p + '%';
  $('#progPct').textContent = Math.round(p) + '%';
  if (msg) $('#progMsg').textContent = msg;
  $('#progMsg').title = msg || '';
  const tag = $('#taskState');
  const map = { running: ['进行中', 'running'], queued: ['排队中', 'queued'], done: ['完成', 'done'], failed: ['失败', 'failed'] };
  if (status && map[status]) {
    tag.textContent = map[status][0];
    tag.className = 'tag ' + map[status][1];
  } else if (!status) {
    tag.textContent = '空闲';
    tag.className = 'tag';
  }
  $('#fill').classList.toggle('busy', status === 'running' && p < 100);
}

/* ---------------------------------------------------------- 候选选择（内联卡片） */
const PICK = {
  open: false,
  data: null,       // 当前层的 inspect 结果
  history: [],      // 上级栈：{data, sub}
  selected: new Map(), // key -> 候选对象
  ranges: new Map(),   // bookKey -> {start, end} 章节范围
  search: '',
  sub: '',
};

function candKey(c) { return [c.kind, c.url, c.title].join('|'); }
function kindIcon(k) {
  return ({ video: '🎬', audio: '🎵', book: '📖', page: '🌐', file: '📄' })[k] || '📄';
}
function kindName(k) {
  return ({ video: '视频', audio: '音乐', book: '小说', page: '整页', file: '文件' })[k] || k || '';
}

function pickVisible() {
  const list = (PICK.data && PICK.data.candidates) || [];
  const q = PICK.search.trim().toLowerCase();
  if (!q) return list;
  const tokens = q.split(/\s+/);
  return list.filter(c => {
    const hay = [c.title, c.note, c.group, c.kind, c.ep == null ? '' : String(c.ep)].join(' ').toLowerCase();
    return tokens.every(t => hay.includes(t));
  });
}

// 按类型分组；视频再按剧名归组
function buildGroups(list) {
  const groups = [];
  const videoMap = new Map();
  const buckets = { audio: [], book: [], file: [], page: [] };
  list.forEach(c => {
    if (c.kind === 'video') {
      const g = (c.group || (PICK.data && PICK.data.shortTitle) || '视频').trim() || '视频';
      if (!videoMap.has(g)) videoMap.set(g, []);
      videoMap.get(g).push(c);
    } else {
      (buckets[c.kind] || buckets.page).push(c);
    }
  });
  for (const [name, items] of videoMap) {
    items.sort((a, b) => ((a.ep == null ? 1e9 : a.ep) - (b.ep == null ? 1e9 : b.ep)));
    groups.push({ kind: 'video', name, items });
  }
  ['audio', 'book', 'file', 'page'].forEach(k => {
    if (buckets[k].length) groups.push({ kind: k, name: kindName(k), items: buckets[k] });
  });
  return groups;
}

function bookTotal(c) {
  const m = /共\s*(\d+)\s*章/.exec(c.note || '');
  return m ? parseInt(m[1], 10) : 0;
}

function updatePickCount() {
  const n = PICK.selected.size;
  const el = $('#pickCount');
  if (el) el.textContent = n ? ('已选 ' + n + ' 项') : '未选择';
  const ok = $('#pickOk');
  if (ok) ok.disabled = n === 0;
}

function renderPick() {
  if (!PICK.data) return;
  $('#pickSub').textContent = PICK.sub || '';
  const host = $('#pickList');
  host.innerHTML = '';
  const rows = pickVisible();
  if (!rows.length) {
    host.innerHTML = '<div class="pick-empty">没有匹配的候选。换个筛选词，或清空后重试。</div>';
    $('#pickBack').hidden = PICK.history.length === 0;
    updatePickCount();
    return;
  }
  buildGroups(rows).forEach(g => host.appendChild(
    g.kind === 'video' ? renderVideoGroup(g) : renderItemGroup(g)
  ));
  $('#pickBack').hidden = PICK.history.length === 0;
  updatePickCount();
}

function renderVideoGroup(g) {
  const box = document.createElement('div');
  box.className = 'pick-group';
  const head = document.createElement('div');
  head.className = 'pick-group-head';

  const allChecked = g.items.length > 0 && g.items.every(c => PICK.selected.has(candKey(c)));
  const cbAll = document.createElement('input');
  cbAll.type = 'checkbox';
  cbAll.checked = allChecked;
  cbAll.addEventListener('change', () => {
    g.items.forEach(c => {
      const k = candKey(c);
      if (cbAll.checked) PICK.selected.set(k, c); else PICK.selected.delete(k);
    });
    renderPick();
  });

  const name = document.createElement('span');
  name.className = 'pick-group-name';
  name.textContent = g.name + '（' + g.items.length + ' 集）';

  const eps = g.items.map(c => c.ep).filter(n => n != null);
  const minEp = eps.length ? Math.min(...eps) : null;
  const maxEp = eps.length ? Math.max(...eps) : null;

  const range = document.createElement('div');
  range.className = 'pick-range';
  const sIn = document.createElement('input');
  sIn.type = 'number'; sIn.min = 1; sIn.className = 'pg-in';
  const eIn = document.createElement('input');
  eIn.type = 'number'; eIn.min = 1; eIn.className = 'pg-in';
  sIn.placeholder = minEp == null ? '起' : minEp;
  eIn.placeholder = maxEp == null ? '止' : maxEp;
  const btn = document.createElement('button');
  btn.type = 'button';
  btn.className = 'btn tiny';
  btn.textContent = '选范围';
  btn.addEventListener('click', () => {
    const s = parseInt(sIn.value, 10), e = parseInt(eIn.value, 10);
    const lo = Math.min(s || minEp || 0, e || minEp || 0);
    const hi = Math.max(s || maxEp || 0, e || maxEp || 0);
    g.items.forEach(c => {
      if (c.ep == null) return;
      if (c.ep >= lo && c.ep <= hi) PICK.selected.set(candKey(c), c);
    });
    renderPick();
  });
  range.append(sIn, document.createTextNode('~'), eIn, btn);
  head.append(cbAll, name, range);
  box.appendChild(head);

  const grid = document.createElement('div');
  grid.className = 'pick-eps';
  g.items.forEach(c => grid.appendChild(epChip(c)));
  box.appendChild(grid);
  return box;
}

function epChip(c) {
  const k = candKey(c);
  const chip = document.createElement('button');
  chip.type = 'button';
  chip.className = 'ep-chip' + (PICK.selected.has(k) ? ' on' : '');
  chip.textContent = c.ep != null ? ('第' + c.ep + '集') : (c.title || '视频');
  chip.title = c.title || c.url;
  chip.addEventListener('click', () => {
    if (PICK.selected.has(k)) PICK.selected.delete(k); else PICK.selected.set(k, c);
    renderPick();
  });
  return chip;
}

function renderItemGroup(g) {
  const box = document.createElement('div');
  box.className = 'pick-group';
  const head = document.createElement('div');
  head.className = 'pick-group-head';
  const lbl = document.createElement('span');
  lbl.className = 'pick-group-name';
  lbl.textContent = g.name + '（' + g.items.length + '）';
  head.appendChild(lbl);
  box.appendChild(head);
  g.items.forEach(c => box.appendChild(pickRow(c)));
  return box;
}

function pickRow(c) {
  const row = document.createElement('div');
  row.className = 'pick-item';

  if (c.container) {
    row.style.cursor = 'pointer';
    row.addEventListener('click', () => openContainer(c));
    row.appendChild(rowIcon(c));
    const main = rowMain(c, '目录 · 点击展开 ›');
    row.appendChild(main);
    return row;
  }

  const k = candKey(c);
  const cb = document.createElement('input');
  cb.type = 'checkbox';
  cb.checked = PICK.selected.has(k);
  cb.addEventListener('change', () => {
    if (cb.checked) PICK.selected.set(k, c); else PICK.selected.delete(k);
    renderPick();
  });
  row.appendChild(cb);
  row.appendChild(rowIcon(c));
  row.appendChild(rowMain(c, c.isDirect ? '直链' : ''));
  if (c.kind === 'book') row.appendChild(bookRange(c));
  return row;
}

function rowIcon(c) {
  const ico = document.createElement('span');
  ico.className = 'pick-ico';
  ico.textContent = kindIcon(c.kind);
  return ico;
}

function rowMain(c, badgeText) {
  const main = document.createElement('div');
  main.className = 'pick-main';
  const nm = document.createElement('div');
  nm.className = 'pick-name';
  nm.textContent = c.title || '(未命名)';
  if (badgeText) {
    const badge = document.createElement('span');
    badge.className = 'pick-badge' + (c.isDirect ? ' direct' : '');
    badge.textContent = badgeText;
    nm.appendChild(badge);
  }
  const note = document.createElement('div');
  note.className = 'pick-note';
  const parts = [];
  if (kindName(c.kind)) parts.push(kindName(c.kind));
  if (c.note) parts.push(c.note);
  if (c.group && c.group !== c.title) parts.push(c.group);
  note.textContent = parts.join(' · ');
  main.append(nm, note);
  return main;
}

function bookRange(c) {
  const wrap = document.createElement('div');
  wrap.className = 'book-range';
  const total = bookTotal(c);
  const saved = PICK.ranges.get(candKey(c)) || {};
  const lab = document.createElement('span');
  lab.className = 'br-label';
  lab.textContent = '章节';
  const sIn = document.createElement('input');
  sIn.type = 'number'; sIn.min = 1; sIn.className = 'pg-in';
  const eIn = document.createElement('input');
  eIn.type = 'number'; eIn.min = 1; eIn.className = 'pg-in';
  if (total) { sIn.max = total; eIn.max = total; }
  sIn.placeholder = '第1章';
  eIn.placeholder = total ? ('第' + total + '章') : '末章';
  sIn.value = saved.start || '';
  eIn.value = saved.end || '';
  const sync = () => {
    const s = parseInt(sIn.value, 10), e = parseInt(eIn.value, 10);
    const r = {};
    if (s >= 1) r.start = s;
    if (e >= 1) r.end = e;
    if (r.start || r.end) PICK.ranges.set(candKey(c), r); else PICK.ranges.delete(candKey(c));
  };
  sIn.addEventListener('change', sync);
  eIn.addEventListener('change', sync);
  const tail = document.createElement('span');
  tail.className = 'br-tail';
  tail.textContent = total ? ('共' + total + '章') : '默认全部';
  wrap.append(lab, sIn, document.createTextNode('~'), eIn, tail);
  return wrap;
}

function openPicker(data, opts = {}) {
  PICK.open = true;
  PICK.data = data;
  PICK.history = [];
  PICK.selected = new Map();
  PICK.ranges = new Map();
  PICK.search = '';
  PICK.sub = opts.sub || '';
  $('#pickSearch').value = '';
  $('#pickError').hidden = true;
  $('#pickCard').hidden = false;
  renderPick();
}

function closePicker() {
  PICK.open = false;
  PICK.data = null;
  $('#pickCard').hidden = true;
  $('#pickError').hidden = true;
}

async function openContainer(c) {
  toast('正在展开：' + (c.title || c.url));
  try {
    const d = await api('/api/inspect', { url: c.url, query: '' });
    if (!d.ok || !d.candidates || !d.candidates.length) {
      toast((d && d.error) || '这个条目里没有识别到可下载的内容', 'bad');
      return;
    }
    PICK.history.push({ data: PICK.data, sub: PICK.sub });
    PICK.data = d;
    PICK.sub = '来自：' + (c.title || '') + ' — ' + (d.pageTitle || '') + '（共 ' + d.total + ' 项）';
    PICK.search = '';
    $('#pickSearch').value = '';
    renderPick();
  } catch (e) {
    toast('展开失败：' + e.message, 'bad');
  }
}

function goPickBack() {
  const prev = PICK.history.pop();
  if (!prev) return;
  PICK.data = prev.data;
  PICK.sub = prev.sub;
  PICK.search = '';
  $('#pickSearch').value = '';
  renderPick();
}

function itemOf(c, pageUrl) {
  // 选集标题通常只有「第01集」，下载文件名补上剧名，避免一堆同名文件。
  let title = c.title || '';
  const group = (c.group || '').trim();
  if (group && c.ep && title && title.indexOf(group) < 0) title = group + ' ' + title;
  const item = {
    url: c.url,
    kind: c.kind || '',
    title,
    referer: c.referer || pageUrl || '',
  };
  if (c.kind === 'book') {
    const r = PICK.ranges.get(candKey(c));
    if (r && r.start) item.start = r.start;
    if (r && r.end) item.end = r.end;
  }
  return item;
}

async function submitCrawl(payload) {
  const url = $('#urlInput').value.trim();
  const d = await api('/api/crawl', Object.assign({
    url,
    quality: $('#quality').value,
    audio: $('#audioOnly').checked,
    engine: $('#engine').value,
    cobalt: ($('#cobalt') && $('#cobalt').value || '').trim(),
    threads: parseInt($('#threads').value || '16', 10),
  }, payload));
  S.activeTask = d.task.id;
  setProgress(0, '已提交，排队中…', 'queued');
  toast('任务已开始', 'ok');
}

async function confirmPick() {
  const items = Array.from(PICK.selected.values()).map(c => itemOf(c, (PICK.data && PICK.data.pageUrl) || ''));
  if (!items.length) return toast('先勾选要爬取的内容', 'bad');
  const btn = $('#pickOk');
  btn.disabled = true;
  try {
    await submitCrawl({ items });
    closePicker();
  } catch (e) {
    toast('提交失败：' + e.message, 'bad');
  } finally {
    updatePickCount();
  }
}

/* ---------------------------------------------------------- 爬取 */
function showPickError(msg) {
  PICK.open = false;
  PICK.data = null;
  PICK.history = [];
  PICK.selected = new Map();
  PICK.ranges = new Map();
  $('#pickCard').hidden = true;
  $('#pickError').hidden = false;
  $('#pickErrorMsg').textContent = msg;
  $('#pickRetry').onclick = doCrawl;
}

async function doCrawl() {
  const url = $('#urlInput').value.trim();
  if (!url) return toast('先粘贴一个网址', 'bad');
  if (!/^https?:\/\//i.test(url)) return toast('网址要以 http:// 或 https:// 开头', 'bad');

  const btn = $('#crawlBtn');
  btn.disabled = true;
  btn.textContent = '识别中';
  $('#pickError').hidden = true;
  setProgress(0, '正在识别页面上的视频 / 小说 / 音乐…', 'running');

  try {
    let d = null;
    try {
      d = await api('/api/inspect', { url, query: '' });
    } catch (e) {
      d = { ok: false, error: e.message, candidates: [] };
    }
    if (!d || d.ok === false || !Array.isArray(d.candidates)) {
      showPickError((d && d.error) || '页面识别失败，请检查网址后重试（未开始下载）');
      setProgress(0, '识别失败，未开始下载', 'failed');
      return;
    }
    if (!d.candidates.length) {
      showPickError('这个页面没有识别到可下载的视频 / 小说 / 音乐。请确认网址，或粘贴直链后重试。');
      setProgress(0, '未识别到可下载内容', 'failed');
      return;
    }
    openPicker(d, { sub: '页面：' + (d.pageTitle || url) + '（共 ' + d.total + ' 个候选），勾选或设定范围后开始下载' });
    setProgress(0, '已识别 ' + d.candidates.length + ' 项，请在下方勾选后下载', 'queued');
  } catch (e) {
    showPickError('识别出错：' + e.message);
    setProgress(0, '失败：' + e.message, 'failed');
  } finally {
    btn.disabled = false;
    btn.textContent = '爬取';
  }
}

async function onTaskSettled(t) {
  if (t.status === 'done') {
    const files = (t.files && t.files.length) ? t.files : (t.file ? [t.file] : []);
    toast(files.length > 1 ? ('下载完成：共 ' + files.length + ' 个文件') : '下载完成', 'ok');
    await loadTree();
    const rel = files[0];
    if (rel) {
      const node = findNode(rel);
      if (node) {
        revealInTree(rel);      // 自动展开到文件所在文件夹并定位
        openFile(node);
        toast('已自动打开：' + node.name, 'ok');
      }
    } else {
      toast('完成，但没识别到具体文件，请到左侧目录里点开', '');
    }
  } else if (t.status === 'failed') {
    toast('失败：' + (t.message || '引擎报错'), 'bad');
  }
}

let polling = false;
async function poll() {
  if (!polling) {
    polling = true;
    try {
      const d = await api('/api/tasks');
      const t = d.tasks && d.tasks[0];
      if (t) {
        S.activeTask = t.id;
        setProgress(t.progress || 0, t.message || '', t.status);
        if (t.status !== 'running' && t.status !== 'queued' && S.lastSettled !== t.id) {
          S.lastSettled = t.id;
          onTaskSettled(t);
        }
      }
    } catch (e) {
      /* 忽略瞬时错误 */
    } finally {
      polling = false;
    }
  }
  setTimeout(poll, 900);
}

/* ---------------------------------------------------------- 路径设置 */
const QUICK_PATHS = ['~/Downloads', '~/Movies', '~/Music', '~/Desktop', 'D:\\Media', 'E:\\Media'];

/* ---------------------------------------------------------- 彻底删除 */
const DEL = { node: null, busy: false };

function askDelete(node) {
  if (!node) return;
  DEL.node = node;
  if (node.dir) {
    $('#delTitle').textContent = '是否删除文件夹？';
    $('#delText').innerHTML = '确定要彻底删除文件夹 <b>「' + esc(node.name) + '」</b> 及其中全部内容吗？';
    $('#delNote').textContent = '文件夹和里面的所有文件都会被删除，无法恢复（不会进入回收站）。';
    $('#delOk').textContent = '删除文件夹';
  } else {
    $('#delTitle').textContent = '是否删除？';
    $('#delText').innerHTML = '确定要彻底删除 <b>「' + esc(node.name) + '」</b> 吗？';
    $('#delNote').textContent = '彻底删除后无法恢复（文件不会进入回收站）。';
    $('#delOk').textContent = '彻底删除';
  }
  $('#delMask').hidden = false;
  $('#delOk').disabled = false;
  setTimeout(() => { try { $('#delCancel').focus(); } catch (e) {} }, 0);
}

function closeDelete() {
  if (DEL.busy) return;
  DEL.node = null;
  $('#delMask').hidden = true;
}

function resetAfterDelete() {
  try { if (S.vjs) S.vjs.pause(); } catch (e) {}
  try { if (S.ap) { S.ap.pause(); S.ap.list.clear(); } } catch (e) {}
  if (S.book && S.book.destroy) { try { S.book.destroy(); } catch (e) {} }
  S.book = null;
  S.rendition = null;
  S.current = null;
  showViewer('empty');
  $('#nowText').textContent = '未选择文件';
  $('#castNow').textContent = '未选择';
  $('#castNowSub').textContent = '—';
  if (window.MTDL_FX && MTDL_FX.onOpen) { try { MTDL_FX.onOpen('empty', null); } catch (e) {} }
  setLanTarget('');
  if (S.tv && S.tv.current) { S.tv.current = null; renderTv(); }
}

async function confirmDelete() {
  if (DEL.busy || !DEL.node) return;
  const node = DEL.node;
  DEL.busy = true;
  $('#delOk').disabled = true;
  try {
    await api('/api/delete', { path: node.path, dir: !!node.dir });
    if (S.current && (S.current.path === node.path || (node.dir && S.current.path.startsWith(node.path + '/')))) resetAfterDelete();
    // 清掉已删除目录的折叠状态记录
    Array.from(S.treeCollapsed).forEach(p => {
      if (p === node.path || p.startsWith(node.path + '/')) S.treeCollapsed.delete(p);
    });
    toast((node.dir ? '已删除文件夹：' : '已彻底删除：') + node.name, 'ok');
    await loadTree();
  } catch (e) {
    toast(e.message, 'bad');
  } finally {
    DEL.busy = false;
    DEL.node = null;
    $('#delMask').hidden = true;
    $('#delOk').disabled = false;
  }
}

/* ---------------------------------------------------------- 新建文件夹 */
const MKDIR = { parent: '', busy: false };

function askMkdir(parentDir) {
  MKDIR.parent = parentDir || '';
  $('#mkdirWhere').textContent = '位置：' + (MKDIR.parent ? MKDIR.parent : '下载根目录');
  $('#mkdirName').value = '';
  $('#mkdirNote').textContent = '';
  $('#mkdirMask').hidden = false;
  $('#mkdirOk').disabled = false;
  setTimeout(() => { try { $('#mkdirName').focus(); } catch (e) {} }, 30);
}

function closeMkdir() {
  if (MKDIR.busy) return;
  $('#mkdirMask').hidden = true;
}

async function confirmMkdir() {
  if (MKDIR.busy) return;
  const name = $('#mkdirName').value.trim();
  if (!name) { $('#mkdirNote').textContent = '请输入文件夹名称'; toast('请输入文件夹名称', 'bad'); return; }
  if (name === '.' || name === '..' || /[\\/:*?"<>|]/.test(name)) {
    $('#mkdirNote').textContent = '文件夹名称不能包含 \\ / : * ? " < > |';
    toast('文件夹名称包含非法字符', 'bad');
    return;
  }
  MKDIR.busy = true;
  $('#mkdirOk').disabled = true;
  try {
    const d = await api('/api/mkdir', { path: MKDIR.parent, name });
    S.treeCollapsed.delete(d.path);                 // 新文件夹默认展开
    if (MKDIR.parent) S.treeCollapsed.delete(MKDIR.parent); // 上级保持打开，能看到新文件夹
    $('#mkdirMask').hidden = true;
    toast('已新建文件夹：' + d.name, 'ok');
    await loadTree();
    const row = $$('#tree .node').find(el => el.dataset.path === d.path);
    if (row) {
      try { row.scrollIntoView({ block: 'center', behavior: 'smooth' }); } catch (e) {}
      row.classList.add('flash');
      setTimeout(() => row.classList.remove('flash'), 1500);
    }
  } catch (e) {
    $('#mkdirNote').textContent = e.message;
    toast(e.message, 'bad');
  } finally {
    MKDIR.busy = false;
    $('#mkdirOk').disabled = false;
  }
}

async function applyRootPath(v) {
  v = (v || '').trim();
  if (!v) return toast('请填写目录路径', 'bad');
  try {
    const d = await api('/api/config', { root: v, threads: parseInt($('#threads').value || '16', 10) });
    S.root = d.root;
    toast('已切换下载目录', 'ok');
    $('#rootEdit').hidden = true;
    $('#editRoot').textContent = '改路径';
    await loadTree();
  } catch (e) {
    toast(e.message, 'bad');
  }
}

function initRootEditor() {
  QUICK_PATHS.forEach(p => {
    const b = document.createElement('button');
    b.type = 'button';
    b.textContent = p;
    b.addEventListener('click', () => {
      $('#rootInput').value = p;
    });
    $('#quickPaths').appendChild(b);
  });

  const showRootEditor = show => {
    const box = $('#rootEdit');
    const next = show === undefined ? box.hidden : !!show;
    box.hidden = !next;
    $('#editRoot').textContent = next ? '收起' : '改路径';
    if (next) {
      $('#rootInput').value = S.root;
      setTimeout(() => { try { $('#rootInput').focus(); } catch (e) {} }, 30);
    }
  };

  $('#editRoot').addEventListener('click', () => showRootEditor());

  $('#applyRoot').addEventListener('click', () => applyRootPath($('#rootInput').value));

  $('#rootInput').addEventListener('keydown', e => {
    if (e.key === 'Enter') $('#applyRoot').click();
  });
  $('#refreshTree').addEventListener('click', () => loadTree());

  $('#folderToggle').addEventListener('click', () => {
    const t = $('#tree');
    const collapsed = t.classList.toggle('collapsed');
    $('#folderToggle').textContent = collapsed ? '展开' : '折叠';
  });

  // 点路径栏：在当前页面内展开文件夹目录树（不再弹资源管理器窗口）
  $('#rootLine').addEventListener('click', () => showRootEditor(true));

  // 文件树工具栏：新建文件夹 / 展开全部 / 收起全部
  $('#newFolderTop').addEventListener('click', () => askMkdir(''));
  $('#treeExpandAll').addEventListener('click', expandAllDirs);
  $('#treeCollapseAll').addEventListener('click', collapseAllDirs);

  // 新建文件夹确认
  $('#mkdirCancel').addEventListener('click', closeMkdir);
  $('#mkdirOk').addEventListener('click', confirmMkdir);
  $('#mkdirName').addEventListener('keydown', e => { if (e.key === 'Enter') confirmMkdir(); });
  $('#mkdirMask').addEventListener('click', e => { if (e.target === $('#mkdirMask')) closeMkdir(); });
  window.addEventListener('keydown', e => {
    if (e.key === 'Escape' && !$('#mkdirMask').hidden) closeMkdir();
  });

  // 彻底删除确认
  $('#delCancel').addEventListener('click', closeDelete);
  $('#delOk').addEventListener('click', confirmDelete);
  $('#delMask').addEventListener('click', e => { if (e.target === $('#delMask')) closeDelete(); });
  window.addEventListener('keydown', e => { if (e.key === 'Escape' && !$('#delMask').hidden) closeDelete(); });
}

/* ---------------------------------------------------------- 投屏 */
function setLanTarget(rel) {
  const base = 'http://' + (S.lanIp || location.hostname) + ':' + (S.port || location.port || '80');
  const url = base + '/' + (rel ? '?path=' + encodeURIComponent(rel) : '');
  S.lanUrl = url;
  $('#lanLink').textContent = url;
  $('#lanLink').title = url;
  $('#qrTip').textContent = rel
    ? '扫码在手机浏览器里打开这个文件的播放页'
    : '扫码在手机上打开「手机接着看」文件列表';

  const qr = $('#qr');
  qr.innerHTML = '';
  const img = new Image();
  img.alt = '局域网访问二维码';
  img.onerror = () => {
    // 本地生成失败时退回外网二维码服务
    const img2 = new Image();
    img2.alt = '局域网访问二维码';
    img2.onerror = () => { qr.innerHTML = '<span class="muted">二维码不可用，用下方链接访问</span>'; };
    img2.src = 'https://api.qrserver.com/v1/create-qr-code/?size=220x220&margin=10&data=' + encodeURIComponent(url);
    qr.innerHTML = '';
    qr.appendChild(img2);
  };
  img.src = '/api/qr?text=' + encodeURIComponent(url);
  qr.appendChild(img);
}

/* 手机 USB 直连（adb）：检测设备状态、在手机浏览器打开工作台或当前文件 */
async function refreshPhone(force) {
  try {
    const p = await api('/api/phone' + (force ? '?refresh=1' : ''));
    S.phone = p;
    renderPhone(p);
  } catch (e) { /* adb 不可用不影响其它功能 */ }
}

function renderPhone(p) {
  const state = $('#usbState');
  const btn = $('#usbOpen');
  const btnLan = $('#usbLan');
  if (!state || !btn) return;
  const devs = (p && p.devices) || [];
  if (!p || !p.adb) {
    state.textContent = '未检测到 adb（Android SDK platform-tools）';
    state.className = 'cast-state off';
    btn.disabled = true;
    if (btnLan) btnLan.disabled = true;
    return;
  }
  if (!devs.length) {
    state.textContent = '未检测到已授权 USB 调试的安卓手机（插好数据线并在手机上允许调试）';
    state.className = 'cast-state off';
    btn.disabled = true;
    if (btnLan) btnLan.disabled = true;
    return;
  }
  const d = devs[0];
  state.textContent = '已连接：' + (d.model || d.serial) + (d.wifiIp ? '（' + d.wifiIp + '）' : '')
    + (d.reverse ? ' · USB 通道已建立' : '');
  state.className = 'cast-state on';
  btn.disabled = false;
  if (btnLan) btnLan.disabled = false;
}

async function openOnPhone(mode) {
  const res = $('#usbResult');
  try {
    const p = S.phone || await api('/api/phone');
    const dev = (p.devices || [])[0];
    if (!dev) return toast('没有检测到安卓手机，请插好数据线并允许 USB 调试', 'bad');
    const rel = S.current ? S.current.path : '';
    const d = await api('/api/phone/open', { serial: dev.serial, path: rel, mode });
    if (res) {
      res.hidden = false;
      res.textContent = (mode === 'usb' ? '已通过 USB 在手机上打开：' : '已让手机打开局域网地址：') + d.url;
    }
    toast(mode === 'usb' ? '已在手机浏览器中打开' : '已让手机用局域网地址打开', 'ok');
    renderPhone(d.state || p);
  } catch (e) {
    toast(e.message || '打开失败', 'bad');
  }
}

const CAST_TOOL_ORDER = ['deskreen', 'sunshine', 'moonlight', 'kdeconnect', 'scrcpy', 'pychromecast', 'pyatv'];
const LIB_PROTO = { pychromecast: 'chromecast', pyatv: 'airplay' };

function renderCast(c) {
  S.cast = c || {};
  S.lanIp = (c && c.lan) || location.hostname;
  S.port = location.port || '80';
  $('#lanChip').textContent = '局域网 ' + S.lanIp;
  setLanTarget(S.current ? S.current.path : '');

  const tools = (c && c.tools) || {};
  const list = $('#toolList');
  if (!list) return;
  list.innerHTML = '';
  const installed = CAST_TOOL_ORDER.filter((id) => tools[id] && tools[id].installed);
  CAST_TOOL_ORDER.forEach((id) => {
    const t = tools[id];
    if (!t) return;
    const item = document.createElement('div');
    item.className = 'tool-item';
    const nm = document.createElement('div');
    nm.className = 'tool-name';
    nm.textContent = t.name;
    const sub = document.createElement('div');
    sub.className = 'tool-sub';
    sub.textContent = t.desc || '';
    item.appendChild(nm);
    item.appendChild(sub);
    if (t.pros) {
      const pros = document.createElement('div');
      pros.className = 'tool-pros';
      pros.textContent = '✦ ' + t.pros;
      item.appendChild(pros);
    }
    const st = document.createElement('div');
    st.className = 'tool-state ' + (t.installed ? 'on' : 'off');
    st.textContent = t.library ? (t.installed ? '推送库已加载' : '推送库未安装') : (t.installed ? '已检测到，可启动' : '未安装');
    const row = document.createElement('div');
    row.className = 'row2';
    const launch = document.createElement('button');
    launch.className = 'btn small';
    launch.textContent = t.library ? '选择设备' : ('启动 ' + t.name);
    launch.disabled = !t.installed;
    launch.addEventListener('click', () => t.library ? openLibDevices(id, item) : launchCastTool(id));
    const install = document.createElement('a');
    install.className = 'btn small ghost';
    install.target = '_blank';
    install.rel = 'noopener';
    install.href = t.url || '#';
    install.textContent = '去安装';
    row.appendChild(launch);
    row.appendChild(install);
    item.appendChild(st);
    item.appendChild(row);
    list.appendChild(item);
  });
  $('#castTag').textContent = installed.length ? ('已装 ' + installed.length + ' 个投屏工具') : '扫码可用';
}

async function launchCastTool(id) {
  try {
    const d = await api('/api/cast/launch', { tool: id });
    if (d && d.error) throw new Error(d.error);
    const t = (S.cast.tools || {})[id];
    toast(d.message || ('已启动 ' + (t ? t.name : id) + '，按提示配对/扫码接收'), 'ok');
  } catch (e) {
    toast(e.message || '启动失败', 'bad');
  }
}

async function openLibDevices(toolId, item) {
  const proto = LIB_PROTO[toolId];
  if (!proto) return;
  if (!S.current || !S.current.path) return toast('先在文件树里点开一个视频或音乐文件', 'bad');
  if (!['video', 'audio'].includes(S.current.kind)) return toast('只有视频 / 音乐文件能投屏', 'bad');
  let d;
  try {
    d = await api('/api/cast/devices?protocol=' + proto);
  } catch (e) {
    return toast(e.message || '发现设备失败', 'bad');
  }
  let box = item.querySelector('.tool-devices');
  if (!box) {
    box = document.createElement('div');
    box.className = 'tool-devices';
    item.appendChild(box);
  }
  box.innerHTML = '';
  const devs = (d && d.devices) || [];
  if (!devs.length) {
    box.className = 'tool-devices off';
    box.textContent = (d && d.error) ? ('未发现设备：' + d.error) : '未发现设备（需和电脑连同一 Wi-Fi）';
    return;
  }
  box.className = 'tool-devices';
  devs.forEach((dev) => {
    const row = document.createElement('div');
    row.className = 'tv-item';
    const nm = document.createElement('div');
    nm.className = 'tv-name';
    nm.textContent = '📡 ' + (dev.name || dev.host);
    const btn = document.createElement('button');
    btn.className = 'btn tiny tv-go';
    btn.textContent = '投到这台';
    btn.addEventListener('click', () => pushLib(proto, dev));
    row.appendChild(nm);
    row.appendChild(btn);
    box.appendChild(row);
  });
}

async function pushLib(proto, dev) {
  try {
    await api('/api/cast/push', { protocol: proto, id: dev.id, path: S.current.path });
    toast('已投到「' + (dev.name || dev.host) + '」', 'ok');
  } catch (e) {
    toast(e.message || '投屏失败', 'bad');
  }
}

/* 投到家里的电视（DLNA）：发现设备 → 把当前文件推过去 → 暂停 / 继续 / 停止 */
function tvStateText(state) {
  const map = {
    PLAYING: '电视正在播放', PAUSED_PLAYBACK: '电视已暂停', STOPPED: '电视已停止',
    TRANSITIONING: '电视正在缓冲', NO_MEDIA_PRESENT: '电视上没有媒体',
  };
  return map[state] || (state ? '电视状态：' + state : '');
}

async function loadTv(refresh) {
  const st = $('#tvState');
  if (!st) return;
  st.textContent = '正在搜索同一 Wi-Fi 下的电视…';
  st.className = 'cast-state';
  try {
    const d = await api('/api/tv/list' + (refresh ? '?refresh=1' : ''));
    S.tv.devices = d.devices || [];
    S.tv.loadedAt = Date.now();
    if (d.current) S.tv.current = d.current;
    renderTv();
  } catch (e) {
    st.textContent = '搜索失败：' + (e.message || e);
    st.className = 'cast-state off';
    if ($('#tvList')) $('#tvList').innerHTML = '';
    if ($('#tvCtrl')) $('#tvCtrl').hidden = true;
  }
}

function renderTv() {
  const st = $('#tvState');
  const list = $('#tvList');
  const ctl = $('#tvCtrl');
  if (!st || !list) return;
  const devs = S.tv.devices || [];
  const cur = S.tv.current;
  if (!devs.length) {
    st.textContent = '没发现能投屏的电视。请确认电视已开机、支持 DLNA/UPnP 投屏（多数智能电视的「多屏互动 / 无线投屏」），并和电脑连同一个 Wi-Fi。';
    st.className = 'cast-state off';
    list.innerHTML = '';
    if (ctl) ctl.hidden = true;
    return;
  }
  st.className = 'cast-state on';
  st.textContent = '找到 ' + devs.length + ' 台电视，选一台播放当前文件：';
  list.innerHTML = '';
  devs.forEach((d) => {
    const row = document.createElement('div');
    row.className = 'tv-item';
    const nm = document.createElement('div');
    nm.className = 'tv-name';
    nm.textContent = '📺 ' + (d.name || '电视');
    const sub = document.createElement('div');
    sub.className = 'tv-sub';
    sub.textContent = [d.manufacturer, d.model].filter(Boolean).join(' · ');
    const btn = document.createElement('button');
    const on = !!(cur && cur.id === d.id);
    btn.className = 'btn tiny tv-go' + (on ? ' on' : '');
    btn.textContent = on ? '正在这部电视上' : '投到这台电视';
    btn.addEventListener('click', () => castToTv(d));
    row.appendChild(nm);
    if (sub.textContent) row.appendChild(sub);
    row.appendChild(btn);
    list.appendChild(row);
  });
  if (ctl) ctl.hidden = !(cur && cur.id);
  if (cur && cur.id) {
    const state = tvStateText(cur.state);
    if (state) st.textContent = cur.name + ' · ' + (cur.path || '') + '　' + state;
  }
}

async function castToTv(dev) {
  if (!S.current || !S.current.path) return toast('先在文件树里点开一个视频或音乐文件', 'bad');
  if (!['video', 'audio'].includes(S.current.kind)) return toast('只有视频 / 音乐文件能投到电视', 'bad');
  try {
    const d = await api('/api/tv/cast', { id: dev.id, path: S.current.path });
    S.tv.current = { id: dev.id, name: dev.name || '电视', path: S.current.path, state: d.state || '' };
    toast('已投到「' + (dev.name || '电视') + '」，电视正在播放', 'ok');
    renderTv();
  } catch (e) {
    toast(e.message || '投屏失败', 'bad');
  }
}

async function tvControl(action) {
  const cur = S.tv.current;
  if (!cur || !cur.id) return;
  try {
    const d = await api('/api/tv/action', { id: cur.id, action });
    cur.state = d.state || '';
    renderTv();
    const s = tvStateText(cur.state);
    if (s) toast(s, 'ok');
  } catch (e) {
    toast(e.message || '控制失败', 'bad');
  }
}

async function initCast() {
  const st = await api('/api/state');
  S.root = st.root;
  $('#rootChip').textContent = st.root;
  $('#rootChip').title = st.root;
  $('#threads').value = st.threads;
  renderCast(st.cast);
}

// ------------------------------------------------------------ 插件更新
let UPDATE_TIMER = null;

function fmtTs(ts) {
  if (!ts) return '—';
  const d = new Date(ts * 1000);
  return (d.getMonth() + 1) + '-' + d.getDate() + ' ' +
    String(d.getHours()).padStart(2, '0') + ':' + String(d.getMinutes()).padStart(2, '0');
}

function updateStateText(s) {
  return { 'up-to-date': '已是最新', 'update-available': '可更新', 'updating': '更新中',
    'updated': '已更新', 'failed': '更新失败', 'unknown': '未知' }[s] || s;
}

function renderGithub(gh) {
  gh = gh || {};
  const authed = !!gh.authed;
  window.__ghAuthed = authed;
  $('#ghAuth').hidden = !authed;
  $('#ghAnon').hidden = authed;
  const state = $('#ghState');
  if (authed) {
    state.textContent = '已授权';
    state.className = 'ubadge up-to-date';
    $('#ghLogin').textContent = gh.login || gh.name || '已授权';
    $('#ghMasked').textContent = gh.masked || '';
    const av = $('#ghAvatar');
    av.src = gh.avatar_url || '';
    av.hidden = !gh.avatar_url;
  } else {
    state.textContent = '未授权';
    state.className = 'ubadge unknown';
  }
  const oa = $('#ghOauthStart');
  if (oa) oa.disabled = !gh.oauth_configured;
}

async function loadUpdates() {
  let r;
  try { r = await api('/api/updates'); } catch (e) { return; }
  $('#updateAuto').checked = !!r.auto;
  const meta = ['上次检查：' + fmtTs(r.last_check)];
  if (r.next_check) meta.push('下次：' + fmtTs(r.next_check));
  if (r.frozen) meta.push('打包版需重建 EXE');
  $('#updateMeta').textContent = meta.join(' · ');

  const comps = r.components || [];
  const avail = comps.filter((c) => c.state === 'update-available');
  $('#updateTag').textContent = (r.phase === 'checking' || r.phase === 'updating') ? '进行中' : (avail.length ? '有更新' : '就绪');
  const badge = $('#updateMenuBadge');
  if (badge) { badge.hidden = avail.length === 0; badge.textContent = avail.length || ''; }

  const groups = { crawler: $('#updateListCrawler'), cast: $('#updateListCast') };
  Object.values(groups).forEach((g) => { if (g) g.innerHTML = ''; });
  comps.forEach((c) => {
    const g = groups[c.category] || groups.crawler;
    if (g) g.appendChild(updateRow(c));
  });

  renderGithub(r.github);

  const log = $('#updateLog');
  log.innerHTML = '';
  (r.log || []).slice(-30).forEach((l) => {
    const d = document.createElement('div');
    d.className = 'update-log-line';
    d.textContent = '[' + l.at + '] ' + l.msg;
    log.appendChild(d);
  });
  log.scrollTop = log.scrollHeight;
  if (r.running) scheduleUpdatesPoll();
}

function updateRow(c) {
  const row = document.createElement('div');
  row.className = 'update-item';
  const main = document.createElement('div');
  main.className = 'umain';
  const nm = document.createElement('div');
  nm.className = 'uname';
  nm.textContent = c.name;
  const sub = document.createElement('div');
  sub.className = 'usub';
  sub.textContent = c.desc;
  const ver = document.createElement('div');
  ver.className = 'uver';
  ver.textContent = c.current + (c.latest && c.latest !== 'unknown' ? ' → ' + c.latest : '');
  main.appendChild(nm);
  main.appendChild(sub);
  main.appendChild(ver);
  if (c.message) main.appendChild(Object.assign(document.createElement('div'), { className: 'umsg', textContent: c.message }));

  const right = document.createElement('div');
  right.className = 'urow';
  const badge = document.createElement('span');
  badge.className = 'ubadge ' + c.state;
  badge.textContent = updateStateText(c.state);
  right.appendChild(badge);
  if (c.state === 'update-available') {
    const btn = document.createElement('button');
    btn.className = 'btn tiny';
    btn.textContent = '更新';
    btn.addEventListener('click', async () => {
      if (c.kind === 'portable' && !window.__ghAuthed) {
        toast('GitHub 线路请先在上方授权登录', 'err');
        return;
      }
      await api('/api/updates/upgrade', { id: c.id });
      scheduleUpdatesPoll();
    });
    right.appendChild(btn);
  }
  row.appendChild(main);
  row.appendChild(right);
  return row;
}

function scheduleUpdatesPoll() {
  if (UPDATE_TIMER) return;
  UPDATE_TIMER = setInterval(async () => {
    const r = await api('/api/updates').catch(() => null);
    if (!r) return;
    await loadUpdates();
    if (!r.running) { clearInterval(UPDATE_TIMER); UPDATE_TIMER = null; }
  }, 2000);
}

async function initUpdates() {
  await loadUpdates();
  const drawer = $('#updateDrawer');
  $('#updateMenuBtn').addEventListener('click', () => { drawer.hidden = !drawer.hidden; });
  $('#updateClose').addEventListener('click', () => { drawer.hidden = true; });
  drawer.addEventListener('click', (e) => { if (e.target === drawer) drawer.hidden = true; });
  $('#updateCheck').addEventListener('click', async () => {
    await api('/api/updates/check', {});
    toast('正在检查更新…', 'ok');
    scheduleUpdatesPoll();
  });
  $('#updateAuto').addEventListener('change', async (e) => {
    await api('/api/updates/auto', { on: e.target.checked });
    toast(e.target.checked ? '已开启自动安装' : '已关闭自动安装', 'ok');
  });

  // GitHub 账号联动
  $('#ghOpenToken').addEventListener('click', () => {
    window.open('https://github.com/settings/tokens/new?scopes=public_repo&description=mtdl-updater', '_blank');
  });
  $('#ghTokenSave').addEventListener('click', async () => {
    const token = $('#ghToken').value.trim();
    if (!token) { toast('请先粘贴令牌', 'err'); return; }
    try {
      const res = await api('/api/github/login', { token });
      if (res && res.ok) { toast('GitHub 已授权', 'ok'); $('#ghToken').value = ''; loadUpdates(); }
      else toast((res && res.error) || '授权失败', 'err');
    } catch (e) { toast(e.message || '授权失败', 'err'); }
  });
  $('#ghOauthStart').addEventListener('click', async () => {
    try {
      const res = await api('/api/github/oauth/start');
      if (res && res.ok) window.open(res.url, '_blank');
      else toast((res && res.error) || '一键授权不可用', 'err');
    } catch (e) { toast(e.message || '一键授权不可用', 'err'); }
  });
  $('#ghOauthSave').addEventListener('click', async () => {
    const client_id = $('#ghClientId').value.trim();
    const client_secret = $('#ghClientSecret').value.trim();
    try {
      const res = await api('/api/github/oauth-app', { client_id, client_secret });
      if (res && res.ok) { toast('OAuth 凭证已保存', 'ok'); $('#ghClientSecret').value = ''; loadUpdates(); }
      else toast('保存失败', 'err');
    } catch (e) { toast(e.message || '保存失败', 'err'); }
  });
  $('#ghLogout').addEventListener('click', async () => {
    await api('/api/github/logout', {});
    toast('已退出 GitHub', 'ok');
    loadUpdates();
  });
}

function initCastEvents() {
  $('#castNative').addEventListener('click', async () => {
    const el = S.mediaEl || S.vEl;
    if (!el) return toast('先选择一个视频', 'bad');
    if (!('remote' in el)) {
      return toast('当前浏览器不支持直接投送，可改用下方 Deskreen 或手机扫码', 'bad');
    }
    try {
      el.remote.prompt();
      toast('已发起投送，请在设备上确认', 'ok');
    } catch (e) {
      toast('投送取消或没有可用设备', 'bad');
    }
  });

  if ($('#tvRefresh')) $('#tvRefresh').addEventListener('click', () => loadTv(true));
  if ($('#tvPause')) $('#tvPause').addEventListener('click', () => tvControl('pause'));
  if ($('#tvPlay')) $('#tvPlay').addEventListener('click', () => tvControl('play'));
  if ($('#tvStop')) $('#tvStop').addEventListener('click', () => tvControl('stop'));

  $('#copyLan').addEventListener('click', async () => {
    try {
      await navigator.clipboard.writeText(S.lanUrl);
      toast('已复制局域网地址', 'ok');
    } catch (e) {
      toast('复制失败，请手动选中链接', 'bad');
    }
  });

  $('#openLan').addEventListener('click', () => window.open(S.lanUrl, '_blank'));

  if ($('#usbOpen')) $('#usbOpen').addEventListener('click', () => openOnPhone('usb'));
  if ($('#usbLan')) $('#usbLan').addEventListener('click', () => openOnPhone('lan'));

  if ($('#fwFix')) $('#fwFix').addEventListener('click', async () => {
    const btn = $('#fwFix');
    btn.disabled = true;
    const old = btn.textContent;
    btn.textContent = '等待管理员确认…';
    try {
      const d = await api('/api/firewall/fix', {});
      toast(d.already ? '防火墙已放行过，无需再设置' : '防火墙已放行，手机现在可以扫码了', 'ok');
    } catch (e) {
      toast(e.message || '放行失败，可改用 USB 连接', 'bad');
    } finally {
      btn.disabled = false;
      btn.textContent = old;
    }
  });

  $('#revealBtn').addEventListener('click', async () => {
    if (!S.current) return toast('先选一个文件', 'bad');
    try { await api('/api/reveal?path=' + encodeURIComponent(S.current.path)); }
    catch (e) { toast(e.message, 'bad'); }
  });
}

/* ---------------------------------------------------------- 阅读器工具 */
function initBookTools() {
  let rt = null;
  window.addEventListener('resize', () => {
    clearTimeout(rt);
    rt = setTimeout(() => {
      if (S.rendition) {
        try { S.rendition.resize(); } catch (e) {}
      }
    }, 200);
  });

  $('#bookPrev').addEventListener('click', () => {
    if (S.rendition) S.rendition.prev();
    else { const h = $('#reader'); h.scrollTop -= h.clientHeight * 0.85; }
  });
  $('#bookNext').addEventListener('click', () => {
    if (S.rendition) S.rendition.next();
    else { const h = $('#reader'); h.scrollTop += h.clientHeight * 0.85; }
  });
  $('#fontMinus').addEventListener('click', () => {
    S.fontSize = Math.max(12, S.fontSize - 1);
    if (S.rendition) S.rendition.themes.fontSize(S.fontSize + 'px');
    const t = $('#reader .txt');
    if (t) t.style.fontSize = S.fontSize + 'px';
  });
  $('#fontPlus').addEventListener('click', () => {
    S.fontSize = Math.min(30, S.fontSize + 1);
    if (S.rendition) S.rendition.themes.fontSize(S.fontSize + 'px');
    const t = $('#reader .txt');
    if (t) t.style.fontSize = S.fontSize + 'px';
  });
}

/* ---------------------------------------------------------- 影院模式 */
/* 播放即展开：中间水波纹铺满窗口，左右收成小三角，点三角可拉出 */
const CINEMA = { on: false, timer: null };

function burstRipple() {
  let host = document.getElementById('rippleBurst');
  if (!host) {
    host = document.createElement('div');
    host.id = 'rippleBurst';
    document.body.appendChild(host);
  }
  host.innerHTML = '';
  for (let i = 0; i < 3; i += 1) {
    const ring = document.createElement('i');
    ring.style.animationDelay = i * 130 + 'ms';
    host.appendChild(ring);
  }
  clearTimeout(burstRipple._t);
  burstRipple._t = setTimeout(() => { host.innerHTML = ''; }, 1500);
}

function closeDrawers() {
  $$('.col-left.pulled, .col-right.pulled').forEach(el => el.classList.remove('pulled'));
  const l = $('#edgeLeft span');
  const r = $('#edgeRight span');
  if (l) l.textContent = '▶';
  if (r) r.textContent = '◀';
}

function resizeBookSoon() {
  setTimeout(() => {
    if (S.rendition) {
      try { S.rendition.resize(); } catch (e) {}
    }
  }, 720);
}

/* 阅读器容器尺寸一变（抽屉开关、影院进出、窗口缩放）就重排，避免 iframe 停在旧宽度 */
function initBookAutoResize() {
  const host = $('#reader');
  if (!host || !window.ResizeObserver) return;
  let t = null;
  const ro = new ResizeObserver(() => {
    clearTimeout(t);
    t = setTimeout(() => {
      if (S.rendition) {
        try { S.rendition.resize(); } catch (e) {}
      }
    }, 220);
  });
  ro.observe(host);
}

function enterCinema() {
  if (CINEMA.on) return;
  CINEMA.on = true;
  clearTimeout(CINEMA.timer);
  document.body.classList.add('cinema');
  const w = document.querySelector('.viewer-wrap');
  w.classList.remove('vw-closing');
  void w.offsetWidth; // 强制重排，让动画可重复触发
  w.classList.add('vw-opening');
  setTimeout(() => w.classList.remove('vw-opening'), 720);
  burstRipple();
  const btn = $('#cinemaBtn');
  if (btn) {
    btn.textContent = '⤡ 退出';
    btn.classList.add('on');
  }
  resizeBookSoon();
}

function exitCinema() {
  if (!CINEMA.on) return;
  CINEMA.on = false;
  clearTimeout(CINEMA.timer);
  closeDrawers();
  const w = document.querySelector('.viewer-wrap');
  w.classList.remove('vw-opening');
  w.classList.add('vw-closing');
  setTimeout(() => {
    document.body.classList.remove('cinema');
    w.classList.remove('vw-closing');
  }, 400);
  const btn = $('#cinemaBtn');
  if (btn) {
    btn.textContent = '⛶ 影院';
    btn.classList.remove('on');
  }
  resizeBookSoon();
}

function toggleCinema() {
  if (CINEMA.on) exitCinema();
  else enterCinema();
}

/* APlayer 内部用未插入文档的 Audio 对象，DOM 事件拿不到，只能挂实例事件 */
function hookAudioCinema(ap) {
  if (!ap || ap.__cinemaHooked) return;
  ap.__cinemaHooked = true;
  ap.on('play', () => enterCinema());
  ap.on('pause', () => {
    clearTimeout(CINEMA.timer);
    CINEMA.timer = setTimeout(() => {
      if (ap.audio && ap.audio.paused && !ap.audio.ended) exitCinema();
    }, 4000);
  });
  ap.on('ended', () => exitCinema());
}

function bindCinema() {
  // 媒体事件不冒泡，用捕获阶段统一处理 video / audio
  document.addEventListener('play', (e) => {
    const el = e.target;
    if (el && (el.tagName === 'VIDEO' || el.tagName === 'AUDIO')) enterCinema();
  }, true);

  document.addEventListener('pause', (e) => {
    const el = e.target;
    if (!el || (el.tagName !== 'VIDEO' && el.tagName !== 'AUDIO')) return;
    if (el.ended) return;
    clearTimeout(CINEMA.timer);
    // 暂停 4 秒才收起，避免拖动进度条时闪一下
    CINEMA.timer = setTimeout(() => {
      if (el.paused && !el.ended) exitCinema();
    }, 4000);
  }, true);

  document.addEventListener('ended', (e) => {
    const el = e.target;
    if (el && (el.tagName === 'VIDEO' || el.tagName === 'AUDIO')) exitCinema();
  }, true);

  window.addEventListener('keydown', (e) => {
    if (e.key === 'Escape' && CINEMA.on) exitCinema();
  });

  const btn = $('#cinemaBtn');
  if (btn) btn.addEventListener('click', toggleCinema);

  [['#edgeLeft', '.col-left'], ['#edgeRight', '.col-right']].forEach(([tabSel, panelSel]) => {
    const tab = $(tabSel);
    const panel = $(panelSel);
    if (!tab || !panel) return;
    tab.addEventListener('click', (ev) => {
      ev.stopPropagation();
      const isLeft = panelSel === '.col-left';
      const open = panel.classList.toggle('pulled');
      const otherPanel = isLeft ? $('.col-right') : $('.col-left');
      if (otherPanel) otherPanel.classList.remove('pulled');
      const otherSpan = isLeft ? $('#edgeRight span') : $('#edgeLeft span');
      if (otherSpan) otherSpan.textContent = isLeft ? '◀' : '▶';
      const selfSpan = tab.querySelector('span');
      if (selfSpan) {
        if (isLeft) selfSpan.textContent = open ? '◀' : '▶';
        else selfSpan.textContent = open ? '▶' : '◀';
      }
    });
  });
}

/* ---------------------------------------------------------- 启动 */
async function boot() {
  initPlayers();
  initRootEditor();
  initCastEvents();
  initBookTools();
  initBookAutoResize();
  bindCinema();
  $('#crawlBtn').addEventListener('click', doCrawl);
  $('#urlInput').addEventListener('keydown', e => { if (e.key === 'Enter') doCrawl(); });
  /* 候选选择卡片事件 */
  $('#pickSearch').addEventListener('input', () => { PICK.search = $('#pickSearch').value; renderPick(); });
  $('#pickAll').addEventListener('click', () => {
    pickVisible().forEach(c => { if (!c.container) PICK.selected.set(candKey(c), c); });
    renderPick();
  });
  $('#pickNone').addEventListener('click', () => { PICK.selected.clear(); renderPick(); });
  $('#pickBack').addEventListener('click', goPickBack);
  $('#pickOk').addEventListener('click', confirmPick);
  $('#quality').addEventListener('change', () => {
    $('#audioOnly').checked = $('#quality').value === 'audio';
  });
  $('#audioOnly').addEventListener('change', () => {
    if ($('#audioOnly').checked && $('#quality').value !== 'audio') $('#quality').value = 'audio';
  });

  try { await initCast(); } catch (e) { toast('读取服务状态失败：' + e.message, 'bad'); }
  initUpdates().catch(() => {});
  const ghCb = new URLSearchParams(location.search).get('github');
  if (ghCb === 'authorized') toast('GitHub 授权成功', 'ok');
  else if (ghCb === 'failed') toast('GitHub 授权失败，请重试', 'err');
  if (ghCb) history.replaceState(null, '', location.pathname);
  loadTv(false).catch(() => {});
  await refreshPhone();
  setInterval(() => { refreshPhone(); }, 5000);
  await loadTree();
  setProgress(0, '等待任务', null);

  // 扫码直达：?path=... 直接打开对应文件（与旧 /m?path= 兼容）
  const qp = new URLSearchParams(location.search).get('path');
  if (qp) {
    const node = findNode(qp);
    if (node) { revealInTree(qp); openFile(node); }
  }

  // 刷新后接上正在跑的任务
  try {
    const d = await api('/api/tasks');
    const t = d.tasks && d.tasks[0];
    if (t) {
      setProgress(t.progress || 0, t.message || '', t.status);
      if (t.status !== 'running' && t.status !== 'queued') S.lastSettled = t.id;
    }
  } catch (e) {}

  poll();
}

let booted = false;
function bootOnce() {
  if (booted) return;
  booted = true;
  boot().catch(e => {
    console.error(e);
    toast('初始化失败：' + e.message, 'bad');
  });
}

if (document.readyState === 'complete') bootOnce();
else window.addEventListener('load', bootOnce);
setTimeout(bootOnce, 4000); // 极端情况下先把界面拉起来
