// Motor SM-2 do Mini-Anki (extension/srs_engine.js): aprendizagem, reaprendizagem, modo sem etapas, fila, Cloze,
// migração do Caderno antigo, backup .json / .tsv com deduplicação e armazenamento. Uso: node tests/test_srs.mjs
import { createRequire } from 'node:module';

const require = createRequire(import.meta.url);
const S = require('../extension/srs_engine.js');

let ok = 0, bad = 0;
const check = (name, cond, detail = '') => {
  if (cond) ok++; else bad++;
  console.log((cond ? '✔ ' : '✖ ') + name + (!cond && detail ? `\n     ${detail}` : ''));
};
const MIN = 60000, DAY = 86400000;
const NOW = new Date(2026, 5, 10, 15, 0, 0).getTime();
const D = S.DEFAULT_SETTINGS;
const OFF = { ...D, learningStepsEnabled: false };
const card = (extra = {}) => S.normalizeCard({ front: 'hello', back: 'olá', ...extra }, NOW);
const mins = (c, now = NOW) => (c.dueAt - now) / MIN;

// ---------------------------------------------------------------- schema
const c0 = card();
check('Cartão novo: padrões do schema', c0.state === 'new' && c0.stepIndex === 0 && c0.interval === 0 && c0.ease === 2.5 && c0.reps === 0 && c0.lapses === 0 && c0.deck === 'Geral', JSON.stringify(c0));
check('ease nunca abaixo de 1.3', card({ ease: 0.5 }).ease === 1.3);

// ---------------------------------------------------------------- aprendizagem
const a = S.answer(c0, 3, D, NOW);
check('new → Bom: learning, passo 1, 10 min', a.state === 'learning' && a.stepIndex === 1 && mins(a) === 10, JSON.stringify(a));
check('answer não altera o cartão original', c0.state === 'new');
const b = S.answer(a, 3, D, a.dueAt);
check('learning → Bom no último passo: gradua para review 1d', b.state === 'review' && b.interval === 1 && b.dueAt > a.dueAt && b.dueAt <= a.dueAt + DAY, JSON.stringify(b));
const e1 = S.answer(a, 1, D, NOW);
check('Errei volta ao passo 0 (1 min) em learning', e1.state === 'learning' && e1.stepIndex === 0 && mins(e1) === 1);
const easy = S.answer(c0, 4, D, NOW);
check('Fácil gradua direto para review 4d', easy.state === 'review' && easy.interval === 4);
check('Difícil no 1º passo: média dos passos (~6m)', mins(S.answer(c0, 2, D, NOW)) === 5.5 && S.answer(c0, 2, D, NOW).stepIndex === 0);
check('Difícil no último passo repete o passo', mins(S.answer(a, 2, D, NOW)) === 10);
const pv = S.previewIntervals(c0, D, NOW);
check('previewIntervals novo: 1m / 6m / 10m / 4d', pv[1] === '1m' && pv[2] === '6m' && pv[3] === '10m' && pv[4] === '4d', JSON.stringify(pv));
const custom = S.answer(c0, 3, { ...D, learningSteps: [2, 15, 60] }, NOW);
check('Passos editados pelo usuário são respeitados', mins(custom) === 15 && S.parseSteps('3, 20 x', [1])[1] === 20 && S.parseSteps('', [1, 10]).join() === '1,10');

// ---------------------------------------------------------------- revisão (SM-2)
const r1 = S.answer(b, 3, D, b.dueAt);
check('review (1ª) → Bom: 6d', r1.interval === 6 && r1.reps === 2, JSON.stringify(r1));
const r2 = S.answer(r1, 3, D, r1.dueAt);
check('review → Bom: interval × ease (15d)', r2.interval === 15);
const hard = S.answer(r2, 2, D, NOW);
check('review → Difícil: ×1.2 e ease −0.15', hard.interval === 18 && hard.ease === 2.35, JSON.stringify(hard));
const ez = S.answer(r2, 4, D, NOW);
check('review → Fácil: ×ease×1.3 e ease +0.15', ez.interval === Math.round(15 * 2.5 * 1.3) && ez.ease === 2.65, JSON.stringify(ez));
const p1 = S.previewIntervals(b, D, b.dueAt);
check('Na 1ª revisão os prazos são crescentes (Difícil < Bom < Fácil)', parseInt(p1[2]) < parseInt(p1[3]) && parseInt(p1[3]) < parseInt(p1[4]), JSON.stringify(p1));

