// Aiyori — popup (também abre em aba inteira com ?full=1). Textos em locales/<idioma>.json.
const FULL_PAGE = new URLSearchParams(location.search).has('full'); // a classe .full no <html> é posta por theme_boot.js

const PRESETS = {
  gemini: { baseUrl: 'https://generativelanguage.googleapis.com/v1beta/openai/', model: 'gemini-3.5-flash-lite' },
  groq: { baseUrl: 'https://api.groq.com/openai/v1', model: 'openai/gpt-oss-120b' },
  openrouter: { baseUrl: 'https://openrouter.ai/api/v1', model: 'meta-llama/llama-3.3-70b-instruct:free' },
  xai: { baseUrl: 'https://api.x.ai/v1', model: 'grok-3-mini' },
  offline: { baseUrl: '', model: '' },
};
// Modelos recomendados por provedor (o último item do <select> é sempre "Personalizado...").
// Mesma lista de PROVIDERS (model + fallbacks) do background.js e de app/config_manager.py.
const MODELS = {
  gemini: ['gemini-3.5-flash-lite', 'gemini-flash-lite-latest', 'gemini-3.1-flash-lite', 'gemini-3.5-flash'],
  groq: ['openai/gpt-oss-120b', 'openai/gpt-oss-20b', 'qwen/qwen3.8-27b'],
  openrouter: ['meta-llama/llama-3.3-70b-instruct:free', 'google/gemma-3-27b-it:free', 'openai/gpt-oss-20b:free'],
  xai: ['grok-3-mini', 'grok-3'],
};
const CUSTOM_MODEL = '__custom__';
const APPEARANCE_KEYS = ['fontFamily', 'fontSize', 'bold', 'textColor', 'outlineColor', 'outlineWidth', 'bgOpacity', 'bottom'];
const TTS_SAMPLE = { 'pt-BR': 'Olá, tudo bem?', en: 'Hello, how are you?', es: 'Hola, ¿cómo estás?', ja: 'こんにちは、お元気ですか？', fr: 'Bonjour, comment ça va ?',
  de: 'Hallo, wie geht es dir?', it: 'Ciao, come stai?', ko: '안녕하세요, 잘 지내세요?', 'zh-CN': '你好，你好吗？', ru: 'Привет, как дела?' };
const LLM_FIELDS = ['llmProvider', 'llmBaseUrl', 'llmModel', 'llmKeys', 'llmBatchSize'];
const LANGUAGES = [
  ['pt-BR', 'Português (Brasil)'], ['en', 'English'], ['es', 'Español'], ['ja', '日本語'], ['fr', 'Français'],
  ['de', 'Deutsch'], ['it', 'Italiano'], ['ko', '한국어'], ['zh-CN', '简体中文'], ['ru', 'Русский'],
];

const DEFAULTS = {
  uiLang: 'pt-BR', sourceLang: 'auto', targetLang: 'pt-BR', study_lang: 'original', study_ts: 0, translationStyle: 'learning', studentMode: false,
  student_invert_subtitles: true, student_invert_ts: 0,
  llmProvider: 'offline', llmBaseUrl: '', llmModel: '', llmKeys: {}, llmBatchSize: 50,
  pipeline: 'desktop', engine: 'auto', desktopPort: 18765, glossarySlug: '', reuseObraGlossary: false, protectedTerms: '',
  protectHonorifics: true, skipSigns: true, hide_native_subtitles: true, hide_native_ts: 0, overlayEnabled: true, showButton: true,
  fontFamily: "'AySans', 'Segoe UI', sans-serif", fontSize: 5, bold: true, textColor: '#ffffff',
  outlineColor: '#000000', outlineWidth: 3, bgOpacity: 0, bottom: 6, offset: 0,
  ttsEngine: 'native', ttsRate: 1, ttsVoice: '', ttsGeminiVoice: 'Kore',
};

const $ = (id) => document.getElementById(id);
let settings = { ...DEFAULTS };
let tabId = null;
let lastStatus = null;
let STR = {};
let STR_FALLBACK = {};

function normLang(code) {
  const low = String(code || '').trim().replace('_', '-').toLowerCase();
  if (!low) return '';
  if (low === 'auto') return 'auto';
  if (low.startsWith('pt')) return 'pt-BR';
  if (low.startsWith('zh')) return 'zh-CN';
  return low.split('-')[0];
}

function L(key, vars) {
  let s = STR[key] || STR_FALLBACK[key] || key;
  if (vars) for (const [k, v] of Object.entries(vars)) s = s.split(`{${k}}`).join(String(v));
  return s;
}

// Erros do background chegam com `code` estável → texto traduzido (e_<code>)
function errText(r) {
  if (!r) return L('failed');
  if (r.status === 429) return L('e_rate_limit');
  if (r.network) return L('e_no_connection');
  const st = Number(r.status) && Number(r.status) !== 429 ? ` (HTTP ${r.status})` : '';
  if (r.code && (STR['e_' + r.code] || STR_FALLBACK['e_' + r.code])) return L('e_' + r.code) + st;
  return r.error || L('failed');
}

async function loadLocale(lang) {
  const get = async (l) => {
    try { const r = await fetch(`locales/${l}.json`); return r.ok ? await r.json() : {}; } catch (_) { return {}; }
  };
  const code = normLang(lang) || 'pt-BR';
  const [fallback, strings] = await Promise.all([get('pt-BR'), code === 'pt-BR' ? null : get(code)]);
  STR_FALLBACK = fallback;
  STR = strings || fallback;
  document.documentElement.lang = normLang(lang) || 'pt-BR';
  document.querySelectorAll('[data-i18n]').forEach((el) => { el.textContent = L(el.dataset.i18n); });
  document.querySelectorAll('[data-i18n-aria]').forEach((el) => { el.setAttribute('aria-label', L(el.dataset.i18nAria)); });
  document.querySelectorAll('[data-i18n-ph]').forEach((el) => { el.placeholder = L(el.dataset.i18nPh); });
  // texto com destaques <b> (atalhos): só tags <b> permitidas
  document.querySelectorAll('[data-i18n-html]').forEach((el) => {
    el.textContent = '';
    for (const part of L(el.dataset.i18nHtml).split(/(<b>.*?<\/b>)/)) {
      const m = part.match(/^<b>(.*)<\/b>$/);
      if (m) { const b = document.createElement('b'); b.textContent = m[1]; el.appendChild(b); }
      else if (part) el.appendChild(document.createTextNode(part));
    }
  });
  fillLanguageSelects();
  renderLLM();
  guardChromeEngine();
  updateValLabels();
  voicesKey = '';
  fillVoices();
  drawSupport();
}

