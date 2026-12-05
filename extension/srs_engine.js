// Aiyori — Mini-Anki local: motor de repetição espaçada (SM-2 com etapas de aprendizagem), schema dos cartões,
// Cloze, backup .json/.tsv e armazenamento. Sem DOM e sem rede: usado por cards.js, popup.js, background.js e testes.
(function (root) {
  'use strict';

  const MIN = 60000;
  const ROLLOVER_H = 4; // o "dia" vira às 4h (como no Anki)
  const DEFAULT_DECK = 'Geral';
  const BACKUP_FORMAT = 'aiyori-cards-v1';
  const KEYS = { cards: 'srsCards', settings: 'srsSettings', legacy: 'vocab', legacyBackup: 'vocabLegacyBackup' };
  const DEFAULT_SETTINGS = Object.freeze({
    learningStepsEnabled: true,
    learningSteps: Object.freeze([1, 10]),
    relearningSteps: Object.freeze([10]),
    graduatingInterval: 1,
    easyInterval: 4,
    learnAheadMins: 20,
  });
  const STATES = ['new', 'learning', 'review', 'relearning'];
  const QUICK_MINS = 10; // modo sem etapas: retorno rápido após erro

  const str = (v, max = 4000) => String(v == null ? '' : v).slice(0, max);
  const num = (v, d) => (v !== null && v !== '' && Number.isFinite(Number(v)) ? Number(v) : d);
  const newId = () => Date.now().toString(36) + Math.random().toString(36).slice(2, 9);

  // ---------------------------------------------------------------- configurações
  // "1, 10" ou [1, 10] → minutos válidos (até 10 passos, no máximo 30 dias cada)
  function parseSteps(value, fallback) {
    const list = Array.isArray(value) ? value : String(value == null ? '' : value).split(/[,;\s]+/);
    const out = list.map(Number).filter((n) => Number.isFinite(n) && n > 0 && n <= 43200).slice(0, 10);
    return out.length ? out : [...fallback];
  }
  function normalizeSettings(raw) {
    const s = raw && typeof raw === 'object' ? raw : {};
    const D = DEFAULT_SETTINGS;
    return {
      learningStepsEnabled: s.learningStepsEnabled !== false,
      learningSteps: parseSteps(s.learningSteps, D.learningSteps),
      relearningSteps: parseSteps(s.relearningSteps, D.relearningSteps),
      graduatingInterval: Math.max(1, Math.round(num(s.graduatingInterval, D.graduatingInterval))),
      easyInterval: Math.max(1, Math.round(num(s.easyInterval, D.easyInterval))),
      learnAheadMins: Math.max(0, num(s.learnAheadMins, D.learnAheadMins)),
    };
  }

  // ---------------------------------------------------------------- cartões
  function normalizeCard(raw, now = Date.now()) {
    const c = raw && typeof raw === 'object' ? raw : {};
    const card = {
      id: str(c.id, 64) || newId(),
      deck: str(c.deck, 120).trim() || DEFAULT_DECK,
      front: str(c.front).trim(),
      back: str(c.back).trim(),
      pronunciation: str(c.pronunciation, 600).trim(),
      notes: str(c.notes).trim(),
      studyLang: str(c.studyLang, 12),
      supportLang: str(c.supportLang, 12),
      createdAt: num(c.createdAt, now),
      updatedAt: num(c.updatedAt, num(c.createdAt, now)),
      lastReviewedAt: num(c.lastReviewedAt, 0),
      state: STATES.includes(c.state) ? c.state : 'new',
      stepIndex: Math.max(0, Math.round(num(c.stepIndex, 0))),
      dueAt: num(c.dueAt, 0),
      interval: Math.max(0, Math.min(36500, Math.round(num(c.interval, 0)))),
      ease: Math.max(1.3, Math.min(5, num(c.ease, 2.5))),
      reps: Math.max(0, Math.round(num(c.reps, 0))),
      lapses: Math.max(0, Math.round(num(c.lapses, 0))),
    };
    if (c.sourceKey) card.sourceKey = str(c.sourceKey, 9000);
    if (c.source && typeof c.source === 'object' && !Array.isArray(c.source)) card.source = { ...c.source };
    return card;
  }

  const squash = (s) => String(s || '').replace(/\s+/g, ' ').trim().toLowerCase();
  const dedupKey = (c) => [c.front, c.back, c.deck || DEFAULT_DECK].map(squash).join('\u0001');
  const sourceKeyOf = (item) => `${squash(item.termo)}|${squash(item.frase)}`;

  const GENERIC_TITLE = /^(netflix|youtube|prime video|primevideo|crunchyroll|amazon(\.[a-z.]+)?|aiyori)?$/i;
  function deckFromTitle(title, cleaner) {
    let t = String(title || '').replace(/\s+/g, ' ').trim();
    if (cleaner) t = cleaner(t);
    else t = t.replace(/^\(\d+\)\s*/, '').replace(/\s*[|\-–—:]\s*(netflix|youtube|crunchyroll|prime video)\s*$/i, '');
    t = String(t || '').trim().slice(0, 120);
    return !t || GENERIC_TITLE.test(t) ? DEFAULT_DECK : t;
  }

  // Item do Caderno de Estudos / botão ★ do player → cartão (o item original inteiro fica em `source`)
  function cardFromVocab(item, opts = {}) {
    const it = item && typeof item === 'object' ? item : {};
    const now = opts.now || Date.now();
    const t = (k) => String(it[k] == null ? '' : it[k]).trim();
    const word = t('termo');
    const front = word || t('frase');
    const back = t('traducao') || t('traducao_frase');
    const notes = [];
    if (word && t('frase')) notes.push(t('frase'));
    if (t('traducao_frase') && t('traducao_frase') !== back) notes.push(t('traducao_frase'));
    if (t('literal')) notes.push('📖 ' + t('literal'));
    if (t('nota')) notes.push('💡 ' + t('nota'));
    if (t('exemplo')) notes.push(t('exemplo') + (t('exemplo_traducao') ? ' — ' + t('exemplo_traducao') : ''));
    const created = Number(it.criado) > 0 ? Number(it.criado) * 1000 : now;
    return normalizeCard({
      id: it.id, deck: opts.deck || deckFromTitle(it.titulo, opts.cleaner), front, back,
      pronunciation: t('pronunciacao'), notes: notes.join('\n'),
      studyLang: t('idioma_origem'), supportLang: t('idioma_destino'),
      createdAt: created, sourceKey: sourceKeyOf(it), source: it,
    }, now);
  }

  // Itens antigos (chave `vocab`) → cartões; nada é descartado (quem não tem texto volta em `skipped`)
  function migrateLegacy(cards, items, opts = {}) {
    const out = cards.slice();
    const ids = new Set(out.map((c) => c.id));
    const seen = new Set(out.map((c) => c.sourceKey).filter(Boolean));
    let added = 0;
    const skipped = [];
    for (const it of Array.isArray(items) ? items : []) {
      const card = cardFromVocab(it, opts);
      if (!card.front) { skipped.push(it); continue; }
      if (seen.has(card.sourceKey)) continue;
      if (ids.has(card.id)) card.id = newId();
      ids.add(card.id); seen.add(card.sourceKey);
      out.push(card);
      added++;
    }
    return { cards: out, added, skipped };
  }

  // ★ no vídeo: cria ou atualiza o conteúdo sem mexer no progresso
  function upsertFromVideo(cards, item, opts = {}) {
    const next = cardFromVocab({ ...item, id: '', criado: 0 }, opts);
    if (!next.front) throw new Error('empty card');
    const i = cards.findIndex((c) => c.sourceKey === next.sourceKey || dedupKey(c) === dedupKey(next));
    if (i < 0) return { cards: [...cards, next], card: next, created: true };
    const old = cards[i];
    const merged = { ...old, sourceKey: next.sourceKey, source: { ...(old.source || {}) }, updatedAt: opts.now || Date.now() };
    for (const k of ['back', 'pronunciation', 'notes', 'studyLang', 'supportLang']) if (next[k]) merged[k] = next[k];
    for (const [k, v] of Object.entries(next.source || {})) if (v !== '' && v != null) merged.source[k] = v;
    const out = cards.slice();
    out[i] = merged;
    return { cards: out, card: merged, created: false };
  }

  // ---------------------------------------------------------------- agendamento
  function dayStart(now) {
    const d = new Date(now);
    d.setHours(d.getHours() - ROLLOVER_H);
    d.setHours(0, 0, 0, 0);
    d.setHours(ROLLOVER_H);
    return d.getTime();
  }
  function daysFrom(now, days) {
    const d = new Date(dayStart(now));
    d.setDate(d.getDate() + days);
    return d.getTime();
  }

  function toReview(c, days, now) {
    const interval = Math.max(1, Math.min(36500, Math.round(days)));
    return { ...c, state: 'review', stepIndex: 0, interval, dueAt: daysFrom(now, interval) };
  }
  const inMinutes = (c, state, stepIndex, mins, now) => ({ ...c, state, stepIndex, dueAt: now + Math.round(mins * MIN) });

  // nota: 1 = Errei · 2 = Difícil · 3 = Bom · 4 = Fácil. Devolve um cartão novo (não altera o recebido).
  function answer(card, grade, settings, now = Date.now()) {
    if (![1, 2, 3, 4].includes(grade)) throw new Error('grade 1-4');
    const s = normalizeSettings(settings);
    const c = { ...card, lastReviewedAt: now, updatedAt: now };

    if (c.state === 'review') {
      if (grade === 1) {
        c.lapses += 1;
        c.ease = Math.max(1.3, round2(c.ease - 0.2));
        c.reps = 0;
        c.interval = 1;
        const mins = s.learningStepsEnabled ? s.relearningSteps[0] : QUICK_MINS;
        return inMinutes(c, 'relearning', 0, mins, now);
      }
      const old = Math.max(1, c.interval);
      const good = c.reps <= 1 ? Math.max(6, old + 1) : Math.max(old + 1, Math.round(old * c.ease));
      let days;
      if (grade === 2) { days = Math.max(1, Math.round(old * 1.2)); c.ease = Math.max(1.3, round2(c.ease - 0.15)); }
      else if (grade === 3) days = good;
      else {
        days = Math.max(good + 1, Math.round(old * c.ease * 1.3)); // Fácil sempre depois de Bom
        c.ease = round2(c.ease + 0.15);
      }
      c.reps += 1;
      return toReview(c, days, now);
    }

    const relearn = c.state === 'relearning';
    const state = relearn ? 'relearning' : 'learning';
    const graduate = (days) => { c.reps = 1; return toReview(c, days, now); };
    const goodDays = relearn ? Math.max(1, c.interval) : s.graduatingInterval;
    const easyDays = relearn ? goodDays + 1 : Math.max(s.easyInterval, goodDays + 1);

    if (!s.learningStepsEnabled) {
      if (grade === 1) return inMinutes(c, state, 0, QUICK_MINS, now);
      return graduate(grade === 4 ? easyDays : goodDays);
    }
    const steps = relearn ? s.relearningSteps : s.learningSteps;
    const i = c.state === 'new' ? 0 : Math.min(c.stepIndex, steps.length - 1);
    if (grade === 1) return inMinutes(c, state, 0, steps[0], now);
    if (grade === 2) return inMinutes(c, state, i, i + 1 < steps.length ? (steps[i] + steps[i + 1]) / 2 : steps[i], now);
    if (grade === 3) return i + 1 < steps.length ? inMinutes(c, state, i + 1, steps[i + 1], now) : graduate(goodDays);
    return graduate(easyDays);
  }
  const round2 = (n) => Math.round(n * 100) / 100;

  function formatDelay(next, now) {
    if (next.state === 'review') return next.interval + 'd';
    const mins = Math.max(1, Math.round((next.dueAt - now) / MIN));
    if (mins < 60) return mins + 'm';
    return mins < 1440 ? Math.round(mins / 60) + 'h' : Math.round(mins / 1440) + 'd';
  }
  function previewIntervals(card, settings, now = Date.now()) {
    const out = {};
    for (const g of [1, 2, 3, 4]) out[g] = formatDelay(answer(card, g, settings, now), now);
    return out;
  }

  // ---------------------------------------------------------------- fila
  const inDeck = (deck) => (c) => !deck || c.deck === deck;
  const isStep = (c) => c.state === 'learning' || c.state === 'relearning';
  const byDue = (a, b) => a.dueAt - b.dueAt || a.createdAt - b.createdAt;

  function counts(cards, now = Date.now(), deck = '') {
    const list = cards.filter(inDeck(deck));
    const endOfDay = daysFrom(now, 1);
    const out = {
      total: list.length,
      new: list.filter((c) => c.state === 'new').length,
      learning: list.filter((c) => isStep(c) && c.dueAt < endOfDay).length,
      review: list.filter((c) => c.state === 'review' && c.dueAt <= now).length,
    };
    out.pending = out.new + out.learning + out.review;
    return out;
  }

  // 1º etapas vencidas → 2º revisões vencidas → 3º novos → 4º etapas dentro do "learn ahead".
  // Sem nada disso: { card: null, nextAt } (quando vence a próxima etapa; 0 = fila vazia)
  function nextCard(cards, settings, now = Date.now(), deck = '') {
    const s = normalizeSettings(settings);
    const list = cards.filter(inDeck(deck));
    const steps = list.filter(isStep).sort(byDue);
    if (steps.length && steps[0].dueAt <= now) return { card: steps[0], nextAt: 0, ahead: false };
    const reviews = list.filter((c) => c.state === 'review' && c.dueAt <= now).sort(byDue);
    if (reviews.length) return { card: reviews[0], nextAt: 0, ahead: false };
    const fresh = list.filter((c) => c.state === 'new').sort((a, b) => a.createdAt - b.createdAt);
    if (fresh.length) return { card: fresh[0], nextAt: 0, ahead: false };
    if (steps.length && steps[0].dueAt <= now + s.learnAheadMins * MIN) return { card: steps[0], nextAt: 0, ahead: true };
    const soon = steps.filter((c) => c.dueAt < daysFrom(now, 1));
    return { card: null, nextAt: soon.length ? soon[0].dueAt : 0, nextId: soon.length ? soon[0].id : '', ahead: false };
  }

  function deckNames(cards) {
    return [...new Set(cards.map((c) => c.deck || DEFAULT_DECK))].sort((a, b) => a.localeCompare(b));
  }

  // ---------------------------------------------------------------- Cloze {{c1::texto}} / {{c1::texto::dica}}
  const CLOZE_RE = /\{\{c\d+::([\s\S]*?)(?:::((?:(?!\}\})[\s\S])*?))?\}\}/g;
  function clozeParts(text, reveal) {
    const src = String(text || '');
    const parts = [];
    let last = 0;
    for (const m of src.matchAll(CLOZE_RE)) {
      if (m.index > last) parts.push({ text: src.slice(last, m.index), cloze: false });
      parts.push({ text: reveal ? m[1] : `[${m[2] || '...'}]`, cloze: true });
      last = m.index + m[0].length;
    }
    if (last < src.length) parts.push({ text: src.slice(last), cloze: false });
    return parts;
  }
  const hasCloze = (text) => clozeParts(text, true).some((p) => p.cloze);
  const clozeText = (text, reveal) => clozeParts(text, reveal).map((p) => p.text).join('');

  // ---------------------------------------------------------------- importação / exportação
  function exportBackup(cards, settings, now = Date.now()) {
    return { _format: BACKUP_FORMAT, exportedAt: now, settings: normalizeSettings(settings), decks: deckNames(cards), cards };
  }
  function parseBackup(text) {
    const data = JSON.parse(String(text).replace(/^﻿/, ''));
    if (!data || data._format !== BACKUP_FORMAT || !Array.isArray(data.cards)) throw new Error('invalid backup');
    return { cards: data.cards, settings: data.settings ? normalizeSettings(data.settings) : null };
  }

  // Junta cartões importados: duplicata = front + back + deck. Duplicata com progresso mais recente atualiza o progresso.
  const PROGRESS = ['state', 'stepIndex', 'dueAt', 'interval', 'ease', 'reps', 'lapses', 'lastReviewedAt'];
  function mergeImport(existing, incoming, now = Date.now()) {
    const cards = existing.slice();
    const byKey = new Map(cards.map((c, i) => [dedupKey(c), i]));
    const ids = new Set(cards.map((c) => c.id));
    let imported = 0, updated = 0, ignored = 0;
    for (const raw of incoming) {
      const c = normalizeCard(raw, now);
      if (!c.front) { ignored++; continue; }
      const k = dedupKey(c);
      if (byKey.has(k)) {
        const i = byKey.get(k);
        if (c.lastReviewedAt > cards[i].lastReviewedAt) {
          const merged = { ...cards[i] };
          for (const f of PROGRESS) merged[f] = c[f];
          cards[i] = merged;
          updated++;
        } else ignored++;
        continue;
      }
      if (ids.has(c.id)) c.id = newId();
      ids.add(c.id);
      byKey.set(k, cards.length);
      cards.push(c);
      imported++;
    }
    return { cards, imported, updated, ignored };
  }

  const escHtml = (s) => String(s || '').replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;');
  const unHtml = (s) => String(s || '').replace(/<br\s*\/?>/gi, '\n').replace(/<\/?(b|i|u|em|strong|div|span)\b[^>]*>/gi, '')
    .replace(/&nbsp;/g, ' ').replace(/&lt;/g, '<').replace(/&gt;/g, '>').replace(/&quot;/g, '"').replace(/&amp;/g, '&');
  const tagWord = (s) => String(s || '').trim().replace(/\s+/g, '_');

  // TSV para o Anki: Frente · Verso · Pronúncia · Notas · Tags
  function toTSV(cards) {
    const cell = (v) => {
      const s = escHtml(v).replace(/\r/g, '').replace(/\n/g, '<br>').replace(/\t/g, ' ');
      return /^["#]/.test(s) ? `"${s.replace(/"/g, '""')}"` : s;
    };
    const rows = ['#separator:tab', '#html:true', '#tags column:5'];
    for (const c of cards) {
      const tags = ['aiyori', 'deck::' + tagWord(c.deck), tagWord(c.studyLang)].filter(Boolean).join(' ');
      rows.push([cell(c.front), cell(c.back), cell(c.pronunciation), cell(c.notes), cell(tags)].join('\t'));
    }
    return rows.join('\n') + '\n';
  }

  // Linhas separadas por tabulação (aceita campos entre aspas, como o Anki exporta)
  function splitTSV(text) {
    const rows = [];
    let row = [], field = '', quoted = false, start = true;
    for (let i = 0; i < text.length; i++) {
      const ch = text[i];
      if (quoted) {
        if (ch === '"' && text[i + 1] === '"') { field += '"'; i++; }
        else if (ch === '"') quoted = false;
        else field += ch;
        continue;
      }
      if (start && ch === '"') {
        // só é campo citado se houver aspas de fechamento seguidas de TAB/fim de linha
        if (/"(?=\t|\r?\n|$)/.test(text.slice(i + 1))) { quoted = true; start = false; continue; }
      }
      if (ch === '\t') { row.push(field); field = ''; start = true; }
      else if (ch === '\n') { row.push(field.replace(/\r$/, '')); rows.push(row); row = []; field = ''; start = true; }
      else { field += ch; start = false; }
    }
    if (field || row.length) { row.push(field.replace(/\r$/, '')); rows.push(row); }
    return rows;
  }

  const LANG_TAG = /^(pt-BR|en|es|ja|fr|de|it|ko|zh-CN|ru)$/;
  function parseTSV(text, opts = {}) {
    let src = String(text || '').replace(/^﻿/, '');
    let html = false, tagsCol = 4;
    // diretivas do Anki só no começo do arquivo (#separator:tab, #html:true, ...)
    for (let m; (m = src.match(/^#([a-z ]+):([^\r\n]*)\r?\n?/i));) {
      const key = m[1].toLowerCase(), val = m[2].trim().toLowerCase();
      if (key === 'html') html = val === 'true';
      if (key === 'tags column') tagsCol = Number(val) - 1;
      src = src.slice(m[0].length);
    }
    const cards = [];
    for (const r of splitTSV(src)) {
      if (!r.some((x) => x.trim())) continue;
      const v = (i) => { const s = r[i] || ''; return (html ? unHtml(s) : s.replace(/<br\s*\/?>/gi, '\n')).trim(); };
      const tags = v(tagsCol).split(/\s+/);
      const tagDeck = tags.find((t) => t.startsWith('deck::'));
      cards.push({
        deck: opts.deck || (tagDeck ? tagDeck.slice(6).replace(/_/g, ' ') : DEFAULT_DECK),
        front: v(0), back: v(1), pronunciation: v(2), notes: v(3),
        studyLang: opts.studyLang || tags.find((t) => LANG_TAG.test(t)) || '', supportLang: opts.supportLang || '',
      });
    }
    return cards;
  }

  // ---------------------------------------------------------------- armazenamento (chrome.storage.local)
  // Todas as gravações passam por um lock compartilhado entre popup, aba de cartões e background (Web Locks).
  function createStore(area, opts = {}) {
    const locks = opts.locks !== undefined ? opts.locks : (root.navigator && root.navigator.locks) || null;
    let chain = Promise.resolve();
    const withLock = (fn) => {
      if (locks) return locks.request('aiyori-srs', fn);
      const run = chain.then(fn);
      chain = run.catch(() => {});
      return run;
    };
    async function read() {
      const r = await area.get([KEYS.cards, KEYS.settings, KEYS.legacy]);
      let cards = (Array.isArray(r[KEYS.cards]) ? r[KEYS.cards] : []).map((c) => normalizeCard(c));
      const legacy = r[KEYS.legacy];
      if (Array.isArray(legacy) && legacy.length) {
        cards = migrateLegacy(cards, legacy, { cleaner: opts.cleaner }).cards;
        const saved = (await area.get([KEYS.legacyBackup]))[KEYS.legacyBackup];
        const backup = Array.isArray(saved) ? saved : [];
        // grava os cartões e a cópia dos itens antigos ANTES de remover a chave antiga
        await area.set({ [KEYS.cards]: cards, [KEYS.legacyBackup]: [...backup, ...legacy] });
        await area.remove(KEYS.legacy);
      }
      return { cards, settings: normalizeSettings(r[KEYS.settings]) };
    }
    return {
      load: () => withLock(read),
      // fn recebe {cards, settings} e devolve {cards?, settings?, result?}
      mutate: (fn) => withLock(async () => {
        const res = (await fn(await read())) || {};
        const patch = {};
        if (res.cards) patch[KEYS.cards] = res.cards;
        if (res.settings) patch[KEYS.settings] = normalizeSettings(res.settings);
        if (Object.keys(patch).length) await area.set(patch);
        return res.result;
      }),
    };
  }

  const api = {
    DEFAULT_DECK, DEFAULT_SETTINGS, BACKUP_FORMAT, KEYS,
    parseSteps, normalizeSettings, normalizeCard, newId, dedupKey, deckFromTitle, cardFromVocab, migrateLegacy, upsertFromVideo,
    dayStart, daysFrom, answer, previewIntervals, formatDelay, counts, nextCard, deckNames,
    clozeParts, clozeText, hasCloze, exportBackup, parseBackup, mergeImport, toTSV, parseTSV, createStore,
  };
  root.AiyoriSRS = api;
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
})(typeof globalThis !== 'undefined' ? globalThis : this);
