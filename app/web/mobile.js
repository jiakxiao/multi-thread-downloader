/* 多线程下载器 · 手机版（/m 单页应用）
 * 下载识别/候选选择、文件管理（进入文件夹/新建/删除/搜索）、播放（视频/音频/图片/txt/epub）、投屏（DLNA）
 */
(() => {
  'use strict';
  const $ = (s, r = document) => r.querySelector(s);
  const $$ = (s, r = document) => Array.from(r.querySelectorAll(s));
  const enc = (s) => encodeURIComponent(s);

  const S = {
    tab: 'download',
    state: null,
    tasks: [],
    activeId: null,
    lastSettled: null,
    files: { root: '', tree: [] },
    dirPath: '',
    filesStale: false,
    lastPlay: null,        // { path, name, kind }
    fontSize: Number(localStorage.getItem('mtdl.mfont') || 17),
    player: { open: false, path: '', name: '', kind: '', node: null, book: null, rendition: null, video: null, audio: null, img: null, txtbox: null },
  };
  const TV = { devices: [], current: null };

  // ------------------------------------------------------------ 基础工具
  async function api(path, body) {
    const opt = body === undefined ? {} : {
      method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body),
    };
    const r = await fetch(path, opt);
    let data = {};
    try { data = await r.json(); } catch (e) {}
    if (!r.ok) throw new Error(data.error || data.message || ('请求失败 ' + r.status));
    return data;
  }

  function toast(msg, kind) {
    const host = $('#toastHost');
    const d = document.createElement('div');
    d.className = 'toast' + (kind ? ' ' + kind : '');
    d.textContent = msg;
    host.appendChild(d);
    setTimeout(() => { d.style.opacity = '0'; d.style.transition = 'opacity .3s'; setTimeout(() => d.remove(), 320); }, 2600);
    while (host.children.length > 3) host.firstChild.remove();
  }

  function fmtSize(n) {
    n = Number(n) || 0;
    if (n >= 1073741824) return (n / 1073741824).toFixed(2) + ' GB';
    if (n >= 1048576) return (n / 1048576).toFixed(1) + ' MB';
    if (n >= 1024) return (n / 1024).toFixed(0) + ' KB';
    return n + ' B';
  }
  function kindIcon(k) {
    return ({ video: '🎬', audio: '🎵', book: '📖', image: '🖼', dir: '📁' })[k] || '📄';
  }
  function streamUrl(p) { return '/api/stream?path=' + enc(p); }
  function parentOf(p) { const i = (p || '').lastIndexOf('/'); return i >= 0 ? p.slice(0, i) : ''; }
  function extOf(name) { const i = name.lastIndexOf('.'); return i >= 0 ? name.slice(i).toLowerCase() : ''; }
  function hostOf(u) { try { return new URL(u).host; } catch (e) { return ''; } }
  function el(tag, cls, text) {
    const d = document.createElement(tag);
    if (cls) d.className = cls;
    if (text != null) d.textContent = text;
    return d;
  }

  // ------------------------------------------------------------ 对话框
  let dlgResolve = null, dlgWithInput = false;
  function showDlg(opts) {
    return new Promise((resolve) => {
      dlgResolve = resolve;
      dlgWithInput = !!opts.input;
      $('#dlgTitle').textContent = opts.title || '确认';
      $('#dlgText').textContent = opts.text || '';
      $('#dlgText').hidden = !opts.text;
      $('#dlgInput').hidden = !opts.input;
      $('#dlgInput').value = opts.value || '';
      $('#dlgInput').placeholder = opts.placeholder || '';
      $('#dlgOk').textContent = opts.okLabel || '确定';
      $('#dlgOk').classList.toggle('danger', !!opts.danger);
      $('#dlg').hidden = false;
      if (opts.input) setTimeout(() => { try { $('#dlgInput').focus(); } catch (e) {} }, 60);
    });
  }
  function finishDlg(val) {
    const r = dlgResolve;
    dlgResolve = null;
    $('#dlg').hidden = true;
    if (r) r(val);
  }
  function confirmDlg(title, text, okLabel, danger) {
    return showDlg({ title, text, okLabel, danger }).then((v) => v === true);
  }
  function promptDlg(title, value, placeholder) {
    return showDlg({ title, input: true, value: value || '', placeholder, okLabel: '确定' });
  }

  // ------------------------------------------------------------ 顶部 / Tab
  function showTab(name) {
    if (!['download', 'files', 'cast'].includes(name)) name = 'download';
    S.tab = name;
    $$('.tab').forEach((b) => b.classList.toggle('active', b.dataset.tab === name));
    $$('.view').forEach((v) => v.classList.toggle('active', v.id === 'view-' + name));
    if (name === 'files') loadFiles().catch((e) => toast(e.message, 'bad'));
    if (name === 'cast') refreshTv(false).then(renderTvAll).catch((e) => toast(e.message, 'bad'));
  }

  function openServerSettings() {
    if (window.MtdlApp && typeof window.MtdlApp.openSettings === 'function') {
      try { window.MtdlApp.openSettings(); return; } catch (e) {}
    }
    const s = S.state || {};
    showDlg({
      title: '服务器',
      text: '当前服务器：' + location.origin + '\n下载目录：' + (s.root || '—') +
        '\n\n在安卓 App 里可以点「修改服务器地址」；浏览器里请直接访问电脑的 IP:8765。',
      okLabel: '知道了',
    });
  }

  // ------------------------------------------------------------ 下载
  function readOpts() {
    const q = $('#dlQuality').value || 'best';
    let th = parseInt($('#dlThreads').value, 10);
    if (!Number.isFinite(th) || th < 1) th = 16;
    if (th > 64) th = 64;
    return {
      quality: q,
      audio: !!$('#dlAudio').checked || q === 'audio',
      engine: $('#dlEngine').value || 'auto',
      threads: th,
    };
  }

  function renderTask(t) {
    const map = { running: ['运行中', 'run'], queued: ['排队中', 'queued'], done: ['已完成', 'done'], failed: ['失败', 'bad'] };
    const state = $('#taskState'), fill = $('#taskFill'), pct = $('#taskPct'), msg = $('#taskMsg'), file = $('#taskFile');
    if (!t) {
      state.textContent = '空闲'; state.className = 'badge';
      fill.style.width = '0%'; pct.textContent = '0%'; msg.textContent = '—'; file.textContent = '';
      return;
    }
    const [label, cls] = map[t.status] || [t.status || '—', ''];
    state.textContent = label; state.className = 'badge ' + cls;
    const p = Math.max(0, Math.min(100, Number(t.progress) || 0));
    fill.style.width = p.toFixed(1) + '%';
    pct.textContent = Math.round(p) + '%';
    msg.textContent = t.message || '—';
    const files = t.files || (t.file ? [t.file] : []);
    file.textContent = files.length ? ('文件：' + files.join('、')) : '';
  }

  // ---------- 候选选择 ----------
  const PICK = { all: [], sub: '', pageUrl: '', history: [], selected: new Map(), ranges: new Map(), search: '' };
  function candKey(c) { return [c.kind || '', c.url || '', c.title || ''].join('|'); }
  function kindName(k) { return ({ video: '视频', audio: '音乐', book: '小说', page: '整页', file: '文件' })[k] || k || ''; }
  function pickFiltered() {
    const q = PICK.search.trim().toLowerCase();
    if (!q) return PICK.all;
    return PICK.all.filter((c) => {
      const hay = [c.title, c.note, c.group, c.kind, c.ep != null ? c.ep : ''].join(' ').toLowerCase();
      return hay.includes(q);
    });
  }
  function bookTotal(c) { const m = /共\s*(\d+)\s*章/.exec(c.note || ''); return m ? parseInt(m[1], 10) : 0; }
  function buildGroups(list) {
    const groups = [], videoMap = new Map(), buckets = { audio: [], book: [], file: [], page: [] };
    list.forEach((c) => {
      if (c.kind === 'video') {
        const g = (c.group || '视频').trim() || '视频';
        if (!videoMap.has(g)) videoMap.set(g, []);
        videoMap.get(g).push(c);
      } else { (buckets[c.kind] || buckets.page).push(c); }
    });
    for (const [name, items] of videoMap) {
      items.sort((a, b) => ((a.ep == null ? 1e9 : a.ep) - (b.ep == null ? 1e9 : b.ep)));
      groups.push({ kind: 'video', name, items });
    }
    ['audio', 'book', 'file', 'page'].forEach((k) => { if (buckets[k].length) groups.push({ kind: k, name: kindName(k), items: buckets[k] }); });
    return groups;
  }
  function updatePickCount() {
    const n = PICK.selected.size;
    $('#pickCount').textContent = '已选 ' + n + ' 项';
    $('#pickOk').disabled = n === 0;
  }
  function openPicker(all, opts) {
    opts = opts || {};
    PICK.all = (all || []).slice();
    PICK.sub = opts.sub || '';
    PICK.pageUrl = opts.pageUrl || '';
    PICK.history = [];
    PICK.selected = new Map();
    PICK.ranges = new Map();
    PICK.search = '';
    $('#pickSearch').value = '';
    $('#pickSub').textContent = PICK.sub;
    $('#sheetPick').hidden = false;
    renderPick();
  }
  function closePicker() {
    $('#sheetPick').hidden = true;
    PICK.selected = new Map();
    PICK.ranges = new Map();
  }
  function renderPick() {
    const listEl = $('#pickList');
    listEl.innerHTML = '';
    $('#pickSub').textContent = PICK.sub;
    const list = pickFiltered();
    if (!list.length) {
      listEl.appendChild(el('div', 'pick-empty', PICK.all.length ? '没有匹配的候选，换个筛选词试试。' : '这个页面里没有识别到可下载的内容。'));
      updatePickCount();
      $('#pickBack').hidden = PICK.history.length === 0;
      return;
    }
    buildGroups(list).forEach((g) => listEl.appendChild(g.kind === 'video' ? videoGroup(g) : itemGroup(g)));
    updatePickCount();
    $('#pickBack').hidden = PICK.history.length === 0;
  }

  function videoGroup(g) {
    const box = el('div', 'pick-group');
    const head = el('div', 'pick-group-head');
    const allCb = document.createElement('input');
    allCb.type = 'checkbox';
    allCb.checked = g.items.length > 0 && g.items.every((c) => PICK.selected.has(candKey(c)));
    allCb.addEventListener('change', () => {
      g.items.forEach((c) => { const k = candKey(c); if (allCb.checked) PICK.selected.set(k, c); else PICK.selected.delete(k); });
      renderPick();
    });
    head.appendChild(allCb);
    head.appendChild(el('span', 'pick-group-name', g.name + '（' + g.items.length + ' 集）'));
    const eps = g.items.map((c) => c.ep).filter((n) => n != null);
    const minEp = eps.length ? Math.min(...eps) : null;
    const maxEp = eps.length ? Math.max(...eps) : null;
    const range = el('div', 'pick-range');
    const sIn = document.createElement('input'); sIn.type = 'number'; sIn.min = 1; sIn.className = 'pg-in';
    const eIn = document.createElement('input'); eIn.type = 'number'; eIn.min = 1; eIn.className = 'pg-in';
    sIn.placeholder = minEp == null ? '起' : minEp;
    eIn.placeholder = maxEp == null ? '止' : maxEp;
    const btn = el('button', 'mini', '选范围');
    btn.type = 'button';
    btn.addEventListener('click', () => {
      const s = parseInt(sIn.value, 10), e = parseInt(eIn.value, 10);
      const lo = Math.min(s || minEp || 0, e || minEp || 0);
      const hi = Math.max(s || maxEp || 0, e || maxEp || 0);
      g.items.forEach((c) => { if (c.ep != null && c.ep >= lo && c.ep <= hi) PICK.selected.set(candKey(c), c); });
      renderPick();
    });
    range.append(sIn, document.createTextNode('~'), eIn, btn);
    head.appendChild(range);
    box.appendChild(head);
    const grid = el('div', 'pick-eps');
    g.items.forEach((c) => {
      const k = candKey(c);
      const chip = el('button', 'ep-chip' + (PICK.selected.has(k) ? ' on' : ''), c.ep != null ? ('第' + c.ep + '集') : (c.title || '视频'));
      chip.type = 'button';
      chip.addEventListener('click', () => { if (PICK.selected.has(k)) PICK.selected.delete(k); else PICK.selected.set(k, c); renderPick(); });
      grid.appendChild(chip);
    });
    box.appendChild(grid);
    return box;
  }

  function itemGroup(g) {
    const box = el('div', 'pick-group');
    box.appendChild(el('div', 'pick-group-name', g.name + '（' + g.items.length + '）'));
    g.items.forEach((c) => box.appendChild(pickRow(c)));
    return box;
  }

  function pickRow(c) {
    const row = el('div', 'pick-item' + (c.container ? ' cont' : ''));
    if (c.container) {
      row.addEventListener('click', () => openContainer(c));
      row.appendChild(el('span', 'pico', kindIcon(c.kind)));
      const main = el('div', 'pmain');
      main.appendChild(el('div', 'pick-name', c.title || c.url));
      main.appendChild(el('div', 'pick-note', c.note || ''));
      row.appendChild(main);
      row.appendChild(el('span', 'pick-badge', '目录 · 展开 ›'));
      return row;
    }
    const k = candKey(c);
    const cb = document.createElement('input');
    cb.type = 'checkbox';
    cb.checked = PICK.selected.has(k);
    if (cb.checked) row.classList.add('sel');
    cb.addEventListener('change', () => {
      if (cb.checked) PICK.selected.set(k, c); else PICK.selected.delete(k);
      row.classList.toggle('sel', cb.checked);
      updatePickCount();
    });
    row.appendChild(cb);
    row.addEventListener('click', (e) => { if (e.target === cb) return; cb.checked = !cb.checked; cb.dispatchEvent(new Event('change')); });
    row.appendChild(el('span', 'pico', kindIcon(c.kind)));
    const main = el('div', 'pmain');
    main.appendChild(el('div', 'pick-name', c.title || c.url));
    const bits = [];
    if (c.note) bits.push(c.note);
    if (c.kind === 'video' || c.kind === 'audio' || c.kind === 'book') bits.push(hostOf(c.url) || '');
    main.appendChild(el('div', 'pick-note', bits.filter(Boolean).join(' · ')));
    row.appendChild(main);
    row.appendChild(el('span', 'pick-badge', c.isDirect ? '直链' : (c.kind || '内容')));
    if (c.kind === 'book') row.appendChild(bookRange(c));
    return row;
  }

  function bookRange(c) {
    const wrap = el('div', 'book-range');
    const total = bookTotal(c);
    const saved = PICK.ranges.get(candKey(c)) || {};
    wrap.appendChild(el('span', 'br-label', '章节'));
    const sIn = document.createElement('input'); sIn.type = 'number'; sIn.min = 1; sIn.className = 'pg-in';
    const eIn = document.createElement('input'); eIn.type = 'number'; eIn.min = 1; eIn.className = 'pg-in';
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
    wrap.append(sIn, document.createTextNode('~'), eIn, el('span', 'br-tail', total ? ('共' + total + '章') : '默认全部'));
    return wrap;
  }

  async function openContainer(c) {
    toast('正在读取目录…');
    try {
      const d = await api('/api/inspect', { url: c.url, query: '' });
      const cands = (d && d.candidates) || [];
      if (!cands.length) { toast('这里没有识别到可下载的内容', 'bad'); return; }
      PICK.history.push({ all: PICK.all, sub: PICK.sub, pageUrl: PICK.pageUrl });
      PICK.all = cands;
      PICK.sub = '来自：' + (c.title || '') + ' — ' + (d.pageTitle || '') + '（共 ' + cands.length + ' 项）';
      PICK.pageUrl = d.url || c.url || PICK.pageUrl;
      PICK.search = '';
      $('#pickSearch').value = '';
      renderPick();
    } catch (e) { toast(e.message, 'bad'); }
  }
  function goPickBack() {
    const prev = PICK.history.pop();
    if (!prev) return;
    PICK.all = prev.all; PICK.sub = prev.sub; PICK.pageUrl = prev.pageUrl;
    PICK.search = ''; $('#pickSearch').value = '';
    renderPick();
  }

  function itemOf(c, pageUrl) {
    let title = c.title || '';
    if ((c.kind === 'video' || c.kind === 'audio') && c.group && c.ep != null && !title.includes(c.group)) {
      title = c.group + ' ' + title;
    }
    const item = { url: c.url, kind: c.kind || '', title, referer: c.referer || pageUrl || '' };
    if (c.kind === 'book') {
      const r = PICK.ranges.get(candKey(c));
      if (r && r.start) item.start = r.start;
      if (r && r.end) item.end = r.end;
    }
    return item;
  }

  async function submitCrawl(payload, opts) {
    const body = Object.assign({
      url: payload.url, quality: opts.quality, audio: opts.audio, engine: opts.engine, threads: opts.threads,
      items: payload.items || [],
    });
    const d = await api('/api/crawl', body);
    if (d && d.task) {
      S.activeId = d.task.id;
      renderTask(d.task);
      toast('已加入下载队列，正在下载…', 'ok');
      showTab('download');
      pollTasks();
    }
  }

  async function doDownload() {
    const url = $('#dlUrl').value.trim();
    if (!url) return toast('先粘贴网页地址', 'bad');
    if (!/^https?:\/\//i.test(url)) return toast('地址需要以 http:// 或 https:// 开头', 'bad');
    const opts = readOpts();
    const btn = $('#dlGo');
    btn.disabled = true; btn.textContent = '正在识别页面…';
    try {
      let d = null;
      try { d = await api('/api/inspect', { url, query: '' }); } catch (e) { d = { ok: false, error: e.message, candidates: [] }; }
      const all = (d && d.ok !== false && Array.isArray(d.candidates)) ? d.candidates : [];
      if (!all.length) {
        toast((d && d.error) || '没有识别到可下载内容，未开始下载', 'bad');
        return;
      }
      const pageUrl = d.url || url;
      openPicker(all, { sub: (d.pageTitle || '') + ' · 共 ' + all.length + ' 项，勾选后开始下载', pageUrl });
    } catch (e) {
      toast(e.message, 'bad');
    } finally {
      btn.disabled = false; btn.textContent = '开始爬取';
    }
  }

  function confirmPick() {
    const picked = Array.from(PICK.selected.values());
    if (!picked.length) return toast('先勾选要下载的内容', 'bad');
    const items = picked.map((c) => itemOf(c, PICK.pageUrl));
    const opts = readOpts();
    const url = PICK.pageUrl || picked[0].url;
    closePicker();
    submitCrawl({ url, items }, opts).catch((e) => toast(e.message, 'bad'));
  }

  // ---------- 任务轮询 ----------
  let polling = false;
  async function pollTasks(silent) {
    if (polling) return;
    polling = true;
    try {
      const d = await api('/api/tasks');
      const list = d.tasks || [];
      S.tasks = list;
      const t = list.find((x) => x.status === 'running') || list.find((x) => x.status === 'queued') || list[0];
      if (t) {
        renderTask(t);
        if (t.status !== 'running' && t.status !== 'queued') {
          if (silent) { if (S.lastSettled == null) S.lastSettled = t.id; }
          else if (S.lastSettled !== t.id) {
            S.lastSettled = t.id;
            handleSettled(t);
          }
        }
      } else renderTask(null);
    } catch (e) { /* 网络抖动忽略 */ } finally { polling = false; }
  }
  function handleSettled(t) {
    if (t.status === 'done') {
      const n = (t.files || []).length || (t.file ? 1 : 0);
      toast('下载完成' + (n > 1 ? '：' + n + ' 个文件' : ''), 'ok');
      S.filesStale = true;
      if (S.tab === 'files') loadFiles().then(renderFiles).catch(() => {});
    } else if (t.status === 'failed') {
      toast('下载失败：' + (t.message || ''), 'bad');
    }
  }

  // ------------------------------------------------------------ 文件
  async function loadFiles() {
    const d = await api('/api/files');
    S.files = { root: d.root || '', tree: d.tree || [] };
    S.filesStale = false;
    if (S.dirPath && !findNode(S.dirPath)) S.dirPath = '';
    renderFiles();
  }
  function findNode(path) {
    if (!path) return { children: S.files.tree || [], path: '', dir: true, name: S.files.root };
    let list = S.files.tree || [];
    let node = null;
    for (const part of path.split('/')) {
      node = (list || []).find((x) => x.dir && x.name === part);
      if (!node) return null;
      list = node.children || [];
    }
    return node;
  }
  function findNodeByPath(path) {
    let list = S.files.tree || [], node = null;
    for (const part of path.split('/')) {
      node = (list || []).find((x) => x.name === part);
      if (!node) return null;
      list = node.children || [];
    }
    return node;
  }

  function renderBreadcrumb() {
    const host = $('#breadcrumb');
    host.innerHTML = '';
    const rootBtn = el('button', '', '根目录');
    rootBtn.type = 'button';
    rootBtn.addEventListener('click', () => { S.dirPath = ''; renderFiles(); });
    host.appendChild(rootBtn);
    const parts = S.dirPath ? S.dirPath.split('/') : [];
    let acc = '';
    parts.forEach((p, i) => {
      acc = acc ? acc + '/' + p : p;
      host.appendChild(el('span', 'sep', '/'));
      if (i === parts.length - 1) {
        host.appendChild(el('span', 'crumb-here', p));
      } else {
        const b = el('button', '', p);
        b.type = 'button';
        const target = acc;
        b.addEventListener('click', () => { S.dirPath = target; renderFiles(); });
        host.appendChild(b);
      }
    });
  }

  function renderFiles() {
    renderBreadcrumb();
    const host = $('#fileList');
    host.innerHTML = '';
    const node = findNode(S.dirPath);
    if (!node) { S.dirPath = ''; }
    const cur = findNode(S.dirPath) || { children: [] };
    const all = (cur.children || []).slice().sort((a, b) => (Number(!!b.dir) - Number(!!a.dir)) || a.name.localeCompare(b.name, 'zh'));
    const q = ($('#filesSearch').value || '').trim().toLowerCase();
    const list = q ? all.filter((c) => c.name.toLowerCase().includes(q)) : all;
    $('#filesInfo').textContent = all.length + ' 项' + (q ? ' · 匹配 ' + list.length : '') + ' · ' + (S.files.root || '');
    $('#dirUp').disabled = !S.dirPath;
    if (!list.length) {
      host.appendChild(el('div', 'empty', q ? '当前文件夹里没有匹配的文件。' : (S.dirPath ? '这个文件夹是空的。' : '下载目录里还没有文件。')));
      return;
    }
    list.forEach((c) => {
      const row = el('div', 'frow' + (c.dir ? ' dir' : ''));
      row.appendChild(el('div', 'fico', c.dir ? '📁' : kindIcon(c.kind)));
      const main = el('div', 'fmain');
      main.appendChild(el('div', 'fname', c.name));
      const meta = c.dir ? ((c.children || []).length + ' 项') : (fmtSize(c.size) + ' · ' + (c.kind || '文件'));
      main.appendChild(el('div', 'fmeta', meta));
      row.appendChild(main);
      const fact = el('div', 'fact');
      if (c.dir) {
        const add = el('button', '', '＋');
        add.type = 'button'; add.title = '新建子文件夹';
        add.addEventListener('click', (e) => { e.stopPropagation(); askMkdir(c.path); });
        fact.appendChild(add);
      }
      const del = el('button', 'danger', '✕');
      del.type = 'button'; del.title = '彻底删除';
      del.addEventListener('click', (e) => { e.stopPropagation(); askDelete(c); });
      fact.appendChild(del);
      row.appendChild(fact);
      row.addEventListener('click', () => {
        if (c.dir) { S.dirPath = c.path; $('#filesSearch').value = ''; renderFiles(); }
        else openPlayer(c);
      });
      host.appendChild(row);
    });
  }

  async function askDelete(c) {
    const isDir = !!c.dir;
    const ok = await confirmDlg(
      isDir ? '是否删除文件夹？' : '是否删除？',
      '确定要彻底删除' + (isDir ? '文件夹 ' : '') + '「' + c.name + '」' + (isDir ? ' 及其中全部内容' : '') +
        '吗？\n彻底删除后无法恢复（不会进回收站）。',
      isDir ? '删除文件夹' : '彻底删除', true);
    if (!ok) return;
    try {
      await api('/api/delete', { path: c.path, dir: isDir });
      if (S.dirPath === c.path || S.dirPath.startsWith(c.path + '/')) S.dirPath = parentOf(c.path);
      if (S.player.open && (S.player.path === c.path || S.player.path.startsWith(c.path + '/'))) closePlayer();
      if (S.lastPlay && S.lastPlay.path === c.path) S.lastPlay = null;
      toast('已彻底删除：' + c.name, 'ok');
      await loadFiles();
    } catch (e) { toast(e.message, 'bad'); }
  }

  async function askMkdir(parent) {
    const name = await promptDlg(parent ? '新建子文件夹（在「' + parent + '」里）' : '新建文件夹', '', '文件夹名称');
    if (name === null) return;
    if (!name) return toast('请输入文件夹名称', 'bad');
    try {
      await api('/api/mkdir', { path: parent || '', name });
      toast('已新建文件夹：' + name, 'ok');
      await loadFiles();
    } catch (e) { toast(e.message, 'bad'); }
  }

  // ------------------------------------------------------------ 播放
  function closePlayer() {
    const p = S.player;
    if (p.video) { try { p.video.pause(); } catch (e) {} p.video.removeAttribute('src'); try { p.video.load(); } catch (e) {} }
    if (p.audio) { try { p.audio.pause(); } catch (e) {} p.audio.removeAttribute('src'); try { p.audio.load(); } catch (e) {} }
    if (p.book && p.book.destroy) { try { p.book.destroy(); } catch (e) {} }
    if (document.fullscreenElement) { try { document.exitFullscreen(); } catch (e) {} }
    $('#plStage').innerHTML = '';
    $('#sheetPlayer').hidden = true;
    S.player = { open: false, path: '', name: '', kind: '', node: null, book: null, rendition: null, video: null, audio: null, img: null, txtbox: null };
  }

  function applyFontSize(size) {
    S.fontSize = Math.max(13, Math.min(30, size));
    localStorage.setItem('mtdl.mfont', String(S.fontSize));
    if (S.player.txtbox) S.player.txtbox.style.fontSize = S.fontSize + 'px';
    if (S.player.rendition) { try { S.player.rendition.themes.fontSize(S.fontSize + 'px'); } catch (e) {} }
  }

  async function openPlayer(node) {
    if (!node) return;
    if (S.player.open) closePlayer();
    const kind = node.kind || (extOf(node.name || '') === '.mp3' ? 'audio' : 'file');
    const p = S.player;
    p.open = true; p.path = node.path; p.name = node.name; p.kind = kind; p.node = node;
    S.lastPlay = { path: node.path, name: node.name, kind };
    $('#plTitle').textContent = node.name || node.path;
    const stage = $('#plStage');
    stage.innerHTML = '';
    const actions = $('#plActions'), bookTools = $('#plBookTools');
    $('#plInfo').textContent = node.size ? fmtSize(node.size) : '';
    actions.hidden = false; bookTools.hidden = true;
    $('#plFull').hidden = !(kind === 'video' || kind === 'image');
    $('#plTv').hidden = !(kind === 'video' || kind === 'audio');
    $('#sheetPlayer').hidden = false;

    try {
      if (kind === 'video') {
        const v = document.createElement('video');
        v.controls = true; v.autoplay = true; v.preload = 'metadata';
        v.setAttribute('playsinline', ''); v.setAttribute('webkit-playsinline', '');
        v.src = streamUrl(node.path);
        v.addEventListener('error', () => { stage.innerHTML = '<div class="pl-msg">视频加载失败：文件可能是浏览器不支持的格式（如 MKV / AVI）。</div>'; });
        stage.appendChild(v);
        p.video = v;
        v.play().catch(() => {});
      } else if (kind === 'audio') {
        stage.appendChild(el('div', 'pl-big', '🎵'));
        const a = document.createElement('audio');
        a.controls = true; a.autoplay = true; a.preload = 'metadata';
        a.src = streamUrl(node.path);
        stage.appendChild(a);
        p.audio = a;
        a.play().catch(() => {});
      } else if (kind === 'image') {
        const img = document.createElement('img');
        img.src = streamUrl(node.path);
        img.alt = node.name || '';
        img.addEventListener('click', () => img.classList.toggle('zoom'));
        img.addEventListener('error', () => { stage.innerHTML = '<div class="pl-msg">图片加载失败。</div>'; });
        stage.appendChild(img);
        p.img = img;
      } else if (extOf(node.name || '') === '.epub' && window.ePub) {
        const host = el('div', 'epubbox');
        stage.appendChild(host);
        await new Promise((r) => requestAnimationFrame(() => requestAnimationFrame(r)));
        const w = Math.max(240, stage.clientWidth), h = Math.max(240, stage.clientHeight);
        try {
          const book = window.ePub(streamUrl(node.path));
          const rendition = book.renderTo(host, { width: w, height: h, flow: 'paginated', spread: 'none', allowScriptedContent: false });
          await rendition.display();
          p.book = book; p.rendition = rendition;
          applyFontSize(S.fontSize);
          const nav = el('div', 'epub-nav');
          const prev = el('button', '', '‹ 上一页'); const next = el('button', '', '下一页 ›');
          prev.type = 'button'; next.type = 'button';
          prev.addEventListener('click', () => { try { rendition.prev(); } catch (e) {} });
          next.addEventListener('click', () => { try { rendition.next(); } catch (e) {} });
          nav.appendChild(prev); nav.appendChild(next);
          stage.appendChild(nav);
        } catch (err) {
          stage.innerHTML = '<div class="pl-msg">epub 打开失败：' + (err.message || err) + '</div>';
        }
      } else if (['.txt', '.md', '.log', '.json', '.srt', '.ass', '.csv'].includes(extOf(node.name || ''))) {
        const box = el('div', 'txtbox', '正在读取…');
        stage.appendChild(box);
        p.txtbox = box;
        box.style.fontSize = S.fontSize + 'px';
        bookTools.hidden = false;
        try {
          const d = await api('/api/text?path=' + enc(node.path));
          box.textContent = d.text || '';
        } catch (e) { box.textContent = '读取失败：' + e.message; }
      } else {
        stage.appendChild(el('div', 'pl-msg', '这个文件不能直接打开：' + node.name + '\n' + (node.path || '')));
      }
    } catch (e) {
      stage.innerHTML = '<div class="pl-msg">打开失败：' + (e.message || e) + '</div>';
    }
  }

  function toggleFullscreen() {
    const p = S.player;
    if (p.kind === 'image' && p.img) { p.img.classList.toggle('zoom'); return; }
    if (document.fullscreenElement) { try { document.exitFullscreen(); } catch (e) {} return; }
    const v = p.video;
    if (!v) return;
    if (v.requestFullscreen) {
      v.requestFullscreen().catch(() => { if (v.webkitEnterFullscreen) v.webkitEnterFullscreen(); });
    } else if (v.webkitEnterFullscreen) v.webkitEnterFullscreen();
    else toast('当前浏览器不支持全屏', 'bad');
  }

  function rotateScreen() {
    if (window.MtdlApp && typeof window.MtdlApp.rotate === 'function') {
      try { window.MtdlApp.rotate(); return; } catch (e) {}
    }
    const so = screen.orientation;
    if (so && so.lock && document.fullscreenElement) {
      const landscape = (so.type || '').startsWith('landscape');
      so.lock(landscape ? 'portrait' : 'landscape').catch(() => toast('旋转失败，请用系统自动旋转', 'bad'));
    } else {
      toast('点全屏后在浏览器里可旋转；安卓 App 里直接点 ⟳ 就行', 'ok');
    }
  }

  // ------------------------------------------------------------ 投屏（DLNA）
  function tvStateText(state) {
    return ({
      PLAYING: '电视正在播放', PAUSED_PLAYBACK: '电视已暂停', STOPPED: '电视已停止',
      TRANSITIONING: '电视正在缓冲', NO_MEDIA_PRESENT: '电视上没有媒体',
    })[state] || ('电视状态：' + (state || '未知'));
  }

  async function refreshTv(refresh) {
    const d = await api('/api/tv/list' + (refresh ? '?refresh=1' : ''));
    TV.devices = d.devices || [];
    TV.current = d.current || null;
    return d;
  }

  function renderTvList(host, castPath) {
    host.innerHTML = '';
    if (!TV.devices.length) {
      host.appendChild(el('div', 'tv-empty', '没有发现电视。确认电视和电脑在同一个 Wi-Fi、电视已开启 DLNA / 多屏互动后，点「刷新」。'));
      return;
    }
    TV.devices.forEach((dev) => {
      const row = el('div', 'tv-item');
      row.appendChild(el('span', 'tv-ico', '📺'));
      const main = el('div', 'tv-main');
      main.appendChild(el('div', 'tv-name', dev.name || '电视'));
      const sub = [dev.manufacturer, dev.model].filter(Boolean).join(' · ');
      main.appendChild(el('div', 'tv-sub', sub || 'DLNA 电视'));
      row.appendChild(main);
      const btn = el('button', 'tv-go', '投到这台');
      btn.type = 'button';
      const cur = TV.current;
      const on = cur && cur.id === dev.id && castPath && cur.path === castPath;
      if (on) { btn.textContent = '正在播放'; btn.classList.add('on'); }
      if (!castPath) { btn.disabled = true; btn.style.opacity = '.45'; btn.title = '先打开一个视频或音乐'; }
      else {
        btn.addEventListener('click', () => castTv(dev, castPath));
      }
      row.appendChild(btn);
      host.appendChild(row);
    });
  }

  function renderTvAll() {
    // 投屏 Tab
    renderTvList($('#castList'), S.lastPlay ? S.lastPlay.path : '');
    $('#castCtl').hidden = !TV.current;
    if (TV.current) {
      $('#castState').textContent = '电视：' + (TV.current.name || '') + ' · ' + (TV.current.path || '') + '　' + tvStateText(TV.current.state);
    } else {
      $('#castState').textContent = '';
    }
    // 播放器里的投屏面板
    renderTvList($('#tvList'), S.player.open ? S.player.path : (S.lastPlay ? S.lastPlay.path : ''));
    $('#tvCtl').hidden = !TV.current;
    if (TV.current) {
      $('#tvState').textContent = '电视：' + (TV.current.name || '') + ' · ' + (TV.current.path || '') + '　' + tvStateText(TV.current.state);
    } else {
      $('#tvState').textContent = '';
    }
  }

  async function castTv(dev, path) {
    try {
      const d = await api('/api/tv/cast', { id: dev.id, path });
      TV.current = { id: dev.id, name: (d.device && d.device.name) || dev.name, path, state: d.state || '' };
      const msg = '已投到「' + TV.current.name + '」，' + tvStateText(d.state);
      toast(msg, 'ok');
      $('#tvMsg').textContent = msg;
      renderTvAll();
    } catch (e) {
      $('#tvMsg').textContent = e.message;
      toast(e.message, 'bad');
    }
  }

  async function tvAction(act) {
    try {
      const id = TV.current && TV.current.id;
      const d = await api('/api/tv/action', { id, action: act });
      if (TV.current) TV.current.state = d.state || TV.current.state;
      toast(tvStateText(d.state), 'ok');
      renderTvAll();
    } catch (e) { toast(e.message, 'bad'); }
  }

  async function openTvSheet() {
    $('#tvSub').textContent = S.player.name || '';
    $('#tvMsg').textContent = '';
    $('#sheetTv').hidden = false;
    renderTvAll();
    $('#tvMsg').textContent = '正在搜索电视…';
    try {
      await refreshTv(true);
      $('#tvMsg').textContent = TV.devices.length ? ('找到 ' + TV.devices.length + ' 台电视') : '';
      renderTvAll();
    } catch (e) { $('#tvMsg').textContent = e.message; }
  }

  // ------------------------------------------------------------ 启动
  const CAST_TOOL_ORDER = ['deskreen', 'sunshine', 'moonlight', 'kdeconnect', 'scrcpy', 'pychromecast', 'pyatv'];
  const LIB_PROTO = { pychromecast: 'chromecast', pyatv: 'airplay' };

  function renderCastTools(tools) {
    const host = $('#toolList');
    if (!host) return;
    host.innerHTML = '';
    const ids = CAST_TOOL_ORDER.filter((id) => tools && tools[id]);
    ids.forEach((id) => {
      const t = tools[id];
      const item = el('div', 'tool-item');
      item.appendChild(el('div', 'tool-name', t.name));
      item.appendChild(el('div', 'tool-sub', t.desc || ''));
      if (t.pros) item.appendChild(el('div', 'tool-pros', '✦ ' + t.pros));
      const st = el('div', 'tool-state ' + (t.installed ? 'on' : 'off'),
        t.library ? (t.installed ? '推送库已加载' : '推送库未安装') : (t.installed ? '已检测到，可启动' : '未安装'));
      const row = el('div', 'tool-row');
      const launch = el('button', 'mini', t.library ? '选择设备' : ('启动 ' + t.name));
      launch.type = 'button';
      launch.disabled = !t.installed;
      launch.addEventListener('click', () => t.library ? openLibDevices(id, item) : launchCastTool(id));
      const install = el('a', 'mini', '去安装');
      install.href = t.url || '#';
      install.target = '_blank';
      install.rel = 'noopener';
      row.appendChild(launch);
      row.appendChild(install);
      item.appendChild(st);
      item.appendChild(row);
      host.appendChild(item);
    });
  }

  async function launchCastTool(id) {
    try {
      const d = await api('/api/cast/launch', { tool: id });
      if (d && d.error) throw new Error(d.error);
      toast(d.message || '已启动，按提示配对/扫码接收', 'ok');
    } catch (e) { toast(e.message, 'bad'); }
  }

  function currentCastPath() {
    if (S.player && S.player.open && S.player.path) return S.player.path;
    if (S.lastPlay && S.lastPlay.path) return S.lastPlay.path;
    return '';
  }

  async function openLibDevices(toolId, item) {
    const proto = LIB_PROTO[toolId];
    if (!proto) return;
    if (!currentCastPath()) return toast('先在文件里点开一个视频或音乐文件', 'bad');
    let d;
    try {
      d = await api('/api/cast/devices?protocol=' + proto);
    } catch (e) { return toast(e.message || '发现设备失败', 'bad'); }
    let box = item.querySelector('.tool-devices');
    if (!box) {
      box = el('div', 'tool-devices');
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
      const row = el('div', 'tv-item');
      row.appendChild(el('span', 'tv-ico', '📡'));
      const main = el('div', 'tv-main');
      main.appendChild(el('div', 'tv-name', dev.name || dev.host));
      const btn = el('button', 'tv-go', '投到这台');
      btn.addEventListener('click', () => pushLib(proto, dev));
      row.appendChild(main);
      row.appendChild(btn);
      box.appendChild(row);
    });
  }

  async function pushLib(proto, dev) {
    try {
      await api('/api/cast/push', { protocol: proto, id: dev.id, path: currentCastPath() });
      toast('已投到「' + (dev.name || dev.host) + '」', 'ok');
    } catch (e) { toast(e.message || '投屏失败', 'bad'); }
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
    (r.log || []).slice(-30).forEach((l) => log.appendChild(el('div', 'update-log-line', '[' + l.at + '] ' + l.msg)));
    log.scrollTop = log.scrollHeight;
    if (r.running) scheduleUpdatesPoll();
  }

  function updateRow(c) {
    const row = el('div', 'update-item');
    const main = el('div', 'umain');
    main.appendChild(el('div', 'uname', c.name));
    main.appendChild(el('div', 'usub', c.desc));
    main.appendChild(el('div', 'uver', c.current + (c.latest && c.latest !== 'unknown' ? ' → ' + c.latest : '')));
    if (c.message) main.appendChild(el('div', 'umsg', c.message));
    const right = el('div', 'urow');
    right.appendChild(el('span', 'ubadge ' + c.state, updateStateText(c.state)));
    if (c.state === 'update-available') {
      const btn = el('button', 'mini', '更新');
      btn.type = 'button';
      btn.addEventListener('click', async () => {
        if (c.kind === 'portable' && !window.__ghAuthed) { toast('GitHub 线路请先在上方授权登录', 'err'); return; }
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

  async function loadState() {
    try {
      const st = await api('/api/state');
      S.state = st;
      if (st.threads) $('#dlThreads').value = st.threads;
      $('#srvInfo').textContent = location.origin + ' · 下载目录：' + (st.root || '—') + (st.frozen ? ' · 打包版' : '');
      renderCastTools(st.tools);
    } catch (e) {
      $('#srvInfo').textContent = location.origin + '（状态读取失败：' + e.message + '）';
    }
  }

  function bindEvents() {
    $$('.tab').forEach((b) => b.addEventListener('click', () => showTab(b.dataset.tab)));

    // 下载
    $('#dlGo').addEventListener('click', doDownload);
    $('#dlPaste').addEventListener('click', async () => {
      let txt = '';
      try { if (window.MtdlApp && window.MtdlApp.getClipboard) txt = window.MtdlApp.getClipboard() || ''; } catch (e) {}
      if (!txt) { try { txt = await navigator.clipboard.readText(); } catch (e) {} }
      if (!txt) { toast('剪贴板为空或没有读取权限，请长按输入框粘贴', 'bad'); return; }
      $('#dlUrl').value = txt.trim();
      toast('已粘贴地址', 'ok');
    });
    $('#dlQuality').addEventListener('change', () => {
      if ($('#dlQuality').value === 'audio') $('#dlAudio').checked = true;
    });

    // 候选面板
    $('#pickClose').addEventListener('click', closePicker);
    $('#pickSearch').addEventListener('input', () => { PICK.search = $('#pickSearch').value; renderPick(); });
    $('#pickBack').addEventListener('click', goPickBack);
    $('#pickAll').addEventListener('click', () => {
      pickFiltered().forEach((c) => { if (!c.container) PICK.selected.set(candKey(c), c); });
      renderPick();
    });
    $('#pickOk').addEventListener('click', confirmPick);
    $('#sheetPick').addEventListener('click', (e) => { if (e.target === $('#sheetPick')) closePicker(); });

    // 文件
    $('#dirUp').addEventListener('click', () => { if (S.dirPath) { S.dirPath = parentOf(S.dirPath); renderFiles(); } });
    $('#refreshFiles').addEventListener('click', () => loadFiles().catch((e) => toast(e.message, 'bad')));
    $('#filesSearch').addEventListener('input', renderFiles);
    $('#newFolder').addEventListener('click', () => askMkdir(S.dirPath));

    // 播放器
    $('#plClose').addEventListener('click', closePlayer);
    $('#plFull').addEventListener('click', toggleFullscreen);
    $('#plRotate').addEventListener('click', rotateScreen);
    $('#plTv').addEventListener('click', openTvSheet);
    $$('#plBookTools button').forEach((b) => b.addEventListener('click', () => applyFontSize(S.fontSize + Number(b.dataset.fs))));

    // 投屏面板
    $('#tvClose').addEventListener('click', () => { $('#sheetTv').hidden = true; });
    $('#sheetTv').addEventListener('click', (e) => { if (e.target === $('#sheetTv')) $('#sheetTv').hidden = true; });
    $('#tvRefresh').addEventListener('click', async () => {
      $('#tvMsg').textContent = '正在搜索电视…';
      try {
        await refreshTv(true);
        $('#tvMsg').textContent = TV.devices.length ? ('找到 ' + TV.devices.length + ' 台电视') : '没有发现电视';
        renderTvAll();
      } catch (e) { $('#tvMsg').textContent = e.message; }
    });
    $('#castRefresh').addEventListener('click', async () => {
      try { await refreshTv(true); renderTvAll(); toast('已刷新设备列表', 'ok'); }
      catch (e) { toast(e.message, 'bad'); }
    });
    $$('.tv-ctl-btns button').forEach((b) => b.addEventListener('click', () => tvAction(b.dataset.act)));

    // 通用对话框
    $('#dlgOk').addEventListener('click', () => finishDlg(dlgWithInput ? $('#dlgInput').value.trim() : true));
    $('#dlgCancel').addEventListener('click', () => finishDlg(null));
    $('#dlgInput').addEventListener('keydown', (e) => { if (e.key === 'Enter') $('#dlgOk').click(); });
    $('#dlg').addEventListener('click', (e) => { if (e.target === $('#dlg')) finishDlg(null); });

    // 设置
    $('#btnSettings').addEventListener('click', openServerSettings);
    $('#srvSettings').addEventListener('click', openServerSettings);

    // 旋转 / 窗口变化：epub 重排
    let rzTimer = null;
    window.addEventListener('resize', () => {
      clearTimeout(rzTimer);
      rzTimer = setTimeout(() => {
        if (S.player.rendition) { try { S.player.rendition.resize(); } catch (e) {} }
      }, 250);
    });

    // 安卓返回键
    window.mtdlHandleBack = function () {
      if (!$('#dlg').hidden) { finishDlg(null); return true; }
      if (!$('#sheetTv').hidden) { $('#sheetTv').hidden = true; return true; }
      if (!$('#sheetPlayer').hidden) { closePlayer(); return true; }
      if (!$('#sheetPick').hidden) { if (PICK.history.length) goPickBack(); else closePicker(); return true; }
      if (S.tab === 'files' && S.dirPath) { S.dirPath = parentOf(S.dirPath); renderFiles(); return true; }
      if (S.tab !== 'download') { showTab('download'); return true; }
      return false;
    };
  }

  async function boot() {
    bindEvents();
    loadState();
    initUpdates().catch(() => {});
    const ghCb = new URLSearchParams(location.search).get('github');
    if (ghCb === 'authorized') toast('GitHub 授权成功', 'ok');
    else if (ghCb === 'failed') toast('GitHub 授权失败，请重试', 'err');
    if (ghCb) history.replaceState(null, '', location.pathname);
    pollTasks(true).then(() => setInterval(pollTasks, 1300));
    // /m?path=... 直接播放某个文件（二维码 / USB / 旧链接兼容）
    const qp = new URLSearchParams(location.search).get('path');
    if (qp) {
      try {
        await loadFiles();
        let node = findNodeByPath(qp);
        if (!node) {
          const ext = extOf(qp);
          const guess = ['.mp4', '.mkv', '.webm', '.ts', '.mov', '.avi', '.m4v'].includes(ext) ? 'video'
            : ['.mp3', '.flac', '.wav', '.m4a', '.ogg', '.aac'].includes(ext) ? 'audio' : 'book';
          node = { path: qp, name: qp.split('/').pop(), kind: guess, size: 0 };
        }
        S.dirPath = parentOf(qp);
        showTab('files');
        await loadFiles();
        openPlayer(node);
      } catch (e) { toast(e.message, 'bad'); }
    }
  }

  boot();
})();