function fillLanguageSelects() {
  document.querySelectorAll('select.langs').forEach((sel) => {
    const current = sel.value || settings[sel.id];
    sel.textContent = '';
    if (sel.classList.contains('with-auto')) sel.appendChild(new Option(L('auto'), 'auto'));
    for (const [code, name] of LANGUAGES) sel.appendChild(new Option(name, code));
    sel.value = normLang(current) || (sel.classList.contains('with-auto') ? 'auto' : 'pt-BR');
  });
  // Idioma de estudo: "Original do vídeo" + os 10 idiomas
  const study = $('study_lang');
  if (study) {
    study.textContent = '';
    study.appendChild(new Option(L('study_original'), 'original'));
    for (const [code, name] of LANGUAGES) study.appendChild(new Option(name, code));
    study.value = settings.study_lang && settings.study_lang !== 'original' ? normLang(settings.study_lang) : 'original';
  }
}

function fieldValue(el) {
  if (el.type === 'checkbox') return el.checked;
  if (el.type === 'range' || el.type === 'number') return parseFloat(el.value);
  return el.value;
}

function fmtVal(span) {
  const el = $(span.dataset.for);
  const v = parseFloat(el.value);
  const txt = span.dataset.signed ? (v > 0 ? '+' : v < 0 ? '-' : '') + Math.abs(v).toFixed(1) : String(v);
  return txt + (span.dataset.unit || '');
}

function updateValLabels() {
  document.querySelectorAll('.val').forEach((s) => {
    s.textContent = fmtVal(s);
    const el = $(s.dataset.for);
    const min = parseFloat(el.min), max = parseFloat(el.max);
    el.style.setProperty('--pct', (((parseFloat(el.value) - min) / (max - min)) * 100).toFixed(1) + '%');
  });
  for (const id of ['textColor', 'outlineColor']) $(id + 'Hex').textContent = $(id).value.toUpperCase();
  updatePreview();
}

// mini-prévia ao vivo (mesma lógica de sombra do content.js, em escala reduzida)
function updatePreview() {
  const t = $('previewText');
  const w = (parseFloat($('outlineWidth').value) || 0) * 0.5;
  const c = $('outlineColor').value;
  const sh = [];
  if (w > 0) for (let a = 0; a < 12; a++) { const g = (a / 12) * Math.PI * 2; sh.push(`${(Math.cos(g) * w).toFixed(1)}px ${(Math.sin(g) * w).toFixed(1)}px 0 ${c}`); }
  const bg = parseFloat($('bgOpacity').value) || 0;
  Object.assign(t.style, {
    fontFamily: $('fontFamily').value, fontWeight: $('bold').checked ? '700' : '400', fontSize: Math.max(11, parseFloat($('fontSize').value) * 3.2) + 'px',
    color: $('textColor').value, textShadow: sh.join(','), background: bg > 0 ? `rgba(0,0,0,${bg / 100})` : 'transparent',
  });
}

// ---------------------------------------------------------------- Voz e Pronúncia
// idioma da legenda detectada no vídeo da aba ativa ('' fora de um vídeo)
function videoLang() {
  const tracks = (lastStatus && lastStatus.tracks) || [];
  const track = tracks.find((t) => t.url === lastStatus.best) || tracks[0];
  const code = normLang((track && track.lang) || (settings.sourceLang !== 'auto' && lastStatus && lastStatus.hasVideo ? settings.sourceLang : ''));
  return code && code !== 'auto' ? code : '';
}
// idioma de estudo escolhido ou, em "Original do vídeo", o detectado
function ttsLang() {
  return settings.study_lang && settings.study_lang !== 'original' ? normLang(settings.study_lang) : videoLang();
}

let voicesKey = '';
// Lista as vozes do navegador: as do idioma em uso primeiro; as demais num grupo à parte (nunca ficam escondidas)
let voicesReady = false; // enumerar as vozes do sistema pode travar: nunca antes do primeiro quadro
function loadVoices() {
  voicesReady = true;
  fillVoices();
}
function fillVoices() {
  const sel = $('ttsVoice');
  if (!voicesReady || !sel || !AiyoriTTS.nativeAvailable()) return;
  const all = AiyoriTTS.voices();
  const lang = ttsLang();
  const cur = settings.ttsVoice || '';
  const key = [settings.uiLang, lang, cur, all.map((v) => v.name).join('|')].join('#');
  $('ttsLocalNote').hidden = !all.length || all.some((v) => v.localService === false);
  if (key === voicesKey) return; // não recria a lista aberta sem necessidade
  voicesKey = key;
  sel.textContent = '';
  sel.appendChild(new Option(L('opt_tts_voice_auto'), ''));
  const same = lang ? all.filter((v) => AiyoriTTS.baseOf(v.lang) === AiyoriTTS.baseOf(lang)) : [];
  const others = all.filter((v) => !same.includes(v));
  const group = (label, list, sort) => {
    if (!list.length) return;
    const g = document.createElement('optgroup');
    g.label = label;
    for (const v of sort(list)) g.appendChild(new Option(`${v.name} (${v.lang})`, v.name));
    sel.appendChild(g);
  };
  const langName = (LANGUAGES.find(([code]) => code === lang) || [lang, lang])[1];
  group(langName, same, AiyoriTTS.rankVoices);
  group(L('tts_other_langs'), others, (list) => AiyoriTTS.rankVoices([...list].sort((a, b) => String(a.lang).localeCompare(String(b.lang)))));
  sel.value = all.some((v) => v.name === cur) ? cur : '';
}

function renderTts() {
  const gemini = settings.ttsEngine === 'gemini';
  $('ttsGeminiBox').hidden = !gemini;
  $('ttsNativeBox').hidden = gemini;
  fillVoices();
}

async function testVoice() {
  // sem idioma de estudo nem vídeo: usa o idioma da voz escolhida ou o inglês/português
  const chosen = settings.ttsEngine !== 'gemini' && AiyoriTTS.voices().find((v) => v.name === settings.ttsVoice);
  const lang = ttsLang() || (chosen && normLang(chosen.lang)) || (settings.uiLang === 'pt-BR' ? 'pt-BR' : 'en');
  const status = $('ttsStatus');
  status.textContent = settings.ttsEngine === 'gemini' ? L('testing') : '';
  const r = await AiyoriTTS.speak(TTS_SAMPLE[lang] || TTS_SAMPLE.en, lang, settings);
  status.textContent = r.fallback ? L('tts_fallback', { reason: L('e_' + r.fallback) }) : '';
}