// ---------------------------------------------------------------- reaprendizagem
const lapse = S.answer(r2, 1, D, NOW);
check('review → Errei: relearning, lapses++, ease −0.20, 10 min', lapse.state === 'relearning' && lapse.lapses === 1 && lapse.ease === 2.3 && mins(lapse) === 10 && lapse.stepIndex === 0, JSON.stringify(lapse));
const back = S.answer(lapse, 3, D, lapse.dueAt);
check('relearning → Bom: volta para review com 1d', back.state === 'review' && back.interval === 1 && back.lapses === 1);
let low = r2;
for (let i = 0; i < 12; i++) low = S.answer({ ...low, state: 'review' }, 1, D, NOW);
check('ease tem piso 1.3', low.ease === 1.3 && low.lapses === 12);

// ---------------------------------------------------------------- sem etapas
check('Sem etapas: novo → Bom vai direto para review 1d', (() => { const x = S.answer(c0, 3, OFF, NOW); return x.state === 'review' && x.interval === 1; })());
check('Sem etapas: novo → Fácil = 4d', S.answer(c0, 4, OFF, NOW).interval === 4);
check('Sem etapas: novo → Errei volta em 10m', mins(S.answer(c0, 1, OFF, NOW)) === 10);
check('Sem etapas: erro em review volta em 10m e conta lapse', (() => { const x = S.answer(r2, 1, { ...OFF, relearningSteps: [99] }, NOW); return mins(x) === 10 && x.lapses === 1; })());

// ---------------------------------------------------------------- fila
const q = [
  card({ id: 'n', front: 'n' }),
  card({ id: 'r', front: 'r', state: 'review', interval: 3, dueAt: NOW - DAY }),
  card({ id: 'l', front: 'l', state: 'learning', dueAt: NOW - MIN }),
  card({ id: 'w', front: 'w', state: 'learning', dueAt: NOW + 15 * MIN }),
  card({ id: 'x', front: 'x', deck: 'Outro', state: 'review', interval: 3, dueAt: NOW + 3 * DAY }),
];
const order = [];
let rest = q.slice();
for (let i = 0; i < 4; i++) { const n = S.nextCard(rest, D, NOW).card; order.push(n && n.id); rest = rest.filter((c) => c !== n); }
check('Fila: etapas vencidas → revisões → novos → learn ahead', order.join() === 'l,r,n,w', order.join());
const far = [card({ id: 'f', state: 'learning', dueAt: NOW + 45 * MIN })];
const w = S.nextCard(far, D, NOW);
check('Fora do learn ahead: sem cartão e informa quando volta', w.card === null && w.nextAt === NOW + 45 * MIN && w.nextId === 'f', JSON.stringify(w));
const ct = S.counts(q, NOW);
check('Contadores Novos / Aprendendo / Revisar', ct.new === 1 && ct.learning === 2 && ct.review === 1 && ct.pending === 4, JSON.stringify(ct));
check('Contadores por baralho', S.counts(q, NOW, 'Outro').pending === 0 && S.deckNames(q).join() === 'Geral,Outro');

// ---------------------------------------------------------------- Cloze
const cz = 'I {{c1::would}} rather {{c2::stay::verbo}}.';
check('Cloze: frente oculta com [...] / [dica]', S.clozeText(cz, false) === 'I [...] rather [verbo].', S.clozeText(cz, false));
check('Cloze: verso destaca a resposta', S.clozeText(cz, true) === 'I would rather stay.' && S.clozeParts(cz, true).filter((p) => p.cloze).map((p) => p.text).join() === 'would,stay');
check('Cartão básico não é Cloze', !S.hasCloze('{a} normal') && S.hasCloze(cz));

// ---------------------------------------------------------------- migração do Caderno antigo
const legacy = [
  { id: 'abc', criado: 1700000000, termo: 'kidding', frase: 'You gotta be kidding me', traducao: 'brincando', traducao_frase: 'Tá de brincadeira', nota: 'gíria',
    pronunciacao: 'KI-ding', idioma_origem: 'en', idioma_destino: 'pt-BR', titulo: '(2) Frieren - Netflix', fonte: 'https://x', tempo: '10' },
  { termo: '', frase: 'ねこがいる', traducao_frase: 'Há um gato', idioma_origem: 'ja', idioma_destino: 'pt-BR' },
  { termo: '', frase: '' },
];
const mig = S.migrateLegacy([], legacy, { now: NOW });
const m = mig.cards[0];
check('Migração: campos mapeados e nada perdido', mig.added === 2 && mig.skipped.length === 1 && m.id === 'abc' && m.front === 'kidding' && m.back === 'brincando' && m.createdAt === 1700000000000
  && m.deck === 'Frieren' && m.pronunciation === 'KI-ding' && m.notes.includes('You gotta be kidding me') && m.notes.includes('gíria') && m.source.fonte === 'https://x' && m.source.tempo === '10', JSON.stringify(m));
