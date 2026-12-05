// Roda no MUNDO PRINCIPAL da página (world: MAIN) em document_start, em todos os frames.
// Captura legendas por 3 caminhos e repassa ao content.js via window.postMessage({type:'ANIME_SUB_CAPTURED'}):
//   1. fetch/XHR de arquivos .ass/.ssa/.vtt/.srt (detectados pela URL, content-type ou conteúdo);
//   2. JSON da API de playback da Crunchyroll (cr-play-service / /play / /streams) → baixa as URLs de "subtitles"/"captions";
//   3. PerformanceObserver('resource', buffered) — ligado só quando há <video>/player relevante (arquivos baixados antes deste script).
// (O que o Web Worker do JASSUB baixa é capturado no background.js via chrome.webRequest.)
(() => {
  if (window.__taInterceptorInstalled) return;
  window.__taInterceptorInstalled = true;

  const SUB_URL_RE = /\.(vtt|webvtt|ass|ssa|srt|ttml2?|dfxp)(\?|#|$)/i; // .ttml2/.dfxp = Prime Video
  const CT_RE = /(text\/vtt|x-ssa|x-ass|subrip|text\/x-srt|ttml|dfxp)/i;
  // Netflix: legendas TTML/DFXP vêm de *.nflxvideo.net sem extensão no caminho
  const NETFLIX_HOST_RE = /(^|\.)nflxvideo\.net$/i;
  const XML_CT_RE = /xml|ttml|text\/plain/i;
  const PLAY_API_RE = /\/play(\b|\/|\?|$)|\/streams(\b|\/|\?|$)|crunchyrollsvc\.com/i;
  const LANG_PRIORITY = ['pt-BR', 'en-US', 'en', 'es-419', 'es'];
  const MAX_SIZE = 8 * 1024 * 1024;

  const origFetch = window.fetch;

  // ---------- navegação SPA: history.pushState/replaceState só são interceptáveis no mundo MAIN ----------
  // O content.js (mundo isolado) escuta TA_ROUTE para desmontar o overlay ao sair do vídeo.
  try {
    for (const name of ['pushState', 'replaceState']) {
      const orig = history[name];
      if (typeof orig !== 'function') continue;
      history[name] = function (...args) {
        const r = orig.apply(this, args);
        try { window.postMessage({ type: 'TA_ROUTE', via: name }, '*'); } catch (_) { /* ignora */ }
        return r;
      };
    }
  } catch (_) { /* ignora */ }

  // ---------- Crunchyroll: legenda GRAVADA no vídeo (hardsub) ----------
  // O player novo (Bitmovin) toca hardSubs[<idioma>].url = vídeo com a legenda queimada nos pixels (sem DOM/canvas/track).
  // Com "Ocultar legenda nativa" ligado e tradução Aiyori pronta para o episódio, trocamos essas URLs pela versão
  // limpa que a própria API devolve (data.url = hardSubs.none). Preferência gravada pelo content.js em localStorage['aiyori-cr'].
  const CR_PLAY_RE = /\/playback\/v\d+\/([A-Z0-9]+)\/[^?#]*\/play(\?|#|$)/i;
  const CR_MPD_RE = /\/playback\/v\d+\/manifest\/([A-Z0-9]+)\/[^?#]*\/([a-z]{2,6})\/cenc\/dash\/manifest\.mpd/i;
  const isCrunchyroll = /(^|\.)crunchyroll\.com$/.test(location.hostname);
  let crLast = null; // {id, variant, rewritten}
  let crRewritten = false;

  function crPageId() {
    const m = location.pathname.match(/\/watch\/([A-Z0-9]+)/i);
    return m ? m[1].toUpperCase() : '';
  }

  function crWantClean(playId) {
    try {
      const pref = JSON.parse(localStorage.getItem('aiyori-cr') || '{}');
      const ids = pref.ids || [];
      return !!pref.on && (ids.includes(crPageId()) || ids.includes(String(playId || '').toUpperCase()));
    } catch (_) { return false; }
  }

  function crPatchPlay(data, playId) {
    crRewritten = false;
    if (!data || typeof data !== 'object' || !data.hardSubs || typeof data.url !== 'string' || !data.url) return data;
    if (!crWantClean(playId)) return data;
    for (const k of Object.keys(data.hardSubs)) {
      const h = data.hardSubs[k];
      if (h && typeof h.url === 'string' && h.url !== data.url) { h.url = data.url; crRewritten = true; }
    }
    return data;
  }

  function crReportManifest(url) {
    const m = String(url || '').match(CR_MPD_RE);
    if (!m) return;
    crLast = { id: crPageId() || m[1].toUpperCase(), variant: m[2].toLowerCase(), rewritten: crRewritten };
    window.postMessage({ type: 'TA_CR_STREAM', ...crLast }, '*');
  }

  if (isCrunchyroll) {
    window.addEventListener('message', (e) => {
      if (e.source === window && e.data && e.data.type === 'TA_CR_STREAM_REQUEST' && crLast) {
        window.postMessage({ type: 'TA_CR_STREAM', ...crLast }, '*');
      }
    });
  }
  const captured = []; // para reenviar ao content.js (que roda em document_idle)
  const seenUrls = new Set();
  const MAX_SEEN_URLS = 500;
  function rememberUrl(key) {
    seenUrls.add(key);
    // Set mantém a ordem de inserção: descarta as mais antigas ao passar do limite
    while (seenUrls.size > MAX_SEEN_URLS) seenUrls.delete(seenUrls.values().next().value);
  }

  function looksLikeSubtitle(text) {
    if (!text || typeof text !== 'string') return false;
    const head = text.slice(0, 5000).replace(/^﻿/, '');
    return (
      /\[Script Info\]|\[V4\+? Styles\]|^Dialogue:/m.test(head) ||
      /<tt[\s>]|http:\/\/www\.w3\.org\/ns\/ttml/.test(head) || // TTML / DFXP (Netflix, Prime Video)
      head.trimStart().startsWith('WEBVTT') ||
      (/^\s*\{/.test(head) && /"events"\s*:/.test(head)) || // YouTube json3
      /<timedtext[\s>]|<transcript[\s>]/.test(head) || // YouTube srv1/srv2/srv3
      /^\s*\d+\s*\r?\n\s*\d{1,2}:\d{2}:\d{2}[,.]\d{1,3}\s*-->/.test(head)
    );
  }

  function emit(url, body, lang, source) {
    try {
      if (!looksLikeSubtitle(body) || body.length > MAX_SIZE) return;
      const msg = { type: 'ANIME_SUB_CAPTURED', url: String(url), body, lang: lang || '', source: source || '', at: Date.now() };
      const i = captured.findIndex((c) => c.url === msg.url);
      if (i >= 0) captured.splice(i, 1);
      captured.push(msg);
      if (captured.length > 10) captured.shift();
      window.postMessage(msg, '*');
    } catch (_) { /* ignora */ }
  }

  function pathOf(url) {
    try { return new URL(url, location.href).pathname; } catch (_) { return String(url || ''); }
  }

  function hostOf(url) {
    try { return new URL(url, location.href).hostname; } catch (_) { return ''; }
  }

  function isSubUrl(url, contentType) {
    const ct = String(contentType || '');
    if (SUB_URL_RE.test(pathOf(url)) || CT_RE.test(ct)) return true;
    // YouTube: /api/timedtext?fmt=json3|srv3|vtt (a resposta json3 vem como application/json)
    if (/\/api\/timedtext/.test(pathOf(url))) return true;
    // Netflix: texto/XML vindo do CDN (segmentos de vídeo são video/* ou octet-stream e ficam de fora)
    return NETFLIX_HOST_RE.test(hostOf(url)) && XML_CT_RE.test(ct);
  }

  async function fetchSub(url, lang, source) {
    const key = String(url).split('#')[0];
    if (seenUrls.has(key)) return;
    rememberUrl(key);
    try {
      const resp = await origFetch.call(window, url, { credentials: 'omit' });
      if (!resp.ok) { seenUrls.delete(key); return; }
      emit(url, await resp.text(), lang, source);
    } catch (_) {
      seenUrls.delete(key);
    }
  }

  // ---------- 2. JSON da API de playback ----------
  function collectSubs(node, out, depth = 0) {
    if (!node || typeof node !== 'object' || depth > 6) return;
    for (const key of ['subtitles', 'captions', 'closed_captions']) {
      const group = node[key];
      if (!group || typeof group !== 'object') continue;
      const entries = Array.isArray(group) ? group.map((v) => [v && (v.language || v.locale), v]) : Object.entries(group);
      for (const [langKey, v] of entries) {
        if (v && typeof v === 'object' && typeof v.url === 'string' && v.url) {
          out.push({ lang: v.language || v.locale || langKey || '', url: v.url, format: v.format || '' });
        }
      }
    }
    for (const v of Object.values(node)) {
      if (v && typeof v === 'object') collectSubs(v, out, depth + 1);
    }
  }

  function handlePlayJson(data) {
    const subs = [];
    collectSubs(data, subs);
    if (!subs.length) return;
    // Prioridade: pt-BR (legenda oficial, dispensa tradução) e depois a melhor fonte para traduzir
    const byLang = (l) => subs.find((s) => String(s.lang).toLowerCase() === l.toLowerCase());
    const chosen = [];
    const pt = byLang('pt-BR');
    if (pt) chosen.push(pt);
    const source = LANG_PRIORITY.slice(1).map(byLang).find(Boolean) || (pt ? null : subs[0]);
    if (source) chosen.push(source);
    for (const s of chosen) fetchSub(s.url, s.lang, 'play-api');
  }

  function maybePlayApi(url, contentType, getJson) {
    if (!PLAY_API_RE.test(String(url)) || !/json/i.test(String(contentType || ''))) return;
    getJson().then(handlePlayJson).catch(() => {});
  }

  // ---------- 1. fetch ----------
  if (typeof origFetch === 'function') {
    window.fetch = function (...args) {
      let p = origFetch.apply(this, args);
      try {
        const req = args[0];
        const reqUrl = typeof req === 'string' ? req : (req && req.url) || '';
        if (isCrunchyroll) {
          const pm = String(reqUrl).match(CR_PLAY_RE);
          if (pm) {
            p = p.then(async (resp) => {
              try {
                if (!resp.ok || !crWantClean(pm[1])) { crRewritten = false; return resp; }
                const data = crPatchPlay(await resp.clone().json(), pm[1]);
                if (!crRewritten) return resp;
                return new Response(JSON.stringify(data), { status: resp.status, statusText: resp.statusText, headers: resp.headers });
              } catch (_) { return resp; }
            });
          }
          crReportManifest(reqUrl);
        }
        p.then((resp) => {
          try {
            if (!resp.ok) return;
            const url = resp.url || reqUrl;
            const ct = resp.headers && resp.headers.get('content-type');
            if (isSubUrl(url, ct)) {
              resp.clone().text().then((t) => emit(url, t, '', 'fetch')).catch(() => {});
            } else {
              maybePlayApi(url, ct, () => resp.clone().json());
            }
          } catch (_) { /* ignora */ }
        }).catch(() => {});
      } catch (_) { /* ignora */ }
      return p;
    };
  }

  // ---------- 1. XMLHttpRequest ----------
  const XHR = window.XMLHttpRequest;
  if (XHR) {
    const origOpen = XHR.prototype.open;
    const origSend = XHR.prototype.send;
    XHR.prototype.open = function (method, url, ...rest) {
      this.__taUrl = url;
      if (isCrunchyroll) crReportManifest(url);
      return origOpen.call(this, method, url, ...rest);
    };
    XHR.prototype.send = function (...args) {
      this.addEventListener('load', function () {
        try {
          if (this.status < 200 || this.status >= 300) return;
          const url = this.responseURL || this.__taUrl || '';
          const ct = this.getResponseHeader('content-type');
          const rt = this.responseType;
          const asText = () => {
            if (rt === '' || rt === 'text') return Promise.resolve(this.responseText);
            if (rt === 'arraybuffer' && this.response) return Promise.resolve(new TextDecoder('utf-8').decode(this.response));
            if (rt === 'blob' && this.response) return this.response.text();
            if (rt === 'json') return Promise.resolve(typeof this.response === 'string' ? this.response : JSON.stringify(this.response));
            return Promise.resolve('');
          };
          if (isSubUrl(url, ct)) {
            asText().then((t) => emit(url, t, '', 'xhr')).catch(() => {});
          } else {
            maybePlayApi(url, ct, () => (rt === 'json' ? Promise.resolve(this.response) : asText().then(JSON.parse)));
          }
        } catch (_) { /* ignora */ }
      });
      return origSend.apply(this, args);
    };
  }

  // Crunchyroll: mesma troca para a API de playback se ela vier por XMLHttpRequest
  if (XHR && isCrunchyroll) {
    for (const prop of ['response', 'responseText']) {
      const desc = Object.getOwnPropertyDescriptor(XHR.prototype, prop);
      if (!desc || !desc.get) continue;
      Object.defineProperty(XHR.prototype, prop, {
        configurable: true,
        enumerable: desc.enumerable,
        get() {
          const v = desc.get.call(this);
          try {
            const pm = String(this.__taUrl || '').match(CR_PLAY_RE);
            if (!pm || this.readyState !== 4 || !crWantClean(pm[1])) return v;
            if (this.__taPatched !== undefined) return typeof v === 'string' ? this.__taPatched : JSON.parse(this.__taPatched);
            const data = crPatchPlay(typeof v === 'string' ? JSON.parse(v) : JSON.parse(JSON.stringify(v)), pm[1]);
            this.__taPatched = JSON.stringify(data);
            return typeof v === 'string' ? this.__taPatched : data;
          } catch (_) { return v; }
        },
      });
    }
  }

  // ---------- 3. Performance API ----------
  // Sem setResourceTimingBufferSize global e sem varredura periódica: um PerformanceObserver (buffered) só fica
  // ativo enquanto há um <video> na página ou o site é um player conhecido; sem vídeo ele é desligado.
  const PLAYER_HOST_RE = /(^|\.)(youtube\.com|netflix\.com|primevideo\.com|amazon\.[a-z.]+|crunchyroll\.com)$/i;
  let perfObs = null;
  let perfIndex = 0;
  // HLS: playlist mestre com #EXT-X-MEDIA TYPE=SUBTITLES (ou playlist de legenda direta) → junta os segmentos WebVTT
  const HLS_RE = /\.m3u8(\?|#|$)/i;
  const NL_RE = /\r?\n/;
  async function hlsText(url) {
    const r = await origFetch.call(window, url, { credentials: 'omit' });
    return r.ok ? r.text() : '';
  }
  // Desloca os tempos de um segmento WebVTT (períodos após #EXT-X-DISCONTINUITY, ex.: vinheta de abertura do TED)
  function shiftVtt(text, off) {
    const fmt = (sec) => {
      const ms = Math.max(0, Math.round(sec * 1000));
      const p = (n, w = 2) => String(n).padStart(w, '0');
      return `${p(Math.floor(ms / 3600000))}:${p(Math.floor(ms / 60000) % 60)}:${p(Math.floor(ms / 1000) % 60)}.${p(ms % 1000, 3)}`;
    };
    const sec = (t) => { const a = t.replace(',', '.').split(':').map(Number); return a.length === 3 ? a[0] * 3600 + a[1] * 60 + a[2] : a[0] * 60 + a[1]; };
    return text.split(NL_RE).map((l) => (l.includes('-->') ? l.replace(/(\d{1,2}:)?\d{2}:\d{2}[.,]\d{3}/g, (m) => fmt(sec(m) + off)) : l)).join('\n');
  }
  async function hlsSubtitle(url, lang) {
    const base = new URL(url, location.href);
    const txt = await hlsText(base.href);
    // linha do tempo da playlist: WebVTT sem X-TIMESTAMP-MAP conta a partir do início do seu período (descontinuidade)
    const segs = [];
    let t = 0, dur = 0, period = 0;
    for (const l of txt.split(NL_RE)) {
      if (l.startsWith('#EXTINF:')) dur = parseFloat(l.slice(8)) || 0;
      else if (l.startsWith('#EXT-X-DISCONTINUITY') && !l.startsWith('#EXT-X-DISCONTINUITY-')) period = t;
      else if (l && !l.startsWith('#')) { segs.push({ u: new URL(l, base).href, off: period }); t += dur; dur = 0; }
      if (segs.length >= 600) break;
    }
    if (!segs.length) return;
    const parts = [];
    for (let i = 0; i < segs.length; i += 6) {
      const got = await Promise.all(segs.slice(i, i + 6).map((sg) => hlsText(sg.u)
        .then((p) => (sg.off > 0 && p && !/X-TIMESTAMP-MAP/i.test(p) ? shiftVtt(p, sg.off) : p)).catch(() => '')));
      parts.push(...got);
    }
    // só o primeiro segmento mantém o cabeçalho WEBVTT; nos demais ele é removido
    const stripHeader = (p) => { const i = p.search(/\r?\n\r?\n/); return p.trimStart().startsWith('WEBVTT') && i >= 0 ? p.slice(i) : p; };
    const body = parts.filter(Boolean).map((p, i) => (i ? stripHeader(p) : p)).join('\n\n');
    emit(base.href, body, lang, 'hls');
  }
  async function fetchHls(url) {
    const key = 'hls:' + String(url).split('#')[0];
    if (seenUrls.has(key)) return;
    rememberUrl(key);
    try {
      const base = new URL(url, location.href);
      const txt = await hlsText(base.href);
      if (!txt.startsWith('#EXTM3U')) return;
      const media = [];
      for (const line of txt.split(NL_RE)) {
        if (!/^#EXT-X-MEDIA:/.test(line) || !/TYPE=SUBTITLES/.test(line)) continue;
        const u = (line.match(/URI="([^"]+)"/) || [])[1];
        if (u) media.push({ u: new URL(u, base).href, lang: (line.match(/LANGUAGE="([^"]+)"/) || [])[1] || '' });
      }
      if (!media.length && /\.(web)?vtt(\?|\s|$)/im.test(txt)) media.push({ u: base.href, lang: '' });
      // inglês e o idioma do navegador primeiro (são as faixas que o usuário costuma ligar); no máximo 6 idiomas
      const nav = String(navigator.language || '').toLowerCase();
      const rank = (l) => {
        const c = String(l).toLowerCase().replace('_', '-');
        if (c === nav) return 0; // pt-br exato antes de pt (Portugal)
        if (c === 'en' || c.startsWith('en-')) return 1;
        return c.split('-')[0] === nav.split('-')[0] ? 2 : 9;
      };
      media.sort((a, b) => rank(a.lang) - rank(b.lang));
      for (const m of media.slice(0, 6)) await hlsSubtitle(m.u, m.lang).catch(() => {});
    } catch (_) { seenUrls.delete(key); }
  }
  function perfEntry(e) {
    try {
      if (!e) return;
      const p = pathOf(e.name);
      if (SUB_URL_RE.test(p)) fetchSub(e.name, '', 'performance');
      else if (HLS_RE.test(p)) fetchHls(e.name);
    } catch (_) { /* ignora */ }
  }
  function startPerf() {
    if (perfObs) return;
    try {
      perfObs = new PerformanceObserver((list) => list.getEntries().forEach(perfEntry));
      perfObs.observe({ type: 'resource', buffered: true });
    } catch (_) { perfObs = null; }
    scanPerformance(); // varre também o buffer atual (arquivos baixados antes de este script entrar)
  }
  function stopPerf() {
    if (!perfObs) return;
    try { perfObs.disconnect(); } catch (_) { /* ignora */ }
    perfObs = null;
  }
  function scanPerformance() { // uma varredura do buffer atual (reenvio sob demanda)
    if (!perfObs) return;
    try {
      const entries = performance.getEntriesByType('resource');
      if (entries.length < perfIndex) perfIndex = 0; // buffer foi limpo
      for (; perfIndex < entries.length; perfIndex++) perfEntry(entries[perfIndex]);
    } catch (_) { /* ignora */ }
  }
  let videoCheckTimer = null;
  function checkVideo() {
    videoCheckTimer = null;
    let has = false;
    try { has = document.getElementsByTagName('video').length > 0; } catch (_) { /* ignora */ }
    if (has || PLAYER_HOST_RE.test(location.hostname)) startPerf(); else stopPerf();
  }
  function scheduleVideoCheck() {
    if (!videoCheckTimer) videoCheckTimer = setTimeout(checkVideo, 400);
  }
  try {
    new MutationObserver(scheduleVideoCheck).observe(document, { childList: true, subtree: true });
  } catch (_) { /* ignora */ }
  checkVideo();

  // ---------- reenvio sob demanda (content.js carrega em document_idle) ----------
  // YouTube: lista de faixas de legenda do player (o content.js usa para buscar a faixa no idioma ORIGINAL)
  window.addEventListener('message', (e) => {
    if (e.source !== window || !e.data || e.data.type !== 'TA_YT_TRACKS_REQUEST') return;
    let tracks = [];
    try {
      const player = document.getElementById('movie_player');
      const resp = (player && player.getPlayerResponse && player.getPlayerResponse()) || window.ytInitialPlayerResponse || {};
      const list = (((resp.captions || {}).playerCaptionsTracklistRenderer || {}).captionTracks) || [];
      tracks = list.map((t) => ({ lang: t.languageCode, kind: t.kind || '', name: (t.name && (t.name.simpleText || '')) || '' }));
    } catch (_) { /* ignora */ }
    window.postMessage({ type: 'TA_YT_TRACKS', tracks }, '*');
  });

  window.addEventListener('message', (e) => {
    if (e.source !== window || !e.data || e.data.type !== 'TA_REPLAY_REQUEST') return;
    scanPerformance();
    for (const c of captured) window.postMessage(c, '*');
  });
  // Vídeo/episódio trocado (content.js → resetVideoSession): o replay nunca devolve legenda do vídeo anterior
  window.addEventListener('message', (e) => {
    if (e.source !== window || !e.data || e.data.type !== 'TA_SESSION_RESET') return;
    const since = Number(e.data.since) || Date.now();
    for (let i = captured.length - 1; i >= 0; i--) if (!(captured[i].at >= since)) captured.splice(i, 1);
  });
})();