function bindTts() {
  const sel = $('ttsGeminiVoice');
  for (const name of AiyoriTTS.GEMINI_VOICES) sel.appendChild(new Option(name, name));
  sel.value = AiyoriTTS.GEMINI_VOICES.includes(settings.ttsGeminiVoice) ? settings.ttsGeminiVoice : 'Kore';
  if (AiyoriTTS.nativeAvailable()) speechSynthesis.addEventListener('voiceschanged', fillVoices);
  // Chromium/Brave carregam a lista com atraso: rechecagens curtas ao abrir
  renderTts();
  for (const ev of ['pointerdown', 'focus']) $('ttsVoice').addEventListener(ev, () => { if (!voicesReady) loadVoices(); });
  $('btnTestVoice').addEventListener('click', testVoice);
  $('btnClearTts').addEventListener('click', async () => {
    const r = await chrome.runtime.sendMessage({ type: 'ta:ttsClear' }).catch(() => null);
    $('ttsStatus').textContent = r && r.ok ? L('tts_cleared', { n: r.count }) : '✖ ' + L('failed');
  });
}

// Abas fixas (role=tablist): clique + setas/Home/End
function bindTabs() {
  const tabs = [...document.querySelectorAll('[role=tab]')];
  const select = (tab, focus) => {
    for (const t of tabs) {
      const on = t === tab;
      t.setAttribute('aria-selected', String(on));
      t.tabIndex = on ? 0 : -1;
      $(t.getAttribute('aria-controls')).hidden = !on;
    }
    if (focus) tab.focus();
  };
  tabs.forEach((t, i) => {
    t.addEventListener('click', () => select(t, false));
    t.addEventListener('keydown', (e) => {
      const k = { ArrowRight: i + 1, ArrowLeft: i - 1, Home: 0, End: tabs.length - 1 }[e.key];
      if (k === undefined) return;
      e.preventDefault();
      select(tabs[(k + tabs.length) % tabs.length], true);
    });
  });
}

async function saveSettings() {
  await chrome.storage.local.set({ settings });
}

// Chrome Translator ausente (Brave/Firefox): "Somente Chrome" fica desabilitado, com aviso, e nunca é o padrão
const HAS_CHROME_TRANSLATOR = (() => {
  try { return !!self.Translator && typeof self.Translator.create === 'function' && typeof self.Translator.availability === 'function'; } catch (_) { return false; }
})();
function guardChromeEngine() {
  const opt = document.querySelector('#engine option[value="chrome"]');
  if (!opt || HAS_CHROME_TRANSLATOR) return;
  opt.disabled = true;
  opt.textContent = `${L('opt_eng_chrome')} — ${L('opt_eng_chrome_missing')}`;
  if (settings.engine === 'chrome') settings.engine = 'auto';
  $('engine').value = settings.engine;
}

function renderLLM() {
  const p = settings.llmProvider || 'offline';
  const preset = PRESETS[p] || PRESETS.offline;
  $('llmBaseUrl').value = settings.llmBaseUrl || preset.baseUrl;
  const model = settings.llmModel || preset.model;
  $('llmModel').value = model;
  // Modelo: lista recomendada + "Personalizado..." (texto livre)
  const list = MODELS[p] || [];
  const sel = $('llmModelSel');
  sel.textContent = '';
  for (const m of list) sel.appendChild(new Option(m, m));
  sel.appendChild(new Option(L('opt_model_custom'), CUSTOM_MODEL));
  const custom = !list.includes(model);
  sel.value = custom ? CUSTOM_MODEL : model;
  $('llmApiKey').value = (settings.llmKeys || {})[p] || '';
  // Base URL fica em "Avançado"; só sobe para a seção principal quando foi personalizada
  const customUrl = !!(settings.llmBaseUrl && settings.llmBaseUrl !== preset.baseUrl);
  const row = $('rowBaseUrl');
  if (customUrl) $('baseUrlSlot').appendChild(row);
  else if (row.parentNode !== $('advanced')) $('advanced').insertBefore(row, $('advanced').children[1]);
  document.querySelectorAll('.llm-only').forEach((el) => { el.style.display = p === 'offline' ? 'none' : ''; });
  $('rowModelCustom').style.display = p === 'offline' || !custom ? 'none' : '';
  $('appBox').hidden = settings.pipeline !== 'desktop';
}

let welcomeShown = false;

async function loadSettings() {
  const r = await chrome.storage.local.get(['settings', 'popupWelcomeShown']);
  welcomeShown = r.popupWelcomeShown === true;
  settings = { ...DEFAULTS, ...(r.settings || {}) };
  if (r.settings && r.settings.hide_native_subtitles === undefined && r.settings.hideNativeSubs !== undefined) {
    settings.hide_native_subtitles = !!r.settings.hideNativeSubs; // migra a chave antiga
  }
  delete settings.hideNativeSubs;
  if (settings.ttsEngine !== 'gemini') settings.ttsEngine = 'native'; // 'browser' era o nome antigo
  settings.llmKeys = { ...(settings.llmKeys || {}) };
  settings.targetLang = normLang(settings.targetLang) || 'pt-BR';
  settings.sourceLang = normLang(settings.sourceLang) || 'auto';
  settings.uiLang = normLang(settings.uiLang) || 'pt-BR';
  fillLanguageSelects();
  for (const [k, v] of Object.entries(settings)) {
    const el = $(k);
    if (!el || k === 'llmBaseUrl' || k === 'llmModel') continue;
    if (el.type === 'checkbox') el.checked = !!v;
    else el.value = v;
  }
  renderLLM();
  if (settings.engine === 'chrome' && !HAS_CHROME_TRANSLATOR) { guardChromeEngine(); await saveSettings(); }
  updateValLabels();
}

function bindLLM() {
  $('llmProvider').addEventListener('change', async () => {
    settings.llmProvider = $('llmProvider').value;
    const preset = PRESETS[settings.llmProvider] || PRESETS.offline;
    settings.llmBaseUrl = preset.baseUrl;
    settings.llmModel = preset.model;
    renderLLM();
    await saveSettings();
  });
  $('llmModelSel').addEventListener('change', async () => {
    const v = $('llmModelSel').value;
    if (v === CUSTOM_MODEL) { $('rowModelCustom').style.display = ''; $('llmModel').focus(); return; }
    settings.llmModel = v;
    $('llmModel').value = v;
    $('rowModelCustom').style.display = 'none';
    await saveSettings();
  });
  $('llmApiKey').addEventListener('input', async () => {
    settings.llmKeys = { ...(settings.llmKeys || {}), [settings.llmProvider]: $('llmApiKey').value.trim() };
    await saveSettings();
  });
  // Enter no campo da chave testa a IA; o olho mostra/oculta a chave
  $('llmApiKey').addEventListener('keydown', (e) => { if (e.key === 'Enter') { e.preventDefault(); $('btnLLMTest').click(); } });
  const eye = $('btnKeyEye');
  const syncEye = () => {
    const shown = $('llmApiKey').type === 'text';
    eye.setAttribute('aria-pressed', String(shown));
    eye.title = L(shown ? 'a11y_hide_key' : 'a11y_show_key');
    eye.setAttribute('aria-label', eye.title);
  };
  eye.addEventListener('click', () => { $('llmApiKey').type = $('llmApiKey').type === 'password' ? 'text' : 'password'; syncEye(); });
  syncEye();
  $('btnLLMTest').addEventListener('click', async () => {
    $('llmResult').textContent = L('testing');
    const r = await chrome.runtime.sendMessage({ type: 'ta:llmTest' }).catch((e) => ({ ok: false, error: e.message }));
    $('llmResult').textContent = '';
    const s = document.createElement('span');
    s.className = r && r.ok ? 'ok' : 'bad';
    s.textContent = r && r.ok ? `✔ ${r.provider} (${r.model}): ${r.sample}` : `✖ ${errText(r)}`;
    $('llmResult').appendChild(s);
  });
}

