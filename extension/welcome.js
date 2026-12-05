// Aiyori — boas-vindas (abre uma única vez, em chrome.runtime.onInstalled "install")
const LANGUAGES = [
  ['pt-BR', 'Português (Brasil)'], ['en', 'English'], ['es', 'Español'], ['ja', '日本語'], ['fr', 'Français'],
  ['de', 'Deutsch'], ['it', 'Italiano'], ['ko', '한국어'], ['zh-CN', '简体中文'], ['ru', 'Русский'],
];
const KEY_LINKS = { gemini: 'https://aistudio.google.com/apikey', groq: 'https://console.groq.com/keys' };
const $ = (id) => document.getElementById(id);
let STR = {}, FALLBACK = {};
const L = (k) => STR[k] || FALLBACK[k] || k;

function normLang(c) {
  const low = String(c || '').replace('_', '-').toLowerCase();
  const codes = LANGUAGES.map(([code]) => code);
  return codes.find((code) => code.toLowerCase() === low) || codes.find((code) => code.toLowerCase() === low.split('-')[0]) || 'en';
}

async function loadLocale(lang) {
  const get = async (l) => { try { const r = await fetch(`locales/${l}.json`); return r.ok ? await r.json() : {}; } catch (_) { return {}; } };
  FALLBACK = await get('en');
  STR = lang === 'en' ? FALLBACK : await get(lang);
  document.documentElement.lang = lang;
  document.querySelectorAll('[data-i18n]').forEach((el) => { el.textContent = L(el.dataset.i18n); });
  document.querySelectorAll('[data-i18n-aria]').forEach((el) => { el.setAttribute('aria-label', L(el.dataset.i18nAria)); });
  syncEye();
  renderSupport();
}

// Cartão opcional de apoio: só com links configurados e enquanto não for dispensado
let supportCfg = null;
async function renderSupport() {
  const hidden = (await chrome.storage.local.get('welcomeSupportDismissed')).welcomeSupportDismissed;
  supportCfg = supportCfg || await AiyoriSupport.config();
  const drawn = AiyoriSupport.render($('supportBody'), supportCfg, { lang: $('uiLang').value, L });
  $('supportCard').hidden = !!hidden || !drawn;
}

// fecha só esta aba (sem permissão extra)
async function closeWelcome() {
  const tab = await chrome.tabs.getCurrent().catch(() => null);
  if (tab) await chrome.tabs.remove(tab.id);
  else window.close();
}

async function loadSettings() {
  const r = await chrome.storage.local.get('settings');
  return r.settings || {};
}

async function saveSettings() {
  const s = await loadSettings();
  const provider = $('provider').value;
  const key = $('apiKey').value.trim();
  const next = { ...s, uiLang: $('uiLang').value, targetLang: $('targetLang').value };
  if (key) {
    next.llmProvider = provider;
    next.llmKeys = { ...(s.llmKeys || {}), [provider]: key };
    next.llmBaseUrl = ''; // usa o preset do provedor
    next.llmModel = '';
  }
  await chrome.storage.local.set({ settings: next });
  return next;
}

function syncEye() {
  const eye = $('btnKeyEye');
  const shown = $('apiKey').type === 'text';
  eye.setAttribute('aria-pressed', String(shown));
  eye.title = L(shown ? 'a11y_hide_key' : 'a11y_show_key');
  eye.setAttribute('aria-label', eye.title);
}

function show(msg, ok) {
  const r = $('result');
  r.className = ok ? 'ok' : 'bad';
  r.textContent = msg;
}

(async function init() {
  const s = await loadSettings();
  const ui = normLang(s.uiLang || navigator.language || 'en');
  for (const sel of [$('uiLang'), $('targetLang')]) for (const [c, n] of LANGUAGES) sel.appendChild(new Option(n, c));
  $('uiLang').value = ui;
  $('targetLang').value = normLang(s.targetLang || ui);
  $('provider').value = s.llmProvider === 'groq' ? 'groq' : 'gemini';
  $('getKey').href = KEY_LINKS[$('provider').value];
  await loadLocale(ui);

  $('uiLang').addEventListener('change', async () => {
    await loadLocale($('uiLang').value);
    if (!s.targetLang) $('targetLang').value = $('uiLang').value;
  });
  $('provider').addEventListener('change', () => { $('getKey').href = KEY_LINKS[$('provider').value]; });

  $('btnKeyEye').addEventListener('click', () => { $('apiKey').type = $('apiKey').type === 'password' ? 'text' : 'password'; syncEye(); });
  $('apiKey').addEventListener('keydown', (e) => { if (e.key === 'Enter') { e.preventDefault(); $('btnTest').click(); } });
  $('btnTest').addEventListener('click', async () => {
    if (!$('apiKey').value.trim()) { show(L('w_no_key'), false); return; }
    $('btnTest').disabled = true;
    show(L('w_testing'), true);
    await saveSettings();
    const r = await chrome.runtime.sendMessage({ type: 'ta:llmTest' }).catch((e) => ({ ok: false, error: e.message }));
    $('btnTest').disabled = false;
    if (r && r.ok) show('✔ ' + L('w_ok'), true);
    else show('✖ ' + ((r && r.code && (STR['e_' + r.code] || FALLBACK['e_' + r.code])) || (r && r.error) || L('e_unknown')), false);
  });

  $('btnSave').addEventListener('click', async () => {
    await saveSettings();
    show('✔ ' + L('w_saved'), true);
  });
  $('btnStart').addEventListener('click', async () => {
    await saveSettings(); // idioma e chave (se digitada) valem mesmo sem "Salvar chave"
    await closeWelcome();
  });
  $('supportDismiss').addEventListener('click', async () => {
    await chrome.storage.local.set({ welcomeSupportDismissed: true });
    $('supportCard').hidden = true;
  });
  $('ver').textContent = 'v' + chrome.runtime.getManifest().version;
})();
