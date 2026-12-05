// Modo Estudante multi-idiomas na extensão (código real de content.js / background.js):
// plano A/B/S/C, chave de cache com estudo+apoio, tokenização CJK/cirílico e parsing da tradução de 3 idiomas.
// Uso: node tests/test_study.mjs
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const here = path.dirname(fileURLToPath(import.meta.url));
const content = fs.readFileSync(path.join(here, '..', 'extension', 'content.js'), 'utf8');
const background = fs.readFileSync(path.join(here, '..', 'extension', 'background.js'), 'utf8');

const a = content.indexOf('/*TA_PURE_START*/'), b = content.indexOf('/*TA_PURE_END*/');
const P = new Function(content.slice(a, b) + '\nreturn { studyPlanPure, studyTagPure, tokenizeWordsPure };')();

// função de background.js por nome (corpo balanceado)
function grab(name) {
  const i = background.indexOf('function ' + name + '(');
  let j = background.indexOf('{', i), depth = 0;
  for (let k = j; k < background.length; k++) {
    if (background[k] === '{') depth++;
    else if (background[k] === '}' && --depth === 0) return background.slice(i, k + 1);
  }
  throw new Error(name);
}
const BG = new Function(
  'function aiErr(code){const e=new Error(code);e.code=code;return e;}\n' +
  grab('escapeRawControlChars') + '\n' + grab('checkAlignment') + '\n' +
  background.match(/const ITEM_RE = [^\n]*\n/)[0] + '\n' + grab('parseJsonArray') + '\n' +
  background.match(/const DUAL_RE = [^\n]*\n/)[0] + '\n' + grab('parseDualArray') + '\n' +
  background.match(/const normKey = [^\n]*\n/)[0] +
  'const normLang=(c)=>String(c||"").toLowerCase();\n' + grab('validated') + '\nreturn { parseDualArray, parseJsonArray, validated };')();

let ok = 0, bad = 0;
const check = (name, cond, detail = '') => { cond ? ok++ : bad++; console.log((cond ? '✔ ' : '✖ ') + name + (cond ? '' : '\n     ' + detail)); };
const words = (arr) => arr.filter((x) => x.isWordLike).map((x) => x.segment);

// ---- plano + chave de cache
check('Plano A/B/S/C', P.studyPlanPure('en', 'pt-BR', 'original') === 'A' && P.studyPlanPure('en', 'en', 'ru') === 'B' &&
  P.studyPlanPure('en', 'pt-BR', 'pt-BR') === 'S' && P.studyPlanPure('en', 'pt-BR', 'ru') === 'C' && P.studyPlanPure('auto', 'pt-BR', 'ru') === 'A');
const key = (study, support) => `tr:sig:en>${support}${P.studyTagPure(P.studyPlanPure('en', support, study), study)}:learning:0`;
check('Chave de cache: original mantém o formato antigo (sem sufixo)', key('original', 'pt-BR') === 'tr:sig:en>pt-BR:learning:0', key('original', 'pt-BR'));
check('Chave de cache muda com o idioma de estudo e com o de apoio',
  new Set([key('original', 'pt-BR'), key('ru', 'pt-BR'), key('ja', 'pt-BR'), key('ru', 'es')]).size === 4);

// ---- tokenização (Intl.Segmenter) e reserva por regex
const ja = words(P.tokenizeWordsPure('今日は天気がいいですね', 'ja'));
check('Japonês (Segmenter): vários tokens', ja.length >= 3 && ja.join('') === '今日は天気がいいですね', ja.join('|'));
const zh = words(P.tokenizeWordsPure('我喜欢学习中文', 'zh'));
check('Chinês (Segmenter): vários tokens', zh.length >= 3 && zh.join('') === '我喜欢学习中文', zh.join('|'));
const ko = words(P.tokenizeWordsPure('저는 한국어를 공부해요', 'ko'));
check('Coreano (Segmenter): palavras separadas por espaço', ko.length === 3, ko.join('|'));
const ru = words(P.tokenizeWordsPure('Привет, как дела?', 'ru'));
check('Russo (cirílico): 3 palavras sem pontuação', ru.join('|') === 'Привет|как|дела', ru.join('|'));
const en = words(P.tokenizeWordsPure("I don't know, really.", 'en'));
check("Inglês: don't é uma palavra", en.join('|') === "I|don't|know|really", en.join('|'));
const fjа = words(P.tokenizeWordsPure('今日は天気', 'ja', true));
check('Reserva por regex: CJK = 1 caractere por token', fjа.join('|') === '今|日|は|天|気', fjа.join('|'));
const fru = words(P.tokenizeWordsPure("Привет, мир! It's ok", 'ru', true));
check('Reserva por regex: cirílico/latino por palavra', fru.join('|') === "Привет|мир|It's|ok", fru.join('|'));
check('Reserva preserva o texto original (palavras + separadores)',
  P.tokenizeWordsPure('Привет, мир!', 'ru', true).map((x) => x.segment).join('') === 'Привет, мир!');