// Formato compartilhado com o App desktop (config.json)
function exportPayload() {
  const ext = {};
  for (const [k, v] of Object.entries(settings)) if (!LLM_FIELDS.includes(k)) ext[k] = v;
  return {
    _format: 'aiyori-config-v1',
    llm: {
      provider: settings.llmProvider,
      base_url: settings.llmBaseUrl,
      model: settings.llmModel,
      keys: settings.llmKeys || {},
      batch_size: Number(settings.llmBatchSize) || 50,
      temperature: 0.3,
    },
    ui: { language: settings.uiLang, source_language: settings.sourceLang, target_language: settings.targetLang, hide_native_subtitles: !!settings.hide_native_subtitles, student_invert_subtitles: !!settings.student_invert_subtitles, theme: AiyoriTheme.current },
    extension: { ...ext, uiTheme: AiyoriTheme.current, popupWelcomeShown: welcomeShown },
  };
}

async function importPayload(data) {
  if (!data || typeof data !== 'object' || (!data.llm && !data.extension)) throw new Error('aiyori-config?');
  const next = { ...settings, ...(data.extension || {}) };
  if (data.llm) {
    const prov = PRESETS[data.llm.provider] ? data.llm.provider : 'offline';
    next.llmProvider = prov;
    next.llmBaseUrl = data.llm.base_url || PRESETS[prov].baseUrl;
    next.llmModel = data.llm.model || PRESETS[prov].model;
    next.llmKeys = { ...(settings.llmKeys || {}), ...(data.llm.keys || {}) };
    next.llmBatchSize = Number(data.llm.batch_size) || 50;
  }
  if (data.ui) {
    if (data.ui.language) next.uiLang = normLang(data.ui.language);
    if (data.ui.source_language) next.sourceLang = normLang(data.ui.source_language);
    if (data.ui.target_language) next.targetLang = normLang(data.ui.target_language);
    if (typeof data.ui.student_invert_subtitles === 'boolean') { next.student_invert_subtitles = data.ui.student_invert_subtitles; next.student_invert_ts = Date.now(); }
    if (typeof data.ui.hide_native_subtitles === 'boolean') { next.hide_native_subtitles = data.ui.hide_native_subtitles; next.hide_native_ts = Date.now(); }
  }
  const theme = (data.ui && data.ui.theme) || next.uiTheme;
  delete next.uiTheme; // o tema mora em chrome.storage.local.uiTheme, fora de `settings`
  const seen = next.popupWelcomeShown;
  delete next.popupWelcomeShown; // idem
  if (typeof seen === 'boolean') await setWelcomeShown(seen);
  if (theme === 'dark' || theme === 'nord') await AiyoriTheme.set(theme);
  settings = { ...DEFAULTS, ...next };
  await saveSettings();
  await loadSettings();
  await loadLocale(settings.uiLang);
}

function bindExportImport() {
  $('btnExport').addEventListener('click', () => {
    const blob = new Blob([JSON.stringify(exportPayload(), null, 2)], { type: 'application/json' });
    const a = document.createElement('a');
    a.href = URL.createObjectURL(blob);
    a.download = 'aiyori-config.json';
    a.click();
    setTimeout(() => URL.revokeObjectURL(a.href), 5000);
  });
  // O seletor de arquivos pode fechar o popup; por isso a importação abre esta página numa aba.
  $('btnImport').addEventListener('click', () => {
    if (FULL_PAGE) $('importFile').click();
    else chrome.tabs.create({ url: chrome.runtime.getURL('popup.html?full=1') });
  });
  $('importFile').addEventListener('change', async (e) => {
    const file = e.target.files && e.target.files[0];
    if (!file) return;
    try {
      await importPayload(JSON.parse(await file.text()));
      $('dataStatus').textContent = '✔ ' + L('st_imported');
    } catch (err) {
      $('dataStatus').textContent = '✖ ' + L('st_import_failed', { err: err.message });
    }
    e.target.value = '';
  });
}

function bindSettings() {
  for (const k of Object.keys(DEFAULTS)) {
    if (k === 'llmProvider' || k === 'llmKeys') continue; // tratados em bindLLM()
    const el = $(k);
    if (!el) continue;
    const ev = el.tagName === 'TEXTAREA' || el.type === 'range' ? 'input' : 'change';
    if (el.type === 'color') el.addEventListener('input', updateValLabels); // prévia/hex ao vivo
    el.addEventListener(ev, async () => {
      settings[k] = fieldValue(el);
      if (k === 'hide_native_subtitles') settings.hide_native_ts = Date.now();
      if (k === 'student_invert_subtitles') settings.student_invert_ts = Date.now();
      if (k === 'study_lang') settings.study_ts = Date.now();
      updateValLabels();
      if (k === 'pipeline' || k === 'llmBaseUrl' || k === 'llmModel') renderLLM();
      await saveSettings(); // a aba ativa aplica na hora via storage.onChanged (sem F5)
      if (k === 'hide_native_subtitles' || k === 'student_invert_subtitles' || k === 'study_lang') chrome.runtime.sendMessage({ type: 'ta:syncPrefs' }).catch(() => {});
      if (k === 'uiLang') { await loadLocale(settings.uiLang); updateCardsCount(); }
      if (k === 'ttsEngine' || k === 'study_lang' || k === 'sourceLang' || k === 'ttsVoice') { $('ttsStatus').textContent = ''; renderTts(); }
    });
  }
}

// Frame que realmente tem o <video> (pode ser um <iframe>): as mensagens do popup vão para ele
let bestFrameId = null;
async function sendToTab(msg) {
  if (tabId == null) return null;
  const opts = bestFrameId != null ? { frameId: bestFrameId } : undefined;
  try { return await (opts ? chrome.tabs.sendMessage(tabId, msg, opts) : chrome.tabs.sendMessage(tabId, msg)); } catch (_) { return null; }
}

const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

// Frames da aba aos quais temos permissão (executeScript só devolve resultado nesses) + quantos <video> cada um tem
async function probeFrames() {
  try {
    const res = await chrome.scripting.executeScript({
      target: { tabId, allFrames: true },
      func: () => {
        const all = (root, d = 0) => {
          let out = Array.from(root.querySelectorAll('video'));
          if (d > 6) return out;
          for (const el of root.querySelectorAll('*')) if (el.shadowRoot) out = out.concat(all(el.shadowRoot, d + 1));
          return out;
        };
        return { videos: all(document).length };
      },
    });
    return res.map((r) => ({ frameId: r.frameId, videos: (r.result && r.result.videos) || 0 }));
  } catch (_) { return []; }
}

