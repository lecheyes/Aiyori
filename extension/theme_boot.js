// Aiyori — aplica o tema antes do primeiro pixel (script síncrono no <head>; a CSP da extensão proíbe inline).
// Fonte da verdade: chrome.storage.local.uiTheme ("dark" | "nord"). localStorage é só o cache de leitura imediata.
(function () {
  'use strict';
  const THEMES = ['dark', 'nord'];
  const doc = document.documentElement;
  if (/[?&]full=1/.test(location.search)) doc.classList.add('full'); // popup aberto como página inteira
  // popup ainda sem boas-vindas vistas (cache síncrono; a fonte da verdade é storage.popupWelcomeShown)
  try {
    if (/\/popup\.html$/.test(location.pathname) && !doc.classList.contains('full') && localStorage.getItem('aiyoriPopupWelcome') !== '1') doc.classList.add('pw-pending');
  } catch (_) { /* sem cache: o popup.js decide */ }
  const clean = (t) => (THEMES.includes(t) ? t : 'dark');
  let current = 'dark';

  const mark = () => document.querySelectorAll('[data-theme-set]').forEach((b) => {
    b.setAttribute('aria-pressed', String(b.dataset.themeSet === current));
  });
  function apply(theme) {
    current = clean(theme);
    doc.dataset.theme = current;
    try { localStorage.setItem('aiyoriTheme', current); } catch (_) { /* sem cache: vale o storage */ }
    mark();
  }

  let cached = '';
  try { cached = localStorage.getItem('aiyoriTheme') || ''; } catch (_) { /* ignora */ }
  apply(cached);

  const storage = globalThis.chrome && chrome.storage;
  if (storage) {
    storage.local.get('uiTheme').then((r) => apply(r.uiTheme)).catch(() => {});
    storage.onChanged.addListener((changes, area) => { if (area === 'local' && changes.uiTheme) apply(changes.uiTheme.newValue); });
  }

  const set = (theme) => { apply(theme); return storage ? storage.local.set({ uiTheme: current }) : Promise.resolve(); };
  // qualquer botão [data-theme-set] (cabeçalho, aba Aparência) troca o tema
  document.addEventListener('click', (e) => {
    const b = e.target && e.target.closest && e.target.closest('[data-theme-set]');
    if (b) set(b.dataset.themeSet);
  });
  document.addEventListener('DOMContentLoaded', mark);

  // Google Sans (~5 MB) só DEPOIS do load + 1º quadro: até lá vale "Segoe UI"/system-ui do --font.
  // Declarada no CSS ela atrasava o `load` e o popup abria como uma caixa minúscula (~24×24) no Brave.
  const loadFont = () => {
    try {
      if (!globalThis.FontFace || !document.fonts) return;
      const face = new FontFace('AySans', 'url("fonts/GoogleSans.ttf") format("truetype")', { weight: '400 700', display: 'swap' });
      document.fonts.add(face);
      face.load().catch(() => { /* fica a fonte do sistema */ });
    } catch (_) { /* ignora */ }
  };
  const afterPaint = () => requestAnimationFrame(() => setTimeout(loadFont, 0));
  if (document.readyState === 'complete') afterPaint();
  else window.addEventListener('load', afterPaint, { once: true });

  globalThis.AiyoriTheme = { set, get current() { return current; } };
})();