// ---- parse da tradução de 3 idiomas (background.js) + anti-falas puladas
const good = JSON.stringify([{ id: 1, support: 'Olá', study: 'Привет' }, { id: 2, support: 'Tchau', study: 'Пока' }]);

// ---- anti-efeito dominó: parse SEMPRE por id; fusão/repetição/itens a mais = lote refeito (nunca desloca vizinhos)
const items = (ids) => JSON.stringify(ids.map((id) => ({ id, texto: 'T' + id })));
const ok1 = BG.parseJsonArray(JSON.stringify([{ id: 2, texto: 'B' }, { id: 1, texto: 'A' }, { id: 3, texto: 'C' }]), 3);
check('parseJsonArray: fora de ordem → mapeado por id', ok1.join() === 'A,B,C', JSON.stringify(ok1));
const gap = BG.parseJsonArray(items([1, 2, 4, 5]), 5);
check('parseJsonArray: id do meio faltando → só ele fica null (vizinhos intactos)', gap[2] === null && gap[3] === 'T4' && gap[4] === 'T5', JSON.stringify(gap));
const throws = (fn) => { try { fn(); return ''; } catch (e) { return e.code || e.message; } };
check('parseJsonArray: ids renumerados 1..k (falas fundidas) → ai_misaligned', throws(() => BG.parseJsonArray(items([1, 2, 3, 4]), 5)) === 'ai_misaligned');
check('parseJsonArray: id repetido → ai_misaligned', throws(() => BG.parseJsonArray(items([1, 2, 2, 3, 4]), 5)) === 'ai_misaligned');
check('parseJsonArray: itens a mais → ai_misaligned', throws(() => BG.parseJsonArray(items([1, 2, 3, 4, 5, 6]), 5)) === 'ai_misaligned');
check('parseJsonArray: lista sem id com tamanho diferente → ai_misaligned', throws(() => BG.parseJsonArray(JSON.stringify(['a', 'b']), 3)) === 'ai_misaligned');
const trunc = BG.parseJsonArray('[{"id": 1, "texto": "A"}, {"id": 2, "texto": "B"}, {"id": 3, "tex', 5);
check('parseJsonArray: resposta truncada aproveita ids completos (resto null)', trunc[0] === 'A' && trunc[1] === 'B' && trunc[2] === null, JSON.stringify(trunc));
check('parseDualArray: id repetido → ai_misaligned', throws(() => BG.parseDualArray(JSON.stringify([{ id: 1, support: 'a', study: 'b' }, { id: 1, support: 'c', study: 'd' }, { id: 2, support: 'e', study: 'f' }]), 3)) === 'ai_misaligned');

const r1 = BG.parseDualArray(good, 2);
check('parseDualArray: {t: apoio, y: estudo} por id', r1[0].t === 'Olá' && r1[0].y === 'Привет' && r1[1].y === 'Пока', JSON.stringify(r1));
const r2 = BG.parseDualArray(JSON.stringify([{ id: 1, support: 'Olá', study: 'Привет' }, { id: 2, support: 'Tchau' }]), 3);
check('Campo faltando / id ausente = fala pulada (null)', r2[0] && r2[1] === null && r2[2] === null, JSON.stringify(r2));
const r3 = BG.parseDualArray(good.slice(0, -14), 2);
check('Resposta truncada: aproveita os itens completos', r3[0] && r3[0].y === 'Привет', JSON.stringify(r3));
const v = BG.validated(['Hello there my friend', 'I really mean it, man'], [{ t: 'Olá, meu amigo', y: 'Привет, друг' }, { t: 'I really mean it, man', y: 'Я серьёзно' }], 'en', 'pt-BR', 'ru');
check('validated: apoio não traduzido (igual ao original) vira null; completo passa', v[0] && v[1] === null, JSON.stringify(v));

console.log(`\nTotal: ${ok} ok, ${bad} falha(s)`);
process.exit(bad ? 1 : 0);