async function frameStatus(frameId) {
  try { return await chrome.tabs.sendMessage(tabId, { type: 'ta:status' }, { frameId }); } catch (_) { return null; }
}

// <iframe>s visíveis (>=250x150) de outra origem na página principal, lidos ANTES do clique (preserva o gesto do permissions.request)
async function findEmbeds(topUrl) {
  try {
    const res = await chrome.scripting.executeScript({
      target: { tabId },
      func: () => Array.from(document.querySelectorAll('iframe')).map((f) => {
        const r = f.getBoundingClientRect();
        return r.width >= 250 && r.height >= 150 && /^https?:/i.test(f.src || '') ? f.src : null;
      }).filter(Boolean),
    });
    const urls = (res[0] && res[0].result) || [];
    const seen = new Map();
    for (const u of urls) {
      let x; try { x = new URL(u); } catch (_) { continue; }
      if (x.origin === topUrl.origin || DEFAULT_SITE_RE.test(x.hostname)) continue;
      const pat = originsFor(x);
      const key = pat[0];
      if (seen.has(key)) continue;
      if (await chrome.permissions.contains({ origins: pat }).catch(() => false)) continue;
      seen.set(key, { host: x.hostname, origins: pat });
    }
    return [...seen.values()];
  } catch (_) { return []; }
}

let injectTried = new Set();
let embedList = [];
let topPerm = { needed: false, origins: [], url: null };
let busyRefresh = false;

function showCard(mode) { // mode: null | 'top' | 'embed'
  const card = $('enableCard');
  card.hidden = !mode;
  if (!mode) return;
  const embed = mode === 'embed';
  $('enableMsg').textContent = embed ? L('st_embed_perm') : L('st_need_perm');
  $('enableHosts').textContent = embed ? embedList.map((e) => e.host).join(', ') : '';
  $('enableHosts').hidden = !embed;
  $('btnEnableSite').textContent = embed ? L('p_enable_embed') : L('p_enable_site');
  $('btnEnableSite').dataset.mode = mode;
  $('btnEnableAll').hidden = !embed;
  $('enableAllHint').hidden = !embed;
}

async function refreshStatus() {
  if (busyRefresh) return;
  busyRefresh = true;
  try { await refreshStatusInner(); } finally { busyRefresh = false; }
}

async function refreshStatusInner() {
  const el = $('status');
  let url = null;
  try { const [tab] = await chrome.tabs.query({ active: true, currentWindow: true }); tabId = tab ? tab.id : tabId; url = new URL(tab.url); } catch (_) { /* ignora */ }
  const web = url && /^https?:$/.test(url.protocol);

  // (a) sem permissão no site
  topPerm = { needed: false, origins: [], url };
  if (web && !DEFAULT_SITE_RE.test(url.hostname)) {
    const origins = originsFor(url);
    if (!(await chrome.permissions.contains({ origins }).catch(() => false))) {
      topPerm = { needed: true, origins, url };
      bestFrameId = null; lastStatus = null;
      showCard('top');
      el.textContent = L('st_need_perm_status');
      return;
    }
  }

  // frames com permissão: consulta cada um e fica com o que tem <video> (não o `{hasVideo:false}` do frame principal)
  const frames = await probeFrames();
  const found = [];
  for (const f of frames) {
    let st = await frameStatus(f.frameId);
    if (!st && f.videos > 0 && !injectTried.has(tabId + ':' + f.frameId)) {
      // permissão já existe mas o script não está nesse frame (ex.: aba aberta antes de conceder): injeta agora
      injectTried.add(tabId + ':' + f.frameId);
      await injectIntoTab([f.frameId]);
      await sleep(300);
      st = await frameStatus(f.frameId);
    }
    if (st) found.push({ frameId: f.frameId, st, videos: f.videos });
  }
  const score = (x) => (x.st.hasVideo ? 4 : 0) + (x.st.tracks && x.st.tracks.length ? 2 : 0) + (x.st.active ? 1 : 0) + (x.videos > 0 ? 0.5 : 0);
  found.sort((a, b) => score(b) - score(a));
  const best = found[0];
  const hasVideoSomewhere = !!best && (best.st.hasVideo || best.videos > 0 || best.st.videoEls > 0);

  // (a') player dentro de <iframe> de outra origem ainda sem permissão
  if (web && !hasVideoSomewhere) {
    embedList = await findEmbeds(url);
    if (embedList.length) {
      bestFrameId = null; lastStatus = best ? best.st : null;
      showCard('embed');
      el.textContent = L('st_embed_status');
      return;
    }
  } else {
    embedList = [];
  }
  showCard(null);

  if (!best) { bestFrameId = null; lastStatus = null; el.textContent = L('st_no_player'); return; }
  bestFrameId = best.frameId;
  const st = best.st;
  lastStatus = st;
  fillVoices(); // o idioma detectado no vídeo muda a ordem das vozes
  const lines = [];
  lines.push((st.hasVideo ? '🎬 ' + L('st_player') : '🎬 ' + L('st_no_video')) + (st.platform ? ` · ${st.platform}` : ''));
  lines.push(st.tracks.length
    ? '📝 ' + L('st_tracks', { n: st.tracks.length, c: st.tracks.reduce((a, t) => Math.max(a, t.cues), 0) })
    : '📝 ' + L('st_no_tracks'));
  lines.push(st.active ? '✅ ' + L('st_active') : '⏳ ' + L('st_not_translated'));
  if (st.busy) lines.push('🔄 ' + (st.status || L('st_busy_default')));
  // (b) vídeo sem legenda ainda · (c) legenda pronta
  if (st.hasVideo && !st.tracks.length && !st.active) lines.push('\nℹ️ ' + L('st_no_subs_hint'));
  else if (st.tracks.length && !st.active) lines.push('\n▶ ' + L('st_ready'));
  el.textContent = lines.join('\n');
}

function toVTT(cues) {
  const fmt = (s) => {
    const ms = Math.round(s * 1000);
    const h = String(Math.floor(ms / 3600000)).padStart(2, '0');
    const m = String(Math.floor((ms % 3600000) / 60000)).padStart(2, '0');
    const sec = String(Math.floor((ms % 60000) / 1000)).padStart(2, '0');
    const mm = String(ms % 1000).padStart(3, '0');
    return `${h}:${m}:${sec}.${mm}`;
  };
  return 'WEBVTT\n\n' + cues.map((c, i) => `${i + 1}\n${fmt(c.s)} --> ${fmt(c.e)}\n${c.t}\n`).join('\n');
}

