// Aiyori — "Sobre & Apoie" nas páginas da extensão (popup, cartões e boas-vindas).
// Os links vêm de support_config.json (ou do App, se aberto); sem nada configurado, nenhum apelo de apoio aparece.
(function (root) {
  'use strict';
  const safeHttps = (u) => (typeof u === 'string' && /^https:\/\//i.test(u.trim()) ? u.trim() : '');
  const hasContent = (cfg) => !!(cfg && (cfg.pix_chave || safeHttps(cfg.link_apoio_br) || safeHttps(cfg.link_apoio_global) || safeHttps(cfg.link_github)));

  async function config(quick) {
    const r = await root.chrome.runtime.sendMessage({ type: 'ta:support', quick: !!quick }).catch(() => null);
    return (r && r.support) || {};
  }

  const el = (tag, cls, text) => {
    const e = document.createElement(tag);
    if (cls) e.className = cls;
    if (text != null) e.textContent = text;
    return e;
  };

  // Pix + LivePix em pt-BR; Ko-fi/link global nos demais idiomas; GitHub (repositório) sempre que houver.
  // Devolve true se algo foi desenhado.
  function render(box, cfg, { lang, L }) {
    box.textContent = '';
    box.classList.add('support-links');
    const pt = lang === 'pt-BR';
    if (pt && cfg.pix_chave) {
      const pix = el('div', 'support-pix');
      const copy = el('button', '', L('copy'));
      copy.type = 'button';
      copy.addEventListener('click', async () => { await navigator.clipboard.writeText(cfg.pix_chave); copy.textContent = '✔'; });
      pix.append(el('small', '', 'Pix' + (cfg.pix_nome ? ` · ${cfg.pix_nome}` : '')), el('span', '', cfg.pix_chave), copy);
      box.appendChild(pix);
    }
    const link = (text, url, secondary) => {
      const safe = safeHttps(url);
      if (!safe) return;
      const a = el('a', secondary ? 'support-link secondary' : 'support-link', text);
      a.href = safe;
      a.target = '_blank';
      a.rel = 'noopener';
      box.appendChild(a);
    };
    if (pt) link('LivePix', cfg.link_apoio_br);
    else link('Ko-fi', cfg.link_apoio_global);
    link('★ GitHub', cfg.link_github, true);
    return box.childElementCount > 0;
  }

  root.AiyoriSupport = { safeHttps, hasContent, config, render };
})(globalThis);
