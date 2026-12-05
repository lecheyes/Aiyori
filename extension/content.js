// Aiyori — content script (mundo isolado), roda em todos os frames.
// Captura legendas (YouTube, Netflix, Prime Video, Crunchyroll, players HTML5), traduz com IA/offline
// e desenha o overlay sobre o <video> — com Modo Estudante (legenda dupla, clique na palavra, caderno).
(() => {
  if (window.__taContentLoaded) return;
  window.__taContentLoaded = true;

  // ------------------------------------------------------------------ configurações
  const DEFAULTS = {
    uiLang: 'pt-BR', // idioma da interface (10 idiomas)
    sourceLang: 'auto', // idioma original (auto = usa o idioma da faixa capturada)
    targetLang: 'pt-BR', // idioma de destino da tradução
    pipeline: 'desktop', // desktop = vídeo vai para o App (IA + glossário); extension = traduz direto na extensão
    engine: 'auto', // motor OFFLINE de fallback: auto | chrome | desktop
    llmProvider: 'offline', // gemini | groq | openrouter | xai | offline
    llmBaseUrl: '',
    llmModel: '',
    llmKeys: {},
    llmBatchSize: 50,
    glossarySlug: '', reuseObraGlossary: false,
    protectedTerms: '',
    protectHonorifics: true,
    skipSigns: true,
    hide_native_subtitles: true, // ocultar a legenda nativa do player enquanto a do Aiyori está visível
    hide_native_ts: 0, // quando a opção mudou (sincronização com o App Desktop)
    studentMode: false, // legenda dupla (original + tradução) e palavras clicáveis
    study_lang: 'original', // Modo Estudante: idioma da linha interativa ('original' = idioma do vídeo)
    study_ts: 0,
    student_invert_subtitles: true, // Modo Estudante: original como legenda principal (embaixo, 100%) e tradução de apoio
    student_invert_ts: 0,
    translationStyle: 'learning', // learning = Aprendizado (Literal + Funcional, padrão) · free = Adaptação Livre
    overlayEnabled: true,
    showButton: true,
    fontFamily: "'AySans', 'Segoe UI', sans-serif",
    fontSize: 5, // % da altura do vídeo
    bold: true,
    textColor: '#ffffff',
    outlineColor: '#000000',
    outlineWidth: 3,
    bgOpacity: 0,
    bottom: 6, // % da altura do vídeo (+10 quando a legenda nativa fica visível)
    offset: 0, // segundos (+ atrasa / - adianta)
  };
  let settings = { ...DEFAULTS };

  // ------------------------------------------------------------------ idiomas
  const LANG_CODES = ['pt-BR', 'en', 'es', 'ja', 'fr', 'de', 'it', 'ko', 'zh-CN', 'ru'];
  function normLang(code) {
    const c = String(code || '').trim().replace('_', '-');
    const low = c.toLowerCase();
    if (!low) return '';
    if (low === 'auto') return 'auto';
    if (low.startsWith('pt')) return 'pt-BR';
    if (low.startsWith('zh')) return 'zh-CN';
    const base = low.split('-')[0];
    return LANG_CODES.includes(base) ? base : base;
  }
  // Chrome Translator usa códigos BCP 47 curtos
  const chromeLang = (code) => ({ 'pt-BR': 'pt', 'zh-CN': 'zh' }[normLang(code)] || normLang(code));
  const targetLang = () => normLang(settings.targetLang) || 'pt-BR';
  const translationStyle = () => (settings.translationStyle === 'free' ? 'free' : 'learning');

  /*TA_PURE_START*/
  // Funções puras (testadas em tests/test_study.mjs; trabalham com códigos já normalizados)
  // Quais traduções o vídeo precisa — mantido em sincronia com study_plan() de app/translator_engine.py:
  // A = fluxo atual (original → apoio) · B = só original → estudo · S = estudo igual ao apoio · C = ponte de 3 idiomas
  function studyPlanPure(src, support, study) {
    if (!study || study === 'original' || !src || src === 'auto' || study === src) return 'A';
    if (support === src) return 'B';
    if (study === support) return 'S';
    return 'C';
  }
  // trecho da chave de cache/índice que separa traduções de pares de idiomas diferentes
  function studyTagPure(plan, study) { return plan === 'A' ? '' : '+' + study; }
  // Palavras clicáveis: Intl.Segmenter(idioma) com reserva por regex (CJK = 1 caractere; demais = sequências de letras)
  function tokenizeWordsPure(text, lang, forceFallback) {
    if (!forceFallback) {
      try {
        const out = Array.from(new Intl.Segmenter(lang || undefined, { granularity: 'word' }).segment(text));
        return out.map((x) => ({ segment: x.segment, isWordLike: !!x.isWordLike }));
      } catch (_) { /* cai na reserva */ }
    }
    const re = /[\p{Script=Han}\p{Script=Hiragana}\p{Script=Katakana}\p{Script=Hangul}]|[\p{L}\p{M}\p{N}]+(?:['’\-][\p{L}\p{M}\p{N}]+)*|\s+|[^\s\p{L}\p{M}\p{N}]/gu;
    return (String(text).match(re) || []).map((seg) => ({ segment: seg, isWordLike: /[\p{L}\p{N}]/u.test(seg) }));
  }
  // Chrome Translator existe de verdade? (Brave/Firefox: não). translateChrome() usa a API `Translator.create`.
  function hasChromeTranslatorPure(g) {
    try {
      const T = g && g.Translator;
      return !!T && typeof T.create === 'function' && typeof T.availability === 'function';
    } catch (_) { return false; }
  }
  // "Somente Chrome" num navegador sem Chrome Translator vira "auto" (nunca é escolhido como fallback inexistente)
  function effectiveEnginePure(engine, hasChrome) {
    const e = engine === 'chrome' || engine === 'desktop' ? engine : 'auto';
    return e === 'chrome' && !hasChrome ? 'auto' : e;
  }
  // App Desktop primeiro? Só no pipeline "Pelo App" e sem IA própria (com IA, a extensão é 100% standalone)
  function useDesktopFirstPure(pipeline, aiConfigured) { return pipeline !== 'extension' && !aiConfigured; }
  // Mensagem do erro real da IA: texto traduzido do código + HTTP <status> (o 429 já cita o código no texto)
  function aiWhyPure(text, resp) {
    const st = resp && Number(resp.status);
    return st && st !== 429 && !String(text).includes(String(st)) ? `${text} (HTTP ${st})` : String(text);
  }
  /*TA_PURE_END*/

  const studySetting = () => {
    const v = normLang(settings.study_lang);
    return !settings.study_lang || settings.study_lang === 'original' || !LANG_CODES.includes(v) ? 'original' : v;
  };
  const studyPlan = (src, support) => studyPlanPure(normLang(src), normLang(support), studySetting());
  const studyIdxTag = () => (studySetting() === 'original' ? '' : ':' + studySetting());
  const pgKey = (page, tgt) => 'pg:' + (page || pageKey()) + ':' + (tgt || targetLang()) + ':' + translationStyle() + studyIdxTag();
  const SPEECH_LANG = { 'pt-BR': 'pt-BR', en: 'en-US', es: 'es-ES', ja: 'ja-JP', fr: 'fr-FR', de: 'de-DE', it: 'it-IT', ko: 'ko-KR', 'zh-CN': 'zh-CN', ru: 'ru-RU' };

  // Textos da interface do player (locales/<uiLang>.json, servidos pelo background)
  let STR = {};
  let STR_FALLBACK = {};
  function L(key, vars) {
    let s = STR[key] || STR_FALLBACK[key] || key;
    if (vars) for (const [k, v] of Object.entries(vars)) s = s.split(`{${k}}`).join(String(v));
    return s;
  }
  async function loadLocale() {
    try {
      const r = await sendMsg({ type: 'ta:locale', lang: settings.uiLang || 'pt-BR' });
      if (r && r.ok) { STR = r.strings || {}; STR_FALLBACK = r.fallback || {}; }
    } catch (_) { /* mantém os textos atuais */ }
    lastText = null;
  }

  // ------------------------------------------------------------------ contexto da extensão
  // Ao recarregar/atualizar a extensão, este script continua vivo na aba mas perde o acesso ao chrome.*
  // ("Extension context invalidated"). Tudo passa por estes wrappers, que nunca deixam o erro quebrar a página.
  let contextDead = false;
  const reloadMsg = () => L('btn_reload') !== 'btn_reload' ? L('btn_reload') : '🔄 Aiyori: reload this tab (F5)';

  function extAlive() {
    try { return !!(chrome.runtime && chrome.runtime.id); } catch (_) { return false; }
  }

  function isInvalidated(e) {
    return /Extension context invalidated/i.test(String((e && e.message) || e)) || !extAlive();
  }

  function reloadTab() {
    try { window.top.location.reload(); } catch (_) { location.reload(); }
  }

  // Auto-cura: remove o overlay antigo e mostra só um botão flutuante que recarrega a aba
  function showReloadButton() {
    try {
      if (root) { root.remove(); root = null; }
      document.documentElement.classList.remove('aiyori-hide-native');
      if (document.getElementById('ta-reload-btn')) return;
      if (!video && window !== window.top) return; // iframes sem player ficam quietos
      const b = document.createElement('button');
      b.id = 'ta-reload-btn';
      b.type = 'button';
      b.textContent = reloadMsg();
      b.setAttribute('style', [
        'position:fixed', 'top:16px', 'right:16px', 'z-index:2147483647', 'pointer-events:auto',
        'font:600 13px/1.2 AySans,"Segoe UI",system-ui,sans-serif',
        uiTheme === 'nord' ? 'color:#ECEFF4' : 'color:#F0F6FC', uiTheme === 'nord' ? 'background:rgba(46,52,64,.92)' : 'background:rgba(14,17,22,.94)',
        'border:1px solid #88C0D0', 'border-radius:999px', 'padding:8px 14px', 'cursor:pointer',
        'backdrop-filter:blur(12px)', 'box-shadow:0 8px 24px rgba(15,18,25,.35)',
      ].join(';'));
      b.addEventListener('click', (e) => { e.preventDefault(); e.stopPropagation(); reloadTab(); }, true);
      (document.fullscreenElement || document.body || document.documentElement).appendChild(b);
    } catch (_) { /* nunca quebra a página */ }
  }

  function markDead() {
    if (contextDead) return;
    contextDead = true;
    busy = false;
    statusText = '';
    console.info('[Aiyori] contexto da extensão invalidado — clique no botão para recarregar a aba.');
    showReloadButton();
  }

  class ContextInvalidatedError extends Error {
    constructor() { super('Extension context invalidated'); this.contextInvalidated = true; }
  }

  async function sendMsg(msg) {
    if (contextDead || !extAlive()) { markDead(); throw new ContextInvalidatedError(); }
    try {
      return await chrome.runtime.sendMessage(msg);
    } catch (e) {
      if (isInvalidated(e)) { markDead(); throw new ContextInvalidatedError(); }
      throw e;
    }
  }

  const store = {
    async get(keys) {
      if (contextDead || !extAlive()) { markDead(); return {}; }
      try { return (await chrome.storage.local.get(keys)) || {}; } catch (e) {
        if (isInvalidated(e)) markDead(); else console.warn('[Aiyori] storage.get:', e);
        return {};
      }
    },
    async set(items) {
      if (contextDead || !extAlive()) { markDead(); return false; }
      try { await chrome.storage.local.set(items); return true; } catch (e) {
        if (isInvalidated(e)) markDead(); else console.warn('[Aiyori] storage.set:', e);
        return false;
      }
    },
    async remove(keys) {
      if (contextDead || !extAlive()) { markDead(); return false; }
      try { await chrome.storage.local.remove(keys); return true; } catch (e) {
        if (isInvalidated(e)) markDead(); else console.warn('[Aiyori] storage.remove:', e);
        return false;
      }
    },
  };

  function applySettings(raw) {
    const prevUi = settings.uiLang;
    const pairOf = (st) => [st.study_lang || 'original', normLang(st.targetLang), normLang(st.sourceLang), st.translationStyle || 'learning', st.glossarySlug || '', st.protectedTerms || ''].join('|');
    const prevPair = pairOf(settings);
    settings = { ...DEFAULTS, ...(raw || {}) };
    if (raw && raw.hide_native_subtitles === undefined && raw.hideNativeSubs !== undefined) {
      settings.hide_native_subtitles = !!raw.hideNativeSubs; // migra a chave antiga
    }
    settings.targetLang = normLang(settings.targetLang) || 'pt-BR';
    settings.sourceLang = normLang(settings.sourceLang) || 'auto';
    styleDirty = true;
    lastText = null;
    if (prevUi !== settings.uiLang || !Object.keys(STR).length) loadLocale();
    try { updateNativeSubs(); } catch (_) { /* estado ainda não inicializado */ }
    // trocou estudo/apoio/origem/estilo/glossário: a tradução ativa (ou em andamento) é de outra combinação →
    // cancela, descarta e relê do cache (a chave inclui tudo isso); nunca mostra o idioma antigo
    if (prevPair !== pairOf(settings)) {
      try { if (engineOn) { cancelTranslation(); deactivate(); tryLoadCacheForPage(); } } catch (_) { /* estado ainda não inicializado */ }
    }
  }

  store.get('settings').then((r) => applySettings(r.settings));
  store.get('uiTheme').then((r) => applyTheme(r.uiTheme));
  try {
    chrome.storage.onChanged.addListener((changes, area) => {
      if (area === 'local' && changes.settings) applySettings(changes.settings.newValue);
      if (area === 'local' && changes.uiTheme) applyTheme(changes.uiTheme.newValue);
    });
  } catch (e) { if (isInvalidated(e)) contextDead = true; }

  // Tema do mini-painel/popover/avisos (chrome.storage.local.uiTheme), trocado sem recarregar a página
  let uiTheme = 'dark';
  function applyTheme(value) {
    uiTheme = value === 'nord' ? 'nord' : 'dark';
    if (root) root.dataset.theme = uiTheme;
  }

  // ------------------------------------------------------------------ estado
  const tracks = new Map(); // chave -> {url, fmt, cues, ts, lang, body}
  let activeCues = null; // [{s, e, t, o}] (o = original, para a legenda dupla)
  let activeKey = null;
  let activeSrcLang = 'en';
  let overlayHidden = false;
  let busy = false;
  let statusText = '';
  let sessionId = 0; // muda a cada vídeo/episódio novo (resetVideoSession)
  let sessionAbort = new AbortController();
  let routeAt = 0; // quando a rota mudou pela última vez (pushState/popstate/href)
  let video = null;
  let root = null, subEl = null, subTopEl = null, btnEl = null, logoEl = null, panelEl = null, statusEl = null, tglStudy = null, tglInvert = null, tglNative = null,
    toastEl = null, popEl = null, bannerEl = null;
  let panelOpen = false, overlayUp = false;
  let lastText = null, lastFontPx = 0, styleDirty = true;
  let lastPageKey = null;
  let popState = null; // {wasPlaying}

  // ------------------------------------------------------------------ utilidades
  function fnv1a(str) {
    let h = 0x811c9dc5;
    for (let i = 0; i < str.length; i++) {
      h ^= str.charCodeAt(i);
      h = Math.imul(h, 0x01000193) >>> 0;
    }
    return h.toString(16).padStart(8, '0');
  }

  const norm = (t) => String(t || '').replace(/\s*\n\s*/g, ' ').replace(/\s+/g, ' ').trim();

  function wrap2(text, width = 42) {
    const t = norm(text);
    if (t.length <= width) return t;
    const mid = Math.floor(t.length / 2);
    const left = t.lastIndexOf(' ', mid);
    const right = t.indexOf(' ', mid);
    let cut = -1;
    if (left < 0) cut = right;
    else if (right < 0) cut = left;
    else cut = mid - left <= right - mid ? left : right;
    return cut > 0 ? t.slice(0, cut) + '\n' + t.slice(cut + 1) : t;
  }

  // Texto de exibição: quebras artificiais (\n / \N / wrap2) viram espaço; só mantém a quebra antes de "- " / "— " (diálogo)
  function flowText(text) {
    let out = '';
    String(text || '').split(/\r?\n/).map((s) => s.trim()).filter(Boolean).forEach((l, i) => {
      out += i === 0 ? l : (/^[-–—]\s/.test(l) ? '\n' + l : ' ' + l);
    });
    return out;
  }

  function decodeEntities(s) {
    return String(s)
      .replace(/&lt;/g, '<').replace(/&gt;/g, '>').replace(/&nbsp;/g, ' ')
      .replace(/&quot;/g, '"').replace(/&#39;/g, "'").replace(/&#(\d+);/g, (_m, n) => String.fromCharCode(+n))
      .replace(/&amp;/g, '&');
  }

  function topHref() {
    try { return window.top.location.href; } catch (_) { return document.referrer || location.href; }
  }

  function platform() {
    const h = location.hostname;
    if (/(^|\.)youtube\.com$|(^|\.)youtube-nocookie\.com$/.test(h)) return 'youtube';
    if (/(^|\.)netflix\.com$/.test(h)) return 'netflix';
    if (/(^|\.)primevideo\.com$|(^|\.)amazon\.[a-z.]+$/.test(h)) return 'prime';
    if (/(^|\.)crunchyroll\.com$/.test(h)) return 'crunchyroll';
    return 'generic';
  }

  function youtubeId(href) {
    try {
      const u = new URL(href);
      if (!/youtube/.test(u.hostname)) return '';
      return u.searchParams.get('v') || (u.pathname.match(/^\/(?:shorts|embed|live)\/([\w-]{6,})/) || [])[1] || '';
    } catch (_) { return ''; }
  }

  // Identificador do vídeo atual (cache por vídeo + troca de vídeo em sites SPA)
  function pageKey() {
    const href = topHref();
    const yt = youtubeId(href) || youtubeId(location.href);
    if (yt) return 'yt:' + yt;
    const cr = href.match(/crunchyroll\.com\/(?:[a-z-]+\/)?watch\/([A-Z0-9]+)/i);
    if (cr) return 'cr:' + cr[1].toUpperCase();
    const nf = href.match(/netflix\.com\/watch\/(\d+)/);
    if (nf) return 'nf:' + nf[1];
    try { const u = new URL(href); return u.origin + u.pathname; } catch (_) { return href; }
  }

  // ------------------------------------------------------------------ parsers
  function parseTime(t) {
    const m = String(t).trim().match(/(?:(\d+):)?(\d{1,2}):(\d{1,2})(?:[.,](\d{1,3}))?/);
    if (!m) return NaN;
    const ms = m[4] ? parseInt(m[4].padEnd(3, '0'), 10) : 0;
    return (parseInt(m[1] || '0', 10) * 3600) + parseInt(m[2], 10) * 60 + parseInt(m[3], 10) + ms / 1000;
  }

  // WebVTT e SRT
  function parseCueBlocks(body) {
    const cues = [];
    const blocks = body.replace(/\r/g, '').replace(/^﻿/, '').split(/\n{2,}/);
    for (const block of blocks) {
      const lines = block.split('\n');
      const idx = lines.findIndex((l) => l.includes('-->'));
      if (idx < 0) continue;
      const [a, b] = lines[idx].split('-->');
      const start = parseTime(a);
      const end = parseTime(String(b).trim().split(/\s+/)[0]);
      if (!isFinite(start) || !isFinite(end)) continue;
      const text = decodeEntities(
        lines.slice(idx + 1).join('\n').replace(/<[^>]+>/g, '').replace(/\{\\[^}]*\}/g, '')
      ).trim();
      if (text) cues.push({ start, end, text });
    }
    return cues;
  }

  // ASS/SSA (Crunchyroll) — timestamps H:MM:SS.cc
  function parseAssTime(t) {
    const m = String(t).trim().match(/^(\d+):(\d{1,2}):(\d{1,2})(?:[.,](\d{1,3}))?$/);
    if (!m) return parseTime(t);
    const frac = m[4] ? parseInt(m[4], 10) / Math.pow(10, m[4].length) : 0;
    return parseInt(m[1], 10) * 3600 + parseInt(m[2], 10) * 60 + parseInt(m[3], 10) + frac;
  }

  const ASS_DEFAULT_FORMAT = ['layer', 'start', 'end', 'style', 'name', 'marginl', 'marginr', 'marginv', 'effect', 'text'];

  function parseASS(body, skipSigns) {
    const cues = [];
    let section = '';
    let fmt = null;
    for (const raw of body.replace(/^﻿/, '').split(/\r?\n/)) {
      const line = raw.trim();
      if (/^\[.*\]$/.test(line)) { section = line.toLowerCase(); continue; }
      if (section && section !== '[events]' && !/^dialogue\s*:/i.test(line)) continue;
      if (/^format\s*:/i.test(line)) {
        fmt = line.replace(/^format\s*:/i, '').split(',').map((s) => s.trim().toLowerCase());
        continue;
      }
      if (!/^dialogue\s*:/i.test(line)) continue;
      const cols = fmt && fmt.includes('text') ? fmt : ASS_DEFAULT_FORMAT;
      const parts = line.replace(/^dialogue\s*:/i, '').split(',');
      const f = {};
      cols.forEach((name, i) => {
        f[name] = i === cols.length - 1 ? parts.slice(i).join(',') : (parts[i] || '').trim();
      });
      let text = f.text || '';
      if (/\{[^}]*\\p[1-9][^}]*\}/.test(text)) continue; // desenho vetorial {\p1}
      const pos = assPosition(text, f.style);
      if (skipSigns && (/\\(pos|move)\s*\(/.test(text) || /sign|kara|lyric|song|kfx|title/i.test(f.style || ''))) continue;
      text = text
        .replace(/\{[^}]*\}/g, '')
        .replace(/\\[Nn]/g, '\n')
        .replace(/\\h/g, ' ')
        .replace(/[ \t]+\n/g, '\n').replace(/\n[ \t]+/g, '\n')
        .trim();
      if (!text) continue;
      const start = parseAssTime(f.start), end = parseAssTime(f.end);
      if (isFinite(start) && isFinite(end) && end > start) cues.push({ start, end, text, pos });
    }
    return cues;
  }

  // Posição da fala no .ass: \an7/\an8/\an9 (topo) ou estilo com top/upper/sign no nome → "top"; senão "bottom"
  function assPosition(rawText, style) {
    const an = String(rawText || '').match(/\{[^}]*\\an([1-9])[^}]*\}/);
    if (an) return an[1] === '7' || an[1] === '8' || an[1] === '9' ? 'top' : 'bottom';
    return /top|upper|sign/i.test(style || '') ? 'top' : 'bottom';
  }

  // TTML / DFXP (Netflix, Prime Video): HH:MM:SS.mmm · HH:MM:SS:ff · ticks "123t" · 12.5s · 1500ms
  function ttmlTime(value, tickRate, frameRate) {
    const v = String(value || '').trim();
    let m;
    if ((m = v.match(/^(\d+(?:\.\d+)?)t$/))) return parseFloat(m[1]) / tickRate;
    if ((m = v.match(/^(\d+(?:\.\d+)?)(h|m|s|ms|f)$/))) {
      const n = parseFloat(m[1]);
      return { h: n * 3600, m: n * 60, s: n, ms: n / 1000, f: n / frameRate }[m[2]];
    }
    if ((m = v.match(/^(\d+):(\d{1,2}):(\d{1,2}):(\d+(?:\.\d+)?)$/))) {
      return +m[1] * 3600 + +m[2] * 60 + +m[3] + parseFloat(m[4]) / frameRate;
    }
    if ((m = v.match(/^(\d+):(\d{1,2}):(\d{1,2}(?:\.\d+)?)$/))) return +m[1] * 3600 + +m[2] * 60 + parseFloat(m[3]);
    return NaN;
  }

  function xmlText(node) {
    let out = '';
    for (const child of node.childNodes) {
      if (child.nodeType === 3) out += child.nodeValue;
      else if (child.nodeType === 1) out += child.localName === 'br' ? '\n' : xmlText(child);
    }
    return out;
  }

  function parseTTML(body) {
    const doc = new DOMParser().parseFromString(body.replace(/^﻿/, ''), 'application/xml');
    if (doc.getElementsByTagName('parsererror').length) return [];
    const rootEl = doc.documentElement;
    const attr = (el, name) => el.getAttribute('ttp:' + name) ||
      el.getAttributeNS('http://www.w3.org/ns/ttml#parameter', name) || el.getAttribute(name);
    const tickRate = parseFloat(attr(rootEl, 'tickRate')) || 10000000;
    const frameRate = (parseFloat(attr(rootEl, 'frameRate')) || 30) *
      (((attr(rootEl, 'frameRateMultiplier') || '1 1').split(/\s+/).map(Number).reduce((a, b) => a / b)) || 1);
    const cues = [];
    for (const p of doc.getElementsByTagNameNS('*', 'p')) {
      const parent = p.parentElement;
      const offset = parent && parent.getAttribute('begin') ? ttmlTime(parent.getAttribute('begin'), tickRate, frameRate) || 0 : 0;
      const start = ttmlTime(p.getAttribute('begin'), tickRate, frameRate) + offset;
      let end = ttmlTime(p.getAttribute('end'), tickRate, frameRate) + offset;
      if (!isFinite(end) && p.getAttribute('dur')) end = start + ttmlTime(p.getAttribute('dur'), tickRate, frameRate);
      const text = xmlText(p).replace(/[ \t]+/g, ' ').replace(/ *\n */g, '\n').trim();
      if (text && isFinite(start) && isFinite(end) && end > start) cues.push({ start, end, text });
    }
    return cues;
  }

  // YouTube json3: events[].segs[].utf8 + tStartMs + dDurationMs
  function parseJSON3(body) {
    let data;
    try { data = JSON.parse(body); } catch (_) { return []; }
    const cues = [];
    for (const ev of data.events || []) {
      if (!ev || !Array.isArray(ev.segs) || ev.tStartMs == null) continue;
      const text = ev.segs.map((s) => (s && s.utf8) || '').join('').replace(/​/g, '').replace(/[ \t]+\n/g, '\n').trim();
      if (!text) continue; // eventos "aAppend" de legendas automáticas só trazem "\n"
      const start = ev.tStartMs / 1000;
      const end = (ev.tStartMs + (ev.dDurationMs || 0)) / 1000;
      cues.push({ start, end: end > start ? end : start + 2, text });
    }
    return clipOverlaps(cues);
  }

  // YouTube srv1/srv2/srv3 (XML): <p t="ms" d="ms"> ou <text start="s" dur="s">
  function parseSRV(body) {
    const doc = new DOMParser().parseFromString(body.replace(/^﻿/, ''), 'application/xml');
    if (doc.getElementsByTagName('parsererror').length) return [];
    const cues = [];
    for (const p of doc.getElementsByTagName('p')) {
      const t = parseFloat(p.getAttribute('t')), d = parseFloat(p.getAttribute('d') || '0');
      const text = decodeEntities(xmlText(p)).replace(/​/g, '').trim();
      if (text && isFinite(t)) cues.push({ start: t / 1000, end: (t + (d || 2000)) / 1000, text });
    }
    for (const el of doc.getElementsByTagName('text')) {
      const s = parseFloat(el.getAttribute('start')), d = parseFloat(el.getAttribute('dur') || '2');
      const text = decodeEntities(xmlText(el)).trim();
      if (text && isFinite(s)) cues.push({ start: s, end: s + d, text });
    }
    return clipOverlaps(cues);
  }

  // Legendas automáticas (rolagem) se sobrepõem: cada fala termina quando a próxima começa
  function clipOverlaps(cues) {
    cues.sort((a, b) => a.start - b.start);
    for (let i = 0; i < cues.length - 1; i++) {
      const next = cues[i + 1];
      if (cues[i].end > next.start && cues[i].text !== next.text) cues[i].end = Math.max(cues[i].start + 0.3, next.start);
    }
    return cues;
  }

  // Agrupa falas simultâneas (mesmo início/fim/posição) e emenda falas idênticas consecutivas
  function groupCues(cues) {
    cues.sort((a, b) => a.start - b.start || a.end - b.end);
    const out = [];
    const lastByPos = { top: null, bottom: null };
    const dash = (t) => (/^[-–—]\s/.test(t) ? t : '- ' + t);
    const flat = (t) => String(t).replace(/\s+/g, ' ').trim();
    const parts = new Map(); // fala agrupada → textos de cada falante
    for (const c of cues) {
      const pos = c.pos === 'top' ? 'top' : 'bottom';
      const prev = lastByPos[pos];
      if (prev && Math.abs(prev.start - c.start) < 0.02 && Math.abs(prev.end - c.end) < 0.02) {
        const list = parts.get(prev) || [prev.text];
        // mesma fala repetida (segmentos HLS sobrepostos, faixa duplicada) não vira "diálogo"
        if (!list.some((p) => flat(p) === flat(c.text) || p.split('\n').some((l) => flat(l) === flat(c.text)))) {
          list.push(c.text);
          parts.set(prev, list);
          // dois falantes ao mesmo tempo: uma linha de diálogo ("- ...") por FALA, que o render preserva
          prev.text = list.map((p) => dash(flat(p))).join('\n');
        }
        continue;
      }
      if (prev && prev.text === c.text && c.start - prev.end <= 0.1) {
        prev.end = Math.max(prev.end, c.end);
        continue;
      }
      const item = { ...c };
      if (pos === 'top') item.pos = 'top'; else delete item.pos; // só "top" é gravado (cache menor)
      out.push(item);
      lastByPos[pos] = item;
    }
    return out;
  }

  function detectFormat(body, url) {
    const head = body.slice(0, 5000).replace(/^﻿/, '');
    const trimmed = head.trimStart();
    if (trimmed.startsWith('WEBVTT')) return 'vtt';
    if (trimmed.startsWith('{') && /"events"\s*:/.test(head)) return 'json3';
    if (/<timedtext[\s>]|<transcript[\s>]/.test(head)) return 'srv';
    if (/\[Script Info\]|\[V4\+? Styles\]|^Dialogue\s*:/im.test(head)) return 'ass';
    if (/<tt[\s>]|http:\/\/www\.w3\.org\/ns\/ttml/.test(head)) return 'ttml';
    if (/-->/.test(head)) return /\.vtt/i.test(url) ? 'vtt' : 'srt';
    return null;
  }

  function parseSubtitle(fmt, body) {
    switch (fmt) {
      case 'ttml': return groupCues(parseTTML(body));
      case 'json3': return groupCues(parseJSON3(body));
      case 'srv': return groupCues(parseSRV(body));
      case 'ass': return groupCues(parseASS(body, settings.skipSigns));
      default: return groupCues(parseCueBlocks(body));
    }
  }

  // ------------------------------------------------------------------ captura
  // Legenda capturada pelo interceptor.js DESTE frame → manda para o background, que repassa
  // a todos os frames da aba (o <video> pode estar em outro frame, ex.: iframe do player).
  window.addEventListener('message', (e) => {
    if (e.source !== window) return;
    const d = e.data;
    if (!d || typeof d.body !== 'string') return;
    if (d.type !== 'ANIME_SUB_CAPTURED' && d.__ta !== 'sub') return;
    sendMsg({ type: 'ANIME_SUB_CAPTURED', url: d.url, body: d.body, lang: d.lang || '', source: d.source || '' }).catch(() => {});
    queueSubtitle(d.url, d.body, d.lang, d.source); // frame do player processa direto (antes do play: fica na fila)
  });

  // Busca no background tudo o que já foi capturado para esta aba (rede/Worker/outros frames)
  async function requestCaptured() {
    try {
      const r = await sendMsg({ type: 'GET_CAPTURED_SUBTITLE' });
      for (const s of (r && r.all) || []) onSubtitle(s.url, s.body, s.lang, s.source);
    } catch (_) { /* ignora */ }
    return tracks.size > 0;
  }

  const seenBodies = new Map(); // url -> tamanho (evita reprocessar a mesma legenda)

  // Chave e idioma da faixa: no YouTube a URL é sempre /api/timedtext (o idioma vem na query).
  // machine = tradução automática do próprio YouTube (tlang) → nunca conta como legenda "oficial".
  function trackIdentity(url, lang) {
    try {
      const u = new URL(url, location.href);
      if (/\/api\/timedtext/.test(u.pathname)) {
        const tlang = u.searchParams.get('tlang');
        const l = tlang || u.searchParams.get('lang') || lang || '';
        const kind = u.searchParams.get('kind') || '';
        const v = u.searchParams.get('v') || youtubeId(topHref());
        return { key: `yt:${v}:${l}:${kind}${tlang ? ':mt' : ''}`, lang: l, machine: !!tlang, youtube: true };
      }
      return { key: u.origin + u.pathname, lang };
    } catch (_) {
      return { key: String(url).split(/[?#]/)[0], lang };
    }
  }

  // ---------- YouTube: garante também a faixa no idioma ORIGINAL (o player costuma pedir a do idioma do usuário)
  function youtubeTrackList() {
    return new Promise((resolve) => {
      const onMsg = (e) => {
        if (e.source !== window || !e.data || e.data.type !== 'TA_YT_TRACKS') return;
        window.removeEventListener('message', onMsg);
        resolve(e.data.tracks || []);
      };
      window.addEventListener('message', onMsg);
      window.postMessage({ type: 'TA_YT_TRACKS_REQUEST' }, '*');
      setTimeout(() => { window.removeEventListener('message', onMsg); resolve([]); }, 1500);
    });
  }

  const ytSourceRequested = new Set();
  async function ensureYoutubeSource(url, capturedLang) {
    let u;
    try { u = new URL(url, location.href); } catch (_) { return; }
    const v = u.searchParams.get('v') || '';
    const tgt = targetLang();
    const captured = normLang(capturedLang);
    const machine = u.searchParams.has('tlang');
    // já é o idioma de origem desejado (e não é tradução automática): nada a fazer
    if (!machine && captured && captured !== tgt && (settings.sourceLang === 'auto' || captured === settings.sourceLang)) return;
    const list = await youtubeTrackList();
    const manual = list.filter((t) => t.kind !== 'asr');
    const notTarget = (t) => normLang(t.lang) !== tgt;
    let pick = null;
    if (settings.sourceLang && settings.sourceLang !== 'auto') {
      pick = list.find((t) => normLang(t.lang) === settings.sourceLang && t.kind !== 'asr') ||
        list.find((t) => normLang(t.lang) === settings.sourceLang);
    }
    pick = pick || manual.find((t) => notTarget(t) && normLang(t.lang) === 'en') || manual.find(notTarget) ||
      list.find((t) => t.kind === 'asr' && notTarget(t)) || (machine ? list.find((t) => t.kind === 'asr') : null);
    if (!pick && machine) pick = { lang: u.searchParams.get('lang'), kind: u.searchParams.get('kind') || '' };
    if (!pick) return;
    const reqKey = `${v}|${pick.lang}|${pick.kind}`;
    if (ytSourceRequested.has(reqKey)) return;
    ytSourceRequested.add(reqKey);
    // mesma URL assinada (mantém pot/assinatura), trocando só o idioma
    u.searchParams.delete('tlang');
    u.searchParams.set('lang', pick.lang);
    if (pick.kind) u.searchParams.set('kind', pick.kind); else u.searchParams.delete('kind');
    try {
      const r = await fetch(u.toString(), { credentials: 'include' });
      const body = r.ok ? await r.text() : '';
      if (body) onSubtitle(u.toString(), body, pick.lang);
      else ytSourceRequested.delete(reqKey);
    } catch (_) {
      ytSourceRequested.delete(reqKey);
    }
  }

  // .vtt que não é fala: capítulos, metadados, audiodescrição, miniaturas/sprites (#xywh=, URLs de imagem)
  const NON_SPEECH_URL_RE = /(^|[\/_.-])(chapters?|metadata|descriptions?|thumbs?|thumbnails?|sprites?|storyboards?|previews?|cuepoints)([\/_.-]|$)/i;
  function nonSpeech(url, cues) {
    let path = '';
    try { path = new URL(url, location.href).pathname; } catch (_) { path = String(url); }
    if (NON_SPEECH_URL_RE.test(path)) return true;
    const img = cues.filter((c) => /#xywh=|^\S+\.(jpe?g|png|webp|gif)(\?\S*)?$|^\s*\{/.test(c.text)).length;
    return img > cues.length / 2;
  }

  // Idioma pelo caminho: ".../subtitles/el.vtt?segment=3", ".../subtitles/en/full.vtt", ".../pt-BR/seg-12.vtt"
  const LANG_SEG_RE = /^[a-z]{2,3}([-_][A-Za-z]{2,4})?$/;
  // pastas no formato idioma+região colados, como a Crunchyroll usa: ptbr, enus, eses, jajp, zhcn…
  const GLUED_LANGS = ['pt', 'en', 'es', 'ja', 'fr', 'de', 'it', 'ko', 'zh', 'ru', 'ar', 'hi', 'id', 'ms', 'th', 'vi', 'tr', 'pl', 'ca'];
  const GLUED_REGIONS = ['br', 'pt', 'us', 'gb', 'es', 'la', 'mx', 'jp', 'kr', 'cn', 'tw', 'hk', 'fr', 'de', 'it', 'ru', 'me', 'sa', 'in', 'id', 'my', 'th', 'vn', 'tr', 'pl', 'ca'];
  function langSeg(seg) {
    if (LANG_SEG_RE.test(seg)) return seg.replace('_', '-');
    const m = /^([a-z]{2})([a-z]{2})$/.exec(seg);
    return m && GLUED_LANGS.includes(m[1]) && GLUED_REGIONS.includes(m[2]) ? `${m[1]}-${m[2].toUpperCase()}` : '';
  }
  function langFromPath(url) {
    try {
      const parts = new URL(url, location.href).pathname.split('/').filter(Boolean);
      const file = (parts.pop() || '').replace(/\.[a-z0-9]+$/i, '');
      if (langSeg(file)) return langSeg(file);
      for (let i = parts.length - 1; i >= Math.max(0, parts.length - 2); i--) if (langSeg(parts[i])) return langSeg(parts[i]);
    } catch (_) { /* ignora */ }
    return '';
  }

  // Segmentos HLS da MESMA faixa: o número do segmento sai da chave (nunca funde idiomas diferentes)
  function segmentKey(url) {
    try {
      const u = new URL(url, location.href);
      const path = u.pathname.replace(/[^/]*$/, (f) => f.replace(/\d+/g, '#'));
      return 'seg:' + u.origin + path;
    } catch (_) { return 'seg:' + String(url).split(/[?#]/)[0]; }
  }

  // Capturas que chegam antes do <video> ficar visível (ex.: TED antes do play) ficam aqui até ele aparecer
  const pendingSubs = [];
  function queueSubtitle(url, body, lang, source) {
    if (video || findVideo()) { onSubtitle(url, body, lang, source); return; }
    pendingSubs.push({ url, body, lang, source });
    if (pendingSubs.length > 300) pendingSubs.shift();
  }
  function flushPendingSubs() {
    while (pendingSubs.length) { const s = pendingSubs.shift(); onSubtitle(s.url, s.body, s.lang, s.source); }
  }

  function onSubtitle(url, body, lang = '', source = '') {
    if (seenBodies.get(url) === body.length) {
      // mesma legenda chegando de novo, agora com o idioma (API do player): completa a faixa já guardada
      const t = lang && tracks.get(trackIdentity(url, lang).key);
      if (t && !t.lang) { t.lang = lang; tryLoadCacheForTrack(pickTrack()); }
      return;
    }
    const fmt = detectFormat(body, url);
    if (!fmt) return;
    const cues = parseSubtitle(fmt, body);
    if (!cues.length || nonSpeech(url, cues)) return;
    seenBodies.set(url, body.length);
    const id = trackIdentity(url, lang);
    if (!id.lang) id.lang = langFromPath(url);

    if (fmt === 'vtt' && (/X-TIMESTAMP-MAP/i.test(body) || /[?&](segment|seg|sq|part|chunk|frag)=-?\d+/i.test(url))) {
      // segmento de legenda HLS: junta os segmentos da mesma faixa (mesmo arquivo/padrão de nome)
      const key = segmentKey(url);
      const t = tracks.get(key) || { url: key, fmt, cues: [], ts: 0, seen: new Set(), lang: id.lang, segmented: true };
      for (const c of cues) {
        const sig = c.start.toFixed(2) + '|' + c.text;
        if (!t.seen.has(sig)) { t.seen.add(sig); t.cues.push(c); }
      }
      t.cues.sort((a, b) => a.start - b.start);
      t.ts = Date.now();
      tracks.set(key, t);
    } else {
      // hls = montada pela playlist inteira (com o deslocamento das descontinuidades): mesmo relógio do player
      tracks.set(id.key, { url: id.key, srcUrl: url, fmt, cues, ts: Date.now(), lang: id.lang || '', body, machine: !!id.machine, hls: source === 'hls' });
    }
    statusText = '';
    tryLoadCacheForTrack(pickTrack());
    if (id.youtube) ensureYoutubeSource(url, id.lang);
  }

  // ---------- players HTML5 genéricos: <track kind="subtitles|captions"> e video.textTracks
  const fetchedTrackSrc = new Set();
  async function scanHtml5Tracks() {
    if (!video || contextDead) return;
    hookTextTracks(video);
    for (const el of video.querySelectorAll('track')) {
      const kind = (el.getAttribute('kind') || 'subtitles').toLowerCase();
      if (!/subtitles|captions/.test(kind) || !el.src || fetchedTrackSrc.has(el.src)) continue;
      fetchedTrackSrc.add(el.src);
      try {
        const r = await sendMsg({ type: 'ta:fetchText', url: el.src });
        if (r && r.ok) onSubtitle(el.src, r.text, el.srclang || '');
      } catch (_) { /* ignora */ }
    }
    // faixas criadas por script (sem src): lê as cues já carregadas
    for (const tt of Array.from(video.textTracks || [])) {
      if (!/subtitles|captions/.test(tt.kind) || tt.mode === 'disabled' || !tt.cues || !tt.cues.length) continue;
      const key = `texttrack:${tt.language || ''}:${tt.label || ''}`;
      const existing = tracks.get(key);
      if (existing && existing.cues.length === tt.cues.length) continue;
      const cues = groupCues(Array.from(tt.cues).map((c) => ({
        start: c.startTime, end: c.endTime, text: decodeEntities(String(c.text || '').replace(/<[^>]+>/g, '')).trim(),
      })).filter((c) => c.text));
      if (cues.length) {
        tracks.set(key, { url: key, fmt: 'vtt', cues, ts: Date.now(), lang: tt.language || '' });
        tryLoadCacheForTrack(pickTrack());
      }
    }
  }

  // Faixas nativas (TED, Video.js, HLS): reage a novas faixas e a cues carregados aos poucos
  const hookedTracks = new WeakSet();
  let trackRescan = null;
  function rescanSoon() {
    if (trackRescan) return;
    trackRescan = setTimeout(() => { trackRescan = null; scanHtml5Tracks().catch(() => {}); }, 500);
  }
  function hookTextTracks(v) {
    try {
      const list = v.textTracks;
      if (!list) return;
      if (!hookedTracks.has(list)) {
        hookedTracks.add(list);
        list.addEventListener('addtrack', (e) => {
          rescanSoon();
          try { if (e.track) e.track.addEventListener('cuechange', rescanSoon); } catch (_) { /* ignora */ }
        });
      }
      for (const tt of Array.from(list)) {
        if (hookedTracks.has(tt)) continue;
        hookedTracks.add(tt);
        tt.addEventListener('cuechange', rescanSoon);
      }
    } catch (_) { /* ignora */ }
  }

  function langMatches(track, code) {
    const c = String(normLang(code) || '').toLowerCase().split('-')[0];
    if (!c || c === 'auto') return 0;
    if (track.lang) return normLang(track.lang).toLowerCase().split('-')[0] === c ? 2 : 0;
    const re = new RegExp(`(^|[^a-z])${c}([-_][a-z0-9]{2,3})?([^a-z]|$)`);
    return re.test(String(track.url).toLowerCase()) ? 1 : 0;
  }

  // Faixa a traduzir: idioma de origem escolhido; faixas já no idioma de destino ficam por último
  // Idioma que o usuário ligou no player (faixa "showing", ou a que o Aiyori deixou "hidden" ao ocultar a nativa)
  function selectedNativeLang() {
    try {
      for (const tt of Array.from((video && video.textTracks) || [])) {
        if (/subtitles|captions/.test(tt.kind) && (tt.mode === 'showing' || hiddenTracks.has(tt)) && tt.language) return tt.language;
      }
    } catch (_) { /* ignora */ }
    return '';
  }

  function pickTrack() {
    let best = null, bestScore = -Infinity;
    const chosen = selectedNativeLang();
    let pageLang = '';
    try { pageLang = (window.top.document.documentElement.lang || ''); } catch (_) { pageLang = document.documentElement.lang || ''; }
    const langs = new Set([...tracks.values()].filter((t) => !t.url.startsWith('texttrack:')).map((t) => normLang(t.lang)));
    for (const t of tracks.values()) {
      let score = langMatches(t, settings.sourceLang) * 10 - (t.lang && langMatches(t, targetLang()) ? 5 : 0) - (t.machine ? 8 : 0);
      if (chosen && langMatches(t, chosen)) score += 6; // legenda escolhida no player
      else if (!chosen && t.lang) { // nenhuma escolhida (players com legenda própria em <div>): idioma da página → inglês
        if (pageLang && langMatches(t, pageLang) && !langMatches(t, targetLang())) score += 3;
        else if (langMatches(t, 'en')) score += 1.5;
      }
      if (t.url.startsWith('texttrack:') && langs.has(normLang(t.lang))) score -= 2; // cues parciais: prefere o arquivo
      if (!t.segmented && !t.url.startsWith('texttrack:')) score += 1; // arquivo completo
      if (t.hls) score += 1.5; // playlist HLS do próprio player: tempos já alinhados ao vídeo
      score += Math.min(1, t.cues.length / 400); // desempate: faixa com mais falas
      if (score > bestScore || (score === bestScore && t.ts > best.ts)) { best = t; bestScore = score; }
    }
    return best;
  }

  // Legenda oficial já no idioma de destino — usada quando não há IA configurada
  function officialTargetTrack() {
    // a mais completa: playlist HLS inteira > arquivo > segmentos soltos (parciais) > cues de textTrack
    const want = targetLang().toLowerCase();
    const exact = (t) => { // pt-BR ≠ pt (Portugal): compara o código cru da faixa
      const raw = String(t.lang || '').toLowerCase().replace('_', '-');
      return raw === want || (!want.includes('-') && raw.split('-')[0] === want);
    };
    const rank = (t) => (exact(t) ? 5 : 0) + (t.hls ? 3 : 0) + (t.segmented ? 0 : 1) + (t.url.startsWith('texttrack:') ? -1 : 0) + Math.min(1, t.cues.length / 1000);
    let best = null;
    for (const t of tracks.values()) {
      if (t.lang && !t.machine && langMatches(t, targetLang()) === 2 && (!best || rank(t) > rank(best))) best = t;
    }
    return best;
  }

  // texto original (para a legenda dupla) de uma faixa no idioma de origem, casado pelo tempo
  function attachOriginals(cues) {
    const src = [...tracks.values()].find((t) => !t.machine && t.lang && !langMatches(t, targetLang()));
    if (!src) return cues;
    return cues.map((c) => {
      if (c.o) return c;
      const mid = (c.s + c.e) / 2;
      const m = src.cues.find((x) => x.start <= mid && x.end >= mid) ||
        src.cues.find((x) => Math.abs(x.start - c.s) < 0.6);
      return m ? { ...c, o: m.text } : c;
    });
  }

  async function desktopReachable() {
    try {
      const r = await sendMsg({ type: 'ta:desktopHealth', timeoutMs: 1000 });
      return !!(r && r.ok);
    } catch (e) {
      if (e && e.contextInvalidated) throw e;
      return false;
    }
  }

  function sourceOf(track) {
    return settings.sourceLang && settings.sourceLang !== 'auto' ? settings.sourceLang : (normLang(track && track.lang) || 'en');
  }

  function cacheKey(track) {
    const sig = track.cues.length + ':' + fnv1a(track.cues.map((c) => c.text).join('\u0001'));
    // o estilo entra na chave: traduções antigas (de outro estilo/prompt) não voltam do cache
    // o glossário/termos protegidos também: mudar o glossário não devolve traduções antigas do cache
    const src = sourceOf(track);
    const tag = studyTagPure(studyPlan(src, targetLang()), studySetting());
    return `tr:${sig}:${src}>${targetLang()}${tag}:${translationStyle()}:${glossaryHash()}`;
  }

  // Hash curto do glossário ativo (termos protegidos do popup + conteúdo do glossário do App, quando houver)
  let desktopGlossaryFp = '';
  let effSlug = ''; // glossário em uso: o escolhido no popup, ou o da obra já salvo (só com o switch "reutilizar" ligado)
  function glossaryHash() {
    const raw = `${effSlug}|${settings.protectedTerms || ''}|${desktopGlossaryFp}`;
    return raw === '||' ? '0' : fnv1a(raw);
  }
  const isLocalGlossary = (slug) => String(slug || '').startsWith('local:');

  // termos do glossário: "local:obra-x" (chrome.storage.local, modo standalone) ou glossário do App Desktop
  async function glossaryTerms(slug) {
    if (!slug) return null;
    if (isLocalGlossary(slug)) {
      const id = 'obra:' + slug.slice(6);
      const r = await store.get(id);
      return (r[id] && r[id].termos) || null;
    }
    const r = await sendMsg({ type: 'ta:desktopGlossary', slug }).catch(() => null);
    return r && r.ok ? r.terms || {} : null;
  }

  // Reutilizar glossário da obra: OPT-IN (switch desligado por padrão); só procura o que o usuário já gerou e salvou
  async function resolveGlossarySlug() {
    effSlug = settings.glossarySlug || '';
    if (!effSlug && settings.reuseObraGlossary) {
      const r = await sendMsg({ type: 'ta:obraFind', raw: workRawTitle() }).catch(() => null);
      if (r && r.found) effSlug = r.found;
    }
    return effSlug;
  }

  async function refreshGlossaryFp() {
    await resolveGlossarySlug();
    if (!effSlug) { desktopGlossaryFp = ''; return; }
    const terms = await glossaryTerms(effSlug);
    desktopGlossaryFp = terms ? fnv1a(JSON.stringify(terms)) : '';
  }

  // ---- Glossário por obra (popup → "ta:workInfo"): título bruto da página + termos recorrentes da legenda (0 tokens)
  function workRawTitle() {
    const sels = {
      crunchyroll: ['h4.title a', '.show-title-link', '[class*="show-title"]'],
      netflix: ['[data-uia="video-title"]', '.video-title h4'],
      prime: ['.atvwebplayersdk-title-text', 'h1[data-automation-id="title"]'],
    }[platform()] || [];
    for (const s of sels) {
      try { const el = document.querySelector(s); if (el && el.textContent.trim()) return el.textContent.trim(); } catch (_) { /* ignora */ }
    }
    try { return window.top.document.title || document.title; } catch (_) { return document.title; }
  }

  const TERM_STOP = new Set(('the a an and but or if so then that this these those what when where who why how yes no not now just well oh hey hello please ' +
    'thank thanks sorry okay ok let lets its ill ive im dont cant wont you your we our they their he his she her it is are was were be do does did have has had ' +
    'will would can could should may might must mr mrs ms dr sir lord lady sensei senpai mom dad monday tuesday wednesday thursday friday saturday sunday ' +
    'january february march april may june july august september october november december i me my mine him them us there here come go get got look see listen wait ' +
    'stop right good great sure yeah tomorrow today tonight never always maybe still even only also too very much many some any all one two three first last ' +
    'o os as um uma mas que não sim eu tu ele ela nós eles elas meu minha seu sua el la los las un una pero si yo tú').split(' '));

  function localTerms(track, limit = 35) {
    if (!track || !track.cues) return [];
    const counts = new Map();
    const names = new Map();
    // coluna Name/Actor do .ass
    if (track.fmt === 'ass' && typeof track.body === 'string') {
      let fmt = null;
      for (const raw of track.body.split(/\r?\n/)) {
        const line = raw.trim();
        if (/^format:/i.test(line) && /start/i.test(line) && /text/i.test(line)) fmt = line.slice(7).split(',').map((c) => c.trim().toLowerCase());
        else if (fmt && line.startsWith('Dialogue:')) {
          const parts = line.slice(9).trimStart().split(',');
          for (const key of ['name', 'actor']) {
            const i = fmt.indexOf(key);
            const nm = i >= 0 && parts[i] ? parts[i].trim() : '';
            if (nm && !['default', 'narrator', 'sign', 'signs', 'title', 'op', 'ed', 'note'].includes(nm.toLowerCase())) names.set(nm, (names.get(nm) || 0) + 1);
          }
        }
      }
    }
    const re = /(?<![\p{L}\p{N}'’])[\p{Lu}][\p{L}'’-]{2,}(?:\s[\p{Lu}][\p{L}'’-]{2,}){0,2}/gu;
    for (const c of track.cues) {
      const line = String(c.text || '');
      for (const m of line.matchAll(re)) {
        const term = m[0].replace(/^[-'’]+|[-'’]+$/g, '');
        const before = line.slice(0, m.index).trimEnd();
        const sentenceStart = !before || /[.!?…:\-–"“«¿¡]$/.test(before);
        const words = term.split(' ');
        if (words.length === 1 && (sentenceStart || TERM_STOP.has(term.toLowerCase()))) continue;
        if (words.every((w) => TERM_STOP.has(w.toLowerCase()))) continue;
        counts.set(term, (counts.get(term) || 0) + 1);
      }
    }
    const out = [];
    const seen = new Set();
    for (const [nm] of [...names.entries()].sort((a, b) => b[1] - a[1])) if (!seen.has(nm.toLowerCase())) { seen.add(nm.toLowerCase()); out.push(nm); }
    for (const [t, n] of [...counts.entries()].sort((a, b) => b[1] - a[1])) if (n >= 2 && !seen.has(t.toLowerCase())) { seen.add(t.toLowerCase()); out.push(t); }
    return out.slice(0, limit).map((t) => t.slice(0, 60));
  }

  // Limpeza automática do cache de traduções: no máximo 200 vídeos e 60 dias (campo `created`)
  const CACHE_MAX_VIDEOS = 200, CACHE_MAX_DAYS = 60;
  async function pruneCache() {
    const all = await store.get(null);
    const entries = Object.entries(all).filter(([k, v]) => k.startsWith('tr:') && v && typeof v === 'object');
    if (!entries.length) return;
    const limit = Date.now() - CACHE_MAX_DAYS * 86400000;
    const last = (v) => Math.max(v.used || 0, v.created || 0);
    entries.sort((a, b) => last(b[1]) - last(a[1])); // LRU: usados por último primeiro
    const drop = new Set(entries.filter(([, v], i) => i >= CACHE_MAX_VIDEOS || (last(v) && last(v) < limit)).map(([k]) => k));
    if (!drop.size) return;
    const idx = Object.entries(all).filter(([k, v]) => k.startsWith('pg:') && drop.has(v)).map(([k]) => k);
    await store.remove([...drop, ...idx]);
  }

  async function tryLoadCacheForTrack(track) {
    if (!track || busy || mediaWait) return; // mídia do vídeo anterior ainda na tela: espera (mediaReady)
    const key = cacheKey(track);
    if (key === activeKey) return;
    const sid = sessionId, pk = pageKey();
    const r = await store.get(key);
    if (sid !== sessionId || busy) return; // vídeo trocou enquanto lia o cache
    if (r[key] && r[key].cues && activate(r[key].cues, key, r[key].source)) { store.set({ [pgKey(pk)]: key }); touchCache(key, r[key]); }
  }

  async function tryLoadCacheForPage() {
    const pk = pageKey(), sid = sessionId;
    lastPageKey = pk;
    const idxKey = pgKey(pk);
    const idx = await store.get(idxKey);
    const key = idx[idxKey];
    if (!key) return;
    // o índice pg: não carrega o glossário nem o par de idiomas: só aceita a entrada se o hash do glossário e
    // idioma de estudo + apoio salvos baterem com os atuais
    if (!String(key).endsWith(':' + glossaryHash())) return;
    const r = await store.get(key);
    const entry = r[key];
    if (!entry || !entry.cues || pageKey() !== pk || sid !== sessionId || activeCues) return;
    if ((entry.study || 'original') !== studySetting() || (entry.target && normLang(entry.target) !== targetLang())) return;
    if (activate(entry.cues, key, entry.source)) touchCache(key, entry);
  }

  // Fonte única por fala: {id, s, e, o (original), t (tradução), y (estudo), sp (apoio)} — o render lê
  // estudo e apoio SEMPRE do mesmo objeto. Só entra fala com tempo válido; ordenada por início (busca binária).
  function normalizeCues(cues) {
    const ok = (Array.isArray(cues) ? cues : []).filter((c) => c && Number.isFinite(c.s) && Number.isFinite(c.e) && c.e > c.s && (c.t || c.o));
    ok.sort((a, b) => a.s - b.s || a.e - b.e);
    ok.forEach((c, i) => { c.id = i; });
    return ok;
  }

  // Legenda compatível com o <video> atual: alguma fala dentro da duração (cache de outro vídeo não "ativa" nada)
  function fitsVideo(cues) {
    const d = video && video.duration;
    return !(Number.isFinite(d) && d > 0) || cues.some((c) => c.s <= d + 5);
  }

  function touchCache(key, entry) {
    if (!key || !entry || !String(key).startsWith('tr:') || Date.now() - (entry.used || entry.created || 0) < 3600000) return;
    store.set({ [key]: { ...entry, used: Date.now() } }).catch(() => {});
  }

  function activate(cues, key, src) {
    cues = normalizeCues(cues);
    if (!cues.length || !fitsVideo(cues)) { console.info('[Aiyori] legenda sem falas válidas para este vídeo:', key); return false; }
    activeCues = cues;
    activeKey = key;
    activeSrcLang = normLang(src) || activeSrcLang;
    overlayHidden = false;
    lastText = null;
    statusText = '';
    updateNativeSubs();
    return true;
  }

  function deactivate() {
    activeCues = null;
    activeKey = null;
    lastText = null;
    closePopover(false);
    updateNativeSubs();
  }

  // ------------------------------------------------------------------ proteção de termos (caminho Chrome)
  const HONORIFICS = 'san|kun|chan|sama|senpai|sensei|dono|tan|chin|nee|nii|neesan|niisan';
  function parseTerms(text) {
    const out = [];
    for (const line of String(text || '').split(/\r?\n/)) {
      const l = line.trim();
      if (!l || l.startsWith('#')) continue;
      const [orig, ...rest] = l.split('=');
      const o = orig.trim();
      if (o) out.push({ orig: o, repl: rest.length ? rest.join('=').trim() : o });
    }
    return out.sort((a, b) => b.orig.length - a.orig.length);
  }

  function escapeRe(s) { return s.replace(/[.*+?^${}()|[\]\\]/g, '\\$&'); }

  function protect(text, terms) {
    const map = [];
    const put = (value) => { map.push(value); return `__T${String(map.length).padStart(2, '0')}__`; };
    let out = text;
    if (settings.protectHonorifics) {
      out = out.replace(new RegExp(`\\b([A-Z][\\w'’]*(?:\\s[A-Z][\\w'’]*)?)-(${HONORIFICS})\\b`, 'g'), (m) => put(m));
      out = out.replace(/\b(senpai|sensei|onii-chan|onee-chan|onii-san|onee-san|nii-san|nee-san)\b/gi, (m) => put(m));
    }
    for (const t of terms) {
      out = out.replace(new RegExp(`\\b${escapeRe(t.orig)}\\b`, 'gi'), () => put(t.repl));
    }
    return { text: out, map };
  }

  function restore(text, map) {
    if (!map.length) return text;
    return text.replace(/_(?:\s*_)?\s*T\s*0*(\d{1,3})(?:\s*_){0,2}/gi, (m, n) => {
      const v = map[parseInt(n, 10) - 1];
      return v !== undefined ? v : m;
    });
  }

  // ------------------------------------------------------------------ tradução
  async function runPool(items, size, worker) {
    let i = 0;
    const runners = Array.from({ length: Math.min(size, items.length) }, async () => {
      while (i < items.length) {
        const idx = i++;
        await worker(items[idx], idx);
      }
    });
    await Promise.all(runners);
  }

  async function translateChrome(texts, src, tgt, onProgress) {
    const s = chromeLang(src), t = chromeLang(tgt);
    const availability = await self.Translator.availability({ sourceLanguage: s, targetLanguage: t });
    if (availability === 'unavailable') throw new Error(`Chrome Translator: ${s}→${t} unavailable`);
    setStatus(L('st_preparing'));
    const translator = await self.Translator.create({
      sourceLanguage: s,
      targetLanguage: t,
      monitor(m) {
        m.addEventListener('downloadprogress', (e) => setStatus(L('st_downloading_lang', { p: Math.round(e.loaded * 100) })));
      },
    });
    const terms = parseTerms(settings.protectedTerms);
    const out = new Array(texts.length);
    let done = 0;
    try {
      await runPool(texts, 4, async (txt, idx) => {
        const p = protect(txt, terms);
        try {
          out[idx] = restore(await translator.translate(p.text), p.map);
        } catch (err) {
          console.warn('[Aiyori] falha em uma fala:', err);
          out[idx] = txt;
        }
        done++;
        if (done % 5 === 0 || done === texts.length) onProgress(done / texts.length);
      });
    } finally {
      try { translator.destroy(); } catch (_) { /* ignora */ }
    }
    return out;
  }

  async function translateDesktop(texts, src, tgt, onProgress, allowLLM = true) {
    const out = [];
    const CHUNK = 40;
    for (let i = 0; i < texts.length; i += CHUNK) {
      const slice = texts.slice(i, i + CHUNK);
      const resp = await sendMsg({
        type: 'ta:desktopTranslate',
        payload: { texts: slice, source: src, target: tgt, glossary: isLocalGlossary(effSlug) ? null : (effSlug || null), allow_llm: allowLLM, style: translationStyle() },
      });
      if (!resp || !resp.ok) {
        // 1ª instalação: sem chave de IA, sem Chrome Translator e sem App → explica o que fazer (nunca só "app indisponível")
        const appDown = !resp || resp.network || /no_connection|timeout|desktop_unavailable/.test(resp.code || '');
        if (appDown && !llmConfigured() && !hasChromeTranslatorPure(self)) throw new Error(L('e_no_engine'));
        throw new Error(resp ? errText(resp) : (llmConfigured() ? L('err_no_desktop') : L('e_no_key_mobile')));
      }
      out.push(...resp.translations);
      onProgress(Math.min(1, (i + slice.length) / texts.length));
    }
    return out;
  }

  function llmConfigured() {
    const p = settings.llmProvider;
    return p && p !== 'offline' && String((settings.llmKeys || {})[p] || '').trim().length > 0;
  }

  async function llmGlossary() {
    const terms = {};
    if (effSlug) {
      const t = await glossaryTerms(effSlug);
      if (t) { Object.assign(terms, t); desktopGlossaryFp = fnv1a(JSON.stringify(t)); }
    }
    for (const t of parseTerms(settings.protectedTerms)) terms[t.orig] = t.repl;
    return terms;
  }

  // IA contextual: vídeo inteiro em lotes de até 50 falas (ids explícitos, ver background.js).
  // Devolve um array com null onde a IA falhou (essas falas vão para o motor offline).
  async function translateLLM(texts, src, tgt, onProgress, study = '') {
    const out = new Array(texts.length).fill(null);
    // 1 mensagem por lote de até 50 falas: progresso real e cancelamento entre lotes ao trocar de vídeo
    const size = Math.max(10, Math.min(50, Number(settings.llmBatchSize) || 50));
    const signal = sessionAbort.signal;
    const glossary = await llmGlossary();
    const batches = Math.ceil(texts.length / size);
    for (let b = 0; b < batches; b++) {
      if (signal.aborted) throw staleErr(); // vídeo trocado: não gasta cota com o vídeo anterior
      const start = b * size;
      const lines = texts.slice(start, start + size);
      setStatus(L('st_ai_batch', { p: settings.llmProvider, b: b + 1, n: batches }));
      const resp = await sendMsg({
        type: 'ta:llmTranslate',
        payload: { lines, context: texts.slice(Math.max(0, start - 8), start), source: src, target: tgt, glossary, style: translationStyle(), study },
      });
      if (!resp || !resp.ok) {
        out.aiFail = resp || { error: L('why_noresp') }; // erro real do provedor: preservado até o fim da cadeia
        console.warn('[Aiyori] LLM falhou:', resp);
        break;
      }
      resp.translations.forEach((t, i) => { if (t) out[start + i] = t; });
      onProgress(Math.min(1, (start + lines.length) / texts.length));
    }
    return out;
  }

  // Texto do erro real da IA (código traduzido + HTTP), usado quando não sobra motor offline
  function aiWhy(resp) { return aiWhyPure(errText(resp), resp); }

  // Motor offline de reserva. `aiFail` = resposta de erro da IA (se ela falhou): só tenta motores que existem
  // de verdade (Chrome Translator presente, App Desktop respondendo) e, se nenhum servir, mostra o erro da IA.
  // Motor offline de reserva para as falas que a IA não entregou. `ai` = { used: IA configurada, fail: resposta de erro
  // da IA (ou null), partial: a IA traduziu ao menos 1 fala }. Com IA configurada o App Desktop NUNCA é exigido:
  // sem motor offline as falas faltantes ficam no original (IA parcial) ou aparece o erro REAL da IA (IA falhou toda).
  async function translateOffline(texts, src, tgt, onProgress, allowDesktopLLM, ai = {}) {
    const aiFail = ai.fail || null;
    const hasChrome = hasChromeTranslatorPure(self);
    const engine = effectiveEnginePure(settings.engine, hasChrome);
    const failAI = (offlineErr) => {
      if (offlineErr) console.warn('[Aiyori] motor offline também falhou:', offlineErr);
      return new Error(L('e_ai_no_offline', { why: aiWhy(aiFail) }));
    };
    // sem motor offline utilizável: nunca "App indisponível" quando há IA
    const noEngine = (offlineErr) => {
      if (aiFail && !ai.partial) throw failAI(offlineErr);
      if (offlineErr) console.warn('[Aiyori] sem motor offline para as falas faltantes:', offlineErr);
      toast(aiFail ? L('t_ai_unavailable_kept', { why: aiWhy(aiFail), n: texts.length }) : L('t_ai_partial', { n: texts.length }), 7000);
      return texts.map(() => null); // quem chama mantém o texto original nessas falas
    };
    let chromeErr = null;
    if (engine !== 'desktop' && hasChrome) {
      try {
        if (aiFail) toast(L('t_ai_unavailable', { why: aiWhy(aiFail) }), 6000);
        setStatus(L('st_chrome'));
        return await translateChrome(texts, src, tgt, onProgress);
      } catch (err) {
        if (err && (err.contextInvalidated || err.stale)) throw err;
        if (engine === 'chrome') { if (ai.used) return noEngine(err); throw err; }
        chromeErr = err;
        console.warn('[Aiyori] Chrome Translator falhou, usando o app:', err);
      }
    }
    // com IA: o app só entra se já estiver no ar (ping curto, sempre DEPOIS da IA)
    if (ai.used && !(await desktopReachable())) return noEngine(chromeErr);
    if (aiFail && !hasChrome) toast(L('t_ai_unavailable', { why: aiWhy(aiFail) }), 6000);
    setStatus(L('st_desktop'));
    try {
      return await translateDesktop(texts, src, tgt, onProgress, allowDesktopLLM);
    } catch (err) {
      if ((err && err.contextInvalidated) || !ai.used) throw err;
      return noEngine(err);
    }
  }

  function cuesToVtt(cues) {
    const ts = (sec) => {
      const ms = Math.max(0, Math.round(sec * 1000));
      const p = (n, w = 2) => String(n).padStart(w, '0');
      return `${p(Math.floor(ms / 3600000))}:${p(Math.floor(ms / 60000) % 60)}:${p(Math.floor(ms / 1000) % 60)}.${p(ms % 1000, 3)}`;
    };
    return 'WEBVTT\n\n' + cues.map((c, i) => `${i + 1}\n${ts(c.start)} --> ${ts(c.end)}\n${c.text}\n`).join('\n');
  }

  // Envia a legenda capturada para o App Desktop (POST /translate-episode). null = app indisponível.
  async function translateViaDesktop(track, src, tgt, study = '') {
    if (isLocalGlossary(effSlug)) return null; // glossário só da extensão (standalone): vai pela IA direta com os termos
    setStatus(L('st_desktop'));
    const nativeFmt = track.body && ['ass', 'vtt', 'srt'].includes(track.fmt);
    const payload = {
      // o app lê .ass/.vtt/.srt; TTML, json3/srv3 e segmentos HLS vão convertidos em VTT
      content: nativeFmt ? track.body : cuesToVtt(track.cues),
      format: nativeFmt ? track.fmt : 'vtt',
      source: src,
      target: tgt,
      glossary: isLocalGlossary(effSlug) ? null : (effSlug || null),
      skip_signs: !!settings.skipSigns,
      style: translationStyle(),
      study: study || 'original',
    };
    try {
      const r = await sendMsg({ type: 'ta:desktopEpisode', payload });
      if (r && r.ok && Array.isArray(r.cues) && r.cues.length) {
        return {
          cues: r.cues.map((c) => ({ s: c.s, e: c.e, t: wrap2(c.t), o: c.o || '', ...(c.y ? { y: wrap2(c.y) } : {}), ...(c.sp ? { sp: wrap2(c.sp) } : {}) })),
          engine: 'App · ' + (r.engine || ''),
        };
      }
      console.info('[Aiyori] App Desktop indisponível, traduzindo pela extensão:', r && r.error);
    } catch (e) {
      if (e && e.contextInvalidated) throw e;
      console.info('[Aiyori] App Desktop indisponível:', e && e.message);
    }
    return null;
  }

  async function translateAll(texts, src, tgt, onProgress) {
    let out = new Array(texts.length).fill(null);
    const useLLM = llmConfigured();
    let aiFail = null;
    if (useLLM) {
      try {
        out = await translateLLM(texts, src, tgt, onProgress);
        aiFail = out.aiFail || null;
      } catch (err) {
        if (err && (err.contextInvalidated || err.stale)) throw err;
        aiFail = { error: String((err && err.message) || err) };
        console.warn('[Aiyori] LLM falhou:', err);
      }
    }
    const missing = [];
    out.forEach((t, i) => { if (!t) missing.push(i); });
    if (missing.length) {
      if (useLLM && missing.length < texts.length) setStatus(L('st_completing', { n: missing.length }));
      const fb = await translateOffline(missing.map((i) => texts[i]), src, tgt, onProgress, !useLLM,
        { used: useLLM, fail: aiFail, partial: out.some(Boolean) });
      missing.forEach((idx, j) => { out[idx] = fb[j]; });
    }
    return out;
  }

  // Caso C (ponte de 3 idiomas): 1 chamada em lote devolve {t: apoio, y: estudo} por fala;
  // o que faltar (ou sem IA) é traduzido em 2 passos offline, um idioma de cada vez.
  async function translateAllDual(texts, src, tgt, study, onProgress) {
    let out = new Array(texts.length).fill(null);
    const useLLM = llmConfigured();
    let aiFail = null;
    if (useLLM) {
      try { out = await translateLLM(texts, src, tgt, onProgress, study); aiFail = out.aiFail || null; } catch (err) {
        if (err && (err.contextInvalidated || err.stale)) throw err;
        aiFail = { error: String((err && err.message) || err) };
        console.warn('[Aiyori] LLM (3 idiomas) falhou:', err);
      }
    }
    const sup = out.map((o) => (o && o.t) || null), stu = out.map((o) => (o && o.y) || null);
    const missing = [];
    texts.forEach((_, i) => { if (!sup[i] || !stu[i]) missing.push(i); });
    if (missing.length) {
      const sub = missing.map((i) => texts[i]);
      if (useLLM && missing.length < texts.length) setStatus(L('st_completing', { n: missing.length }));
      const ai = { used: useLLM, fail: aiFail, partial: sup.some(Boolean) || stu.some(Boolean) };
      const a = await translateOffline(sub, src, tgt, onProgress, !useLLM, ai);
      const b = await translateOffline(sub, src, study, onProgress, !useLLM, ai);
      // o que a IA já entregou (apoio OU estudo) nunca é trocado por null do motor offline
      missing.forEach((idx, j) => { sup[idx] = a[j] || sup[idx]; stu[idx] = b[j] || stu[idx]; });
    }
    return { sup, stu };
  }

  // Erro de "sessão trocada": o vídeo mudou enquanto traduzia → resultado descartado em silêncio
  function staleErr() { const e = new Error('stale session'); e.stale = true; return e; }
  function checkSession(sid) { if (sid !== sessionId || sessionAbort.signal.aborted) throw staleErr(); }

  async function pretranslate(forceTranslate = false) {
    if (contextDead || !extAlive()) { markDead(); return { ok: false, error: reloadMsg() }; }
    if (busy) return { ok: false, error: L('t_busy') };
    const sid = sessionId, pk = pageKey(); // tudo abaixo pertence a ESTE vídeo
    if (!tracks.size) {
      window.postMessage({ type: 'TA_REPLAY_REQUEST' }, '*');
      await requestCaptured();
      await scanHtml5Tracks();
      if (sid !== sessionId) return { ok: false, stale: true };
    }
    // YouTube: dá um instante para chegar a faixa no idioma original (buscada em segundo plano)
    const hasSource = () => [...tracks.values()].some((t) => t.lang && !t.machine && !langMatches(t, targetLang()));
    if (platform() === 'youtube' && tracks.size && !hasSource()) {
      const first = [...tracks.values()].find((t) => t.srcUrl);
      if (first) await ensureYoutubeSource(first.srcUrl, first.lang).catch(() => {});
      for (let i = 0; i < 12 && !hasSource(); i++) await new Promise((r) => setTimeout(r, 250));
    }
    // Legenda oficial no idioma de destino: só quando NÃO há como traduzir (sem IA e app fechado)
    const official = officialTargetTrack();
    const sourceTrack = [...tracks.values()].find((t) => !t.machine && t.lang && !langMatches(t, targetLang()));
    if (official && !forceTranslate && (!sourceTrack || (!llmConfigured() && !(await desktopReachable())))) {
      if (sid !== sessionId) return { ok: false, stale: true };
      const cues = attachOriginals(official.cues.map((c) => ({ s: c.start, e: c.end, t: wrap2(c.text), o: '' })));
      activate(cues, 'official:' + official.url, sourceTrack ? sourceTrack.lang : official.lang);
      toast(L('t_official', { lang: official.lang }), 6000);
      return { ok: true, official: true };
    }
    const track = pickTrack();
    if (!track) {
      toast(L('t_no_subs'));
      return { ok: false, error: L('t_no_subs') };
    }
    busy = true;
    try {
      const src = sourceOf(track), tgt = targetLang();
      const plan = studyPlan(src, tgt);
      const studyAt = studySetting();
      const study = plan === 'A' ? '' : studyAt;
      await refreshGlossaryFp();
      const key = cacheKey(track);
      let cues = null;
      let engineName = '';
      // 1º: App Desktop (IA + glossário personalizado) — só SEM IA configurada na extensão.
      // Com Gemini/Groq + chave o modo é standalone: IA direta via HTTPS, sem consultar o 127.0.0.1 antes.
      if (useDesktopFirstPure(settings.pipeline, llmConfigured())) {
        const r = await translateViaDesktop(track, src, tgt, study);
        if (r) { cues = r.cues; engineName = r.engine; }
      }
      // 2º: a própria extensão (IA direta pelo background.js → Chrome Translator → offline)
      if (!cues) {
        const uniq = [...new Set(track.cues.map((c) => norm(c.text)))].filter(Boolean);
        setStatus(L('st_progress', { p: 0 }));
        const prog = (p) => setStatus(L('st_progress', { p: Math.round(p * 100) }));
        let sup = null, stu = null;
        if (plan === 'C') ({ sup, stu } = await translateAllDual(uniq, src, tgt, study, prog));
        else if (plan === 'B') { sup = uniq; stu = await translateAll(uniq, src, study, prog); } // apoio já é o idioma do vídeo
        else { sup = await translateAll(uniq, src, tgt, prog); stu = plan === 'S' ? sup : null; }
        const dict = new Map(uniq.map((u, i) => [u, sup[i] || u]));
        const sdict = stu ? new Map(uniq.map((u, i) => [u, stu[i] || u])) : null;
        cues = track.cues.map((c) => {
          const k = norm(c.text);
          const cue = { s: c.start, e: c.end, t: wrap2(dict.get(k) || c.text), o: c.text, ...(c.pos === 'top' ? { pos: 'top' } : {}) };
          if (sdict) cue.y = wrap2(sdict.get(k) || c.text);
          if (plan === 'S') cue.sp = wrap2(c.text); // estudo = apoio: a linha de apoio passa a ser o original
          return cue;
        });
        engineName = llmConfigured() ? L('engine_ai', { p: settings.llmProvider }) : L('engine_offline');
      }
      // garante o texto original em cada fala (legenda dupla do Modo Estudante)
      cues.forEach((c, i) => {
        const tc = track.cues[i];
        if (!tc || Math.abs(tc.start - c.s) >= 0.05) return;
        if (!c.o) c.o = tc.text;
        if (tc.pos === 'top' && !c.pos) c.pos = 'top'; // o App Desktop não conhece a posição: reaplica pelo índice
      });
      checkSession(sid); // resposta atrasada do vídeo anterior: não grava índice nem ativa no vídeo novo
      const title = (() => { try { return window.top.document.title; } catch (_) { return document.title; } })();
      await store.set({
        [key]: { cues, src: track.url, page: pk, title, source: src, target: tgt, study: studyAt, created: Date.now() },
        [pgKey(pk, tgt)]: key,
      });
      checkSession(sid);
      if (!activate(cues, key, src)) { toast(L('t_no_subs')); return { ok: false, error: L('t_no_subs') }; }
      pruneCache().catch(() => {});
      toast(L('t_done', { n: cues.length, engine: engineName }));
      countTranslation();
      return { ok: true };
    } catch (err) {
      if (err && err.stale) { console.info('[Aiyori] tradução do vídeo anterior descartada'); return { ok: false, stale: true }; }
      statusText = '';
      if ((err && err.contextInvalidated) || isInvalidated(err)) {
        markDead();
        return { ok: false, error: reloadMsg() };
      }
      console.warn('[Aiyori]', err); // erro esperado (sem chave, app fechado…): aviso, não erro de página
      const msg = String(err && err.message ? err.message : err);
      toast(L('t_error', { err: msg }), 7000);
      return { ok: false, error: msg };
    } finally {
      if (sid === sessionId) busy = false; // a sessão nova já começou livre (resetVideoSession)
    }
  }

  // ------------------------------------------------------------------ apoio (banner discreto a cada 5 vídeos)
  async function countTranslation() {
    const r = await store.get('translatedCount');
    const n = (Number(r.translatedCount) || 0) + 1;
    await store.set({ translatedCount: n });
    if (n % 5 === 0) showSupportBanner(n).catch(() => {});
  }

  // só links https:// são abertos (config de apoio vem de arquivo editável)
  const safeHttps = (u) => (typeof u === 'string' && /^https:\/\//i.test(u.trim()) ? u.trim() : '');
  const supportHasContent = (cfg) => !!(cfg && (cfg.pix_chave || safeHttps(cfg.link_apoio_br) || safeHttps(cfg.link_apoio_global) || safeHttps(cfg.link_github)));

  async function openSupportLink() {
    try {
      const r = await sendMsg({ type: 'ta:support' });
      const cfg = (r && r.support) || {};
      const pt = normLang(settings.uiLang) === 'pt-BR';
      const link = (pt ? cfg.link_apoio_br : cfg.link_apoio_global) || cfg.link_apoio_global || cfg.link_apoio_br || cfg.link_github;
      if (safeHttps(link)) window.open(safeHttps(link), '_blank', 'noopener');
      else toast(L('support_unconfigured'), 5000);
    } catch (_) { /* ignora */ }
  }

  async function showSupportBanner(n) {
    // nunca em tela cheia, em vídeo estreito (<400px), com "não mostrar mais" ou sem nenhum link/Pix configurado
    if (document.fullscreenElement || !video || video.clientWidth < 400) return;
    const flag = await store.get('supportBannerOff');
    if (flag.supportBannerOff) return;
    const r = await sendMsg({ type: 'ta:support' }).catch(() => null);
    if (!supportHasContent(r && r.support)) return;
    ensureUI();
    if (bannerEl) bannerEl.remove();
    bannerEl = document.createElement('div');
    bannerEl.className = 'ta-banner';
    const txt = document.createElement('span');
    txt.textContent = '♥ ' + L('banner_support', { n });
    const go = document.createElement('button');
    go.className = 'ta-banner-go';
    go.textContent = L('banner_btn');
    go.addEventListener('click', (e) => { e.stopPropagation(); openSupportLink(); bannerEl && bannerEl.remove(); }, true);
    const x = document.createElement('button');
    x.className = 'ta-banner-x';
    x.textContent = '✕';
    x.title = L('a11y_close');
    x.setAttribute('aria-label', L('a11y_close'));
    x.addEventListener('click', (e) => { e.stopPropagation(); bannerEl && bannerEl.remove(); }, true);
    const never = document.createElement('button');
    never.className = 'ta-banner-x ta-banner-never';
    never.textContent = L('banner_never');
    never.addEventListener('click', (e) => { e.stopPropagation(); store.set({ supportBannerOff: true }); bannerEl && bannerEl.remove(); }, true);
    stopPlayerEvents(bannerEl);
    bannerEl.append(txt, go, never, x);
    root.appendChild(bannerEl);
    setTimeout(() => { if (bannerEl) { bannerEl.remove(); bannerEl = null; } }, 15000);
  }

  // ------------------------------------------------------------------ UI / overlay
  function setStatus(t) { statusText = t; }

  // Erros do background/app chegam com `code` estável → texto traduzido (e_<code>); o `error` cru é só diagnóstico
  function errText(resp) {
    if (!resp) return L('why_noresp');
    if (resp.status === 429) return L('why_429');
    if (resp.network) return L('why_offline');
    if (resp.code && (STR['e_' + resp.code] !== undefined || STR_FALLBACK['e_' + resp.code] !== undefined)) return L('e_' + resp.code);
    return resp.error || L('e_unknown');
  }

  function stopPlayerEvents(el) {
    ['mousedown', 'mouseup', 'pointerdown', 'pointerup', 'pointercancel', 'click', 'dblclick', 'touchstart', 'touchmove', 'touchend'].forEach((ev) =>
      el.addEventListener(ev, (e) => e.stopPropagation(), false)
    );
  }

  function makeToggle(cls, kbd, fn) {
    const b = document.createElement('button');
    b.type = 'button';
    b.className = 'ta-tgl ' + cls;
    b.setAttribute('role', 'switch');
    const l = document.createElement('span');
    l.className = 'ta-tgl-l';
    const k = document.createElement('kbd');
    k.textContent = kbd;
    const sw = document.createElement('span');
    sw.className = 'ta-sw';
    b.append(l, k, sw);
    b._l = l;
    b.addEventListener('click', (e) => { e.preventDefault(); e.stopPropagation(); fn(); }, true);
    return b;
  }

  function setPanel(open) {
    panelOpen = !!open;
    if (panelEl) panelEl.classList.toggle('ta-open', panelOpen);
    if (logoEl) logoEl.classList.toggle('ta-open', panelOpen);
  }

  // AySans a partir dos bytes (fetch no mundo isolado + FontFace): CSP font-src do site não se aplica
  let fontLoaded = false;
  function loadOverlayFont() {
    if (fontLoaded || !globalThis.FontFace || !document.fonts) return;
    fontLoaded = true;
    fetch(chrome.runtime.getURL('fonts/GoogleSans.ttf'))
      .then((r) => (r.ok ? r.arrayBuffer() : Promise.reject(new Error('font'))))
      .then((buf) => { const f = new FontFace('AySans', buf, { weight: '400 700', display: 'swap' }); document.fonts.add(f); return f.load(); })
      .catch(() => { /* fica a fonte do sistema */ });
  }

  function ensureUI() {
    if (root) return;
    loadOverlayFont();
    root = document.createElement('div');
    root.className = 'ta-root';
    root.dataset.theme = uiTheme;
    subEl = document.createElement('div');
    subEl.className = 'ta-sub';
    subTopEl = document.createElement('div');
    subTopEl.className = 'ta-sub ta-sub-top'; // falas com \an8 / estilo Top (placas, letreiros, TV) — como o player nativo

    // botão único: logo do Aiyori (36px) minimizado por padrão + bolinha de status
    logoEl = document.createElement('button');
    logoEl.className = 'ta-logo';
    logoEl.type = 'button';
    const img = document.createElement('img');
    img.alt = L('a11y_logo');
    img.draggable = false;
    try { img.src = chrome.runtime.getURL('icons/icon48.png'); } catch (_) { /* contexto invalidado */ }
    const dot = document.createElement('span');
    dot.className = 'ta-dot';
    logoEl.append(img, dot);
    logoEl.addEventListener('click', (e) => {
      e.preventDefault();
      e.stopPropagation();
      if (contextDead || !extAlive()) { markDead(); reloadTab(); return; }
      setPanel(!panelOpen);
    }, true);

    // mini-painel ancorado abaixo da logo
    panelEl = document.createElement('div');
    panelEl.className = 'ta-panel';
    const head = document.createElement('div');
    head.className = 'ta-panel-head';
    const title = document.createElement('span');
    title.className = 'ta-panel-title';
    title.textContent = 'Aiyori';
    const minBtn = document.createElement('button');
    minBtn.type = 'button';
    minBtn.className = 'ta-min';
    minBtn.textContent = '—';
    minBtn.title = L('a11y_minimize');
    minBtn.setAttribute('aria-label', L('a11y_minimize'));
    minBtn.addEventListener('click', (e) => { e.preventDefault(); e.stopPropagation(); setPanel(false); }, true);
    head.append(title, minBtn);
    btnEl = document.createElement('button');
    btnEl.className = 'ta-btn';
    btnEl.type = 'button';
    btnEl.addEventListener('click', (e) => {
      e.preventDefault();
      e.stopPropagation();
      if (contextDead || !extAlive()) { markDead(); reloadTab(); return; }
      if (busy) return;
      if (activeCues && !e.shiftKey) { overlayHidden = !overlayHidden; lastText = null; updateNativeSubs(); return; }
      pretranslate(e.shiftKey); // o clique fornece a ativação de usuário exigida por Translator.create()
    }, true);
    statusEl = document.createElement('div');
    statusEl.className = 'ta-status';
    tglStudy = makeToggle('ta-study', 'Alt+D', toggleStudent);
    tglInvert = makeToggle('ta-invert', 'Alt+I', toggleInvert);
    tglNative = makeToggle('ta-native', 'Alt+N', toggleNative);
    // botões táteis (celular, sem teclado): repetir fala e salvar no Caderno
    const actions = document.createElement('div');
    actions.className = 'ta-actions';
    const mkAct = (txt, fn, titleKey) => {
      const b = document.createElement('button');
      b.type = 'button';
      b.className = 'ta-act';
      b.textContent = txt;
      b.title = L(titleKey);
      b.setAttribute('aria-label', L(titleKey));
      b.addEventListener('click', (e) => { e.preventDefault(); e.stopPropagation(); fn(); }, true);
      stopPlayerEvents(b);
      return b;
    };
    actions.append(mkAct('↺', repeatLine, 'act_repeat'), mkAct('★', saveCurrentLine, 'act_save'));
    panelEl.append(head, btnEl, statusEl, tglStudy, tglInvert, tglNative, actions);

    toastEl = document.createElement('div');
    toastEl.className = 'ta-toast';
    popEl = document.createElement('div');
    popEl.className = 'ta-pop';
    for (const el of [logoEl, panelEl, popEl, subEl, subTopEl]) stopPlayerEvents(el);
    // não rouba o foco do player (Espaço/setas continuam funcionando depois de clicar no painel)
    for (const el of [logoEl, panelEl]) el.addEventListener('mousedown', (e) => e.preventDefault(), false);
    root.append(subEl, subTopEl, logoEl, panelEl, toastEl, popEl);
  }

  // clicar fora do painel minimiza de volta para a logo
  window.addEventListener('pointerdown', (e) => {
    if (!panelOpen || !root) return;
    const path = typeof e.composedPath === 'function' ? e.composedPath() : [e.target];
    if (!path.includes(root)) setPanel(false);
  }, true);

  // rótulos, estado dos toggles e status do painel (barato: só escreve quando muda)
  function syncPanel() {
    const lab = busy ? L('btn_translating') : buttonLabel();
    if (btnEl.textContent !== lab) btnEl.textContent = lab;
    btnEl.classList.toggle('ta-btn-busy', busy);
    btnEl.title = activeCues ? L('btn_title_active') : L('btn_title_idle');
    const st = busy ? (statusText || L('btn_translating')) : activeCues ? L('panel_status_on') : tracks.size ? L('panel_status_ready') : L('btn_waiting');
    if (statusEl.textContent !== st) statusEl.textContent = st;
    const set = (el, key, on, dim) => {
      const t = L(key);
      if (el._l.textContent !== t) el._l.textContent = t;
      el.classList.toggle('ta-on', !!on);
      el.classList.toggle('ta-dim', !!dim);
      el.setAttribute('aria-checked', on ? 'true' : 'false');
    };
    set(tglStudy, 'panel_student', settings.studentMode);
    set(tglInvert, 'panel_invert', settings.student_invert_subtitles, !settings.studentMode);
    set(tglNative, 'panel_native', settings.hide_native_subtitles);
    logoEl.title = L('logo_title');
    logoEl.setAttribute('aria-label', L('logo_title'));
    try { const im = logoEl.querySelector('img'); if (im) im.alt = L('a11y_logo'); } catch (_) { /* ignora */ }
    logoEl.classList.toggle('ta-active', !!activeCues && !overlayHidden && !busy);
    logoEl.classList.toggle('ta-busy', busy);
  }

  // Desmonta tudo o que é do vídeo: texto, botão, painel, popover e a classe que oculta a legenda nativa
  function teardownUI() {
    overlayUp = false;
    if (root) root.style.display = 'none';
    if (subEl) { subEl.textContent = ''; subEl.style.display = 'none'; }
    if (subTopEl) { subTopEl.textContent = ''; subTopEl.style.display = 'none'; }
    lastText = null;
    setPanel(false);
    closePopover(false);
    if (toastEl) toastEl.classList.remove('ta-show');
    updateNativeSubs();
  }

  // O <video> sumiu/ficou oculto/trocou de rota: nada do vídeo anterior pode aparecer na home ou no próximo vídeo
  function videoLost() {
    try { clearNativeDomMarks(); } catch (_) { /* ignora */ }
    teardownUI();
    deactivate();
    lastPageKey = null; // quando um vídeo voltar, o cache do episódio é relido
  }

  let toastTimer = null;
  function toast(msg, ms = 4000) {
    if (contextDead) return;
    ensureUI();
    toastEl.textContent = msg;
    toastEl.classList.add('ta-show');
    clearTimeout(toastTimer);
    toastTimer = setTimeout(() => toastEl && toastEl.classList.remove('ta-show'), ms);
  }

  // Só vale um <video> REAL do player: conectado, visível, >= 250x150, fora de miniaturas de preview em hover
  // (ytd-video-preview…) e em rota de reprodução (/watch no YouTube/Netflix/Crunchyroll, player ativo no Prime Video).
  const PREVIEW_SEL = 'ytd-video-preview, #video-preview, #inline-preview-player, ytd-moving-thumbnail-renderer, ytd-thumbnail, ytd-rich-item-renderer, ytd-grid-video-renderer';

  function routeAllowsPlayer() {
    const p = platform();
    if (p === 'youtube') return /^\/(watch|shorts|live|embed)(\/|$)/.test(location.pathname);
    if (p === 'netflix') return /^\/watch(\/|$)/.test(location.pathname);
    if (p === 'crunchyroll') return /\/watch\//.test(topHref()) || /\/watch\//.test(location.href);
    return true;
  }

  function usableVideo(v) {
    if (!v || !v.isConnected) return false;
    const r = v.getBoundingClientRect();
    if (r.width < 250 || r.height < 150) return false;
    try { if (v.closest(PREVIEW_SEL)) return false; } catch (_) { /* ignora */ }
    return true;
  }

  function visibleVideo(v) {
    try {
      const cs = getComputedStyle(v);
      if (cs.display === 'none' || cs.visibility === 'hidden' || parseFloat(cs.opacity) === 0) return false;
      if (typeof v.checkVisibility === 'function' && !v.checkVisibility({ checkOpacity: true, checkVisibilityCSS: true })) return false;
      const r = v.getBoundingClientRect();
      if (r.bottom <= 0 || r.right <= 0 || r.top >= innerHeight || r.left >= innerWidth) return false;
    } catch (_) { /* ignora */ }
    return true;
  }

  function primePlayerOk(v) {
    if (platform() !== 'prime') return true;
    try { if (v.closest('.webPlayerSDKContainer, .webPlayerContainer, #dv-web-player, .atvwebplayersdk-overlays-container')) return true; } catch (_) { /* ignora */ }
    const r = v.getBoundingClientRect();
    return r.width * r.height >= innerWidth * innerHeight * 0.5; // trailers do carrossel são pequenos
  }

  // <video> no DOM comum e dentro de Shadow Roots abertos (players como web components)
  function queryAllVideos(root = document, depth = 0) {
    let out = [];
    try { out = Array.from(root.querySelectorAll('video')); } catch (_) { return out; }
    if (depth > 6) return out;
    try {
      for (const el of root.querySelectorAll('*')) {
        if (el.shadowRoot) out = out.concat(queryAllVideos(el.shadowRoot, depth + 1));
      }
    } catch (_) { /* ignora */ }
    return out;
  }

  function findVideo() {
    if (!routeAllowsPlayer()) return null;
    let best = null, area = 0;
    for (const v of queryAllVideos()) {
      if (!usableVideo(v) || !visibleVideo(v) || !primePlayerOk(v)) continue;
      const r = v.getBoundingClientRect();
      const a = r.width * r.height;
      if (a > area) { best = v; area = a; }
    }
    return best;
  }

  // Sem colisão: com a legenda nativa oculta o Aiyori fica na base (6%); com ela visível, sobe 10 pontos (16%)
  function subBottom() {
    const b = Number(settings.bottom);
    const base = Number.isFinite(b) ? b : 6;
    return settings.hide_native_subtitles ? base : base + 10;
  }

  function applyStyle(heightPx) {
    const fontPx = Math.max(12, (settings.fontSize / 100) * heightPx);
    if (!styleDirty && Math.abs(fontPx - lastFontPx) < 0.5) return;
    styleDirty = false;
    lastFontPx = fontPx;
    const w = Number(settings.outlineWidth) || 0;
    const c = settings.outlineColor;
    const shadows = [];
    if (w > 0) {
      for (let a = 0; a < 16; a++) {
        const ang = (a / 16) * Math.PI * 2;
        shadows.push(`${(Math.cos(ang) * w).toFixed(1)}px ${(Math.sin(ang) * w).toFixed(1)}px 0 ${c}`);
      }
    }
    const common = {
      fontFamily: settings.fontFamily,
      fontSize: fontPx + 'px',
      fontWeight: settings.bold ? '700' : '400',
      color: settings.textColor,
      textShadow: shadows.join(','),
      background: settings.bgOpacity > 0 ? `rgba(0,0,0,${settings.bgOpacity / 100})` : 'transparent',
    };
    Object.assign(subEl.style, common, { bottom: subBottom() + '%' });
    Object.assign(subTopEl.style, common, { top: '5%', bottom: 'auto' }); // mesma tipografia, ancorado no topo
  }

  // índices das falas ativas no tempo t
  function activeIndexes(t) {
    const cues = activeCues;
    if (!cues || !cues.length) return [];
    let lo = 0, hi = cues.length - 1, idx = -1;
    while (lo <= hi) {
      const mid = (lo + hi) >> 1;
      if (cues[mid].s <= t) { idx = mid; lo = mid + 1; } else hi = mid - 1;
    }
    const out = [];
    for (let i = idx; i >= 0 && i > idx - 30; i--) if (cues[i].e > t && cues[i].s <= t) out.unshift(i);
    return out;
  }

  // Palavras clicáveis (Intl.Segmenter entende japonês/chinês/coreano sem espaços)
  // linha de estudo (interativa) e linha de apoio de uma fala: A = original/tradução · B/C = tradução no idioma de estudo
  const studyText = (c) => c.y || c.o;
  const supportText = (c) => (c.sp !== undefined ? c.sp : c.t);
  const studyLangOf = (c) => (c.y ? studySetting() : activeSrcLang);

  function wordSpans(text, lang, cue) {
    const frag = document.createDocumentFragment();
    const segs = tokenizeWordsPure(text, chromeLang(lang) || undefined);
    for (const s of segs) {
      if (s.segment === '\n') { frag.appendChild(document.createElement('br')); continue; }
      if (!s.isWordLike) { frag.appendChild(document.createTextNode(s.segment)); continue; }
      const w = document.createElement('span');
      w.className = 'ta-word';
      w.textContent = s.segment;
      w.addEventListener('click', (e) => { e.preventDefault(); e.stopPropagation(); openExplain(s.segment, cue, w); }, true);
      frag.appendChild(w);
    }
    return frag;
  }

  // Falas visíveis agora, separadas por posição. Filtros: sem duplicatas idênticas; na troca (<150 ms para acabar e já
  // existe uma fala nova na mesma posição) só a nova aparece; no máximo 2 blocos por posição (os mais recentes).
  const MAX_STACK = 2, SWAP_MS = 0.15;
  function visibleCues(t) {
    const out = { bottom: [], top: [] };
    const seen = new Set();
    for (const i of activeIndexes(t)) {
      const c = activeCues[i];
      const pos = c.pos === 'top' ? 'top' : 'bottom';
      const key = pos + '|' + c.t + '|' + (c.o || '');
      if (seen.has(key)) continue;
      seen.add(key);
      out[pos].push(i);
    }
    for (const pos of ['bottom', 'top']) {
      let list = out[pos].sort((a, b) => activeCues[a].s - activeCues[b].s || a - b);
      list = list.filter((i) => !(activeCues[i].e - t < SWAP_MS && list.some((j) => activeCues[j].s > activeCues[i].s)));
      // celular em retrato (vídeo baixo): 1 fala por posição, para nunca encostarem
      out[pos] = list.slice(-(video && video.clientHeight > 0 && video.clientHeight < 300 ? 1 : MAX_STACK));
    }
    return out;
  }

  // Um par isolado por fala: linha principal + linha de apoio juntas (.aiyori-cue)
  function buildCue(c, dual, inverted) {
    const wrap = document.createElement('div');
    wrap.className = 'aiyori-cue';
    wrap.dataset.cueId = String(c.id); // estudo e apoio deste bloco vêm do MESMO objeto (mesmo id)
    const tr = document.createElement('div');
    tr.className = 'ta-tr';
    tr.textContent = flowText(dual && c.o ? supportText(c) : c.t);
    let orig = null;
    if (dual && c.o) {
      orig = document.createElement('div');
      orig.className = 'ta-orig';
      orig.appendChild(wordSpans(flowText(studyText(c)), studyLangOf(c), c));
      const bulb = document.createElement('span');
      bulb.className = 'ta-bulb';
      bulb.textContent = '💡';
      bulb.title = L('pop_explain_line');
      bulb.setAttribute('role', 'button');
      bulb.setAttribute('aria-label', L('pop_explain_line'));
      bulb.addEventListener('click', (e) => { e.preventDefault(); e.stopPropagation(); openExplain(norm(studyText(c)), c, bulb); }, true);
      orig.appendChild(bulb);
    }
    // padrão: original (apoio) em cima + tradução embaixo · invertido: tradução (apoio) em cima + original embaixo
    if (orig && inverted) wrap.append(tr, orig);
    else if (orig) wrap.append(orig, tr);
    else wrap.appendChild(tr);
    return wrap;
  }

  function renderSub(vis) {
    subEl.textContent = '';
    subTopEl.textContent = '';
    const all = vis.bottom.concat(vis.top).map((i) => activeCues[i]);
    const dual = !!settings.studentMode && all.some((c) => c.o);
    const inverted = dual && !!settings.student_invert_subtitles;
    for (const el of [subEl, subTopEl]) {
      el.classList.toggle('ta-dual', dual);
      el.classList.toggle('aiyori-student-inverted', inverted);
    }
    for (const i of vis.bottom) subEl.appendChild(buildCue(activeCues[i], dual, inverted));
    for (const i of vis.top) subTopEl.appendChild(buildCue(activeCues[i], dual, inverted));
  }

  function buttonLabel() {
    if (contextDead) return reloadMsg();
    if (busy) return statusText || L('btn_translating');
    if (activeCues) return overlayHidden ? L('btn_show') : L('btn_hide');
    if (!tracks.size) return L('btn_waiting');
    return L('btn_translate');
  }

  function frame() {
    if (!engineOn) return;
    engineRaf = requestAnimationFrame(frame);
    if (contextDead) { showReloadButton(); return; }
    if (!video || !usableVideo(video)) { if (overlayUp) teardownUI(); return; }
    ensureUI();
    overlayUp = true;
    root.style.display = '';

    const host = document.fullscreenElement && document.fullscreenElement !== video
      ? document.fullscreenElement
      : document.documentElement;
    if (root.parentNode !== host) host.appendChild(root);

    const r = video.getBoundingClientRect();
    root.style.left = r.left + 'px';
    root.style.top = r.top + 'px';
    root.style.width = r.width + 'px';
    root.style.height = r.height + 'px';
    applyStyle(r.height);

    const showUI = settings.showButton !== false;
    logoEl.style.display = showUI ? '' : 'none';
    if (!showUI && panelOpen) setPanel(false);
    syncPanel();

    let vis = { bottom: [], top: [] };
    if (activeCues && settings.overlayEnabled && !overlayHidden) {
      vis = visibleCues(video.currentTime - (Number(settings.offset) || 0));
    }
    const sig = vis.bottom.join(',') + '/' + vis.top.join(',') + '|' + (settings.studentMode ? 'd' : 'n') + (settings.student_invert_subtitles ? 'i' : '');
    if (sig !== lastText) {
      lastText = sig;
      renderSub(vis);
      subEl.style.display = vis.bottom.length ? 'flex' : 'none';
      subTopEl.style.display = vis.top.length ? 'flex' : 'none';
    }
  }

  // ------------------------------------------------------------------ Modo Estudante
  function currentCue() {
    if (!activeCues || !video) return null;
    const idxs = activeIndexes(video.currentTime - (Number(settings.offset) || 0));
    if (idxs.length) return activeCues[idxs[idxs.length - 1]];
    // entre falas: a última que já passou
    const t = video.currentTime;
    let last = null;
    for (const c of activeCues) { if (c.s <= t) last = c; else break; }
    return last;
  }

  async function toggleStudent() {
    const r = await store.get('settings');
    const next = { ...(r.settings || {}), studentMode: !settings.studentMode };
    settings.studentMode = next.studentMode;
    await store.set({ settings: next });
    lastText = null;
    toast(settings.studentMode ? L('t_dual_on') : L('t_dual_off'), 2500);
  }

  // Liga/desliga o ocultamento da legenda nativa na hora (botão CC e atalho N); vale para todos os frames e o App
  async function toggleNative() {
    const r = await store.get('settings');
    const val = !settings.hide_native_subtitles;
    const next = { ...(r.settings || {}), hide_native_subtitles: val, hide_native_ts: Date.now() };
    delete next.hideNativeSubs;
    settings.hide_native_subtitles = val;
    settings.hide_native_ts = next.hide_native_ts;
    styleDirty = true;
    updateNativeSubs();
    await store.set({ settings: next });
    sendMsg({ type: 'ta:syncPrefs' }).catch(() => {});
    toast(val ? L('t_native_hidden') : L('t_native_shown'), 2500);
  }

  // Modo Estudante: original como legenda principal ⇄ tradução principal (botão ⇅ e atalho I)
  async function toggleInvert() {
    const r = await store.get('settings');
    const val = !settings.student_invert_subtitles;
    const next = { ...(r.settings || {}), student_invert_subtitles: val, student_invert_ts: Date.now() };
    settings.student_invert_subtitles = val;
    settings.student_invert_ts = next.student_invert_ts;
    lastText = null;
    await store.set({ settings: next });
    sendMsg({ type: 'ta:syncPrefs' }).catch(() => {});
    toast(val ? L('t_invert_on') : L('t_invert_off'), 2500);
  }

  function repeatLine() {
    const c = currentCue();
    if (!c || !video) return;
    video.currentTime = Math.max(0, c.s - 0.05 + (Number(settings.offset) || 0));
    video.play().catch(() => {});
    toast(L('t_repeat'), 1500);
  }

  async function saveVocab(item) {
    try {
      const r = await sendMsg({ type: 'ta:vocabSave', item });
      if (r && r.ok) { toast(L('t_saved') + (r.where === 'local' ? ' (' + L('t_saved_local') + ')' : ''), 2500); return true; }
    } catch (_) { /* ignora */ }
    toast(L('t_save_failed'), 3000);
    return false;
  }

  function saveCurrentLine() {
    const c = currentCue();
    if (!c) { toast(L('t_nothing_to_save'), 2000); return; }
    saveVocab({
      termo: '', frase: norm(studyText(c) || ''), traducao: '', traducao_frase: norm(supportText(c) || ''),
      idioma_origem: studyLangOf(c), idioma_destino: targetLang(), fonte: topHref(),
      titulo: (() => { try { return window.top.document.title; } catch (_) { return document.title; } })(),
      tempo: video ? String(Math.round(video.currentTime)) : '',
    });
  }

  function closePopover(resume = true) {
    if (!popEl) return;
    popEl.classList.remove('ta-show');
    popEl.textContent = '';
    if (resume && popState && popState.wasPlaying && video) video.play().catch(() => {});
    popState = null;
  }

  function el(tag, cls, text) {
    const e = document.createElement(tag);
    if (cls) e.className = cls;
    if (text != null) e.textContent = text;
    return e;
  }

  // 🔊 sempre disponível quando o navegador tem speechSynthesis (a lista de vozes pode chegar depois: não bloqueia o botão)
  let voiceCache = [];
  try {
    if ('speechSynthesis' in window) {
      voiceCache = window.speechSynthesis.getVoices() || [];
      window.speechSynthesis.onvoiceschanged = () => { try { voiceCache = window.speechSynthesis.getVoices() || []; } catch (_) { /* ignora */ } };
    }
  } catch (_) { /* ignora */ }
  function speechAvailable() {
    return settings.ttsEngine === 'gemini' || ('speechSynthesis' in window && typeof SpeechSynthesisUtterance !== 'undefined');
  }
  // "Automática": vozes neurais/online primeiro (mesmo ranking de tts_manager.js)
  function voiceScore(v) {
    const n = String(v.name || '');
    return (/natural/i.test(n) ? 50 : 0) + (/neural/i.test(n) ? 40 : 0) + (/online/i.test(n) ? 30 : 0) + (/google/i.test(n) ? 20 : 0)
      + (/enhanced|premium/i.test(n) ? 10 : 0) + (v.localService === false ? 5 : 0);
  }
  function speakNative(text, lang) {
    try {
      if (!('speechSynthesis' in window) || typeof SpeechSynthesisUtterance === 'undefined') return;
      const code = SPEECH_LANG[normLang(lang)] || 'en-US';
      const u = new SpeechSynthesisUtterance(text);
      u.lang = code;
      u.rate = Number(settings.ttsRate) || 1;
      const pool = voiceCache.length ? voiceCache : window.speechSynthesis.getVoices();
      const same = pool.filter((x) => String(x.lang).toLowerCase().startsWith(code.split('-')[0].toLowerCase()));
      const region = (x) => Number(String(x.lang).toLowerCase() === code.toLowerCase());
      const v = same.find((x) => x.name === settings.ttsVoice) || same.sort((a, b) => voiceScore(b) - voiceScore(a) || region(b) - region(a))[0];
      if (v) u.voice = v;
      window.speechSynthesis.cancel();
      window.speechSynthesis.speak(u);
    } catch (_) { /* sem voz: ignora */ }
  }
  // Voz Natural (Gemini): o background sintetiza (chave salva + cache); falhou → voz do navegador, em silêncio
  let ttsAudio = null;
  let ttsSeq = 0;
  async function speak(text, lang) {
    if (!text) return;
    const mine = ++ttsSeq;
    if (ttsAudio) { ttsAudio.pause(); ttsAudio = null; }
    if (settings.ttsEngine !== 'gemini') { speakNative(text, lang); return; }
    try {
      if ('speechSynthesis' in window) window.speechSynthesis.cancel();
      const r = await sendMsg({ type: 'ta:tts', text, voice: settings.ttsGeminiVoice || '' });
      if (mine !== ttsSeq) return;
      if (!r || !r.ok) { speakNative(text, lang); return; }
      const bytes = Uint8Array.from(atob(r.audio), (ch) => ch.charCodeAt(0));
      const url = URL.createObjectURL(new Blob([bytes], { type: 'audio/wav' }));
      const rate = Number(settings.ttsRate) || 1;
      try {
        ttsAudio = new Audio(url);
        ttsAudio.preservesPitch = true;
        ttsAudio.defaultPlaybackRate = ttsAudio.playbackRate = rate;
        ttsAudio.addEventListener('ended', () => URL.revokeObjectURL(url));
        await ttsAudio.play();
      } catch (_) { // a CSP do site pode bloquear blob: em <audio>; o Web Audio não depende dela
        URL.revokeObjectURL(url);
        const ac = new AudioContext();
        const source = ac.createBufferSource();
        source.buffer = await ac.decodeAudioData(bytes.buffer);
        source.playbackRate.value = rate;
        source.connect(ac.destination);
        source.onended = () => ac.close();
        source.start();
      }
    } catch (_) { if (mine === ttsSeq) speakNative(text, lang); }
  }

  // Flip automático (abaixo se a legenda é do topo ou falta espaço acima) + clamp de 12px dentro do container do player
  function positionPopover(popoverEl, anchorEl) {
    if (!popoverEl || !anchorEl || !root) return;
    const M = 12;
    const rr = root.getBoundingClientRect();
    const ar = anchorEl.getBoundingClientRect();
    const ph = popoverEl.offsetHeight, pw = popoverEl.offsetWidth;
    const isTop = !!(anchorEl.closest && anchorEl.closest('.ta-sub-top, .aiyori-top')) || (subTopEl && subTopEl.contains(anchorEl));
    const spaceAbove = ar.top - rr.top - M;
    const below = isTop || spaceAbove < ph + 10;
    let top = below ? ar.bottom - rr.top + 10 : ar.top - rr.top - ph - 10;
    let left = ar.left - rr.left + ar.width / 2 - pw / 2;
    top = Math.min(Math.max(M, top), Math.max(M, rr.height - ph - M));
    left = Math.min(Math.max(M, left), Math.max(M, rr.width - pw - M));
    popoverEl.style.bottom = 'auto';
    popoverEl.style.top = top + 'px';
    popoverEl.style.left = left + 'px';
    popoverEl.dataset.flip = below ? 'below' : 'above';
  }

  function popButton(cls, label, aria, fn) {
    const b = el('button', cls, label);
    b.type = 'button';
    b.title = aria;
    b.setAttribute('aria-label', aria);
    stopPlayerEvents(b);
    b.addEventListener('click', (e) => { e.preventDefault(); e.stopPropagation(); fn(); }, true);
    return b;
  }

  async function openExplain(word, cue, anchor) {
    if (!video || contextDead) return;
    ensureUI();
    const wasPlaying = popState ? popState.wasPlaying : !video.paused;
    video.pause();
    popState = { wasPlaying };
    popEl.textContent = '';
    const head = el('div', 'ta-pop-head');
    const closeBtn = el('button', 'ta-pop-x', '✕');
    closeBtn.title = L('a11y_close');
    closeBtn.setAttribute('aria-label', L('a11y_close'));
    head.append(el('span', 'ta-pop-word', word), closeBtn);
    head.lastChild.addEventListener('click', (e) => { e.stopPropagation(); closePopover(true); }, true);
    const body = el('div', 'ta-pop-body', L('pop_loading'));
    const sl0 = studyLangOf(cue);
    const sentence = norm(studyText(cue) || '');
    // 🔊 da palavra/expressão (sempre visível quando há speechSynthesis, mesmo com study_lang original e sem vozes carregadas)
    if (speechAvailable()) head.insertBefore(popButton('ta-pop-speak', '🔊', L('pop_speak'), () => speak(word, sl0)), closeBtn);
    // barra de ações: ouvir a frase inteira + voltar o vídeo ao início da fala
    const actions = el('div', 'ta-pop-actions');
    if (speechAvailable()) actions.appendChild(popButton('ta-pop-act ta-pop-sentence', '🔊 ' + L('pop_hear_sentence'), L('pop_hear_sentence'), () => speak(sentence, sl0)));
    if (video && cue && typeof cue.s === 'number') {
      actions.appendChild(popButton('ta-pop-act ta-pop-replay', '↺ ' + L('pop_hear_video'), L('pop_hear_video'), () => {
        video.currentTime = Math.max(0, cue.s - 0.05 + (Number(settings.offset) || 0));
        video.play().catch(() => {});
      }));
    }
    popEl.append(head, body, actions);
    popEl.classList.add('ta-show');
    positionPopover(popEl, anchor); // 1ª vez: estado de carregamento

    let data = null;
    try {
      const r = await sendMsg({
        type: 'ta:explain',
        payload: {
          word, sentence: norm(studyText(cue) || ''), translation: norm(supportText(cue) || ''),
          source: studyLangOf(cue), target: targetLang(), study_lang: studyLangOf(cue), support_lang: targetLang(),
        },
      });
      if (r && r.ok) data = r.result;
      else throw new Error(r ? aiWhy(r) : L('why_noresp')); // erro real da IA (texto traduzido + HTTP)
    } catch (e) {
      if (!popState) return;
      body.textContent = L('pop_error', { err: e.message || e });
      positionPopover(popEl, anchor);
      return;
    }
    if (!popState) return; // fechado enquanto carregava
    body.textContent = '';
    const sl = studyLangOf(cue);
    // pronúncia (leitura/romanização/IPA + guia fonético no idioma de apoio) — só textContent
    if (data.pronunciation) body.appendChild(el('div', 'ta-pop-pron', data.pronunciation));
    body.appendChild(el('div', 'ta-pop-tr', data.traducao || '—'));
    // sentido literal (ao pé da letra) + sentido real/funcional na cena
    if (data.literal) {
      const lit = el('div', 'ta-pop-sense');
      lit.append(el('span', 'ta-pop-label', L('pop_literal')), el('div', 'ta-pop-lit', data.literal));
      body.appendChild(lit);
    }
    const real = data.funcional || data.nota;
    if (real) {
      const fn = el('div', 'ta-pop-sense');
      fn.append(el('span', 'ta-pop-label', L('pop_real')), el('div', 'ta-pop-note', '💡 ' + real));
      body.appendChild(fn);
    }
    if (data.exemplo) {
      const ex = el('div', 'ta-pop-ex');
      ex.appendChild(el('div', 'ta-pop-label', L('pop_example')));
      ex.appendChild(el('div', 'ta-pop-ex-o', data.exemplo));
      if (data.exemplo_traducao) ex.appendChild(el('div', 'ta-pop-ex-t', data.exemplo_traducao));
      body.appendChild(ex);
    }
    if (data.engine === 'offline') body.appendChild(el('div', 'ta-pop-hint', L('pop_offline_note')));
    const save = el('button', 'ta-pop-save', L('pop_save'));
    save.addEventListener('click', async (e) => {
      e.stopPropagation();
      save.disabled = true;
      const ok = await saveVocab({
        termo: word, frase: norm(studyText(cue) || ''), traducao: data.traducao || '', traducao_frase: norm(supportText(cue) || ''),
        pronunciacao: data.pronunciation || '',
        literal: data.literal || '', nota: data.funcional || data.nota || '', exemplo: data.exemplo || '', exemplo_traducao: data.exemplo_traducao || '',
        idioma_origem: sl, idioma_destino: targetLang(), fonte: topHref(), // frente = estudo → verso = apoio (ex.: ru→pt-BR)
        titulo: (() => { try { return window.top.document.title; } catch (_) { return document.title; } })(),
        tempo: video ? String(Math.round(video.currentTime)) : '',
      });
      save.textContent = ok ? L('pop_saved') : L('pop_save');
      save.disabled = ok;
    }, true);
    body.appendChild(save);
    positionPopover(popEl, anchor); // 2ª vez: conteúdo final (altura real maior)
  }

  // Atalhos: Alt+D (legenda dupla) · Alt+R (repetir fala) · Alt+S (salvar frase) · Alt+N (legenda nativa) · Alt+I (inverter destaque) · Esc
  // (com Alt nunca colidem com o YouTube, onde "i" é miniplayer etc.; e.code evita depender do layout/AltGr)
  // Esc minimiza o mini-painel flutuante da logo (sem engolir o Esc do player: tela cheia continua saindo)
  window.addEventListener('keydown', (e) => {
    if (e.key === 'Escape' && panelOpen && !popState && !e.ctrlKey && !e.altKey && !e.metaKey) setPanel(false);
  }, true);
  window.addEventListener('keydown', (e) => {
    if (!video || !activeCues || contextDead) return;
    // composedPath()[0] enxerga o alvo real mesmo dentro de Shadow DOM (e.target vira o host)
    const t = (typeof e.composedPath === 'function' && e.composedPath()[0]) || e.target;
    if (t && (t.isContentEditable || /^(input|textarea|select)$/i.test(t.tagName || ''))) return;
    if (e.key === 'Escape' && popState && !e.ctrlKey && !e.altKey && !e.metaKey) { closePopover(true); e.stopImmediatePropagation(); return; }
    if (!e.altKey || e.ctrlKey || e.metaKey || e.shiftKey) return;
    const k = String((/^Key[A-Z]$/.test(e.code || '') ? e.code.slice(3) : e.key) || '').toLowerCase();
    if (!['d', 'r', 's', 'n', 'i'].includes(k)) return;
    e.preventDefault();
    e.stopImmediatePropagation();
    if (k === 'd') toggleStudent();
    else if (k === 'r') repeatLine();
    else if (k === 's') saveCurrentLine();
    else if (k === 'n') toggleNative();
    else if (k === 'i') toggleInvert();
  }, true);

  // ------------------------------------------------------------------ mensagens do popup / background
  function onRuntimeMessage(msg, _sender, sendResponse) {
    // legenda capturada em qualquer lugar da aba (rede, Worker do JASSUB, outro frame)
    if (msg && msg.type === 'SUBTITLE_CAPTURED') {
      if (typeof msg.body === 'string') queueSubtitle(msg.url, msg.body, msg.lang, msg.source);
      return false;
    }
    if (!msg || typeof msg.type !== 'string' || !msg.type.startsWith('ta:')) return false;
    const relevant = !!video || tracks.size > 0;
    if (!relevant && msg.type !== 'ta:status') return false;

    if (msg.type === 'ta:status') {
      const t = pickTrack();
      let nativeTracks = 0;
      try { for (const tt of Array.from((video && video.textTracks) || [])) if (/subtitles|captions/.test(tt.kind)) nativeTracks++; } catch (_) { /* ignora */ }
      sendResponse({
        top: window === window.top,
        videoEls: queryAllVideos().length,
        nativeTracks,
        hasVideo: !!video,
        platform: platform(),
        tracks: [...tracks.values()].map((x) => ({ url: x.url, cues: x.cues.length, lang: x.lang })),
        best: t ? t.url : null,
        active: !!activeCues,
        key: activeKey,
        busy,
        status: statusText,
        chromeTranslator: hasChromeTranslatorPure(self),
        page: pageKey(),
      });
      return false;
    }
    if (msg.type === 'ta:debugCues') { // diagnóstico: falas visíveis agora (mesmo objeto que o render usa)
      const t = video ? video.currentTime - (Number(settings.offset) || 0) : 0;
      const vis = activeCues && video ? visibleCues(t) : { bottom: [], top: [] };
      sendResponse({
        time: t, total: activeCues ? activeCues.length : 0,
        cues: vis.bottom.concat(vis.top).map((i) => {
          const c = activeCues[i];
          return { id: c.id, start: c.s, end: c.e, original: c.o || '', study: studyText(c) || '', support: supportText(c) || '', t: c.t };
        }),
      });
      return false;
    }
    if (msg.type === 'ta:workInfo') {
      sendResponse({ raw: workRawTitle(), terms: localTerms(pickTrack()), platform: platform() });
      return false;
    }
    if (msg.type === 'ta:pretranslate') {
      pretranslate(!!msg.force).then(sendResponse);
      return true;
    }
    if (msg.type === 'ta:toggle') {
      overlayHidden = !overlayHidden;
      lastText = null;
      updateNativeSubs();
      sendResponse({ hidden: overlayHidden });
      return false;
    }
    if (msg.type === 'ta:clearEpisode') {
      const keys = [pgKey()];
      if (activeKey) keys.push(activeKey);
      if (platform() === 'crunchyroll') crForget(crEpisodeId());
      store.remove(keys).then(() => { deactivate(); sendResponse({ ok: true }); });
      return true;
    }
    return false;
  }

  try {
    chrome.runtime.onMessage.addListener((msg, sender, sendResponse) => {
      try {
        return onRuntimeMessage(msg, sender, sendResponse);
      } catch (e) {
        if (isInvalidated(e)) markDead(); else console.warn('[Aiyori] mensagem:', e);
        return false;
      }
    });
  } catch (e) { if (isInvalidated(e)) contextDead = true; }

  // ------------------------------------------------------------------ legenda nativa de cada plataforma
  // YouTube: .ytp-caption-window-container · Netflix: .player-timedtext · Prime Video: .atvwebplayersdk-captions-overlay
  // Crunchyroll: canvas do JASSUB/libass/Velocity · HTML5: video::cue + track.mode (regras em styles.css sob html.aiyori-hide-native)
  // Só oculta quando a legenda do Aiyori está VISÍVEL e settings.hide_native_subtitles === true.
  const hiddenNative = new Set();
  const hiddenTracks = new Set();

  function nativeSubCanvases() {
    const found = new Set(document.querySelectorAll(
      'canvas.libassjs-canvas, #velocity-canvas, canvas.jassub, .JASSUB canvas, .libassjs-canvas-parent canvas, #vilosVttJs canvas'
    ));
    if (video) {
      // qualquer <canvas> sobreposto ao vídeo com largura >= 50% dele (legendas ASS desenhadas em canvas)
      const vr = video.getBoundingClientRect();
      if (vr.width > 0) {
        for (const c of document.getElementsByTagName('canvas')) {
          if (c.closest('.ta-root')) continue;
          const cr = c.getBoundingClientRect();
          const overlaps = cr.right > vr.left && cr.left < vr.right && cr.bottom > vr.top && cr.top < vr.bottom;
          if (overlaps && cr.width >= vr.width * 0.5) found.add(c);
        }
      }
    }
    return found;
  }

  // ---- players HTML5 genéricos: <style> dentro do Shadow Root do <video> + fallback por texto (classes dinâmicas/Tailwind)
  const SHADOW_HIDE_CSS = 'video::cue{color:transparent!important;background:transparent!important;text-shadow:none!important}' +
    '.vjs-text-track-display,.vjs-text-track-cue,.jw-captions,.plyr__captions,.shaka-text-container,.vp-captions,.mejs__captions-layer,.bitmovinplayer-subtitles{opacity:0!important;visibility:hidden!important;pointer-events:none!important}';
  const shadowStyled = new Set();
  function syncShadowStyle(hide) {
    try {
      const rootNode = video && video.getRootNode && video.getRootNode();
      if (hide && rootNode && rootNode.host && rootNode instanceof ShadowRoot && !shadowStyled.has(rootNode)) {
        const st = document.createElement('style');
        st.setAttribute('data-aiyori-shadow-hide', '');
        st.textContent = SHADOW_HIDE_CSS;
        rootNode.appendChild(st);
        shadowStyled.add(rootNode);
      }
    } catch (_) { /* ignora */ }
    if (!hide) {
      for (const r of shadowStyled) { try { r.querySelectorAll('style[data-aiyori-shadow-hide]').forEach((n) => n.remove()); } catch (_) { /* ignora */ } }
      shadowStyled.clear();
    }
  }

  const foldText = (t) => String(t || '').toLowerCase().replace(/[^\p{L}\p{N}]+/gu, ' ').trim();
  const CONTROL_SEL = 'button,input,select,textarea,[role="slider"],[role="button"],[role="menu"],[role="progressbar"]';
  let lastDomScan = 0;
  let domMarked = false;
  function clearNativeDomMarks() {
    if (!domMarked) return;
    domMarked = false;
    try { document.querySelectorAll('[data-aiyori-native-sub]').forEach((n) => n.removeAttribute('data-aiyori-native-sub')); } catch (_) { /* ignora */ }
  }
  // Procura, dentro do container do <video>, a caixa de legenda do site cujo texto bate com a fala original atual
  function markNativeDomSub() {
    if (platform() !== 'generic' || !video) return;
    const now = Date.now();
    if (now - lastDomScan < 400) return;
    lastDomScan = now;
    // fala atual e as vizinhas (tolera players que trocam a legenda alguns décimos antes/depois)
    const c = currentCue();
    if (!c || !activeCues) return;
    const wants = [activeCues[c.id - 1], c, activeCues[c.id + 1]].map((x) => foldText(x && x.o)).filter((w) => w.length >= 3);
    if (!wants.length) return;
    const vr = video.getBoundingClientRect();
    const varea = vr.width * vr.height;
    // contêiner do player: sobe do <video> enquanto o pai ainda é do tamanho do player
    let player = video.parentElement;
    for (let i = 0; i < 4 && player && player.parentElement && player.parentElement !== document.body; i++) {
      const pr = player.parentElement.getBoundingClientRect();
      if (pr.width * pr.height > varea * 1.6) break;
      player = player.parentElement;
    }
    if (!player) return;
    const parea = Math.max(varea, player.getBoundingClientRect().width * player.getBoundingClientRect().height);
    let best = null, bestLen = Infinity;
    for (const el of player.querySelectorAll('*')) {
      if (el === video || el.contains(video) || el.closest('.ta-root, [data-aiyori-native-sub]') || /aiyori/.test(String(el.getAttribute('class') || '')) || el.matches(CONTROL_SEL) || el.closest(CONTROL_SEL)) continue;
      if (!el.firstElementChild && !el.textContent) continue;
      const txt = foldText(el.textContent);
      if (!txt) continue;
      const same = wants.some((want) => txt.length <= want.length * 1.5 + 6 &&
        (txt === want || (txt.length >= 8 && (want.includes(txt) || txt.includes(want)))));
      if (!same) continue;
      const r = el.getBoundingClientRect();
      if (r.width < 2 || r.height < 2 || r.right <= vr.left || r.left >= vr.right || r.bottom <= vr.top || r.top >= vr.bottom) continue;
      if (txt.length < bestLen) { best = el; bestLen = txt.length; }
    }
    if (!best) return;
    // sobe até a caixa imediata da legenda (sem video, sem controles, < 40% do player)
    let box = best;
    while (box.parentElement && box.parentElement !== player) {
      const par = box.parentElement;
      const r = par.getBoundingClientRect();
      if (par.contains(video) || par.querySelector(CONTROL_SEL) || r.width * r.height >= parea * 0.4 || foldText(par.textContent) !== foldText(box.textContent)) break;
      box = par;
    }
    box.setAttribute('data-aiyori-native-sub', '1');
    domMarked = true;
  }

  function nativeHideActive() {
    return !!(activeCues && settings.overlayEnabled && !overlayHidden && settings.hide_native_subtitles && video && usableVideo(video) && !contextDead);
  }

  function updateNativeSubs() {
    crPublish();
    const hide = nativeHideActive();
    try { document.documentElement.classList.toggle('aiyori-hide-native', hide); } catch (_) { /* ignora */ }
    syncShadowStyle(hide);
    if (hide) markNativeDomSub(); else clearNativeDomMarks();
    if (hide) {
      for (const c of nativeSubCanvases()) {
        if (!hiddenNative.has(c)) c.dataset.taPrevOpacity = c.style.opacity || '';
        if (c.style.getPropertyValue('opacity') !== '0' || c.style.getPropertyPriority('opacity') !== 'important') {
          c.style.setProperty('opacity', '0', 'important');
        }
        hiddenNative.add(c);
      }
      // players HTML5: a faixa nativa que estava aparecendo vira "hidden" (os cues continuam acessíveis)
      for (const tt of Array.from((video && video.textTracks) || [])) {
        if (/subtitles|captions/.test(tt.kind) && tt.mode === 'showing') {
          try { tt.mode = 'hidden'; hiddenTracks.add(tt); } catch (_) { /* ignora */ }
        }
      }
    } else {
      if (hiddenNative.size) {
        for (const c of hiddenNative) {
          c.style.removeProperty('opacity');
          if (c.dataset.taPrevOpacity) c.style.opacity = c.dataset.taPrevOpacity;
          delete c.dataset.taPrevOpacity;
        }
        hiddenNative.clear();
      }
      if (hiddenTracks.size) {
        for (const tt of hiddenTracks) { try { if (tt.mode === 'hidden') tt.mode = 'showing'; } catch (_) { /* ignora */ } }
        hiddenTracks.clear();
      }
    }
  }

  // ---------- Crunchyroll: legenda gravada no vídeo (hardsub do player Bitmovin) ----------
  // Não existe nó de legenda para esconder: o interceptor.js troca o stream por hardSubs.none (vídeo limpo)
  // quando localStorage['aiyori-cr'] = {on, ids:[episódios com tradução Aiyori]}. Mudou a opção com o vídeo já
  // carregado → recarrega o player na mesma posição (uma vez, com trava contra laço).
  let crStream = null; // {id, variant, rewritten}
  let crPrefSig = '';

  function crEpisodeId() {
    const m = topHref().match(/crunchyroll\.com\/(?:[a-z-]+\/)?watch\/([A-Z0-9]+)/i);
    return m ? m[1].toUpperCase() : '';
  }

  function crPublish() {
    if (platform() !== 'crunchyroll') return;
    const id = crEpisodeId();
    let pref = {};
    try { pref = JSON.parse(localStorage.getItem('aiyori-cr') || '{}'); } catch (_) { pref = {}; }
    let ids = Array.isArray(pref.ids) ? pref.ids : [];
    if (id && activeCues && !ids.includes(id)) ids = [...ids, id].slice(-300);
    const on = !!(settings.hide_native_subtitles && settings.overlayEnabled);
    const sig = on + '|' + ids.join(',');
    if (sig === crPrefSig) return;
    crPrefSig = sig;
    try { localStorage.setItem('aiyori-cr', JSON.stringify({ on, ids })); } catch (_) { /* ignora */ }
  }

  function crForget(id) {
    try {
      const pref = JSON.parse(localStorage.getItem('aiyori-cr') || '{}');
      pref.ids = (pref.ids || []).filter((x) => x !== id);
      localStorage.setItem('aiyori-cr', JSON.stringify(pref));
      crPrefSig = '';
    } catch (_) { /* ignora */ }
  }

  function crReload(mode) {
    const id = crEpisodeId();
    const guardKey = 'aiyori-cr-reload';
    try {
      const last = JSON.parse(sessionStorage.getItem(guardKey) || '{}');
      if (last.id === id && last.mode === mode && Date.now() - last.ts < 60000) return; // trava anti-laço
      sessionStorage.setItem(guardKey, JSON.stringify({ id, mode, ts: Date.now() }));
      if (video) sessionStorage.setItem('aiyori-resume', JSON.stringify({ id, t: video.currentTime, play: !video.paused }));
    } catch (_) { return; }
    toast(L(mode === 'clean' ? 't_cr_clean' : 't_cr_native'), 3000);
    setTimeout(() => { try { window.top.location.reload(); } catch (_) { location.reload(); } }, 700);
  }

  function crCheck() {
    if (platform() !== 'crunchyroll' || !crStream || !video) return;
    const id = crEpisodeId();
    if (!id || crStream.id !== id) return;
    const on = !!(settings.hide_native_subtitles && settings.overlayEnabled);
    if (on && activeCues && crStream.variant !== 'clean') crReload('clean');
    else if (!on && crStream.rewritten) crReload('native');
  }

  // A Crunchyroll já retoma do progresso salvo; aqui só fazemos o ajuste fino. Seek direto em trecho fora do buffer
  // trava o player Bitmovin (MSE), por isso só pulamos quando o alvo já está carregado.
  let resumeDone = false;
  function crResume() {
    if (resumeDone || !video || !(video.duration > 0) || video.readyState < 3) return;
    let r;
    try { r = JSON.parse(sessionStorage.getItem('aiyori-resume') || 'null'); } catch (_) { r = null; }
    resumeDone = true;
    if (!r || r.id !== crEpisodeId()) return;
    sessionStorage.removeItem('aiyori-resume');
    const b = video.buffered;
    let inBuffer = false;
    for (let i = 0; i < b.length; i++) if (r.t >= b.start(i) && r.t <= b.end(i) - 0.5) inBuffer = true;
    if (Math.abs(video.currentTime - r.t) > 3 && inBuffer) video.currentTime = r.t;
    if (!r.play && !video.paused) video.pause();
  }

  window.addEventListener('message', (e) => {
    if (e.source !== window || !e.data || e.data.type !== 'TA_CR_STREAM') return;
    crStream = { id: String(e.data.id || '').toUpperCase(), variant: String(e.data.variant || ''), rewritten: !!e.data.rewritten };
  });
  if (platform() === 'crunchyroll') window.postMessage({ type: 'TA_CR_STREAM_REQUEST' }, '*');

  // Blindagem: players recriam o canvas/contêiner da legenda a qualquer momento → reaplica no próximo frame
  // (ativo só enquanto o motor completo roda, i.e. há um <video> na página)
  let nativeMoPending = false;
  let nativeMo = null;
  try {
    nativeMo = new MutationObserver(() => {
      if (nativeMoPending || !nativeHideActive()) return;
      nativeMoPending = true;
      requestAnimationFrame(() => { nativeMoPending = false; updateNativeSubs(); });
    });
  } catch (_) { /* ignora */ }

  // ------------------------------------------------------------------ inicialização
  // Troca de vídeo/episódio sem F5 (SPA, novo src, iframe recarregado): zera TUDO do vídeo anterior.
  // sessionId + AbortController descartam a tradução que ainda estiver em andamento (resposta atrasada do vídeo A
  // nunca chega no vídeo B). Legendas capturadas DEPOIS da troca de rota (routeAt) são do vídeo novo e ficam.
  function resetVideoSession(reason = '') {
    sessionId++;
    try { sessionAbort.abort(); } catch (_) { /* ignora */ }
    sessionAbort = new AbortController();
    const since = routeAt || Date.now();
    const ytNow = youtubeId(topHref()) || youtubeId(location.href);
    for (const [k, t] of [...tracks.entries()]) {
      const keep = ytNow ? k.startsWith(`yt:${ytNow}:`) : (t.ts >= since && platform() !== 'youtube');
      if (!keep) tracks.delete(k);
    }
    seenBodies.clear();
    fetchedTrackSrc.clear();
    pendingSubs.length = 0;
    busy = false;
    statusText = '';
    overlayHidden = false;
    deactivate();
    clearNativeDomMarks();
    ttsSeq++; // voz da fala anterior não toca no vídeo novo
    if (ttsAudio) { try { ttsAudio.pause(); } catch (_) { /* ignora */ } ttsAudio = null; }
    try { if ('speechSynthesis' in window) window.speechSynthesis.cancel(); } catch (_) { /* ignora */ }
    if (bannerEl) { bannerEl.remove(); bannerEl = null; }
    // interceptor (replay) e background (legendas da aba) esquecem o que é anterior à troca
    window.postMessage({ type: 'TA_SESSION_RESET', since }, '*');
    sendMsg({ type: 'ta:resetTabSubs', since, keepYt: ytNow || '' }).catch(() => {});
    if (reason) console.info('[Aiyori] novo vídeo detectado (' + reason + '): sessão ' + sessionId);
    // o cache do vídeo novo só volta quando a MÍDIA nova carregar (o player ainda mostra o episódio anterior por
    // alguns instantes depois do pushState); sem src conhecido, ou após 8 s, carrega direto
    const sig = mediaSig(video);
    if (sig) mediaWait = { sig, el: video, until: Date.now() + 8000 };
    else tryLoadCacheForPage();
  }
  let mediaWait = null;
  function mediaSig(v) {
    const src = v ? (v.currentSrc || v.src || '') : '';
    return src ? src + '|' + v.duration : '';
  }
  function mediaReady() { // chamado pelo scan: mídia trocou (src/duração/elemento) ou acabou o prazo
    if (!mediaWait) return true;
    if (video === mediaWait.el && mediaSig(video) === mediaWait.sig && Date.now() < mediaWait.until) return false;
    mediaWait = null;
    tryLoadCacheForPage();
    tryLoadCacheForTrack(pickTrack());
    return true;
  }
  function onPageChange() { resetVideoSession('url'); }

  // Só a tradução em andamento (mesmo vídeo, configuração nova): a resposta antiga é descartada
  function cancelTranslation() {
    if (!busy) return;
    sessionId++;
    try { sessionAbort.abort(); } catch (_) { /* ignora */ }
    sessionAbort = new AbortController();
    busy = false;
    statusText = '';
  }

  // emptied/loadstart = o player trocou a mídia → reavalia já (rota/src) em vez de esperar o próximo scan
  const hookedMedia = new WeakSet();
  let lastMediaSrc = '';
  function hookMedia(v) {
    if (hookedMedia.has(v)) return;
    hookedMedia.add(v);
    for (const ev of ['emptied', 'loadstart']) v.addEventListener(ev, () => scheduleScan(80));
    // seek com a explicação 💡 aberta: ela é da fala anterior → fecha (sem retomar o play que o usuário controla)
    v.addEventListener('seeking', () => { if (popState) closePopover(false); });
  }

  let lastTrackScan = 0;
  let lastPrefSync = 0;
  function scan() {
    if (!contextDead && !extAlive()) markDead();
    // 1º a rota (polling leve do href do frame/topo, além de pushState/popstate): reset ANTES de olhar o vídeo
    const href = topHref();
    if (href !== lastHref) { if (lastHref && Date.now() - routeAt > 2000) routeAt = Date.now(); lastHref = href; }
    const pk = pageKey();
    if (pk !== lastPageKey) {
      const first = lastPageKey === null;
      lastPageKey = pk;
      if (!first) onPageChange();
      else tryLoadCacheForPage();
    }
    const v = findVideo();
    if (v !== video) {
      const firstVideo = !video && v;
      const lost = !!video && !v;
      video = v;
      lastText = null;
      if (v) { hookTextTracks(v); hookMedia(v); }
      if (lost) videoLost();
      if (firstVideo) { flushPendingSubs(); requestCaptured(); scanHtml5Tracks(); }
    }
    mediaReady();
    // mesmo endereço, outro vídeo (Prime Video troca o episódio sem mudar a URL): novo src no mesmo player
    if (video && platform() === 'prime') {
      const src = video.currentSrc || video.src || '';
      if (src && lastMediaSrc && src !== lastMediaSrc && activeCues) resetVideoSession('src');
      if (src) lastMediaSrc = src;
    }
    if (video && Date.now() - lastTrackScan > 3000) { lastTrackScan = Date.now(); scanHtml5Tracks(); }
    // opção "Ocultar legenda nativa" alterada no App Desktop chega aqui (background → storage.onChanged)
    if (video && Date.now() - lastPrefSync > 30000) { lastPrefSync = Date.now(); sendMsg({ type: 'ta:syncPrefs' }).catch(() => {}); }
    updateNativeSubs();
    crResume();
    crCheck();
  }

  // Rotas SPA: pushState/replaceState (aviso do interceptor.js, mundo MAIN), popstate, hashchange e presença do <video>
  let scanPending = false;
  function scheduleScan(delay = 120) {
    if (scanPending || !engineOn) return;
    scanPending = true;
    setTimeout(() => { scanPending = false; try { scan(); } catch (_) { /* ignora */ } }, delay);
  }
  let lastHref = '';
  const routeSignal = () => { routeAt = Date.now(); scheduleScan(60); };
  window.addEventListener('message', (e) => {
    if (e.source === window && e.data && e.data.type === 'TA_ROUTE') routeSignal();
  });
  window.addEventListener('popstate', routeSignal);
  window.addEventListener('hashchange', () => scheduleScan(60));
  document.addEventListener('yt-navigate-start', routeSignal);
  // Motor leve/pesado: em páginas SEM <video> só um observer barato (debounce + querySelector) fica ativo.
  // Ao surgir um <video> liga o motor completo (scan 1 s, rAF, observer da legenda nativa);
  // ao sumir o último <video> desliga tudo de novo.
  let engineOn = false, engineTimer = null, engineRaf = 0, probeTimer = null;
  function startEngine() {
    if (engineOn || contextDead) return;
    engineOn = true;
    try { if (nativeMo) nativeMo.observe(document.documentElement, { childList: true, subtree: true }); } catch (_) { /* ignora */ }
    scan();
    engineTimer = setInterval(scan, 1000);
    engineRaf = requestAnimationFrame(frame);
    window.postMessage({ type: 'TA_REPLAY_REQUEST' }, '*');
    if (video) requestCaptured();
    if (window === window.top) setTimeout(() => { pruneCache().catch(() => {}); }, 5000);
    refreshGlossaryFp().then(() => { if (engineOn) tryLoadCacheForPage(); }).catch(() => {});
  }
  function stopEngine() {
    if (!engineOn) return;
    try { scan(); } catch (_) { /* ignora */ } // dispara videoLost() se ainda havia vídeo
    engineOn = false;
    clearInterval(engineTimer); engineTimer = null;
    cancelAnimationFrame(engineRaf);
    try { if (nativeMo) nativeMo.disconnect(); } catch (_) { /* ignora */ }
  }
  function probeVideo() {
    probeTimer = null;
    let has = false;
    try { has = queryAllVideos().length > 0; } catch (_) { /* ignora */ }
    if (has && !engineOn) startEngine();
    else if (!has && engineOn) stopEngine();
    else if (engineOn && contextDead) stopEngine();
  }
  function scheduleProbe(delay = 250) {
    if (probeTimer) return;
    probeTimer = setTimeout(probeVideo, delay);
  }
  try {
    new MutationObserver((records) => {
      if (engineOn) {
        if (root && records.every((r) => root.contains(r.target))) return; // mudanças do próprio overlay
        scheduleScan(150);
      }
      scheduleProbe(engineOn ? 600 : 250);
    }).observe(document.documentElement, { childList: true, subtree: true });
  } catch (_) { /* ignora */ }

  // YouTube dispara este evento ao terminar cada navegação interna (SPA)
  document.addEventListener('yt-navigate-finish', () => setTimeout(() => { if (engineOn) scan(); else scheduleProbe(50); }, 50));

  function start() {
    probeVideo(); // busca imediata: também quando injetado dinamicamente com o vídeo já em reprodução
    setInterval(() => { if (!engineOn && !contextDead) probeVideo(); }, 3000);
  }

  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', start, { once: true });
  else start();
})();
