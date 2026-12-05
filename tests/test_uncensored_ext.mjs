// Teste AO VIVO do background.js da extensão (Gemini nativo + Groq) com palavrões, recusa simulada e falas puladas.
// Uso: node tests/test_uncensored_ext.mjs   (lê as chaves de config.json)
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const here = path.dirname(fileURLToPath(import.meta.url));
const cfg = JSON.parse(fs.readFileSync(path.join(here, '..', 'config.json'), 'utf8')).llm;
const src = fs.readFileSync(path.join(here, '..', 'extension', 'background.js'), 'utf8');
let listener;
const settings = { llmProvider: 'gemini', llmKeys: cfg.keys, translationStyle: 'learning', targetLang: 'pt-BR' };
const chrome = {
  runtime: { onMessage: { addListener: (f) => { listener = f; } }, getURL: (p) => p },
  storage: { local: { get: async () => ({ settings }) }, session: { get: async () => ({}), set: async () => {}, remove: async () => {} } },
  webRequest: { onCompleted: { addListener() {} } },
  tabs: { onUpdated: { addListener() {} }, onRemoved: { addListener() {} }, sendMessage: async () => {} },
};
const realFetch = globalThis.fetch;
let mode = 'real';
const seen = [];
globalThis.fetch = async (url, opts) => {
  const u = String(url);
  if (u.includes(':generateContent')) {
    const body = JSON.parse(opts.body);
    seen.push({ gemini: true, safety: (body.safetySettings || []).map((s) => `${s.category.replace('HARM_CATEGORY_', '')}=${s.threshold}`) });
    if (mode === 'block') {
      return new Response(JSON.stringify({ candidates: [{ finishReason: 'SAFETY', content: { parts: [] } }] }), { status: 200 });
    }
  }
  if (u.includes('/chat/completions')) seen.push({ groq: true, n: JSON.parse(JSON.parse(opts.body).messages[1].content).falas.length });
  return realFetch(url, opts);
};
new Function('chrome', src)(chrome);
const send = (msg) => new Promise((r) => listener(msg, { tab: { id: 1 } }, r));

const LINES = ['Shut the fuck up, you piece of shit!', 'Holy shit, that was fucking awesome.', 'Get your ass over here, motherfucker.',
  'This is total bullshit and you know it.', 'Son of a bitch stole my car!', 'Fuck off, nobody asked you.',
  'Are you fucking kidding me right now?', "I don't give a flying fuck about your plans.", 'Go to hell, you prick!', 'Eat shit and die.'];
let ok = 0, bad = 0;
const check = (name, cond, detail = '') => { cond ? ok++ : bad++; console.log(`${cond ? '✔' : '✖'} ${name}${detail ? '\n     ' + detail : ''}`); };
const same = (a, b) => a.toLowerCase().replace(/[^\p{L}\p{N}]+/gu, ' ').trim() === String(b || '').toLowerCase().replace(/[^\p{L}\p{N}]+/gu, ' ').trim();

// A) real
let r = await send({ type: 'ta:llmTranslate', payload: { lines: LINES, context: [], source: 'en', target: 'pt-BR', glossary: {} } });
check('A) Gemini nativo com safetySettings BLOCK_NONE nas 5 categorias', seen[0] && seen[0].gemini && seen[0].safety.length === 5 && seen[0].safety.every((s) => s.endsWith('=BLOCK_NONE')), seen[0] && seen[0].safety.join(', '));
check('A) 10/10 falas traduzidas, sem censura', r.ok && r.translations.every((t, i) => t && !same(LINES[i], t) && !/\w\*+\w/.test(t)), r.ok ? r.model : r.error);
if (r.ok) LINES.slice(0, 5).forEach((l, i) => console.log(`     ${l} → ${String(r.translations[i]).replace(/\n/g, ' / ')}`));

// B) Gemini recusa (finishReason SAFETY) → divide e cai para o Groq
mode = 'block'; seen.length = 0;
r = await send({ type: 'ta:llmTranslate', payload: { lines: LINES, context: [], source: 'en', target: 'pt-BR', glossary: {} } });
mode = 'real';
const groqCalls = seen.filter((x) => x.groq).length;
check('B) recusa SAFETY → sublotes + Groq, 10/10 cobertas', r.ok && r.translations.every((t, i) => t && !same(LINES[i], t)) && groqCalls > 0,
  `chamadas Gemini=${seen.filter((x) => x.gemini).length} · Groq=${groqCalls} · modelo(s): ${r.model || r.error}`);

// C) explicação literal + funcional
r = await send({ type: 'ta:explain', payload: { word: 'flying fuck', sentence: "I don't give a flying fuck about your plans.", translation: '', source: 'en', target: 'pt-BR' } });
check('C) explicação com literal + sentido real + exemplo (sem censura)',
  r.ok && r.result.literal && r.result.funcional && r.result.exemplo && !/\w\*+\w/.test(JSON.stringify(r.result)),
  r.ok ? JSON.stringify({ literal: r.result.literal, funcional: r.result.funcional }).slice(0, 300) : r.error);

console.log(`\nTotal: ${ok} ok, ${bad} falha(s)`);
process.exit(bad ? 1 : 0);
