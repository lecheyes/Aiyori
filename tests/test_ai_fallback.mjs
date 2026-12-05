// Cadeia IA → motor offline da extensão (código real de content.js / background.js / popup.js), tudo simulado, sem cota:
// (a) IA falhou + navegador sem Chrome Translator (Brave/Firefox) → aparece o erro REAL da IA, nunca "Chrome indisponível";
// (b) popup, content.js e background.js leem as mesmas chaves de provedor/modelo/chave; "Testar IA" = mesmo fluxo do player;
// (c) detecção da ausência do Chrome Translator. Também confere a paridade dos 10 locales.
// Uso: node tests/test_ai_fallback.mjs
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const here = path.dirname(fileURLToPath(import.meta.url));
const ext = path.join(here, '..', 'extension');
const content = fs.readFileSync(path.join(ext, 'content.js'), 'utf8');
const background = fs.readFileSync(path.join(ext, 'background.js'), 'utf8');
const popup = fs.readFileSync(path.join(ext, 'popup.js'), 'utf8');

let ok = 0, bad = 0;
const check = (name, cond, detail = '') => { cond ? ok++ : bad++; console.log((cond ? '✔ ' : '✖ ') + name + (cond ? '' : '\n     ' + detail)); };

function grab(src, name) {
  let i = src.indexOf('function ' + name + '(');
  if (i < 0) throw new Error('função não encontrada: ' + name);
  if (src.slice(i - 6, i) === 'async ') i -= 6;
  const j = src.indexOf('{', src.indexOf(')', i));
  let depth = 0;
  for (let k = j; k < src.length; k++) {
    if (src[k] === '{') depth++;
    else if (src[k] === '}' && --depth === 0) return src.slice(i, k + 1);
  }
  throw new Error(name);
}

// ---------------------------------------------------------------- funções puras de content.js
const a = content.indexOf('/*TA_PURE_START*/'), b = content.indexOf('/*TA_PURE_END*/');
const P = new Function(content.slice(a, b) + '\nreturn { hasChromeTranslatorPure, effectiveEnginePure, aiWhyPure };')();

// (c) detecção do Chrome Translator
check('(c) Brave/Firefox (sem Translator) → indisponível', P.hasChromeTranslatorPure({}) === false && P.hasChromeTranslatorPure(null) === false);
check('(c) Translator parcial (sem create/availability) → indisponível', P.hasChromeTranslatorPure({ Translator: {} }) === false);
check('(c) Chrome 138+ (Translator.create + availability) → disponível',
  P.hasChromeTranslatorPure({ Translator: { create() {}, availability() {} } }) === true);
check('(c) getter que lança não quebra a detecção', P.hasChromeTranslatorPure({ get Translator() { throw new Error('x'); } }) === false);
check('(c) "Somente Chrome" sem Chrome Translator vira auto', P.effectiveEnginePure('chrome', false) === 'auto' && P.effectiveEnginePure('chrome', true) === 'chrome'
  && P.effectiveEnginePure('desktop', false) === 'desktop' && P.effectiveEnginePure(undefined, true) === 'auto');
check('aiWhy acrescenta o HTTP (exceto 429, que já está no texto)',
  P.aiWhyPure('Chave inválida', { status: 400 }) === 'Chave inválida (HTTP 400)' && P.aiWhyPure('limite (429)', { status: 429 }) === 'limite (429)'
  && P.aiWhyPure('sem internet', { network: true }) === 'sem internet');