async function loadGlossaries() {
  // glossários de obra salvos só na extensão (modo standalone/celular) + glossários do App (obra-* levam o prefixo [Obra])
  const local = await chrome.runtime.sendMessage({ type: 'ta:glossaryList' }).catch(() => null);
  let resp = await chrome.runtime.sendMessage({ type: 'ta:desktopGlossaries', quick: true }).catch(() => null);
  if (resp && !resp.ok) { // App fechado ou ocupado: mostra o que houver já e tenta de novo sem bloquear
    chrome.runtime.sendMessage({ type: 'ta:desktopGlossaries' }).then((r) => { if (r && r.ok) fillGlossaries(local, r); }).catch(() => {});
  }
  fillGlossaries(local, resp);
}

function fillGlossaries(local, resp) {
  const sel = $('glossarySlug');
  const wanted = new Map();
  for (const g of (resp && resp.ok ? resp.glossaries : [])) {
    wanted.set(g.slug, String(g.slug).startsWith('obra-') ? `${L('obra_prefix')} ${g.name || g.slug}` : (g.name || g.slug));
  }
  for (const g of (local && local.ok ? local.glossaries : [])) wanted.set(g.slug, `${L('obra_prefix')} ${g.name}`);
  for (const o of [...sel.options]) if (o.value && !wanted.has(o.value)) o.remove(); // excluídos
  for (const [slug, name] of wanted) {
    const opt = [...sel.options].find((o) => o.value === slug);
    if (opt) opt.textContent = name; else sel.appendChild(new Option(name, slug));
  }
  sel.value = settings.glossarySlug || '';
}

// ---- Glossário desta obra: 100% manual (nada roda ao abrir o popup nem ao traduzir o vídeo)
let obraTerms = [];
let obraFound = '';
let obraDelArmed = false;

function obraStatus(text, cls) {
  const el = $('obraStatus');
  el.textContent = text || '';
  el.className = 'hint' + (cls ? ' ' + cls : '');
}

async function obraRefreshState() {
  const title = $('obraTitle').value.trim();
  const r = title ? await chrome.runtime.sendMessage({ type: 'ta:obraFind', raw: title }).catch(() => null) : null;
  obraFound = (r && r.found) || '';
  $('btnObraGen').textContent = L(obraFound ? 'obra_refresh' : 'obra_generate');
  $('btnObraDel').hidden = !obraFound;
  obraDelArmed = false;
  $('btnObraDel').textContent = L('obra_delete');
}

async function obraOpen() {
  const box = $('obraBox');
  const open = box.hidden;
  box.hidden = !open;
  $('btnObra').setAttribute('aria-expanded', String(open));
  if (!open || $('obraTitle').dataset.ready) return;
  $('obraTitle').dataset.ready = '1';
  const info = await sendToTab({ type: 'ta:workInfo' });
  let tabTitle = '';
  try { const [tab] = await chrome.tabs.query({ active: true, currentWindow: true }); tabTitle = (tab && tab.title) || ''; } catch (_) { /* ignora */ }
  obraTerms = (info && info.terms) || [];
  const c = await chrome.runtime.sendMessage({ type: 'ta:cleanTitle', raw: (info && info.raw) || tabTitle }).catch(() => null);
  $('obraTitle').value = (c && c.title) || '';
  await obraRefreshState();
}

async function obraGenerate() {
  const title = $('obraTitle').value.trim();
  if (!title) { obraStatus(L('e_gen_no_title'), 'bad'); return; }
  const btn = $('btnObraGen');
  btn.disabled = true;
  obraStatus(L('obra_generating'));
  const r = await chrome.runtime.sendMessage({
    type: 'ta:glossaryGenerate',
    payload: { title, category: $('obraCategory').value, target: settings.targetLang, terms: obraTerms },
  }).catch(() => null);
  btn.disabled = false;
  if (!r || !r.ok) { obraStatus('✖ ' + errText(r), 'bad'); return; }
  obraStatus('✔ ' + L('obra_done', { n: r.count }), 'ok');
  settings.glossarySlug = r.slug; // geração explícita pelo usuário → já deixa selecionado
  await saveSettings();
  await loadGlossaries();
  await obraRefreshState();
}

async function obraDelete() {
  if (!obraFound) return;
  if (!obraDelArmed) { // 2 cliques: o primeiro só pede confirmação
    obraDelArmed = true;
    $('btnObraDel').textContent = L('obra_delete_confirm');
    return;
  }
  const r = await chrome.runtime.sendMessage({ type: 'ta:glossaryDelete', slug: obraFound }).catch(() => null);
  if (!r || !r.ok) { obraStatus('✖ ' + errText(r), 'bad'); return; }
  if (settings.glossarySlug === obraFound) { settings.glossarySlug = ''; await saveSettings(); }
  obraStatus(L('obra_deleted'), 'ok');
  await loadGlossaries();
  await obraRefreshState();
}

// Sites com a extensão ativa por padrão (iguais aos matches do manifest)
const DEFAULT_SITE_RE = /(^|\.)(youtube\.com|netflix\.com|primevideo\.com|amazon\.com|amazon\.com\.br|crunchyroll\.com)$/i;
const SCRIPT_FILES = { main: ['interceptor.js'], iso: ['content.js'], css: ['styles.css'] };

// Padrão de origem para um site: domínio-base com subdomínios (www.ted.com → *://*.ted.com/*), que cobre embeds irmãos
function siteBase(host) {
  const h = String(host).replace(/^www\./i, '').toLowerCase();
  if (/^[\d.]+$/.test(h) || h.includes(':') || !h.includes('.')) return h;
  const parts = h.split('.');
  const sld = parts.length >= 3 && parts[parts.length - 1].length === 2 && /^(co|com|org|net|gov|edu|ac)$/.test(parts[parts.length - 2]);
  return parts.slice(sld ? -3 : -2).join('.');
}
function originsFor(url) {
  const b = siteBase(url.hostname);
  return /^[\d.]+$/.test(b) || b.includes(':') || !b.includes('.') ? [`${url.protocol}//${url.hostname}/*`] : [`*://*.${b}/*`];
}

// Registra os scripts para visitas futuras (id já existente não gera erro) e injeta já na aba ativa
async function registerScripts(idSuffix, origins) {
  const defs = [
    { id: 'aiyori-main-' + idSuffix, matches: origins, js: SCRIPT_FILES.main, runAt: 'document_start', allFrames: true, matchOriginAsFallback: true, world: 'MAIN', persistAcrossSessions: true },
    { id: 'aiyori-iso-' + idSuffix, matches: origins, js: SCRIPT_FILES.iso, css: SCRIPT_FILES.css, runAt: 'document_idle', allFrames: true, matchOriginAsFallback: true, persistAcrossSessions: true },
  ];
  let have = [];
  try { have = (await chrome.scripting.getRegisteredContentScripts()).map((s) => s.id); } catch (_) { /* ignora */ }
  const fresh = defs.filter((d) => !have.includes(d.id));
  const known = defs.filter((d) => have.includes(d.id));
  try { if (fresh.length) await chrome.scripting.registerContentScripts(fresh); } catch (_) { /* ignora */ }
  try { if (known.length) await chrome.scripting.updateContentScripts(known); } catch (_) { /* ignora */ }
}

