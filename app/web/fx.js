'use strict';
/* ============================================================
   MTDL 画质与音效增强（fx.js）
   - 视频：WebGL 实时锐化 + 升采样渲染（输出上限 3840×2160），可选帧间平滑
   - 音频：Web Audio 影院音效（对白增强 / 虚拟空间环绕 / 响度均衡）
   说明：4K 输出与平滑属于「渲染增强」，不会改变源片分辨率 / 帧率 / 声道；
   浏览器渲染跟随显示器刷新率（显示器/显卡到 240Hz 时即按 240Hz 绘制）；
   真正的杜比全景声需要 Atmos 片源 + 认证功放/耳机，这里做的是立体声虚拟环绕。
   ============================================================ */
(function () {
  const LS_KEY = 'mtdl.fx.v1';
  const DEFAULTS = { upscale: true, sharp: 55, smooth: false, audio: false, dialog: false, surround: false, loud: true };
  let st = Object.assign({}, DEFAULTS);
  try { Object.assign(st, JSON.parse(localStorage.getItem(LS_KEY) || '{}')); } catch (e) {}
  const save = () => { try { localStorage.setItem(LS_KEY, JSON.stringify(st)); } catch (e) {} };
  const $ = (s, r = document) => r.querySelector(s);

  let cur = { kind: '', node: null };
  let info = null;
  let hz = 0;
  let rafId = 0;
  let lastT = 0, frames = 0;
  let built = false;

  /* ===================================================== 视频：WebGL 超清渲染 */
  const V = {
    canvas: null, gl: null, prog: null, copyProg: null, quad: null,
    loc: {}, copyLoc: {}, tex: [null, null], fbo: null,
    video: null, hooked: false, hasFrame: false, newFrame: false, rvfc: 0,
    lastTime: -1, failed: false,
  };

  const VS = 'attribute vec2 aPos; varying vec2 vUv; uniform vec2 uFit; void main(){ vUv = aPos * 0.5 + 0.5; gl_Position = vec4(aPos * uFit, 0.0, 1.0); }';
  const FS = [
    'precision mediump float;',
    'varying vec2 vUv;',
    'uniform sampler2D uCur; uniform sampler2D uPrev;',
    'uniform vec2 uTexel; uniform float uSharp; uniform float uBlend;',
    'void main(){',
    '  vec4 c = texture2D(uCur, vUv);',
    '  vec4 n = texture2D(uCur, vUv + vec2(0.0, uTexel.y));',
    '  vec4 s = texture2D(uCur, vUv - vec2(0.0, uTexel.y));',
    '  vec4 e = texture2D(uCur, vUv + vec2(uTexel.x, 0.0));',
    '  vec4 w = texture2D(uCur, vUv - vec2(uTexel.x, 0.0));',
    '  vec4 ne = texture2D(uCur, vUv + vec2(uTexel.x, uTexel.y));',
    '  vec4 nw = texture2D(uCur, vUv + vec2(-uTexel.x, uTexel.y));',
    '  vec4 se = texture2D(uCur, vUv + vec2(uTexel.x, -uTexel.y));',
    '  vec4 sw = texture2D(uCur, vUv + vec2(-uTexel.x, -uTexel.y));',
    '  vec4 avg = (n + s + e + w + ne + nw + se + sw) * 0.125;',
    '  vec3 rgb = clamp(c.rgb + (c.rgb - avg.rgb) * uSharp, 0.0, 1.0);',
    '  rgb = clamp(rgb * rgb * (3.0 - 2.0 * rgb) * 0.16 + rgb * 0.84, 0.0, 1.0);',
    '  vec4 cur = vec4(rgb, 1.0);',
    '  vec4 prev = texture2D(uPrev, vUv);',
    '  gl_FragColor = mix(prev, cur, uBlend);',
    '}',
  ].join('\n');
  const COPY_FS = 'precision mediump float; varying vec2 vUv; uniform sampler2D uTex; void main(){ gl_FragColor = texture2D(uTex, vUv); }';

  function compile(gl, type, src) {
    const sh = gl.createShader(type);
    gl.shaderSource(sh, src); gl.compileShader(sh);
    if (!gl.getShaderParameter(sh, gl.COMPILE_STATUS)) {
      console.warn('[fx] shader:', gl.getShaderInfoLog(sh));
      gl.deleteShader(sh); return null;
    }
    return sh;
  }
  function link(gl, fs) {
    const vs = compile(gl, gl.VERTEX_SHADER, VS), f = compile(gl, gl.FRAGMENT_SHADER, fs);
    if (!vs || !f) return null;
    const p = gl.createProgram(); gl.attachShader(p, vs); gl.attachShader(p, f); gl.linkProgram(p);
    if (!gl.getProgramParameter(p, gl.LINK_STATUS)) { console.warn('[fx] link:', gl.getProgramInfoLog(p)); return null; }
    return p;
  }

  function ensureCanvas() {
    if (V.canvas) return V.canvas;
    const root = document.querySelector('#viewVideo .video-js');
    if (!root) return null; // 原生兜底模式不盖 canvas，保留原生控件
    const c = document.createElement('canvas');
    c.className = 'fx-canvas';
    const tech = root.querySelector('.vjs-tech');
    if (tech) root.insertBefore(c, tech.nextSibling); else root.appendChild(c);
    V.canvas = c;
    return c;
  }

  function setupGL() {
    if (V.gl) return true;
    const c = ensureCanvas(); if (!c) return false;
    let gl = null;
    try { gl = c.getContext('webgl', { alpha: false, antialias: false, depth: false, stencil: false, preserveDrawingBuffer: false }); } catch (e) {}
    if (!gl) { V.failed = true; c.style.display = 'none'; return false; }
    V.gl = gl;
    V.prog = link(gl, FS); V.copyProg = link(gl, COPY_FS);
    if (!V.prog || !V.copyProg) { V.failed = true; return false; }
    V.loc = {
      aPos: gl.getAttribLocation(V.prog, 'aPos'), uFit: gl.getUniformLocation(V.prog, 'uFit'),
      uTexel: gl.getUniformLocation(V.prog, 'uTexel'), uSharp: gl.getUniformLocation(V.prog, 'uSharp'),
      uBlend: gl.getUniformLocation(V.prog, 'uBlend'), uCur: gl.getUniformLocation(V.prog, 'uCur'),
      uPrev: gl.getUniformLocation(V.prog, 'uPrev'),
    };
    V.copyLoc = {
      aPos: gl.getAttribLocation(V.copyProg, 'aPos'), uFit: gl.getUniformLocation(V.copyProg, 'uFit'),
      uTex: gl.getUniformLocation(V.copyProg, 'uTex'),
    };
    V.quad = gl.createBuffer();
    gl.bindBuffer(gl.ARRAY_BUFFER, V.quad);
    gl.bufferData(gl.ARRAY_BUFFER, new Float32Array([-1, -1, 1, -1, -1, 1, 1, 1]), gl.STATIC_DRAW);
    const mkTex = () => {
      const t = gl.createTexture();
      gl.bindTexture(gl.TEXTURE_2D, t);
      gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MIN_FILTER, gl.LINEAR);
      gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MAG_FILTER, gl.LINEAR);
      gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_S, gl.CLAMP_TO_EDGE);
      gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_T, gl.CLAMP_TO_EDGE);
      gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGBA, 1, 1, 0, gl.RGBA, gl.UNSIGNED_BYTE, null);
      return t;
    };
    V.tex = [mkTex(), mkTex()];
    V.fbo = gl.createFramebuffer();
    gl.bindTexture(gl.TEXTURE_2D, null);
    bindVideo();
    return true;
  }

  function bindVideo() {
    const v = document.querySelector('#viewVideo video');
    if (!v) return;
    if (V.video === v && V.hooked) return;
    V.video = v; V.hooked = true; V.hasFrame = false; V.newFrame = false; V.rvfc = 0; V.lastTime = -1;
    v.addEventListener('emptied', () => { V.hasFrame = false; });
    v.addEventListener('loadeddata', () => { V.hasFrame = false; V.newFrame = true; });
    v.addEventListener('seeked', () => { V.newFrame = true; });
    armRvfc(v);
  }

  function armRvfc(v) {
    if (!v || !v.requestVideoFrameCallback || V.rvfc) return;
    const step = () => { V.newFrame = true; V.rvfc = 0; if (V.video === v) armRvfc(v); };
    try { V.rvfc = v.requestVideoFrameCallback(step); } catch (e) { V.rvfc = 0; }
  }

  function sizeCanvas() {
    const c = V.canvas, gl = V.gl;
    if (!c || !gl) return false;
    const rect = c.getBoundingClientRect();
    if (rect.width < 2 || rect.height < 2) return false;
    const dpr = Math.min(window.devicePixelRatio || 1, 2);
    const w = Math.max(2, Math.min(3840, Math.round(rect.width * dpr)));
    const h = Math.max(2, Math.min(2160, Math.round(rect.height * dpr)));
    if (c.width !== w || c.height !== h) {
      c.width = w; c.height = h; V.hasFrame = false;
      gl.bindTexture(gl.TEXTURE_2D, V.tex[1]);
      gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGBA, w, h, 0, gl.RGBA, gl.UNSIGNED_BYTE, null);
    }
    return true;
  }

  function copyPrev() {
    const gl = V.gl;
    gl.bindFramebuffer(gl.FRAMEBUFFER, V.fbo);
    gl.framebufferTexture2D(gl.FRAMEBUFFER, gl.COLOR_ATTACHMENT0, gl.TEXTURE_2D, V.tex[1], 0);
    gl.viewport(0, 0, V.canvas.width, V.canvas.height);
    gl.disable(gl.BLEND);
    gl.clearColor(0, 0, 0, 1); gl.clear(gl.COLOR_BUFFER_BIT);
    gl.useProgram(V.copyProg);
    gl.bindBuffer(gl.ARRAY_BUFFER, V.quad);
    gl.enableVertexAttribArray(V.copyLoc.aPos);
    gl.vertexAttribPointer(V.copyLoc.aPos, 2, gl.FLOAT, false, 0, 0);
    gl.uniform2f(V.copyLoc.uFit, 1, 1);
    gl.activeTexture(gl.TEXTURE0); gl.bindTexture(gl.TEXTURE_2D, V.tex[0]);
    gl.uniform1i(V.copyLoc.uTex, 0);
    gl.drawArrays(gl.TRIANGLE_STRIP, 0, 4);
    gl.bindFramebuffer(gl.FRAMEBUFFER, null);
  }

  function drawFrame(v) {
    const gl = V.gl, c = V.canvas;
    if (!gl || !c || !sizeCanvas()) return;
    const vw = v.videoWidth, vh = v.videoHeight;
    if (!vw || !vh) return;
    const smooth = !!st.smooth;
    const wasFrame = V.hasFrame;
    if (!wasFrame || V.newFrame) {
      if (wasFrame && smooth) copyPrev();
      gl.activeTexture(gl.TEXTURE0); gl.bindTexture(gl.TEXTURE_2D, V.tex[0]);
      gl.pixelStorei(gl.UNPACK_FLIP_Y_WEBGL, true);
      try { gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGBA, gl.RGBA, gl.UNSIGNED_BYTE, v); } catch (e) { V.newFrame = false; return; }
      gl.pixelStorei(gl.UNPACK_FLIP_Y_WEBGL, false);
      if (!wasFrame && smooth) copyPrev();
      V.hasFrame = true; V.newFrame = false;
      V.vw = vw; V.vh = vh;
    }
    const cw = c.width, ch = c.height;
    const va = vw / vh, ca = cw / ch;
    const fitX = Math.min(1, va / ca), fitY = Math.min(1, ca / va);
    const sharp = (Number(st.sharp) / 100) * 1.5;
    const blend = smooth ? 0.7 : 1.0;
    gl.bindFramebuffer(gl.FRAMEBUFFER, null);
    gl.viewport(0, 0, cw, ch);
    gl.disable(gl.BLEND);
    gl.clearColor(0, 0, 0, 1); gl.clear(gl.COLOR_BUFFER_BIT);
    gl.useProgram(V.prog);
    gl.bindBuffer(gl.ARRAY_BUFFER, V.quad);
    gl.enableVertexAttribArray(V.loc.aPos);
    gl.vertexAttribPointer(V.loc.aPos, 2, gl.FLOAT, false, 0, 0);
    gl.uniform2f(V.loc.uFit, fitX, fitY);
    gl.uniform2f(V.loc.uTexel, 1 / vw, 1 / vh);
    gl.uniform1f(V.loc.uSharp, sharp);
    gl.uniform1f(V.loc.uBlend, blend);
    gl.activeTexture(gl.TEXTURE1); gl.bindTexture(gl.TEXTURE_2D, V.tex[1]); gl.uniform1i(V.loc.uPrev, 1);
    gl.activeTexture(gl.TEXTURE0); gl.bindTexture(gl.TEXTURE_2D, V.tex[0]); gl.uniform1i(V.loc.uCur, 0);
    gl.drawArrays(gl.TRIANGLE_STRIP, 0, 4);
  }

  /* ===================================================== 音频：Web Audio 影院音效 */
  const A = { ctx: null, map: new WeakMap(), list: [] };

  function audioCtx() {
    if (!A.ctx) {
      const AC = window.AudioContext || window.webkitAudioContext;
      if (!AC) return null;
      A.ctx = new AC({ latencyHint: 'playback' });
    }
    return A.ctx;
  }
  function resumeCtx() {
    if (A.ctx && A.ctx.state === 'suspended') A.ctx.resume().catch(() => {});
  }
  function setParam(node, value) {
    const t = A.ctx ? A.ctx.currentTime : 0;
    try { node.setTargetAtTime(value, t, 0.03); } catch (e) { try { node.value = value; } catch (e2) {} }
  }

  function makeIR(ctx) {
    const sr = ctx.sampleRate;
    const len = Math.floor(sr * 0.9);
    const buf = ctx.createBuffer(2, len, sr);
    for (let c = 0; c < 2; c += 1) {
      const d = buf.getChannelData(c);
      const p1 = (c + 1) * 7589, p2 = (c + 1) * 9103, p3 = (c + 1) * 7537, p4 = (c + 1) * 9973;
      for (let i = 0; i < len; i += 1) {
        const x = (i + p1) | 0;
        const y = (i + p2) | 0;
        const z = ((i + p3) | 0) & 16383;
        const a = (0x9e3779b9 >>> 0) * (x ^ (x >>> 15)) >>> 0;
        const b = (0x85ebca6b >>> 0) * (y ^ (y >>> 13)) >>> 0;
        const c2 = (0xc2b2ae35 >>> 0) * (z ^ (y >>> 16)) >>> 0;
        const noise = ((a ^ b ^ c2) & 0xffff) / 32768 - 1;
        const env = Math.pow(1 - i / len, 2.6) * Math.exp(-i / (sr * 0.32));
        d[i] = noise * env * 0.35;
      }
    }
    return buf;
  }

  function ensureChain(el) {
    if (!el) return null;
    if (A.map.has(el)) return A.map.get(el);
    const ctx = audioCtx(); if (!ctx) return null;
    try {
      const src = ctx.createMediaElementSource(el);
      const bypass = ctx.createGain(); bypass.gain.value = 1;
      const dialog = ctx.createBiquadFilter(); dialog.type = 'peaking'; dialog.frequency.value = 2600; dialog.Q.value = 0.9; dialog.gain.value = 0;
      const stereo = ctx.createGain(); stereo.channelCount = 2; stereo.channelCountMode = 'explicit'; stereo.channelInterpretation = 'speakers';
      const splitter = ctx.createChannelSplitter(2);
      const ll = ctx.createGain(), lr = ctx.createGain(), rl = ctx.createGain(), rr = ctx.createGain();
      const merger = ctx.createChannelMerger(2);
      const dry = ctx.createGain(); dry.gain.value = 1;
      const conv = ctx.createConvolver(); conv.buffer = makeIR(ctx);
      const wet = ctx.createGain(); wet.gain.value = 0;
      const sum = ctx.createGain();
      const comp = ctx.createDynamicsCompressor();
      const makeup = ctx.createGain(); makeup.gain.value = 1;
      const master = ctx.createGain(); master.gain.value = 0;

      src.connect(bypass); bypass.connect(ctx.destination);
      src.connect(dialog); dialog.connect(stereo); stereo.connect(splitter);
      splitter.connect(ll, 0); splitter.connect(lr, 0); splitter.connect(rl, 1); splitter.connect(rr, 1);
      ll.connect(merger, 0, 0); rl.connect(merger, 0, 0); rr.connect(merger, 0, 1); lr.connect(merger, 0, 1);
      merger.connect(dry); dry.connect(sum);
      merger.connect(conv); conv.connect(wet); wet.connect(sum);
      sum.connect(comp); comp.connect(makeup); makeup.connect(master); master.connect(ctx.destination);

      const ch = { el, src, bypass, dialog, ll, lr, rl, rr, dry, conv, wet, sum, comp, makeup, master };
      A.map.set(el, ch);
      A.list.push(ch);
      applyAudioParams(ch);
      return ch;
    } catch (e) {
      console.warn('[fx] audio chain failed:', e);
      return null;
    }
  }

  function applyAudioParams(ch) {
    if (!A.ctx) return;
    const on = !!st.audio;
    setParam(ch.bypass.gain, on ? 0 : 1);
    setParam(ch.master.gain, on ? 1 : 0);
    setParam(ch.dialog.gain, (on && st.dialog) ? 4.5 : 0);
    const g = (on && st.surround) ? 1.35 : 1.0;
    const a = (1 + g) / 2, b = (1 - g) / 2;
    setParam(ch.ll.gain, a); setParam(ch.rr.gain, a);
    setParam(ch.lr.gain, b); setParam(ch.rl.gain, b);
    setParam(ch.wet.gain, (on && st.surround) ? 0.16 : 0);
    if (on && st.loud) {
      ch.comp.threshold.value = -22; ch.comp.knee.value = 20; ch.comp.ratio.value = 3;
      ch.comp.attack.value = 0.005; ch.comp.release.value = 0.25;
      setParam(ch.makeup.gain, 1.25);
    } else {
      ch.comp.threshold.value = 0; ch.comp.knee.value = 0; ch.comp.ratio.value = 1;
      setParam(ch.makeup.gain, 1);
    }
  }

  function appMediaEl() {
    try { if (typeof S !== 'undefined' && S && S.mediaEl) return S.mediaEl; } catch (e) {}
    return null;
  }

  function ourMediaEls() {
    const els = [];
    const v = document.querySelector('#viewVideo video');
    if (v) els.push(v);
    const a = document.querySelector('#aplayer audio');
    if (a) els.push(a);
    const m = appMediaEl();
    if (m && (m.tagName === 'VIDEO' || m.tagName === 'AUDIO') && els.indexOf(m) < 0) els.push(m);
    return els;
  }

  function applyAudio() {
    A.list.forEach(applyAudioParams);
    if (st.audio) {
      ourMediaEls().forEach(el => ensureChain(el));
      resumeCtx();
    }
  }

  /* ===================================================== 循环：渲染 + 刷新率测量 */
  let panelOpen = false;
  function loop(ts) {
    rafId = requestAnimationFrame(loop);
    if (lastT) {
      frames += 1;
      if (ts - lastT >= 1000) {
        hz = Math.round(frames * 1000 / (ts - lastT));
        frames = 0; lastT = ts;
        if (panelOpen) refreshInfoUI();
      }
    } else lastT = ts;

    if (!V.canvas || V.failed) return;
    const v = V.video;
    const on = !!st.upscale;
    V.canvas.style.display = on ? 'block' : 'none';
    if (!on || !V.gl || !v) return;
    if (v.readyState >= 2 && v.videoWidth) {
      if (!v.requestVideoFrameCallback) {
        if (v.currentTime !== V.lastTime) { V.lastTime = v.currentTime; V.newFrame = true; }
      }
      drawFrame(v);
    } else if (sizeCanvas()) {
      const gl = V.gl;
      gl.bindFramebuffer(gl.FRAMEBUFFER, null);
      gl.viewport(0, 0, V.canvas.width, V.canvas.height);
      gl.clearColor(0, 0, 0, 1); gl.clear(gl.COLOR_BUFFER_BIT);
    }
  }

  /* ===================================================== 面板与状态 */
  function fmtInfo() {
    let vtxt = '—', atxt = '—';
    if (info && info.ok !== false) {
      if (info.video) {
        const v = info.video;
        vtxt = v.width + '×' + v.height + ' · ' + (v.fps ? (v.fps % 1 ? v.fps.toFixed(2) : v.fps) : '?') + ' fps · ' + (v.codec || '?').toUpperCase();
      } else if (info.audio) vtxt = '纯音频';
      if (info.audio) {
        const a = info.audio;
        atxt = (a.codec || '?').toUpperCase() + ' · ' + (a.channels || '?') + ' · ' + (a.sampleRate || '?') + ' Hz · ' + (a.bitrateKbps || '?') + ' kbps';
        if (a.surround) atxt += '（多声道源）';
      }
    } else if (info && info.error) {
      vtxt = info.error;
    }
    return { vtxt, atxt };
  }

  function refreshInfoUI() {
    if (!built) return;
    const f = fmtInfo();
    const src = $('#fxSrc'), disp = $('#fxDisplay'), out = $('#fxOut'), ainfo = $('#fxAudioInfo');
    if (src) src.textContent = (cur.node ? cur.node.name : '未选择文件') + (f.vtxt !== '—' ? ' · ' + f.vtxt : '');
    if (out) out.textContent = (V.canvas && st.upscale && !V.failed) ? ('输出 ' + V.canvas.width + '×' + V.canvas.height) : (V.failed ? 'WebGL 不可用' : '关闭');
    if (disp) {
      const srcFps = info && info.video && info.video.fps ? ('；源 ' + info.video.fps.toFixed(info.video.fps % 1 ? 2 : 0) + ' fps') : '';
      disp.textContent = '显示器约 ' + (hz || '?') + ' Hz（渲染跟随刷新率' + srcFps + '）' + (st.smooth ? ' · 帧间平滑已开' : '');
    }
    if (ainfo) ainfo.textContent = (f.atxt !== '—') ? f.atxt : '—';
  }

  function syncUI() {
    const map = { fxUpscale: 'upscale', fxSmooth: 'smooth', fxAudio: 'audio', fxDialog: 'dialog', fxSurround: 'surround', fxLoud: 'loud' };
    Object.keys(map).forEach(id => { const el = $('#' + id); if (el) el.checked = !!st[map[id]]; });
    const sh = $('#fxSharp');
    if (sh) sh.value = st.sharp;
    const sv = $('#fxSharpVal'); if (sv) sv.textContent = String(st.sharp);
  }

  function applyAll() {
    if (st.upscale) {
      ensureCanvas(); setupGL();
      if (V.video) { V.hasFrame = false; V.newFrame = true; }
    }
    applyAudio();
    syncUI();
    refreshInfoUI();
  }

  function buildUI() {
    if (built) return;
    built = true;
    const nowbar = $('.nowbar');
    if (nowbar && !$('#fxBtn')) {
      const btn = document.createElement('button');
      btn.id = 'fxBtn'; btn.className = 'btn tiny ghost'; btn.type = 'button';
      btn.title = '画质与音效增强（4K 渲染 / 对白 / 环绕 / 响度）';
      btn.textContent = '✦ 画质/音效';
      const cin = $('#cinemaBtn');
      if (cin) nowbar.insertBefore(btn, cin); else nowbar.appendChild(btn);
    }
    if ($('#fxPanel')) return;
    const panel = document.createElement('div');
    panel.id = 'fxPanel'; panel.className = 'fx-panel'; panel.hidden = true;
    panel.innerHTML = [
      '<div class="fx-head"><span class="fx-title">画质与音效</span><span class="fx-src" id="fxSrc">—</span><button class="fx-x" id="fxClose" type="button" title="关闭">×</button></div>',
      '<div class="fx-sec">',
      '  <div class="fx-sec-t"><span>视频渲染</span><span class="fx-out" id="fxOut">—</span></div>',
      '  <label class="fx-row"><input type="checkbox" id="fxUpscale"><span class="fx-sw">4K 超清渲染<em>WebGL 锐化 + 最高 3840×2160 升采样输出</em></span></label>',
      '  <label class="fx-row fx-indent"><span>锐化</span><input type="range" id="fxSharp" min="0" max="100" step="5"><span class="fx-val" id="fxSharpVal">55</span></label>',
      '  <label class="fx-row"><input type="checkbox" id="fxSmooth"><span class="fx-sw">动态平滑<em>帧间融合，减轻 25fps 顿挫感（轻微拖影）</em></span></label>',
      '  <div class="fx-meta" id="fxDisplay">—</div>',
      '</div>',
      '<div class="fx-sec">',
      '  <div class="fx-sec-t"><span>音效</span><span class="fx-out" id="fxAudioInfo">—</span></div>',
      '  <label class="fx-row"><input type="checkbox" id="fxAudio"><span class="fx-sw">影院音效增强<em>对白 + 环绕 + 响度三段处理</em></span></label>',
      '  <label class="fx-row fx-indent"><input type="checkbox" id="fxDialog"><span>对白增强（2.6kHz +4.5dB）</span></label>',
      '  <label class="fx-row fx-indent"><input type="checkbox" id="fxSurround"><span>空间环绕（虚拟全景声：立体声加宽 + 混响）</span></label>',
      '  <label class="fx-row fx-indent"><input type="checkbox" id="fxLoud"><span>响度均衡（压缩动态范围）</span></label>',
      '  <div class="fx-meta">真实杜比全景声需要 Atmos 片源与认证设备；这里是浏览器端的虚拟环绕增强。</div>',
      '</div>',
      '<div class="fx-note">提示：4K 为渲染升采样（不增加源细节）；帧率跟随显示器刷新率，源片帧率不变。</div>',
    ].join('');
    document.body.appendChild(panel);

    const sync = () => { syncUI(); refreshInfoUI(); };
    const togglePanel = (open) => {
      panel.hidden = !open;
      panelOpen = open;
      if (open) { refreshInfoUI(); }
    };
    $('#fxBtn').addEventListener('click', () => togglePanel(panel.hidden));
    $('#fxClose').addEventListener('click', () => togglePanel(false));
    document.addEventListener('pointerdown', (e) => {
      if (panel.hidden) return;
      const t = e.target;
      if (t && t.closest && (t.closest('#fxPanel') || t.closest('#fxBtn'))) return;
      togglePanel(false);
    });

    const bindChk = (id, key) => {
      const el = $('#' + id); if (!el) return;
      el.checked = !!st[key];
      el.addEventListener('change', () => { st[key] = el.checked; save(); applyAll(); });
    };
    bindChk('fxUpscale', 'upscale');
    bindChk('fxSmooth', 'smooth');
    bindChk('fxAudio', 'audio');
    bindChk('fxDialog', 'dialog');
    bindChk('fxSurround', 'surround');
    bindChk('fxLoud', 'loud');

    const sh = $('#fxSharp');
    sh.value = st.sharp;
    sh.addEventListener('input', () => {
      st.sharp = Number(sh.value); save();
      const sv = $('#fxSharpVal'); if (sv) sv.textContent = String(st.sharp);
    });
    sync();
  }

  async function loadInfo(node) {
    info = null; refreshInfoUI();
    if (!node || !node.path) return;
    try {
      const r = await fetch('/api/media-info?path=' + encodeURIComponent(node.path));
      const d = await r.json();
      if (cur.node === node) { info = d; refreshInfoUI(); }
    } catch (e) {}
  }

  function init() {
    buildUI();
    if (!V.gl && !V.failed) { ensureCanvas(); setupGL(); }
    bindVideo();
    if (!rafId) rafId = requestAnimationFrame(loop);
    syncUI();
    refreshInfoUI();
  }

  function onOpen(kind, node) {
    init();
    cur = { kind: kind, node: node };
    if (kind === 'video') {
      ensureCanvas(); if (!V.gl) setupGL(); bindVideo();
      V.hasFrame = false; V.newFrame = true;
      if (st.upscale) V.canvas && (V.canvas.style.display = 'block');
    }
    if (kind === 'audio' && st.audio) setTimeout(applyAudio, 80);
    refreshInfoUI();
    loadInfo(node);
  }

  /* 用户手势后恢复 AudioContext（浏览器自动播放策略） */
  document.addEventListener('play', (e) => {
    const el = e.target;
    if (!el || (el.tagName !== 'VIDEO' && el.tagName !== 'AUDIO')) return;
    const inView = (el.closest && (el.closest('#viewVideo') || el.closest('#aplayer')));
    if (!inView && el !== appMediaEl()) return;
    if (st.audio) { ensureChain(el); resumeCtx(); }
  }, true);
  ['pointerdown', 'keydown'].forEach(ev => document.addEventListener(ev, () => {
    if (st.audio) resumeCtx();
  }, true));

  window.MTDL_FX = {
    init, onOpen, state: st,
    debug: () => ({ chains: A.list.length, ctx: A.ctx ? A.ctx.state : 'none', hz: hz, canvas: V.canvas ? [V.canvas.width, V.canvas.height] : null, failed: V.failed }),
  };
})();