// ---------------------------------------------------------------- (a) translateOffline real com o resto simulado
const STR = JSON.parse(fs.readFileSync(path.join(ext, 'locales', 'pt-BR.json'), 'utf8'));
function makeOffline({ engine, hasChrome, desktopUp, chromeFails = false, desktopFails = false }) {
  const calls = [];
  const toasts = [];
  const env = {
    settings: { engine },
    self: hasChrome ? { Translator: { create() {}, availability() {} } } : {},
    L: (k, v) => { let s = STR[k] || k; for (const [x, y] of Object.entries(v || {})) s = s.split(`{${x}}`).join(String(y)); return s; },
    toast: (t) => toasts.push(t),
    setStatus: () => {},
    desktopReachable: async () => { calls.push('health'); return desktopUp; },
    translateChrome: async (texts) => { calls.push('chrome'); if (chromeFails) throw new Error('chrome boom'); return texts.map((t) => 'C:' + t); },
    // igual ao real: app fechado → background responde code 'desktop_unavailable' → "App Aiyori indisponível..."
    translateDesktop: async (texts) => { calls.push('desktop'); if (desktopFails || !desktopUp) throw new Error(STR.e_desktop_unavailable); return texts.map((t) => 'D:' + t); },
  };
  const STR_FALLBACK = STR;
  const fn = new Function(...Object.keys(env), 'STR', 'STR_FALLBACK',
    content.slice(a, b) + '\n' + grab(content, 'errText') + '\n' + grab(content, 'aiWhy') + '\n' + grab(content, 'translateOffline') + '\nreturn translateOffline;',
  )(...Object.values(env), STR, STR_FALLBACK);
  return { fn, calls, toasts };
}
// aiFail = erro da IA (null = IA não configurada); ai = sobrescreve { used, fail, partial }
const run = async (opts, aiFail, ai = null) => {
  const m = makeOffline(opts);
  const arg = ai || (aiFail ? { used: true, fail: aiFail, partial: false } : {});
  try { return { out: await m.fn(['hi'], 'en', 'pt-BR', () => {}, false, arg), ...m }; } catch (e) { return { err: e.message, ...m }; }
};
const badKey = { ok: false, code: 'bad_key', status: 400, error: 'bad_key: HTTP 400: API_KEY_INVALID' };

let r = await run({ engine: 'chrome', hasChrome: false, desktopUp: false }, badKey);
check('(a) Brave + "Somente Chrome" + IA 400 → erro real da IA, não "Chrome indisponível"',
  r.err && r.err.includes(STR.e_bad_key) && r.err.includes('HTTP 400') && !r.err.includes(STR.e_chrome_unavailable) && !r.calls.includes('chrome'), r.err);
r = await run({ engine: 'auto', hasChrome: false, desktopUp: false }, { ok: false, code: 'model_not_found', status: 404 });
check('(a) Brave + Auto + app fechado + IA 404 → erro real da IA (modelo), sem tentar o app',
  r.err && r.err.includes(STR.e_model_not_found) && r.err.includes('HTTP 404') && !r.calls.includes('desktop'), r.err + ' ' + r.calls);
r = await run({ engine: 'auto', hasChrome: false, desktopUp: false }, { ok: false, code: 'rate_limit', status: 429 });
check('(a) IA 429 sem motor offline → "limite (429)" no erro', r.err && r.err.includes('429') && !r.err.includes(STR.err_no_desktop), r.err);
r = await run({ engine: 'auto', hasChrome: false, desktopUp: false }, { ok: false, network: true, code: 'no_connection' });
check('(a) IA sem internet sem motor offline → "sem internet"', r.err && r.err.includes(STR.why_offline), r.err);
r = await run({ engine: 'auto', hasChrome: false, desktopUp: true }, badKey);
check('(a) Brave + app aberto → usa o app (Argos) e avisa o erro da IA', r.out && r.out[0] === 'D:hi' && r.toasts.some((t) => t.includes(STR.e_bad_key)), JSON.stringify(r));
r = await run({ engine: 'auto', hasChrome: false, desktopUp: true, desktopFails: true }, badKey);
check('(a) app aberto mas falhou → erro final continua sendo o da IA', r.err && r.err.includes(STR.e_bad_key), r.err);
r = await run({ engine: 'auto', hasChrome: true, desktopUp: false }, badKey);
check('(a) Chrome com Translator → fallback Chrome funciona', r.out && r.out[0] === 'C:hi', JSON.stringify(r));
r = await run({ engine: 'chrome', hasChrome: true, desktopUp: false, chromeFails: true }, badKey);
check('(a) Chrome Translator falhou + IA falhou → erro da IA', r.err && r.err.includes(STR.e_bad_key), r.err);
r = await run({ engine: 'auto', hasChrome: false, desktopUp: false }, null);
check('(a) sem IA configurada e sem motores → erro do app (único motor possível, sem "Chrome indisponível")',
  r.err === STR.e_desktop_unavailable, r.err);