async function injectIntoTab(frameIds) {
  const target = frameIds ? { tabId, frameIds } : { tabId, allFrames: true };
  try { await chrome.scripting.insertCSS({ target, files: SCRIPT_FILES.css }); } catch (_) { /* ignora */ }
  try { await chrome.scripting.executeScript({ target, files: SCRIPT_FILES.main, world: 'MAIN' }); } catch (_) { /* ignora */ }
  try { await chrome.scripting.executeScript({ target, files: SCRIPT_FILES.iso }); } catch (_) { /* ignora */ }
}

// Handlers: o PRIMEIRO await de cada clique é permissions.request (mantém o gesto do usuário);
// as origens dos iframes já foram calculadas antes, em refreshStatus()
function bindEnable() {
  const finish = async (btn, ok, suffix, origins) => {
    if (!ok) { btn.textContent = L('p_enable_site_denied'); return; }
    await registerScripts(suffix, origins);
    await injectIntoTab(null);
    injectTried = new Set();
    btn.textContent = '✔ ' + L('p_enable_site_ok');
    await sleep(300); // dá tempo de o content.js inicializar antes de consultar os frames
    bestFrameId = null;
    await refreshStatus();
  };
  $('btnEnableSite').addEventListener('click', async () => {
    const btn = $('btnEnableSite');
    const embed = btn.dataset.mode === 'embed';
    const origins = embed ? [...new Set(embedList.flatMap((e) => e.origins))] : topPerm.origins;
    if (!origins.length) return;
    let granted = false;
    try { granted = await chrome.permissions.request({ origins }); } catch (_) { /* ignora */ }
    const key = embed ? 'embed-' + origins.join('|').replace(/[^\w.|-]/g, '') : 'site-' + origins[0].replace(/[^\w.-]/g, '');
    try { await finish(btn, granted, key.slice(0, 100), origins); } catch (e) { btn.textContent = '✖ ' + (e && e.message ? e.message : L('failed')); }
  });
  $('btnEnableAll').addEventListener('click', async () => {
    const btn = $('btnEnableAll');
    let granted = false;
    try { granted = await chrome.permissions.request({ origins: ['<all_urls>'] }); } catch (_) { /* ignora */ }
    try { await finish(btn, granted, 'all', ['<all_urls>']); } catch (e) { btn.textContent = '✖ ' + (e && e.message ? e.message : L('failed')); }
  });
}

// ♥ Apoiar: Pix + LivePix em pt-BR; Ko-fi/link global nos demais idiomas
// 🗂️ Cartões: contador de pendentes e abre (ou foca) a aba local
async function updateCardsCount() {
  try {
    let r = await chrome.storage.local.get([AiyoriSRS.KEYS.cards, AiyoriSRS.KEYS.legacy]);
    if (Array.isArray(r[AiyoriSRS.KEYS.legacy]) && r[AiyoriSRS.KEYS.legacy].length) { // Caderno antigo: o background migra
      await chrome.runtime.sendMessage({ type: 'ta:cardsMigrate' });
      r = await chrome.storage.local.get(AiyoriSRS.KEYS.cards);
    }
    const n = AiyoriSRS.counts(r[AiyoriSRS.KEYS.cards] || []).pending;
    const badge = $('cardsCount');
    badge.textContent = n > 999 ? '999+' : String(n);
    badge.hidden = !n;
    $('btnCards').title = L('fc_open_aria', { n });
    $('btnCards').setAttribute('aria-label', L('fc_open_aria', { n }));
  } catch (_) { /* sem contador */ }
}

function bindCards() {
  $('btnCards').addEventListener('click', async () => {
    const r = await chrome.runtime.sendMessage({ type: 'ta:cardsFocus' }).catch(() => null);
    if (!r || !r.ok) await chrome.tabs.create({ url: chrome.runtime.getURL('cards.html') });
    if (!FULL_PAGE) window.close();
  });
  chrome.storage.onChanged.addListener((changes, area) => {
    if (area === 'local' && changes[AiyoriSRS.KEYS.cards]) updateCardsCount();
  });
}

