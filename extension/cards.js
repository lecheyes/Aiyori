// Aiyori — aba local do Mini-Anki: revisão, criação/edição e backup. Tudo em chrome.storage.local (sem App, sem rede).
(function () {
  'use strict';
  const S = globalThis.AiyoriSRS;
  const LANGUAGES = [
    ['pt-BR', 'Português (Brasil)'], ['en', 'English'], ['es', 'Español'], ['ja', '日本語'], ['fr', 'Français'],
    ['de', 'Deutsch'], ['it', 'Italiano'], ['ko', '한국어'], ['zh-CN', '简体中文'], ['ru', 'Русский'],
  ];
  const LIST_LIMIT = 200;
  const $ = (id) => document.getElementById(id);
  const store = S.createStore(chrome.storage.local);

  let STR = {}, FALLBACK = {};
  let prefs = {};
  let cards = [];
  let srs = S.normalizeSettings();
  let deck = '';          // '' = todos
  let current = null;     // { id, reviewedAt } do cartão na tela
  let flipped = false;
  let forcedId = '';      // "Antecipar revisão"
  let waitingFor = 0;     // vencimento da próxima etapa (contagem regressiva)
  let busy = false;
  let editingId = '';

  function L(key, vars) {
    let s = STR[key] || FALLBACK[key] || key;
    if (vars) for (const [k, v] of Object.entries(vars)) s = s.split(`{${k}}`).join(String(v));
    return s;
  }
  function el(tag, cls, text) {
    const e = document.createElement(tag);
    if (cls) e.className = cls;
    if (text != null) e.textContent = text;
    return e;
  }
  function button(cls, text, fn) {
    const b = el('button', cls, text);
    b.type = 'button';
    b.addEventListener('click', fn);
    return b;
  }
  const deckLabel = (d) => (d === S.DEFAULT_DECK ? L('fc_deck_general') : d);
  const normUi = (c) => (LANGUAGES.some(([code]) => code === c) ? c : 'pt-BR');

  async function loadLocale() {
    const get = async (l) => { try { const r = await fetch(`locales/${l}.json`); return r.ok ? await r.json() : {}; } catch (_) { return {}; } };
    const lang = normUi(prefs.uiLang);
    FALLBACK = await get('pt-BR');
    STR = lang === 'pt-BR' ? FALLBACK : await get(lang);
    document.documentElement.lang = lang;
    document.title = `Aiyori · ${L('fc_button')}`;
    document.querySelectorAll('[data-i18n]').forEach((e) => { e.textContent = L(e.dataset.i18n); });
    document.querySelectorAll('[data-i18n-ph]').forEach((e) => { e.placeholder = L(e.dataset.i18nPh); });
    document.querySelectorAll('[data-i18n-aria]').forEach((e) => { e.setAttribute('aria-label', L(e.dataset.i18nAria)); });
    for (const id of ['fLang', 'importLang']) {
      const sel = $(id), cur = sel.value;
      sel.textContent = '';
      sel.appendChild(new Option(L('fc_lang_none'), ''));
      for (const [code, name] of LANGUAGES) sel.appendChild(new Option(name, code));
      sel.value = cur || (id === 'fLang' ? defaultStudyLang() : '');
    }
    $('formTitle').textContent = L(editingId ? 'fc_edit_card' : 'fc_new_card');
    drawSupport();
  }
  function defaultStudyLang() {
    const v = prefs.study_lang && prefs.study_lang !== 'original' ? prefs.study_lang : prefs.sourceLang;
    return LANGUAGES.some(([code]) => code === v) ? v : '';
  }

  // ---------------------------------------------------------------- dados
  async function refresh() {
    const data = await store.load();
    cards = data.cards;
    srs = data.settings;
    renderDecks();
    renderOptions();
    renderReview();
    renderList();
  }

  function fillDeckSelect(sel, value) {
    const names = S.deckNames(cards);
    sel.textContent = '';
    sel.appendChild(new Option(L('fc_all_decks'), ''));
    for (const d of names) sel.appendChild(new Option(deckLabel(d), d));
    sel.value = names.includes(value) ? value : '';
    return sel.value;
  }
  function renderDecks() {
    deck = fillDeckSelect($('deckSelect'), deck);
    fillDeckSelect($('listDeck'), $('listDeck').value);
    fillDeckSelect($('exportDeck'), $('exportDeck').value);
    const list = $('deckList');
    list.textContent = '';
    for (const d of S.deckNames(cards)) list.appendChild(new Option(d, d));
  }
  function renderOptions() {
    $('optSteps').checked = srs.learningStepsEnabled;
    for (const [id, key] of [['optLearn', 'learningSteps'], ['optRelearn', 'relearningSteps']]) {
      if (document.activeElement !== $(id)) $(id).value = srs[key].join(', ');
    }
  }

  // ---------------------------------------------------------------- revisão
  function pickCard(now) {
    const list = cards.filter((c) => !deck || c.deck === deck);
    // mantém o cartão na tela enquanto ele não for avaliado/excluído em outro lugar
    if (current) {
      const same = list.find((c) => c.id === current.id && c.lastReviewedAt === current.reviewedAt);
      if (same) return { card: same };
    }
    flipped = false;
    if (forcedId) {
      const forced = list.find((c) => c.id === forcedId);
      if (forced) return { card: forced };
      forcedId = '';
    }
    return S.nextCard(cards, srs, now, deck);
  }

  function renderCounts() {
    const c = S.counts(cards, Date.now(), deck);
    $('cNew').textContent = c.new;
    $('cLearning').textContent = c.learning;
    $('cReview').textContent = c.review;
  }

  function countdown(ms) {
    const s = Math.max(0, Math.ceil(ms / 1000));
    const mm = String(Math.floor((s % 3600) / 60)).padStart(2, '0');
    const ss = String(s % 60).padStart(2, '0');
    return s >= 3600 ? `${Math.floor(s / 3600)}:${mm}:${ss}` : `${mm}:${ss}`;
  }

  function clozeNode(cls, text, reveal) {
    const box = el('div', cls);
    for (const p of S.clozeParts(text, reveal)) box.appendChild(p.cloze ? el('mark', 'cloze', p.text) : document.createTextNode(p.text));
    box.querySelectorAll('mark').forEach((m) => { m.style.background = 'transparent'; });
    box.dir = 'auto';
    return box;
  }

  function renderReview() {
    renderCounts();
    const box = $('study');
    const hadFocus = box.contains(document.activeElement);
    box.textContent = '';
    waitingFor = 0;
    const next = pickCard(Date.now());
    const c = next.card;
    if (!c) {
      current = null;
      if (next.nextAt) {
        waitingFor = next.nextAt;
        const msg = el('div', 'message');
        const timer = el('p', '', L('fc_waiting', { time: countdown(next.nextAt - Date.now()) }));
        timer.id = 'waitTimer';
        msg.append(timer, button('primary ahead', L('fc_ahead'), () => { forcedId = next.nextId; renderReview(); }));
        box.appendChild(msg);
      } else {
        box.appendChild(el('div', 'message', L(cards.length ? 'fc_done' : 'fc_empty')));
      }
      if (hadFocus) box.focus();
      return;
    }
    current = { id: c.id, reviewedAt: c.lastReviewedAt };
    box.appendChild(el('span', 'badge', `${L('fc_state_' + c.state)} · ${deckLabel(c.deck)}`));
    const cloze = S.hasCloze(c.front);
    box.appendChild(clozeNode('front', c.front, flipped));
    if (globalThis.AiyoriTTS.available(prefs)) {
      const sp = button('speak', L('fc_listen'), speakCurrent);
      sp.setAttribute('aria-label', L('fc_listen'));
      box.appendChild(sp);
    }
    if (!flipped) {
      const row = el('div', 'row');
      row.style.marginTop = '16px';
      row.appendChild(button('primary show', L('fc_show'), flip));
      box.appendChild(row);
    } else {
      const ans = el('div', 'answer');
      if (c.back || !cloze) {
        const b = el('div', 'back', c.back || '—');
        b.dir = 'auto';
        ans.appendChild(b);
      }
      for (const [value, cls, label] of [[c.pronunciation, 'pron', 'fc_pron'], [c.notes, 'notes', 'fc_notes']]) {
        if (!value) continue;
        const d = el('div', cls);
        d.append(el('span', 'field-label', L(label)), document.createTextNode(value));
        ans.appendChild(d);
      }
      const preview = S.previewIntervals(c, srs, Date.now());
      const grades = el('div', 'grades');
      ['fc_again', 'fc_hard', 'fc_good', 'fc_easy'].forEach((key, i) => {
        const g = i + 1;
        const b = button('', '', () => grade(g));
        b.dataset.grade = g;
        b.setAttribute('aria-label', `${L(key)} (${preview[g]})`);
        b.append(el('span', '', L(key)), el('small', '', preview[g]));
        grades.appendChild(b);
      });
      ans.appendChild(grades);
      box.appendChild(ans);
    }
    if (hadFocus) box.focus();
  }

  function flip() {
    if (!current || flipped) return;
    flipped = true;
    renderReview();
    $('study').focus();
  }

  function speakCurrent() {
    const c = current && cards.find((x) => x.id === current.id);
    if (!c) return;
    // antes de virar, o Cloze não pode "falar" a resposta
    const text = flipped ? S.clozeText(c.front, true) : S.clozeParts(c.front, false).map((p) => (p.cloze ? '…' : p.text)).join('');
    globalThis.AiyoriTTS.speak(text, c.studyLang || defaultStudyLang() || 'en', prefs);
  }

  async function grade(g) {
    if (busy || !current || !flipped) return;
    busy = true;
    const id = current.id;
    try {
      await store.mutate((data) => {
        const i = data.cards.findIndex((c) => c.id === id);
        if (i < 0) return null;
        data.cards[i] = S.answer(data.cards[i], g, data.settings, Date.now());
        return { cards: data.cards };
      });
      current = null; flipped = false; forcedId = '';
      await refresh();
      $('study').focus();
    } finally { busy = false; }
  }

  // ---------------------------------------------------------------- criar / gerenciar
  function resetForm(keepDeck) {
    editingId = '';
    for (const id of ['fFront', 'fBack', 'fPron', 'fNotes']) $(id).value = '';
    if (!keepDeck) { $('fDeck').value = ''; $('fLang').value = defaultStudyLang(); }
    $('fCancel').hidden = true;
    $('formTitle').textContent = L('fc_new_card');
  }

  async function saveForm(e) {
    e.preventDefault();
    const fields = {
      deck: $('fDeck').value.trim() || S.DEFAULT_DECK, front: $('fFront').value.trim(), back: $('fBack').value.trim(),
      pronunciation: $('fPron').value.trim(), notes: $('fNotes').value.trim(), studyLang: $('fLang').value,
    };
    if (!fields.front) { $('formStatus').textContent = L('fc_required'); $('fFront').focus(); return; }
    const id = editingId;
    const result = await store.mutate((data) => {
      const key = S.dedupKey(fields);
      if (data.cards.some((c) => c.id !== id && S.dedupKey(c) === key)) return { result: 'duplicate' };
      const i = data.cards.findIndex((c) => c.id === id);
      if (i >= 0) data.cards[i] = S.normalizeCard({ ...data.cards[i], ...fields, updatedAt: Date.now() }); // progresso intacto
      else data.cards.push(S.normalizeCard({ ...fields, supportLang: prefs.targetLang || 'pt-BR' }));
      return { cards: data.cards, result: 'ok' };
    });
    if (result === 'duplicate') { $('formStatus').textContent = L('fc_duplicate'); return; }
    resetForm(true);
    $('formStatus').textContent = '✔ ' + L('fc_saved');
    await refresh();
    $('fFront').focus();
  }

  function editCard(c) {
    editingId = c.id;
    $('fDeck').value = c.deck; $('fFront').value = c.front; $('fBack').value = c.back;
    $('fPron').value = c.pronunciation; $('fNotes').value = c.notes; $('fLang').value = c.studyLang;
    if ($('fLang').value !== c.studyLang) $('fLang').value = '';
    $('fCancel').hidden = false;
    $('formTitle').textContent = L('fc_edit_card');
    $('formStatus').textContent = '';
    $('cardForm').scrollIntoView({ behavior: 'smooth', block: 'start' });
    $('fFront').focus();
  }

  function deleteButton(c) {
    let timer = null;
    const b = button('del', L('fc_delete'), async () => {
      if (!b.classList.contains('armed')) { // 2 cliques; volta ao normal em 4 s
        b.classList.add('armed');
        b.textContent = L('confirm_again');
        timer = setTimeout(() => { b.classList.remove('armed'); b.textContent = L('fc_delete'); }, 4000);
        return;
      }
      clearTimeout(timer);
      await store.mutate((data) => ({ cards: data.cards.filter((x) => x.id !== c.id) }));
      if (editingId === c.id) resetForm(false);
      await refresh();
    });
    return b;
  }

  function renderList() {
    const q = $('search').value.trim().toLowerCase();
    const d = $('listDeck').value;
    const found = cards.filter((c) => (!d || c.deck === d)
      && (!q || [c.front, c.back, c.pronunciation, c.notes, c.deck].some((v) => String(v).toLowerCase().includes(q))))
      .sort((a, b) => b.createdAt - a.createdAt);
    const ul = $('cardList');
    ul.textContent = '';
    for (const c of found.slice(0, LIST_LIMIT)) {
      const li = el('li');
      const text = el('div', 'text');
      const front = el('div', 'item-front', S.clozeText(c.front, true));
      front.dir = 'auto';
      text.append(front, el('div', 'sub', c.back), el('div', 'sub', `${deckLabel(c.deck)} · ${L('fc_state_' + c.state)}`));
      const edit = button('edit', L('fc_edit'), () => editCard(c));
      li.append(text, edit, deleteButton(c));
      ul.appendChild(li);
    }
    $('listInfo').textContent = !found.length ? L('fc_none_found') : found.length > LIST_LIMIT ? L('fc_more', { n: LIST_LIMIT, total: found.length }) : '';
  }

  // ---------------------------------------------------------------- exportar / importar
  function download(name, text, type) {
    const a = document.createElement('a');
    a.href = URL.createObjectURL(new Blob([text], { type }));
    a.download = name;
    document.body.appendChild(a);
    a.click();
    a.remove();
    setTimeout(() => URL.revokeObjectURL(a.href), 5000);
  }
  const today = () => new Date().toISOString().slice(0, 10);

  async function exportJson() {
    await refresh();
    download(`aiyori-cards-${today()}.json`, JSON.stringify(S.exportBackup(cards, srs), null, 2), 'application/json');
    $('exportStatus').textContent = '✔ ' + L('fc_exported', { n: cards.length });
  }
  async function exportTsv() {
    await refresh();
    const d = $('exportDeck').value;
    const list = cards.filter((c) => !d || c.deck === d);
    if (!list.length) { $('exportStatus').textContent = L('fc_nothing_export'); return; }
    download(`aiyori-cards-anki-${today()}.tsv`, S.toTSV(list), 'text/tab-separated-values;charset=utf-8');
    $('exportStatus').textContent = '✔ ' + L('fc_exported', { n: list.length });
  }

  async function importFile(file) {
    const status = $('importStatus');
    try {
      if (file.size > 20 * 1024 * 1024) throw new Error('too big');
      const text = await file.text();
      const isJson = /\.json$/i.test(file.name) || /^﻿?\s*\{\s*"/.test(text);
      const data = isJson ? S.parseBackup(text)
        : { cards: S.parseTSV(text, { deck: $('importDeck').value.trim(), studyLang: $('importLang').value, supportLang: prefs.targetLang || '' }), settings: null };
      if (!data.cards.length) throw new Error('empty');
      const r = await store.mutate((cur) => {
        const m = S.mergeImport(cur.cards, data.cards);
        return { cards: m.cards, settings: data.settings || undefined, result: m };
      });
      status.textContent = '✔ ' + L('fc_import_done', { n: r.imported, u: r.updated, s: r.ignored });
      await refresh();
    } catch (_) {
      status.textContent = '✖ ' + L('fc_import_fail');
    }
  }

  // ---------------------------------------------------------------- eventos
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

  function onKey(e) {
    if ($('supportDialog').open || $('view-review').hidden || !current || e.ctrlKey || e.altKey || e.metaKey || e.repeat) return;
    const t = e.target;
    if (t && t.closest && t.closest('input, textarea, select, summary, [role=tab]')) return;
    if (e.key === ' ' || e.key === 'Enter') {
      if (t && t.closest && t.closest('button')) return; // o botão focado já trata a tecla
      e.preventDefault();
      flip();
    } else if (/^[1-4]$/.test(e.key)) {
      e.preventDefault();
      grade(Number(e.key));
    } else if (e.key.toLowerCase() === 'r') {
      e.preventDefault();
      speakCurrent();
    }
  }

  function bind() {
    bindTabs();
    document.addEventListener('keydown', onKey);
    $('deckSelect').addEventListener('change', () => { deck = $('deckSelect').value; current = null; forcedId = ''; flipped = false; renderReview(); });
    const saveOptions = async (patch) => {
      await store.mutate((data) => ({ settings: { ...data.settings, ...patch } }));
      await refresh();
    };
    $('optSteps').addEventListener('change', () => saveOptions({ learningStepsEnabled: $('optSteps').checked }));
    for (const [id, key] of [['optLearn', 'learningSteps'], ['optRelearn', 'relearningSteps']]) {
      $(id).addEventListener('change', async () => {
        const steps = S.parseSteps($(id).value, S.DEFAULT_SETTINGS[key]);
        $(id).value = steps.join(', ');
        await saveOptions({ [key]: steps });
      });
    }
    $('optReset').addEventListener('click', () => saveOptions(S.normalizeSettings()));
    $('cardForm').addEventListener('submit', saveForm);
    $('fCancel').addEventListener('click', () => { resetForm(false); $('formStatus').textContent = ''; });
    $('search').addEventListener('input', renderList);
    $('listDeck').addEventListener('change', renderList);
    $('btnExportJson').addEventListener('click', exportJson);
    $('btnExportTsv').addEventListener('click', exportTsv);
    $('btnImportCards').addEventListener('click', () => $('importCards').click());
    $('importCards').addEventListener('change', async (e) => {
      const file = e.target.files && e.target.files[0];
      if (file) await importFile(file);
      e.target.value = '';
    });
    // contagem regressiva ao vivo; a cada 30 s atualiza os contadores (cartões que venceram)
    let ticks = 0;
    setInterval(() => {
      ticks++;
      if (waitingFor) {
        if (Date.now() >= waitingFor - srs.learnAheadMins * 60000) renderReview();
        else if ($('waitTimer')) $('waitTimer').textContent = L('fc_waiting', { time: countdown(waitingFor - Date.now()) });
      }
      if (ticks % 30 === 0) { if (current) renderCounts(); else renderReview(); }
    }, 1000);
    // ★ salvo no player (ou outra aba) → atualiza sem recarregar
    let pending = null;
    chrome.storage.onChanged.addListener((changes, area) => {
      if (area !== 'local') return;
      if (changes.settings) {
        const before = prefs.uiLang;
        prefs = changes.settings.newValue || {};
        if (prefs.uiLang !== before) loadLocale().then(refresh);
      }
      if (changes[S.KEYS.cards] || changes[S.KEYS.settings] || (changes[S.KEYS.legacy] && changes[S.KEYS.legacy].newValue)) {
        clearTimeout(pending);
        pending = setTimeout(() => { if (!busy) refresh(); }, 150);
      }
    });
    // o popup pede para focar esta aba em vez de abrir outra
    chrome.runtime.onMessage.addListener((msg, _sender, sendResponse) => {
      if (!msg || msg.type !== 'ta:cardsFocus') return false;
      (async () => {
        const tab = await chrome.tabs.getCurrent();
        if (!tab) return { ok: false };
        await chrome.tabs.update(tab.id, { active: true });
        if (chrome.windows) await chrome.windows.update(tab.windowId, { focused: true }).catch(() => {});
        return { ok: true };
      })().then(sendResponse, () => sendResponse({ ok: false }));
      return true;
    });
  }

  // ♥ Apoie: modal com os links configurados (sem links, a pílula nem aparece)
  let supportCfg = {};
  function drawSupport() {
    const drawn = globalThis.AiyoriSupport.render($('supportLinks'), supportCfg, { lang: normUi(prefs.uiLang), L });
    $('btnSupport').hidden = !drawn;
  }
  async function bindSupport() {
    $('aboutVer').textContent = 'v' + chrome.runtime.getManifest().version;
    $('btnSupport').addEventListener('click', () => $('supportDialog').showModal());
    $('supportClose').addEventListener('click', () => $('supportDialog').close());
    supportCfg = await globalThis.AiyoriSupport.config(true);
    drawSupport();
  }

  async function init() {
    prefs = (await chrome.storage.local.get('settings')).settings || {};
    // o background migra o Caderno antigo usando a mesma limpeza de título das obras
    await chrome.runtime.sendMessage({ type: 'ta:cardsMigrate' }).catch(() => {});
    await loadLocale();
    bind();
    await refresh();
    document.body.dataset.ready = '1';
    bindSupport();
  }

  init();
})();