// Bug real (Brave + Crunchyroll + "Direto na extensão"): a IA respondeu OK mas deixou falas sem tradução
// (letras de abertura/encerramento em romaji, falas devolvidas iguais) → antes caía no App e estourava "App Aiyori indisponível".
r = await run({ engine: 'auto', hasChrome: false, desktopUp: false }, null, { used: true, fail: null, partial: true });
check('(a) IA parcial + Brave + app fechado → falas faltantes ficam no original, nunca "App Aiyori indisponível"',
  r.out && r.out.length === 1 && r.out[0] === null && !r.calls.includes('desktop') && r.toasts.some((t) => t.includes('1'))
  && !r.toasts.some((t) => t.includes(STR.e_desktop_unavailable)), JSON.stringify(r));
r = await run({ engine: 'auto', hasChrome: false, desktopUp: true, desktopFails: true }, null, { used: true, fail: null, partial: true });
check('(a) IA parcial + app no ar mas falhou → mantém o original, sem erro do app', r.out && r.out[0] === null && !r.err, JSON.stringify(r));
r = await run({ engine: 'auto', hasChrome: false, desktopUp: false }, badKey, { used: true, fail: badKey, partial: true });
check('(a) lote 2 da IA falhou depois do lote 1 OK → mantém o que traduziu e avisa o erro real da IA',
  r.out && r.out[0] === null && r.toasts.some((t) => t.includes(STR.e_bad_key) && t.includes('HTTP 400')), JSON.stringify(r));
r = await run({ engine: 'chrome', hasChrome: false, desktopUp: false }, null, { used: true, fail: null, partial: true });
check('(a) "Somente Chrome" no Brave + IA parcial → original, sem "Chrome indisponível"', r.out && r.out[0] === null, JSON.stringify(r));

// ---------------------------------------------------------------- (b) background.js real com chrome/fetch simulados
let listener;
let settings = {};
const chrome = {
  runtime: { onMessage: { addListener: (f) => { listener = f; } }, onInstalled: { addListener() {} }, onStartup: { addListener() {} }, getURL: (p) => p },
  storage: { local: { get: async () => ({ settings }), set: async () => {} }, session: { get: async () => ({}), set: async () => {}, remove: async () => {} }, onChanged: { addListener() {} } },
  webRequest: { onCompleted: { addListener() {} } },
  tabs: { onUpdated: { addListener() {} }, onRemoved: { addListener() {} }, sendMessage: async () => {}, create: async () => {} },
  action: { setBadgeText() {}, setBadgeBackgroundColor() {} },
  contextMenus: { create() {}, removeAll(cb) { cb && cb(); }, onClicked: { addListener() {} } },
  alarms: { create() {}, onAlarm: { addListener() {} } },
};
globalThis.AiyoriSRS = {};
const hits = [];
let reply = () => new Response('{}', { status: 500 });
globalThis.fetch = async (url, opts) => { hits.push({ url: String(url), headers: opts && opts.headers }); return reply(String(url), opts); };
new Function('chrome', background)(chrome);
const send = (msg) => new Promise((res) => listener(msg, { tab: { id: 1 } }, res));

// popup grava exatamente estas chaves (llmProvider / llmModel / llmKeys[provedor])
const popDefaults = popup.match(/const DEFAULTS = \{[\s\S]*?\n\};/)[0];
const ctDefaults = content.match(/const DEFAULTS = \{[\s\S]*?\n {2}\};/)[0];
for (const k of ['llmProvider', 'llmModel', 'llmKeys', 'engine']) {
  check(`(b) chave "${k}" existe nos DEFAULTS do popup e do content.js`, popDefaults.includes(k + ':') && ctDefaults.includes(k + ':'));
}
check('(b) background lê s.llmProvider / s.llmModel / s.llmKeys[provider]',
  /s\.llmProvider/.test(background) && /s\.llmModel/.test(background) && /\(s\.llmKeys \|\| \{\}\)\[provider\]/.test(background));
check('(b) content.js llmConfigured lê llmProvider + llmKeys[provider]', /settings\.llmProvider/.test(grab(content, 'llmConfigured')) && /llmKeys/.test(grab(content, 'llmConfigured')));