// Fase 1: só configurações e textos → a interface aparece e responde na hora
async function init() {
  await loadSettings();
  await loadLocale(settings.uiLang);
  initWelcome();
  bindSettings();
  bindLLM();
  bindExportImport();
  bindTabs();
  bindCards();
  $('ver').textContent = 'v' + chrome.runtime.getManifest().version;
  bindTts();
  document.querySelectorAll('[data-nudge]').forEach((b) => b.addEventListener('click', async () => {
    const d = parseFloat(b.dataset.nudge);
    const cur = parseFloat($('offset').value) || 0;
    const v = d === 0 ? 0 : Math.min(5, Math.max(-5, Math.round((cur + d) * 10) / 10));
    $('offset').value = v;
    settings.offset = v;
    updateValLabels();
    await saveSettings();
  }));
  $('btnResetLook').addEventListener('click', async () => {
    for (const k of APPEARANCE_KEYS) {
      settings[k] = DEFAULTS[k];
      const el = $(k);
      if (el.type === 'checkbox') el.checked = !!DEFAULTS[k]; else el.value = DEFAULTS[k];
    }
    updateValLabels();
    await saveSettings();
  });
  $('lnkAbout').addEventListener('click', openAbout);
  $('aboutVer').textContent = 'v' + chrome.runtime.getManifest().version;
  bindEnable();
  $('btnObra').addEventListener('click', obraOpen);
  $('btnObraGen').addEventListener('click', obraGenerate);
  $('obraTitle').addEventListener('keydown', (e) => { if (e.key === 'Enter') { e.preventDefault(); obraGenerate(); } });
  $('btnObraDel').addEventListener('click', obraDelete);
  let obraTimer = null;
  $('obraTitle').addEventListener('input', () => { clearTimeout(obraTimer); obraTimer = setTimeout(obraRefreshState, 350); });

  $('btnTranslate').addEventListener('click', async () => {
    $('status').textContent = L('st_starting');
    const r = await sendToTab({ type: 'ta:pretranslate' });
    if (r && !r.ok && r.error) $('status').textContent = '❌ ' + r.error + '\n\n' + L('st_tip_chrome');
    refreshStatus();
  });

  $('btnToggle').addEventListener('click', () => sendToTab({ type: 'ta:toggle' }));

  $('btnClear').addEventListener('click', async () => {
    await sendToTab({ type: 'ta:clearEpisode' });
    refreshStatus();
  });

  $('btnDownload').addEventListener('click', async () => {
    const key = lastStatus && lastStatus.key;
    if (!key) { $('status').textContent = L('st_nothing_to_download'); return; }
    const r = await chrome.storage.local.get(key);
    const data = r[key];
    if (!data) return;
    const blob = new Blob([toVTT(data.cues)], { type: 'text/vtt' });
    const a = document.createElement('a');
    a.href = URL.createObjectURL(blob);
    const name = (data.title || 'video').replace(/[\\/:*?"<>|]+/g, '_').slice(0, 80);
    a.download = `${name}.${data.target || settings.targetLang}.vtt`;
    a.click();
    setTimeout(() => URL.revokeObjectURL(a.href), 5000);
  });

  let clearTimer = null;
  $('btnClearAll').addEventListener('click', async () => {
    const btn = $('btnClearAll');
    if (!btn.classList.contains('armed')) { // 1º clique só arma; volta ao normal em 4 s
      btn.classList.add('armed');
      btn.textContent = L('confirm_again');
      clearTimeout(clearTimer);
      clearTimer = setTimeout(() => { btn.classList.remove('armed'); btn.textContent = L('b_clear_all'); }, 4000);
      return;
    }
    clearTimeout(clearTimer);
    btn.classList.remove('armed');
    btn.textContent = L('b_clear_all');
    const all = await chrome.storage.local.get(null);
    const keys = Object.keys(all).filter((k) => k.startsWith('tr:') || k.startsWith('pg:'));
    await chrome.storage.local.remove(keys);
    $('dataStatus').textContent = L('st_cache_cleared', { n: keys.length });
  });

  $('btnHealth').addEventListener('click', async () => {
    $('health').textContent = L('testing');
    const r = await chrome.runtime.sendMessage({ type: 'ta:desktopHealth' }).catch(() => null);
    $('health').textContent = '';
    const s = document.createElement('span');
    if (r && r.ok) {
      s.className = 'ok';
      s.textContent = '✔ ' + L('h_ok', { url: r.url, pairs: (r.info.pairs || []).join(', ') || '—' });
      loadGlossaries();
    } else {
      s.className = 'bad';
      s.textContent = '✖ ' + L('h_bad', { url: (r && r.url) || '?', err: (r && r.code ? errText(r) : r && r.error) || '—' });
    }
    $('health').appendChild(s);
  });
  document.body.dataset.ready = '1';
  requestAnimationFrame(() => setTimeout(startBackgroundWork, 0));
}

// puxa do App Desktop as opções que foram mudadas lá por último
async function syncAppPrefs() {
  const r = await chrome.runtime.sendMessage({ type: 'ta:syncPrefs', quick: true });
  if (!r || !r.changed) return;
  for (const k of ['hide_native_subtitles', 'student_invert_subtitles']) {
    settings[k] = !!r[k];
    $(k).checked = settings[k];
  }
  if (typeof r.study_lang === 'string') { settings.study_lang = r.study_lang; $('study_lang').value = r.study_lang; }
}

// "Sobre & Apoie" (fim da aba IA & Config): os apelos de apoio só aparecem com links configurados
let supportCfg = {};
function drawSupport() {
  for (const [links, box] of [['aboutLinks', 'aboutSupport'], ['pwLinks', 'pwSupport']]) {
    const drawn = AiyoriSupport.render($(links), supportCfg, { lang: normLang(settings.uiLang), L });
    $(box).hidden = !drawn;
  }
}
async function loadSupport() {
  supportCfg = await AiyoriSupport.config(true);
  drawSupport();
}
function openAbout() {
  $('tabbtn-ai').click();
  $('aboutCard').scrollIntoView({ block: 'start' });
  $('aboutCard').focus({ preventScroll: true });
}

// ---------------------------------------------------------------- boas-vindas (primeira abertura do popup)
const behindWelcome = () => document.querySelectorAll('body > header, body > .tabs, body > main, body > footer');

async function setWelcomeShown(value) {
  welcomeShown = value;
  try { localStorage.setItem('aiyoriPopupWelcome', value ? '1' : '0'); } catch (_) { /* sem cache */ }
  await chrome.storage.local.set({ popupWelcomeShown: value });
}

function openWelcome() {
  const view = $('welcomeView');
  view.classList.remove('running', 'leaving', 'paused');
  void view.offsetWidth; // reinicia a barra ao rever
  view.classList.add('open', 'running');
  behindWelcome().forEach((el) => { el.inert = true; });
  $('pwStart').focus({ preventScroll: true });
}

function closeWelcome() {
  const view = $('welcomeView');
  if (!view.classList.contains('open') || view.classList.contains('leaving')) return;
  setWelcomeShown(true);
  view.classList.add('leaving'); // fade-out revelando as abas
  behindWelcome().forEach((el) => { el.inert = false; });
  setTimeout(() => {
    view.classList.remove('open', 'running', 'leaving', 'paused');
    document.documentElement.classList.remove('pw-pending');
  }, 300);
}

// fase 1: decide sem esperar nada além do que já foi lido
function initWelcome() {
  const view = $('welcomeView');
  const support = $('pwSupport');
  $('pwVer').textContent = 'v' + chrome.runtime.getManifest().version;
  $('pwStart').addEventListener('click', closeWelcome);
  $('pwProgress').addEventListener('animationend', closeWelcome);
  support.addEventListener('mouseenter', () => view.classList.add('paused'));
  support.addEventListener('mouseleave', () => view.classList.remove('paused'));
  // abrir um link de apoio fecha o popup: já conta como vista
  support.addEventListener('click', (e) => { if (e.target.closest('a')) setWelcomeShown(true); });
  view.addEventListener('keydown', (e) => { if (e.key === 'Escape') { e.preventDefault(); closeWelcome(); } });
  $('btnReplayWelcome').addEventListener('click', openWelcome);
  if (!welcomeShown && !FULL_PAGE) { openWelcome(); return; }
  document.documentElement.classList.remove('pw-pending');
  if (welcomeShown) try { localStorage.setItem('aiyoriPopupWelcome', '1'); } catch (_) { /* sem cache */ }
}

// Fase 2: depois do primeiro quadro, tudo em paralelo — nada aqui segura a abertura do popup
function startBackgroundWork() {
  const status = async () => {
    const [tab] = await chrome.tabs.query({ active: true, currentWindow: true });
    tabId = tab ? tab.id : null;
    await refreshStatus();
    setInterval(refreshStatus, 1000);
  };
  const voices = async () => {
    loadVoices();
    for (const ms of [150, 600]) setTimeout(fillVoices, ms); // Chromium/Brave carregam a lista com atraso
  };
  return Promise.allSettled([status(), loadGlossaries(), updateCardsCount(), syncAppPrefs(), loadSupport(), voices()]);
}

init();
