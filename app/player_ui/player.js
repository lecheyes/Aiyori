/* Aiyori — Player Web Local de Estudo. JS puro, sem build.
 * Linha de cima = tradução (auxílio), linha de baixo = original (estudo, palavras clicáveis).
 * Dados do servidor entram sempre por textContent (nunca innerHTML). */
(() => {
  'use strict';

  const sid = decodeURIComponent(location.pathname.split('/').filter(Boolean)[1] || '');
  const api = (p) => `/player/api/${encodeURIComponent(sid)}/${p}`;
  const $ = (id) => document.getElementById(id);
  const stage = $('stage'), video = $('video'), subsEl = $('subs'), pop = $('pop');
  const TTS_LANG = { 'pt-BR': 'pt-BR', en: 'en-US', es: 'es-ES', ja: 'ja-JP', fr: 'fr-FR', de: 'de-DE',
    it: 'it-IT', ko: 'ko-KR', 'zh-CN': 'zh-CN', ru: 'ru-RU' };

  let S = {};            // textos da interface (pl_*), no idioma do app
  let meta = null;
  let token = '';
  let cues = [];
  let rendered = '';
  let lastT = 0;
  let lastActive = [];
  let popState = null;   // {word, cue, wasPlaying, ctrl, data}

  // ------------------------------------------------------------ preferências (por navegador; falha = padrão)
  const DEF = { showAid: true, blurAid: false, autoPause: false, invert: false };
  const prefs = (() => {
    try { return { ...DEF, ...JSON.parse(localStorage.getItem('aiyori-player') || '{}') }; } catch { return { ...DEF }; }
  })();
  const savePrefs = () => { try { localStorage.setItem('aiyori-player', JSON.stringify(prefs)); } catch { /* sem storage */ } };

  const L = (k, vars) => {
    let s = S[k] || k;
    if (vars) for (const [a, b] of Object.entries(vars)) s = s.split(`{${a}}`).join(String(b));
    return s;
  };

  function toast(msg) {
    const t = $('toast');
    t.textContent = msg;
    t.classList.add('show');
    clearTimeout(toast.h);
    toast.h = setTimeout(() => t.classList.remove('show'), 1600);
  }

  function headers(json) {
    const h = {};
    if (json) h['Content-Type'] = 'application/json';
    if (token) h['X-Aiyori-Token'] = token;
    return h;
  }

  // ------------------------------------------------------------ preparo / metadados
  async function loadMeta() {
    const r = await fetch(api('meta'), { cache: 'no-store' });
    if (!r.ok) throw new Error(`HTTP ${r.status}`);
    return r.json();
  }

  function applyStrings() {
    document.querySelectorAll('[data-l]').forEach((el) => { el.textContent = L(el.dataset.l); });
    $('menuTitle').textContent = L('pl_settings');
    $('menuBtn').title = L('pl_settings');
    $('fsBtn').title = L('pl_fullscreen') + ' (Alt+F)';
    $('popClose').title = L('pl_close');
    $('popListen').textContent = '🔊 ' + L('pl_listen');
    $('popSave').textContent = '★ ' + L('pl_save');
  }

  function showStatus(text, pct, error) {
    const st = $('status');
    st.hidden = false;
    st.classList.toggle('err', !!error);
    $('statusText').textContent = text;
    $('statusBar').style.width = `${Math.round((pct || 0) * 100)}%`;
  }

  async function boot() {
    try {
      meta = await loadMeta();
    } catch (e) {
      showStatus(`404 — ${e.message}`, 0, true);
      return;
    }
    S = meta.strings || {};
    token = meta.token || '';
    document.documentElement.lang = meta.source_lang || 'en';
    document.title = `${meta.title} · Aiyori`;
    $('title').textContent = meta.title;
    applyStrings();
    syncPrefsUI();
    try {
      const r = await fetch(api('cues'), { cache: 'no-store' });
      cues = (await r.json()).cues || [];
    } catch { cues = []; }
    if (!cues.length) toast(L('pl_no_cues'));
    waitReady();
  }

  async function waitReady() {
    for (;;) {
      if (meta.status === 'ready') {
        $('status').hidden = true;
        video.src = api('video');
        requestAnimationFrame(tick);
        return;
      }
      if (meta.status === 'error') {
        showStatus(L('pl_error', { err: meta.error || '?' }), 0, true);
        return;
      }
      const pct = Math.round((meta.progress || 0) * 100);
      const base = meta.mode === 'transcode' ? L('pl_transcoding') : L('pl_preparing');
      showStatus(pct > 0 ? `${base} ${L('pl_preparing_pct', { pct })}` : base, meta.progress);
      await new Promise((r) => setTimeout(r, 1000));
      try { meta = { ...meta, ...(await loadMeta()) }; } catch { /* tenta de novo */ }
    }
  }

  // ------------------------------------------------------------ cues ativas
  function lastStartIndex(t) {   // último índice com start <= t (cues ordenadas)
    let lo = 0, hi = cues.length - 1, ans = -1;
    while (lo <= hi) {
      const mid = (lo + hi) >> 1;
      if (cues[mid].start <= t) { ans = mid; lo = mid + 1; } else hi = mid - 1;
    }
    return ans;
  }

  function activeAt(t) {
    const out = [];
    for (let i = lastStartIndex(t); i >= 0 && out.length < 6; i--) {
      const c = cues[i];
      if (c.end > t) out.unshift(c);
      if (t - c.start > 60) break;
    }
    return out.slice(-2);   // no máximo 2 blocos (os mais recentes)
  }

  function tokens(text, lang) {
    if (window.Intl && Intl.Segmenter) {
      try {
        const seg = new Intl.Segmenter(lang || undefined, { granularity: 'word' });
        return Array.from(seg.segment(text), (s) => ({ t: s.segment, w: !!s.isWordLike }));
      } catch { /* idioma não suportado → regex */ }
    }
    return text.split(/([\p{L}\p{N}][\p{L}\p{N}'’-]*)/u).filter(Boolean)
      .map((t) => ({ t, w: /^[\p{L}\p{N}]/u.test(t) }));
  }

  function lineNodes(parent, text, clickable, cue) {
    text.split('\n').forEach((line, i) => {
      if (i) parent.appendChild(document.createElement('br'));
      if (!clickable) { parent.appendChild(document.createTextNode(line)); return; }
      for (const tk of tokens(line, meta.source_lang)) {
        if (!tk.w) { parent.appendChild(document.createTextNode(tk.t)); continue; }
        const span = document.createElement('span');
        span.className = 'w';
        span.textContent = tk.t;
        span.addEventListener('click', (e) => { e.stopPropagation(); openWord(tk.t, cue, span); });
        parent.appendChild(span);
      }
    });
  }

  function render(active) {
    const key = active.map((c) => c.id).join(',');
    if (key === rendered) return;
    rendered = key;
    subsEl.textContent = '';
    for (const c of active) {
      const box = document.createElement('div');
      box.className = 'cue';
      box.dataset.cueId = c.id;
      const aid = document.createElement('div');
      aid.className = 'aid';
      aid.lang = meta.target_lang || '';
      lineNodes(aid, c.translated || '', false);
      const study = document.createElement('div');
      study.className = 'study';
      study.lang = meta.source_lang || '';
      lineNodes(study, c.original || '', true, c);
      box.append(aid, study);
      subsEl.appendChild(box);
    }
  }

  function tick() {
    const t = video.currentTime;
    const active = activeAt(t);
    if (prefs.autoPause && !video.paused && !video.seeking && !popState) {
      for (const c of lastActive) {
        const edge = c.end - 0.05;
        if (lastT < edge && t >= edge && t - lastT < 1) { video.pause(); toast('⏸'); break; }
      }
    }
    lastT = t;
    lastActive = active;
    render(active);
    requestAnimationFrame(tick);
  }

  video.addEventListener('seeked', () => { lastT = video.currentTime; lastActive = activeAt(lastT); });

  // ------------------------------------------------------------ navegação entre falas
  function seekTo(c, play = true) {
    if (!c) return;
    video.currentTime = c.start + 0.001;
    lastT = c.start;
    lastActive = [];
    if (play) video.play().catch(() => {});
  }

  function step(dir) {
    if (!cues.length) return;
    const t = video.currentTime;
    const i = lastStartIndex(t + 0.05);
    const inside = i >= 0 && cues[i].end > t;
    if (dir < 0) seekTo(cues[Math.max(0, inside ? i - 1 : i)]);
    else seekTo(cues[Math.min(cues.length - 1, i + 1)]);
  }

  function repeat() {
    const t = video.currentTime;
    const act = activeAt(t);
    seekTo(act.length ? act[act.length - 1] : cues[Math.max(0, lastStartIndex(t))]);
  }

  // ------------------------------------------------------------ preferências da legenda
  function syncPrefsUI() {
    subsEl.classList.toggle('no-aid', !prefs.showAid);
    subsEl.classList.toggle('blur-aid', prefs.blurAid);
    subsEl.classList.toggle('inverted', prefs.invert);
    $('optAid').checked = prefs.showAid;
    $('optBlur').checked = prefs.blurAid;
    $('optPause').checked = prefs.autoPause;
    $('optInvert').checked = prefs.invert;
  }

  function setPref(k, v, label) {
    prefs[k] = v;
    savePrefs();
    syncPrefsUI();
    if (label) toast(`${L(label)}: ${v ? '✔' : '✕'}`);
  }

  [['optAid', 'showAid'], ['optBlur', 'blurAid'], ['optPause', 'autoPause'], ['optInvert', 'invert']].forEach(([id, k]) => {
    $(id).addEventListener('change', (e) => setPref(k, e.target.checked));
  });

  // ------------------------------------------------------------ card da palavra (/explain, TTS, Caderno)
  function placePop(anchor) {
    const sr = stage.getBoundingClientRect();
    const ar = anchor.getBoundingClientRect();
    pop.hidden = false;
    const pw = pop.offsetWidth, ph = pop.offsetHeight;
    let left = ar.left - sr.left + ar.width / 2 - pw / 2;
    left = Math.max(12, Math.min(left, sr.width - pw - 12));
    let top = ar.top - sr.top - ph - 14;
    if (top < 12) top = Math.min(ar.bottom - sr.top + 14, sr.height - ph - 12);
    pop.style.left = `${left}px`;
    pop.style.top = `${Math.max(12, top)}px`;
  }

  function setPopText(id, text) {
    const el = $(id);
    el.textContent = text || '';
    el.hidden = !text;
  }

  async function openWord(word, cue, anchor) {
    const wasPlaying = popState ? popState.wasPlaying : !video.paused;
    if (popState && popState.ctrl) popState.ctrl.abort();
    document.querySelectorAll('.w.on').forEach((el) => el.classList.remove('on'));
    anchor.classList.add('on');
    video.pause();
    const ctrl = new AbortController();
    popState = { word, cue, wasPlaying, ctrl, data: null, anchor };
    $('popWord').textContent = word;
    $('popMain').textContent = L('pl_explaining');
    ['popLiteral', 'popNote'].forEach((id) => setPopText(id, ''));
    $('popExample').hidden = true;
    $('popSave').disabled = false;
    $('popSave').textContent = '★ ' + L('pl_save');
    pop.classList.add('loading');
    placePop(anchor);
    try {
      const r = await fetch('/explain', {
        method: 'POST', headers: headers(true), signal: ctrl.signal,
        body: JSON.stringify({ word, sentence: cue.original, translation: cue.translated, source: meta.source_lang,
          target: meta.target_lang, study_lang: meta.source_lang, support_lang: meta.target_lang }),
      });
      const data = await r.json().catch(() => ({}));
      if (!r.ok) throw new Error(data.detail || `HTTP ${r.status}`);
      if (!popState || popState.ctrl !== ctrl) return;
      popState.data = data;
      $('popMain').textContent = data.traducao || '—';
      setPopText('popLiteral', data.literal && data.literal !== data.traducao ? `${L('pl_literal')}: ${data.literal}` : '');
      setPopText('popNote', data.nota || '');
      if (data.exemplo) {
        $('popEx').textContent = data.exemplo;
        $('popExTr').textContent = data.exemplo_traducao || '';
        $('popExample').hidden = false;
      }
    } catch (e) {
      if (e.name === 'AbortError') return;
      $('popMain').textContent = L('pl_error', { err: e.message });
    } finally {
      pop.classList.remove('loading');
      if (popState && popState.ctrl === ctrl) placePop(anchor);
    }
  }

  function closePop(resume = true) {
    if (!popState) return;
    const { wasPlaying, ctrl } = popState;
    if (ctrl) ctrl.abort();
    popState = null;
    pop.hidden = true;
    document.querySelectorAll('.w.on').forEach((el) => el.classList.remove('on'));
    if (window.speechSynthesis) speechSynthesis.cancel();
    if (resume && wasPlaying) video.play().catch(() => {});
  }

  function speak(text, lang) {
    if (!('speechSynthesis' in window) || !window.SpeechSynthesisUtterance) { toast(L('pl_no_tts')); return; }
    try {
      speechSynthesis.cancel();
      const u = new SpeechSynthesisUtterance(text);
      u.lang = TTS_LANG[lang] || lang || 'en-US';
      const prefix = u.lang.slice(0, 2).toLowerCase();
      const voices = speechSynthesis.getVoices();
      const v = voices.find((x) => x.lang === u.lang) || voices.find((x) => x.lang.toLowerCase().startsWith(prefix));
      if (v) u.voice = v;
      else if (voices.length) toast(L('pl_no_tts'));
      u.rate = 0.9;
      u.onerror = () => toast(L('pl_no_tts'));
      speechSynthesis.speak(u);
    } catch { toast(L('pl_no_tts')); }
  }

  const fmtTime = (s) => `${Math.floor(s / 60)}:${String(Math.floor(s % 60)).padStart(2, '0')}`;

  async function saveVocab() {
    if (!popState) return;
    const { word, cue, data } = popState;
    const d = data || {};
    const item = { termo: word, frase: cue.original, traducao: d.traducao || '', traducao_frase: cue.translated,
      nota: d.nota || '', literal: d.literal || '', exemplo: d.exemplo || '', exemplo_traducao: d.exemplo_traducao || '',
      pronunciacao: d.pronunciacao || '', idioma_origem: meta.source_lang, idioma_destino: meta.target_lang,
      fonte: 'player', titulo: meta.title, tempo: fmtTime(cue.start) };
    const btn = $('popSave');
    btn.disabled = true;
    try {
      const r = await fetch('/vocab/save', { method: 'POST', headers: headers(true), body: JSON.stringify(item) });
      if (!r.ok) throw new Error((await r.json().catch(() => ({}))).detail || `HTTP ${r.status}`);
      btn.textContent = '✔ ' + L('pl_saved');
    } catch (e) {
      btn.disabled = false;
      toast(L('pl_error', { err: e.message }));
    }
  }

  $('popClose').addEventListener('click', () => closePop());
  $('popListen').addEventListener('click', () => popState && speak(popState.word, meta.source_lang));
  $('popSave').addEventListener('click', saveVocab);
  pop.addEventListener('click', (e) => e.stopPropagation());
  if (!('speechSynthesis' in window)) { $('popListen').disabled = true; $('popListen').title = L('pl_no_tts'); }

  // ------------------------------------------------------------ menu, tela cheia, ociosidade
  const menu = $('menu');
  $('menuBtn').addEventListener('click', (e) => {
    e.stopPropagation();
    menu.hidden = !menu.hidden;
    $('menuBtn').setAttribute('aria-expanded', String(!menu.hidden));
  });
  menu.addEventListener('click', (e) => e.stopPropagation());
  stage.addEventListener('click', (e) => {
    if (!menu.hidden) { menu.hidden = true; $('menuBtn').setAttribute('aria-expanded', 'false'); }
    if (popState && !pop.contains(e.target)) closePop();
  });

  function toggleFullscreen() {
    if (document.fullscreenElement) document.exitFullscreen().catch(() => {});
    else stage.requestFullscreen().catch(() => {});
  }
  $('fsBtn').addEventListener('click', (e) => { e.stopPropagation(); toggleFullscreen(); });
  video.addEventListener('dblclick', (e) => { e.preventDefault(); toggleFullscreen(); });

  let idleTimer = 0;
  const wake = () => {
    stage.classList.remove('idle');
    clearTimeout(idleTimer);
    idleTimer = setTimeout(() => { if (!video.paused && menu.hidden && !popState) stage.classList.add('idle'); }, 2500);
  };
  stage.addEventListener('mousemove', wake);
  video.addEventListener('pause', wake);

  // ------------------------------------------------------------ atalhos (sempre com Alt)
  window.addEventListener('keydown', (e) => {
    if (e.key === 'Escape') { if (popState) { closePop(); e.preventDefault(); } else if (!menu.hidden) menu.hidden = true; return; }
    if (!e.altKey || e.ctrlKey || e.metaKey) return;
    const actions = {
      ArrowLeft: () => step(-1),
      ArrowRight: () => step(1),
      KeyR: repeat,
      KeyP: () => setPref('autoPause', !prefs.autoPause, 'pl_autopause'),
      KeyS: () => setPref('showAid', !prefs.showAid, 'pl_show_aid'),
      KeyB: () => setPref('blurAid', !prefs.blurAid, 'pl_blur_aid'),
      KeyF: toggleFullscreen,
    };
    const fn = actions[e.code];
    if (!fn) return;
    e.preventDefault();
    e.stopPropagation();
    if (popState && (e.code === 'ArrowLeft' || e.code === 'ArrowRight' || e.code === 'KeyR')) closePop(false);
    fn();
  }, true);

  boot();
})();