settings = { llmProvider: 'gemini', llmModel: 'gemini-3.5-flash-lite', llmKeys: { gemini: 'KEY-123' }, targetLang: 'pt-BR' };
reply = () => new Response(JSON.stringify({ candidates: [{ content: { parts: [{ text: '[{"id":1,"texto":"Tá de brincadeira!"},{"id":2,"texto":"Tanto faz. Tô fora."}]' }] }, finishReason: 'STOP' }] }), { status: 200 });
hits.length = 0;
let t = await send({ type: 'ta:llmTest' });
const testHit = hits[0];
hits.length = 0;
let p = await send({ type: 'ta:llmTranslate', payload: { lines: ["You gotta be kidding me!", "Whatever. I'm outta here."], context: [], source: 'en', target: 'pt-BR', glossary: {} } });
check('(b) "Testar IA" e tradução do player: mesmo endpoint Gemini nativo + mesmo cabeçalho de chave',
  t.ok && p.ok && testHit && hits[0] && testHit.url === hits[0].url && /models\/gemini-3\.5-flash-lite:generateContent$/.test(testHit.url)
  && testHit.headers['x-goog-api-key'] === 'KEY-123' && hits[0].headers['x-goog-api-key'] === 'KEY-123', JSON.stringify({ t, p, testHit }));

// chave inválida: Gemini devolve 400 API_KEY_INVALID — o código real precisa chegar ao player e ao "Testar IA"
reply = () => new Response('{"error":{"code":400,"message":"API key not valid.","status":"INVALID_ARGUMENT","details":[{"reason":"API_KEY_INVALID"}]}}', { status: 400 });
t = await send({ type: 'ta:llmTest' });
p = await send({ type: 'ta:llmTranslate', payload: { lines: ['Hello there, my friend.'], context: [], source: 'en', target: 'pt-BR', glossary: {} } });
check('(b) chave inválida: player e "Testar IA" recebem code=bad_key + status 400 (não ai_no_lines)',
  t.code === 'bad_key' && p.code === 'bad_key' && t.status === 400 && p.status === 400, JSON.stringify({ t, p }));

reply = () => new Response('{"error":{"code":404,"message":"models/x is not found"}}', { status: 404 });
p = await send({ type: 'ta:llmTranslate', payload: { lines: ['Hello there, my friend.'], context: [], source: 'en', target: 'pt-BR', glossary: {} } });
check('(b) modelo inexistente em toda a lista → code=model_not_found + 404', p.code === 'model_not_found' && p.status === 404, JSON.stringify(p));

reply = () => new Response('{"error":{"code":401}}', { status: 401 });
settings = { llmProvider: 'groq', llmModel: 'openai/gpt-oss-120b', llmKeys: { groq: 'gsk_x' } };
hits.length = 0;
p = await send({ type: 'ta:llmTranslate', payload: { lines: ['Hello there, my friend.'], context: [], source: 'en', target: 'pt-BR', glossary: {} } });
check('(b) Groq 401 → code=bad_key, endpoint /chat/completions com Bearer', p.code === 'bad_key' && p.status === 401
  && hits[0].url === 'https://api.groq.com/openai/v1/chat/completions' && hits[0].headers.Authorization === 'Bearer gsk_x', JSON.stringify(p));

settings = { llmProvider: 'gemini', llmKeys: {} };
p = await send({ type: 'ta:llmTranslate', payload: { lines: ['x'], source: 'en', target: 'pt-BR' } });
check('(b) Gemini sem chave → not_configured', p.code === 'not_configured' && p.notConfigured, JSON.stringify(p));