check('Migração: frase sem termo vira frente, baralho Geral', mig.cards[1].front === 'ねこがいる' && mig.cards[1].back === 'Há um gato' && mig.cards[1].deck === 'Geral');
check('Migração é idempotente', S.migrateLegacy(mig.cards, legacy).added === 0);

const up = S.upsertFromVideo([S.answer(m, 4, D, NOW)], { ...legacy[0], traducao: 'zoando', titulo: 'outro' }, { now: NOW });
check('★ repetido atualiza o conteúdo sem perder o progresso', !up.created && up.cards.length === 1 && up.card.back === 'zoando' && up.card.interval === 4 && up.card.deck === 'Frieren', JSON.stringify(up.card));

// ---------------------------------------------------------------- backup .json
const deckCards = [S.answer(m, 4, D, NOW), card({ id: 'z', front: 'a\tb\nc <i>', back: '"aspas" & #', notes: 'linha1\nlinha2', deck: 'Meu Baralho' }), card({ id: 'h', front: '#hashtag', back: '"x"' })];
const json = JSON.stringify(S.exportBackup(deckCards, { ...D, learningSteps: [3] }, NOW));
const parsed = S.parseBackup(json);
const imp = S.mergeImport([], parsed.cards, NOW);
check('Roundtrip .json preserva progresso e configurações', imp.imported === 3 && JSON.stringify(imp.cards) === JSON.stringify(deckCards) && parsed.settings.learningSteps.join() === '3', JSON.stringify(imp.cards));
const again = S.mergeImport(imp.cards, parsed.cards, NOW);
check('Importar de novo: tudo ignorado (dedup)', again.imported === 0 && again.ignored === 3 && again.cards.length === 3);
const newer = S.mergeImport(imp.cards, [{ ...deckCards[0], interval: 30, lastReviewedAt: NOW + DAY }], NOW);
check('Backup com progresso mais recente atualiza a duplicata', newer.updated === 1 && newer.cards.length === 3 && newer.cards[0].interval === 30);
let threw = false;
try { S.parseBackup('{"foo":1}'); } catch (_) { threw = true; }
check('JSON que não é backup do Aiyori é rejeitado', threw);

// ---------------------------------------------------------------- .tsv
const tsv = S.toTSV(deckCards);
const rows = tsv.trim().split('\n').filter((l) => !/^#[a-z ]+:/.test(l));
check('TSV: 5 colunas limpas por cartão', rows.length === 3 && rows.every((r) => r.split('\t').length === 5) && tsv.startsWith('#separator:tab'), tsv);
const t = S.parseTSV(tsv);
const tm = S.mergeImport(deckCards, t, NOW);
check('Roundtrip .tsv: tudo reconhecido como duplicata', t.length === 3 && tm.imported === 0 && tm.ignored === 3, JSON.stringify(t));
const dest = S.mergeImport([], S.parseTSV('um\tone\ndois\ttwo\num\tone\n\n"campo\ncom quebra"\tx\n"sem fim\ty\n', { deck: 'Destino', studyLang: 'pt-BR' }), NOW);
check('.txt simples: baralho escolhido, dedup interna e aspas', dest.imported === 4 && dest.ignored === 1 && dest.cards.every((c) => c.deck === 'Destino') && dest.cards[2].front === 'campo\ncom quebra' && dest.cards[3].front === '"sem fim', JSON.stringify(dest));

// ---------------------------------------------------------------- armazenamento
const mem = (data) => ({
  data,
  async get(keys) { return Object.fromEntries(keys.filter((k) => k in data).map((k) => [k, structuredClone(data[k])])); },
  async set(p) { Object.assign(data, structuredClone(p)); },
  async remove(k) { delete data[k]; },
});
const area = mem({ vocab: legacy });
const store = S.createStore(area, { locks: null });
const loaded = await store.load();
check('Store migra `vocab` e guarda cópia de segurança', loaded.cards.length === 2 && !area.data.vocab && area.data.vocabLegacyBackup.length === 3 && area.data.srsCards.length === 2, JSON.stringify(area.data).slice(0, 300));
await Promise.all([1, 2, 3, 4, 5].map((i) => store.mutate(({ cards }) => ({ cards: [...cards, card({ id: 'p' + i, front: 'p' + i })] }))));
check('Gravações simultâneas não se perdem', area.data.srsCards.length === 7);

console.log(`\nTotal: ${ok} ok, ${bad} falha(s)`);
process.exit(bad ? 1 : 0);