// lista de modelos do popup = modelo + reservas do background (nada aposentado no <select>)
const popModels = (prov) => JSON.parse(popup.match(new RegExp(`\\n  ${prov}: (\\[[^\\]]*\\])`))[1].replace(/'/g, '"'));
const bgModels = (prov) => {
  const m = background.match(new RegExp(`\\n  ${prov}: \\{[^}]*?model: '([^']+)'(?:,\\s*fallbacks: (\\[[^\\]]*\\]))?`));
  return [m[1], ...(m[2] ? JSON.parse(m[2].replace(/'/g, '"')) : [])];
};
for (const prov of ['gemini', 'groq']) {
  check(`(b) modelos do popup (${prov}) = modelo + reservas do background`, JSON.stringify(popModels(prov)) === JSON.stringify(bgModels(prov)),
    popModels(prov) + ' ≠ ' + bgModels(prov));
}
check('(b) gemini-3.5-flash-lite é o padrão no popup e no background',
  /gemini: \{[^}]*model: 'gemini-3\.5-flash-lite'/.test(popup) && /gemini: \{[^}]*model: 'gemini-3\.5-flash-lite'/.test(background));

// ---------------------------------------------------------------- popup: opção "Somente Chrome" protegida + zero innerHTML
check('(c) popup desabilita "Somente Chrome" sem Translator e migra o padrão para auto',
  /opt\.disabled = true/.test(grab(popup, 'guardChromeEngine')) && /settings\.engine = 'auto'/.test(grab(popup, 'guardChromeEngine')));
for (const f of ['content.js', 'popup.js', 'background.js']) {
  check(`zero innerHTML em ${f}`, !/\.innerHTML\s*=|insertAdjacentHTML/.test(fs.readFileSync(path.join(ext, f), 'utf8')));
}

// ---------------------------------------------------------------- modo standalone: IA OK → zero chamadas ao 127.0.0.1
const GEM_OK = (n) => new Response(JSON.stringify({ candidates: [{ finishReason: 'STOP', content: { parts: [{
  text: JSON.stringify(Array.from({ length: n }, (_, i) => ({ id: i + 1, texto: 'Fala traduzida número ' + (i + 1) }))) }] } }] }), { status: 200 });
const EXPLAIN_OK = new Response(JSON.stringify({ candidates: [{ finishReason: 'STOP', content: { parts: [{
  text: '{"traducao":"cara","literal":"cara","funcional":"gíria","exemplo":"Hey dude","exemplo_traducao":"E aí, cara"}' }] } }] }), { status: 200 });
const local = () => hits.filter((h) => h.url.startsWith('http://127.0.0.1'));
// 127.0.0.1 inacessível (app fechado): qualquer chamada falharia como conexão recusada
const refused = (url) => { if (url.startsWith('http://127.0.0.1')) throw new TypeError('Failed to fetch (ECONNREFUSED)'); return null; };

settings = { llmProvider: 'gemini', llmModel: 'gemini-3.5-flash-lite', llmKeys: { gemini: 'K' }, pipeline: 'desktop', targetLang: 'pt-BR' };
hits.length = 0;
reply = (url, opts) => refused(url) || (opts && JSON.parse(opts.body).systemInstruction.parts[0].text.includes('language tutor') ? EXPLAIN_OK.clone()
  : GEM_OK(JSON.parse(JSON.parse(opts.body).contents[0].parts[0].text).falas.length));
p = await send({ type: 'ta:llmTranslate', payload: { lines: ['Hello there, my friend.', 'See you tomorrow, buddy.'], context: [], source: 'en', target: 'pt-BR', glossary: {} } });
const ex = await send({ type: 'ta:explain', payload: { word: 'dude', sentence: 'Hey dude', translation: 'E aí, cara', source: 'en', target: 'pt-BR' } });
t = await send({ type: 'ta:llmTest' });
check('(1) Gemini + app fechado: tradução, 💡 e "Testar IA" OK com ZERO chamadas a 127.0.0.1',
  p.ok && ex.ok && t.ok && local().length === 0 && hits.every((h) => h.url.startsWith('https://generativelanguage.googleapis.com/')),
  JSON.stringify({ p: p.ok, ex, t: t.ok, local: local().map((h) => h.url) }));

settings = { llmProvider: 'groq', llmModel: 'openai/gpt-oss-120b', llmKeys: { groq: 'gsk' }, pipeline: 'desktop' };
hits.length = 0;
reply = (url, opts) => refused(url) || new Response(JSON.stringify({ choices: [{ message: { content:
  JSON.stringify(JSON.parse(JSON.parse(opts.body).messages[1].content).falas.map((f) => ({ id: f.id, texto: 'Tradução ' + f.id + ' ok' }))) } }] }), { status: 200 });
p = await send({ type: 'ta:llmTranslate', payload: { lines: ['Hello there, my friend.'], context: [], source: 'en', target: 'pt-BR', glossary: {} } });
check('(1) Groq + app fechado: tradução OK com ZERO chamadas a 127.0.0.1', p.ok && local().length === 0 && hits.every((h) => h.url.startsWith('https://api.groq.com/')),
  JSON.stringify({ p, local: local().map((h) => h.url) }));

settings = { llmProvider: 'gemini', llmKeys: { gemini: 'K' } };
hits.length = 0;
reply = (url) => refused(url) || new Response('{"error":{"code":400,"details":[{"reason":"API_KEY_INVALID"}]}}', { status: 400 });
const exBad = await send({ type: 'ta:explain', payload: { word: 'dude', sentence: 'Hey dude', source: 'en', target: 'pt-BR' } });
check('(1) 💡 com IA 400 e app fechado → erro real da IA (bad_key/400), app só recebe 1 ping /health',
  !exBad.ok && exBad.code === 'bad_key' && exBad.status === 400 && local().length === 1 && local()[0].url.endsWith('/health'),
  JSON.stringify({ exBad, local: local().map((h) => h.url) }));

// content.js real: IA respondeu tudo → nenhuma mensagem ta:desktop* (translateOffline/127.0.0.1 nunca chamados)
function makeContentChain(llmReply) {
  const msgs = [];
  const env = {
    settings: { llmProvider: 'gemini', llmKeys: { gemini: 'K' }, llmBatchSize: 150, engine: 'auto', pipeline: 'desktop' },
    self: {}, L: (k) => k, toast: () => {}, setStatus: () => {}, translationStyle: () => 'learning',
    llmGlossary: async () => ({}), sessionAbort: new AbortController(), staleErr: () => Object.assign(new Error("stale"), { stale: true }),
    sendMsg: async (m) => { msgs.push(m.type); return m.type === 'ta:llmTranslate' ? llmReply(m.payload) : { ok: false }; },
    desktopReachable: async () => { msgs.push('ta:desktopHealth'); return false; },
    translateChrome: async () => { msgs.push('chrome'); throw new Error('x'); },
    translateDesktop: async () => { msgs.push('ta:desktopTranslate'); throw new Error('x'); },
  };
  const fn = new Function(...Object.keys(env), 'STR', 'STR_FALLBACK', content.slice(a, b) + '\n' +
    ['errText', 'aiWhy', 'llmConfigured', 'translateLLM', 'translateOffline', 'translateAll'].map((n) => grab(content, n)).join('\n') +
    '\nreturn translateAll;')(...Object.values(env), STR, STR);
  return { fn, msgs };
}
let cc = makeContentChain((pl) => ({ ok: true, translations: pl.lines.map((l) => 'PT:' + l) }));
const outAll = await cc.fn(['a b c d', 'e f g h'], 'en', 'pt-BR', () => {});
check('(1) content.js: IA respondeu tudo → translateOffline/127.0.0.1 nunca chamados',
  outAll.join('|') === 'PT:a b c d|PT:e f g h' && cc.msgs.every((m) => m === 'ta:llmTranslate'), cc.msgs.join(','));
cc = makeContentChain(() => ({ ok: false, code: 'bad_key', status: 401 }));
let chainErr = '';
try { await cc.fn(['a b c d'], 'en', 'pt-BR', () => {}); } catch (e) { chainErr = e.message; }
check('(1) content.js: IA 401 + app fechado → erro da IA, nunca "app precisa estar rodando"',
  chainErr.startsWith('e_ai_no_offline') && !cc.msgs.includes('ta:desktopTranslate'), chainErr + ' ' + cc.msgs);
// cenário do Brave: "Direto na extensão" + Motor "Auto" + Crunchyroll — a IA devolve 149/150 (1 fala pulada)
cc = makeContentChain((pl) => ({ ok: true, translations: pl.lines.map((l, i) => (i === 1 ? null : 'PT:' + l)) }));
cc.settings = null;
let partialErr = '', partialOut = null;
try { partialOut = await cc.fn(['Hello there my friend', 'Kimi no na wa ashita no sora', 'See you'], 'en', 'pt-BR', () => {}); } catch (e) { partialErr = e.message; }
check('(1) content.js: IA parcial + app fechado + Brave → sem erro, fala pulada fica null (mostra o original), app não traduz nada',
  !partialErr && partialOut && partialOut[0] === 'PT:Hello there my friend' && partialOut[1] === null && partialOut[2] === 'PT:See you'
  && !cc.msgs.includes('ta:desktopTranslate'), partialErr + ' ' + JSON.stringify(partialOut) + ' ' + cc.msgs);
// Modo Estudante 3 idiomas (Caso C): mesmo cenário pelo translateAllDual real
const dualEnv = {
  settings: { llmProvider: 'gemini', llmKeys: { gemini: 'K' }, llmBatchSize: 150, engine: 'auto', pipeline: 'extension' },
  self: {}, L: (k) => k, toast: () => {}, setStatus: () => {}, translationStyle: () => 'learning', llmGlossary: async () => ({}), sessionAbort: new AbortController(), staleErr: () => Object.assign(new Error('stale'), { stale: true }),
  sendMsg: async (m) => (m.type === 'ta:llmTranslate' ? { ok: true, translations: [{ t: 'Olá', y: 'Hello' }, null] } : { ok: false, code: 'desktop_unavailable' }),
  desktopReachable: async () => false,
  translateChrome: async () => { throw new Error('x'); },
  translateDesktop: async () => { throw new Error(STR.e_desktop_unavailable); },
};
const dualFn = new Function(...Object.keys(dualEnv), 'STR', 'STR_FALLBACK', content.slice(a, b) + '\n' +
  ['errText', 'aiWhy', 'llmConfigured', 'translateLLM', 'translateOffline', 'translateAllDual'].map((n) => grab(content, n)).join('\n') +
  '\nreturn translateAllDual;')(...Object.values(dualEnv), STR, STR);
let dualErr = '', dualOut = null;
try { dualOut = await dualFn(['こんにちは', '君の名は'], 'ja', 'pt-BR', 'en', () => {}); } catch (e) { dualErr = e.message; }
check('(1) content.js 3 idiomas: IA parcial + app fechado → sem "App Aiyori indisponível", o que a IA entregou é mantido',
  !dualErr && dualOut && dualOut.sup[0] === 'Olá' && dualOut.stu[0] === 'Hello' && dualOut.sup[1] === null, dualErr + ' ' + JSON.stringify(dualOut));
check('(1) lote de 150 falas no modo 3 idiomas cabe no limite de saída (8192 cortava em ~13,8k tokens)',
  /const maxTokens = Math\.min\(16384,/.test(background));
const PD = new Function(content.slice(a, b) + '\nreturn useDesktopFirstPure;')();
check('(1) pipeline "Pelo App" + IA configurada → não consulta o app antes da IA',
  PD('desktop', true) === false && PD('desktop', false) === true && PD('extension', false) === false
  && /if \(useDesktopFirstPure\(settings\.pipeline, llmConfigured\(\)\)\) \{\s*const r = await translateViaDesktop/.test(content));
const manifest = JSON.parse(fs.readFileSync(path.join(ext, 'manifest.json'), 'utf8'));
check('(1) manifest: host_permissions do Gemini e do Groq', ['https://generativelanguage.googleapis.com/*', 'https://api.groq.com/*']
  .every((h) => manifest.host_permissions.includes(h)));

// ---------------------------------------------------------------- popup.html: pintura inicial sem a "caixa minúscula"
const html = fs.readFileSync(path.join(ext, 'popup.html'), 'utf8');
const head = html.slice(0, html.indexOf('</head>'));
const firstStyle = head.indexOf('<style>');
const critical = head.slice(firstStyle, head.indexOf('</style>', firstStyle));
check('(2) <style> crítico é o primeiro recurso do <head> (antes de scripts/folhas externas)',
  firstStyle > 0 && firstStyle < head.indexOf('<script') && firstStyle < head.indexOf('<link'));
const rule = (critical.match(/html, body \{([^}]*)\}/) || [])[1] || '';
check('(2) html, body { width:390px; min-height:520px; margin:0; background:#0E1116 } inline',
  /width:\s*390px/.test(rule) && /min-height:\s*520px/.test(rule) && /margin:\s*0/.test(rule) && /background:\s*#0E1116/i.test(rule), rule);
const scripts = [...html.matchAll(/<script\b([^>]*)>/g)].map((m) => m[1]);
check('(2) só theme_boot.js é síncrono; os demais <script> usam defer',
  scripts.filter((s) => !/\bdefer\b/.test(s)).map((s) => s.trim()).join() === 'src="theme_boot.js"', scripts.join(' | '));
const css = [html, ...['popup.css', 'theme.css'].map((f) => fs.readFileSync(path.join(ext, f), 'utf8'))].join('\n');
const bodyRules = [...css.matchAll(/(^|[},\s])((?:html[^{,]*\s)?body(?:\[[^\]]*\])?)\s*(?:,[^{]*)?\{([^}]*)\}/g)].map((m) => m[3]);
check('(2) nenhuma regra do body esconde a 1ª pintura (display:none / visibility:hidden / opacity:0)',
  bodyRules.length > 0 && bodyRules.every((r) => !/display:\s*none|visibility:\s*hidden|opacity:\s*0(?![.\d])/.test(r)), bodyRules.join(' || '));
const bgWork = grab(popup, 'startBackgroundWork'), initFn = grab(popup, 'init');
check('(2) popup.js em 2 fases: abas, vozes, cartões e App só depois do 1º quadro',
  /requestAnimationFrame\(\(\) => setTimeout\(startBackgroundWork, 0\)\)/.test(initFn)
  && !/tabs\.query|getVoices|loadVoices|executeScript|desktopHealth|desktopGlossaries|syncAppPrefs\(\)|updateCardsCount\(\)/.test(initFn.replace(/\$\('btn\w+'\)\.addEventListener[\s\S]*?\n {2}\}\);/g, ''))
  && /tabs\.query/.test(bgWork) && /loadVoices/.test(bgWork) && /updateCardsCount/.test(bgWork));
check('(2) ping rápido do App limitado a 250 ms', /const QUICK_MS = 250;/.test(background));
check('(2) fonte embutida é o recorte enxuto (< 400 KB; refazer com tools/subset_font.py)',
  fs.statSync(path.join(ext, 'fonts', 'GoogleSans.ttf')).size < 400 * 1024, fs.statSync(path.join(ext, 'fonts', 'GoogleSans.ttf')).size + ' bytes');
check('(2) body com altura fixa (580px) no CSS crítico — o popup não abre em 24×24',
  /body \{ height:580px;/.test(critical.length ? head : '') && head.indexOf('body { height:580px;') < head.indexOf('<script'));
// a fonte de ~5 MB não pode ser recurso de carregamento do popup (segurava o `load` → quadradinho escuro no Brave)
const themeCss = fs.readFileSync(path.join(ext, 'theme.css'), 'utf8');
const boot = fs.readFileSync(path.join(ext, 'theme_boot.js'), 'utf8');
check('(2) GoogleSans.ttf fora do caminho crítico: sem @font-face no theme.css/popup.html, carregada pelo theme_boot.js após o load',
  !/@font-face\s*\{/.test(themeCss) && !/@font-face\s*\{|GoogleSans/.test(html) && /new FontFace\('AySans'/.test(boot)
  && /addEventListener\('load', afterPaint/.test(boot) && /requestAnimationFrame\(\(\) => setTimeout\(loadFont, 0\)\)/.test(boot));
const openPath = grab(popup, 'loadSettings') + grab(popup, 'loadLocale') + initFn.replace(/\$\('btn\w+'\)\.addEventListener[\s\S]*?\n {2}\}\);/g, '');
check('(2) abertura do popup lê só chaves pequenas (nada de storage.get(null), cache de áudio ou legendas)',
  !/get\(null\)|get\(\)|tts:|ttsCache|'tr:'|pg:/.test(openPath) && /chrome\.storage\.local\.get\(\['settings', 'popupWelcomeShown'\]\)/.test(openPath));

// ---------------------------------------------------------------- paridade dos 10 locales
const LANGS = ['pt-BR', 'en', 'es', 'ja', 'fr', 'de', 'it', 'ko', 'zh-CN', 'ru'];
const loc = Object.fromEntries(LANGS.map((l) => [l, JSON.parse(fs.readFileSync(path.join(ext, 'locales', l + '.json'), 'utf8'))]));
const ph = (s) => [...String(s).matchAll(/\{(\w+)\}/g)].map((m) => m[1]).sort().join(',');
const NEW = ['e_bad_key', 'e_model_not_found', 'e_rate_limit', 'e_bad_request', 'e_ai_no_offline', 'opt_eng_chrome_missing'];
for (const k of NEW) {
  check(`locale: "${k}" nos 10 idiomas com os mesmos {placeholders}`, LANGS.every((l) => typeof loc[l][k] === 'string' && loc[l][k] && ph(loc[l][k]) === ph(loc['pt-BR'][k])));
}
const base = Object.keys(loc['pt-BR']).sort().join('|');
check('locale: os 10 arquivos têm exatamente as mesmas chaves', LANGS.every((l) => Object.keys(loc[l]).sort().join('|') === base),
  LANGS.filter((l) => Object.keys(loc[l]).sort().join('|') !== base).join(', '));

console.log(`\n${ok} ok, ${bad} falha(s)`);
process.exit(bad ? 1 : 0);
