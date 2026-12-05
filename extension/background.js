// Aiyori — service worker:
// (1) cliente LLM compatível com OpenAI (/chat/completions) — tradução e explicações do Modo Estudante;
// (2) ponte para o App Desktop local (fallback offline, glossário, Caderno de Estudos, apoio);
// (3) captura de legendas na rede (YouTube, Netflix, Prime Video, Crunchyroll, HTML5) e ponte entre frames.
// Porta da ponte do App Desktop (configurável no popup; 8765 conflitava com outros apps locais)
// Motor dos cartões (Mini-Anki). No Firefox ele já vem carregado por background.scripts.
if (typeof importScripts === 'function' && !globalThis.AiyoriSRS) importScripts('srs_engine.js');
const DEFAULT_DESKTOP_PORT = 18765;

async function desktopUrl() {
  const s = await getSettings();
  const port = parseInt(s.desktopPort, 10);
  return `http://127.0.0.1:${port >= 1024 && port <= 65535 ? port : DEFAULT_DESKTOP_PORT}`;
}

// Erros com código estável (traduzido na interface por L('e_<code>')); `detail` é só diagnóstico técnico.
function aiErr(code, extra = {}) {
  return Object.assign(new Error(extra.detail ? `${code}: ${extra.detail}` : code), { code }, extra);
}

const PROVIDERS = {
  // Testado em 2026-11-18: flash-lite responde 150 falas em ~8 s; os flash maiores estavam com 503/timeout.
  gemini: { label: 'Google Gemini (grátis)', baseUrl: 'https://generativelanguage.googleapis.com/v1beta/openai/', model: 'gemini-3.5-flash-lite',
    fallbacks: ['gemini-flash-lite-latest', 'gemini-3.1-flash-lite', 'gemini-3.5-flash'] },
  // llama-3.3-70b-versatile foi aposentado na Groq; qwen recusa lotes de 150 no plano grátis.
  groq: { label: 'Groq (grátis / ultra-rápido)', baseUrl: 'https://api.groq.com/openai/v1', model: 'openai/gpt-oss-120b',
    fallbacks: ['openai/gpt-oss-20b', 'qwen/qwen3.8-27b'] },
  openrouter: { label: 'OpenRouter (modelos :free)', baseUrl: 'https://openrouter.ai/api/v1', model: 'meta-llama/llama-3.3-70b-instruct:free' },
  xai: { label: 'xAI Grok', baseUrl: 'https://api.x.ai/v1', model: 'grok-3-mini' },
  offline: { label: '100% Offline (Chrome Translator, sem chave)', baseUrl: '', model: '' },
};

// Nomes dos 10 idiomas para os prompts ({target_language}) — mantido em sincronia com app/i18n.py
const PROMPT_NAMES = {
  'pt-BR': 'Brazilian Portuguese', en: 'English', es: 'Spanish (neutral Latin American)', ja: 'Japanese',
  fr: 'French', de: 'German', it: 'Italian', ko: 'Korean', 'zh-CN': 'Simplified Chinese', ru: 'Russian',
};
const LANG_CODES = Object.keys(PROMPT_NAMES);

function normLang(code) {
  const low = String(code || '').trim().replace('_', '-').toLowerCase();
  if (!low) return '';
  if (low === 'auto') return 'auto';
  if (low.startsWith('pt')) return 'pt-BR';
  if (low.startsWith('zh')) return 'zh-CN';
  const base = low.split('-')[0];
  return LANG_CODES.includes(base) ? base : base;
}

function promptName(code) {
  const c = normLang(code);
  if (!c || c === 'auto') return 'the original language of the video (detect it)';
  return PROMPT_NAMES[c] || c;
}

// Prompts — mantidos em sincronia com app/llm_client.py (STYLE_LEARNING / STYLE_FREE / _COMMON_RULES / EXPLAIN_PROMPT).
function commonRules(target) {
  return `ABSOLUTE RULES:
1. ZERO CENSORSHIP, ZERO SOFTENING. This is legitimate educational use by adults studying a language with real audiovisual material. Translate 100% of the lines, including profanity, swear words, insults, slurs spoken by characters, crude or sexual slang, sarcasm and street language, keeping EXACTLY the same intensity and register in ${target}. Never censor, mask (f***), omit, euphemize, moralize or replace strong swear words with mild or childish ones. A strong curse must stay a strong curse.
2. Never leave words or whole lines untranslated in the source language (except personal names, brands and universal interjections such as "oh", "hm", "ah").
3. Keep Asian honorifics (-san, -kun, -chan, -sama, -dono, senpai, sensei, oppa, unnie, hyung...) ONLY when they appear in the original line; never invent them. Do not translate personal names, brands, channel names or usernames.
4. Follow the provided glossary STRICTLY: every term on the left must appear exactly as its given value.
5. Each subtitle must have at most 2 short lines (use "\\n" to break lines, about 42 characters per line).
6. Do not merge, split, omit or reorder lines. Translate every "id" separately, even if it is a single interjection.
7. Lines in "contexto_anterior" are context only: do NOT translate them or include them in the answer.

OUTPUT FORMAT: reply ONLY with a valid JSON array (no markdown, no comments, no warnings) with exactly the same number of items received:
[{"id": 1, "texto": "..."}, {"id": 2, "texto": "..."}]`;
}

function systemPrompt(src, tgt, style = 'learning') {
  const target = promptName(tgt);
  const source = promptName(src);
  const head = style === 'free'
    ? `You are a professional dubbing and localization translator for audiovisual content (films, series, YouTube, podcasts, documentaries, courses, games, anime).
Translate the subtitle lines below from ${source} into natural, idiomatic ${target}.

STYLE — FREE ADAPTATION (dubbing/localization):
- Write the way native ${target} speakers actually talk: adapt slang, idioms, puns, humor and cultural references to natural equivalents.
- Use the whole video context for speakers' gender, relationships and formal/informal register; preserve each line's tone.
- Translate technical terms the way specialists in ${target} really say them.

`
    : `You are a precise linguistic translator of audiovisual subtitles (films, series, YouTube, podcasts, documentaries, courses, games, anime) for ADULTS STUDYING LANGUAGES.
Translate the subtitle lines below from ${source} into ${target}.

STYLE — LITERAL + FUNCTIONAL (for learning):
- Stay as close as possible to the original structure and vocabulary, so the learner can match what they HEAR with what they READ, while the sentence still makes natural, functional sense in ${target}.
- For slang and idioms whose literal translation would lose the meaning, translate the REAL meaning faithfully, without inventing sentences disconnected from the original.
- Keep technical terms precise; use the equivalent specialists in ${target} actually use.
- Use the whole video context for speakers' gender, relationships and formal/informal register.

`;
  return head + commonRules(target);
}

// Ponte de 3 idiomas (Caso C): uma chamada devolve apoio + estudo por id — mantido em sincronia com app/llm_client.py (dual_system_prompt)
function dualSystemPrompt(src, support, study) {
  const rules = commonRules(`${promptName(support)} and ${promptName(study)}`).split('OUTPUT FORMAT')[0];
  return `You are a precise linguistic translator of audiovisual subtitles (films, series, YouTube, podcasts, documentaries, courses, games, anime) for ADULTS STUDYING LANGUAGES.
Translate EACH subtitle line from ${promptName(src)} into TWO languages at once:
- "support": ${promptName(support)} (the learner's own language)
- "study": ${promptName(study)} (the language the learner is studying)

STYLE — LITERAL + FUNCTIONAL (for learning): stay close to the original structure and vocabulary so the learner can match what they HEAR with what they READ, while each sentence still makes natural, functional sense. Translate the REAL meaning of slang and idioms in BOTH languages. Both fields must translate the SAME original line; never copy one field into the other.

${rules}OUTPUT FORMAT: reply ONLY with a valid JSON array (no markdown, no comments, no warnings) with exactly the same number of items received; EVERY item must contain both fields:
[{"id": 1, "support": "...", "study": "..."}, {"id": 2, "support": "...", "study": "..."}]`;
}

// Modo Estudante: sentido literal + sentido real/funcional + exemplo + pronúncia (sem censura)
function explainPrompt(src, tgt) {
  const target = promptName(tgt);
  const source = promptName(src);
  return `You are a frank language tutor for ADULT learners. The learner is watching a video in ${source}; their own language is ${target}.
Explain the selected word or expression exactly as it is used in the given subtitle line. Profanity, insults and crude slang must be explained honestly and uncensored, with the real-life equivalent of the same intensity — never soften, mask or moralize.
Reply ONLY with a compact JSON object (no markdown), all explanations written in ${target}.
The field "pronunciation" is a lean pronunciation guide for the selected word/expression in ${source}: for non-Latin scripts (Japanese, Chinese, Korean, Russian...) give the reading/romanization (hiragana + romaji, pinyin with tone marks, Revised Romanization, Latin transliteration) followed by an approximate phonetic guide written for a native speaker of ${target}; for Latin-alphabet languages give the IPA between slashes followed by an intuitive phonetic respelling adapted to the sounds of ${target} (example: English "really" for a Portuguese speaker -> /ˈrɪəli/ · "rí-â-li"). Max ~80 characters; empty string if unsure.
{"traducao": "short equivalent in this context", "pronunciation": "reading/IPA + phonetic guide", "literal": "literal meaning, word by word", "funcional": "real/functional meaning in this scene (slang, idiom or swear word) and the real equivalent native speakers of ${target} would use", "exemplo": "one short natural everyday example sentence in ${source}", "exemplo_traducao": "translation of the example into ${target}"}`;
}

// Gemini nativo (:generateContent) sem filtros: legendas reais têm palavrões e violência
const GEMINI_SAFETY = ['HARM_CATEGORY_HARASSMENT', 'HARM_CATEGORY_HATE_SPEECH', 'HARM_CATEGORY_SEXUALLY_EXPLICIT',
  'HARM_CATEGORY_DANGEROUS_CONTENT', 'HARM_CATEGORY_CIVIC_INTEGRITY'].map((category) => ({ category, threshold: 'BLOCK_NONE' }));
const BLOCK_REASONS = new Set(['SAFETY', 'RECITATION', 'PROHIBITED_CONTENT', 'BLOCKLIST', 'SPII', 'IMAGE_SAFETY', 'LANGUAGE']);
let primaryCooldownUntil = 0; // provedor principal em pausa por limite (429)

async function getSettings() {
  const r = await chrome.storage.local.get('settings');
  return r.settings || {};
}

function providerConfig(provider, s, isActive) {
  const preset = PROVIDERS[provider];
  const baseUrl = String((isActive && s.llmBaseUrl) || preset.baseUrl).trim();
  const model = String((isActive && s.llmModel) || preset.model).trim();
  const apiKey = String((s.llmKeys || {})[provider] || '').trim();
  if (!baseUrl || !model || !apiKey) return null;
  // modelo escolhido → modelo do preset → reservas (cobre configs salvas com modelos aposentados)
  const models = [...new Set([model, preset.model, ...(preset.fallbacks || [])])];
  return { provider, baseUrl, model, models, apiKey, temperature: 0.3 };
}

function activeLLM(s) {
  const provider = s.llmProvider || 'offline';
  if (provider === 'offline' || !PROVIDERS[provider]) return null;
  return providerConfig(provider, s, true);
}

// Provedor escolhido primeiro + outros provedores com chave salva (ex.: Groq) para recusas e falas faltantes
function llmChain(s) {
  const first = activeLLM(s);
  if (!first) return [];
  const chain = [first];
  for (const p of Object.keys(PROVIDERS)) {
    if (p === 'offline' || p === first.provider) continue;
    const cfg = providerConfig(p, s, false);
    if (cfg) chain.push(cfg);
  }
  return chain;
}

// LLMs às vezes colocam quebras de linha "cruas" dentro das strings JSON; escapa só dentro de strings.
function escapeRawControlChars(json) {
  let out = '', inStr = false, esc = false;
  for (const ch of json) {
    if (inStr) {
      if (esc) { esc = false; out += ch; continue; }
      if (ch === '\\') { esc = true; out += ch; continue; }
      if (ch === '"') { inStr = false; out += ch; continue; }
      if (ch === '\n') { out += '\\n'; continue; }
      if (ch === '\r') continue;
      if (ch === '\t') { out += '\\t'; continue; }
      out += ch;
    } else {
      if (ch === '"') inStr = true;
      out += ch;
    }
  }
  return out;
}

const ITEM_RE = /\{\s*"id"\s*:\s*"?(\d+)"?\s*,\s*"(?:texto|text)"\s*:\s*"((?:[^"\\]|\\.)*)"\s*\}/g;

function parseJsonArray(content, expected) {
  const text = String(content || '').trim().replace(/^```(?:json)?\s*|\s*```$/gi, '');
  const a = text.indexOf('['), b = text.lastIndexOf(']');
  let data = null;
  if (a >= 0 && b > a) {
    try { data = JSON.parse(escapeRawControlChars(text.slice(a, b + 1))); } catch (_) { data = null; }
  }
  const complete = data !== null; // resposta truncada (regex) só aproveita os ids completos, sem checar fusões
  if (data === null) {
    // resposta truncada/quebrada: aproveita os itens {"id": N, "texto": "..."} completos
    data = [];
    for (const m of escapeRawControlChars(text).matchAll(ITEM_RE)) {
      try { data.push({ id: parseInt(m[1], 10), texto: JSON.parse('"' + m[2] + '"') }); } catch (_) { /* ignora */ }
    }
    if (!data.length) throw aiErr('ai_no_json');
  }
  if (!Array.isArray(data)) data = data.falas || data.items || [];
  const out = new Array(expected).fill(null);
  const bare = data.every((item) => typeof item === 'string');
  if (bare && data.length !== expected) throw aiErr('ai_misaligned', { blocked: true, misaligned: true }); // sem id: só aceita 1:1 exato
  const seen = new Set();
  data.forEach((item, pos) => {
    let id, txt;
    if (item && typeof item === 'object') { id = item.id; txt = item.texto ?? item.text ?? item.traducao; }
    else { id = pos + 1; txt = item; }
    id = parseInt(id, 10);
    if (seen.has(id)) { if (id >= 1 && id <= expected) out[id - 1] = null; out.dup = true; return; } // id repetido = resposta embaralhada
    seen.add(id);
    if (id >= 1 && id <= expected && typeof txt === 'string' && txt.trim()) {
      out[id - 1] = txt.replace(/\\n/g, '\n').trim();
    }
  });
  if (complete) checkAlignment(out, data.length, expected, seen);
  return out;
}

// Anti-efeito dominó: JSON completo com falas FUNDIDAS (ids renumerados 1..k, k < esperado), ids repetidos ou itens
// a mais → o conteúdo dos ids vizinhos pode estar deslocado. Nada é aproveitado: o lote é dividido e refeito.
function checkAlignment(out, count, expected, seen) {
  const ids = [...seen].filter((id) => id >= 1 && id <= expected);
  const max = ids.length ? Math.max(...ids) : 0;
  const tailGap = count < expected && max === ids.length && max < expected; // só faltam os últimos ids
  if (out.dup || count > expected || seen.size !== count || (tailGap && expected > 3)) {
    throw aiErr('ai_misaligned', { blocked: true, misaligned: true, detail: `${count}/${expected}` });
  }
}

// Caso C: [{id, support, study}] → [{t, y}|null]; falta de QUALQUER campo = fala pulada (null)
const DUAL_RE = /\{\s*"id"\s*:\s*"?(\d+)"?\s*,\s*"support"\s*:\s*"((?:[^"\\]|\\.)*)"\s*,\s*"study"\s*:\s*"((?:[^"\\]|\\.)*)"\s*\}/g;
function parseDualArray(content, expected) {
  const text = String(content || '').trim().replace(/^```(?:json)?\s*|\s*```$/gi, '');
  const a = text.indexOf('['), b = text.lastIndexOf(']');
  let data = null;
  if (a >= 0 && b > a) {
    try { data = JSON.parse(escapeRawControlChars(text.slice(a, b + 1))); } catch (_) { data = null; }
  }
  const complete = data !== null;
  if (data === null) {
    data = [];
    for (const m of escapeRawControlChars(text).matchAll(DUAL_RE)) {
      try { data.push({ id: parseInt(m[1], 10), support: JSON.parse('"' + m[2] + '"'), study: JSON.parse('"' + m[3] + '"') }); } catch (_) { /* ignora */ }
    }
    if (!data.length) throw aiErr('ai_no_json');
  }
  if (!Array.isArray(data)) data = data.falas || data.items || [];
  const out = new Array(expected).fill(null);
  const seen = new Set();
  for (const item of data) {
    if (!item || typeof item !== 'object') continue;
    const id = parseInt(item.id, 10);
    if (seen.has(id)) { if (id >= 1 && id <= expected) out[id - 1] = null; out.dup = true; continue; }
    seen.add(id);
    const sup = item.support, stu = item.study;
    if (id >= 1 && id <= expected && typeof sup === 'string' && typeof stu === 'string' && sup.trim() && stu.trim()) {
      out[id - 1] = { t: sup.replace(/\\n/g, '\n').trim(), y: stu.replace(/\\n/g, '\n').trim() };
    }
  }
  if (complete) checkAlignment(out, data.filter((x) => x && typeof x === 'object').length, expected, seen);
  return out;
}

// Código estável por status HTTP (o Gemini devolve chave inválida como 400 + API_KEY_INVALID)
function httpCode(status, body = '') {
  if (status === 401 || status === 403 || /API_KEY_INVALID|invalid api key|invalid_api_key/i.test(body)) return 'bad_key';
  if (status === 404) return 'model_not_found';
  if (status === 429) return 'rate_limit';
  if (status === 400) return 'bad_request';
  return 'http';
}

async function postJson(url, body, headers, timeoutMs, label) {
  const ctrl = new AbortController();
  const timer = setTimeout(() => ctrl.abort(), timeoutMs);
  try {
    let resp;
    try {
      resp = await fetch(url, {
        method: 'POST', signal: ctrl.signal, headers: { 'Content-Type': 'application/json', ...headers }, body: JSON.stringify(body),
      });
    } catch (e) {
      if (e.name === 'AbortError') throw aiErr('timeout', { status: 408, detail: label });
      throw aiErr('no_connection', { network: true, detail: e.message });
    }
    if (!resp.ok) {
      const body = (await resp.text()).slice(0, 300);
      const err = aiErr(httpCode(resp.status, body), { detail: `HTTP ${resp.status}: ${body}` });
      err.status = resp.status;
      err.retryAfter = parseFloat(resp.headers.get('retry-after') || '');
      throw err;
    }
    return await resp.json();
  } finally {
    clearTimeout(timer);
  }
}

async function chatCompletion(cfg, model, messages, maxTokens, timeoutMs = 60000) {
  if (cfg.provider === 'gemini') {
    // endpoint nativo com safetySettings BLOCK_NONE (o endpoint compatível com OpenAI não aceita safetySettings)
    const system = messages.filter((m) => m.role === 'system').map((m) => m.content).join('\n\n');
    const generationConfig = { temperature: cfg.temperature, responseMimeType: 'application/json' };
    if (maxTokens) generationConfig.maxOutputTokens = maxTokens;
    const body = {
      contents: messages.filter((m) => m.role !== 'system')
        .map((m) => ({ role: m.role === 'user' ? 'user' : 'model', parts: [{ text: m.content }] })),
      safetySettings: GEMINI_SAFETY,
      generationConfig,
    };
    if (system) body.systemInstruction = { parts: [{ text: system }] };
    const root = cfg.baseUrl.includes('/v1beta') ? cfg.baseUrl.split('/v1beta')[0] : 'https://generativelanguage.googleapis.com';
    const path = model.startsWith('models/') ? model : 'models/' + model;
    const j = await postJson(`${root}/v1beta/${path}:generateContent`, body, { 'x-goog-api-key': cfg.apiKey }, timeoutMs, model);
    const blockReason = j.promptFeedback && j.promptFeedback.blockReason;
    if (blockReason) throw aiErr('blocked', { blocked: true, detail: blockReason });
    const cand = (j.candidates || [])[0];
    if (!cand) throw aiErr('blocked', { blocked: true, detail: 'no candidates' });
    const parts = (cand.content && cand.content.parts) || [];
    const text = parts.filter((p) => !p.thought).map((p) => p.text || '').join('');
    const reason = cand.finishReason || 'no reason';
    if (!text.trim()) throw aiErr('blocked', { blocked: true, detail: reason });
    if (BLOCK_REASONS.has(cand.finishReason)) console.warn('[Aiyori] Gemini cortou a resposta:', cand.finishReason);
    return text;
  }
  // max_tokens explícito: sem ele a Groq corta a resposta em ~2-3k tokens
  const j = await postJson(cfg.baseUrl.replace(/\/+$/, '') + '/chat/completions',
    { model, messages, temperature: cfg.temperature, stream: false, max_tokens: maxTokens },
    { Authorization: `Bearer ${cfg.apiKey}`, 'X-Title': 'Aiyori' }, timeoutMs, model);
  const choice = (j.choices || [])[0] || {};
  const content = (choice.message && choice.message.content) || '';
  if (!content.trim()) {
    throw aiErr('blocked', { blocked: true, detail: choice.finish_reason === 'content_filter' ? 'content_filter' : 'empty' });
  }
  return content;
}

// modelo principal → modelos reserva (aposentado 404, sobrecarga 503, timeout, 429).
// Recusas (blocked) sobem direto: quem chama divide o lote ou troca de provedor.
async function runModels(cfg, messages, maxTokens, parse) {
  let last = null;
  for (const model of cfg.models) {
    try {
      let content;
      try {
        content = await chatCompletion(cfg, model, messages, maxTokens);
      } catch (e) {
        if (e.network) {
          await new Promise((r) => setTimeout(r, 1500)); // falha de conexão pontual: tenta mais uma vez
          content = await chatCompletion(cfg, model, messages, maxTokens);
        } else if (e.status === 429 && e.retryAfter > 0 && e.retryAfter <= 8) {
          await new Promise((r) => setTimeout(r, e.retryAfter * 1000));
          content = await chatCompletion(cfg, model, messages, maxTokens);
        } else throw e;
      }
      return { result: parse(content, model), model };
    } catch (e) {
      last = e;
      if (e.network || e.blocked) throw e;
      if (e.status && ![404, 408, 429, 500, 502, 503, 504].includes(e.status)) throw e; // chave inválida etc.
      console.warn(`[Aiyori] ${model} falhou:`, e.message);
    }
  }
  throw last || aiErr('no_model');
}

async function translateOnce(cfg, lines, context, source, target, glossary, style, study = '') {
  const dual = !!study;
  const messages = [
    { role: 'system', content: dual ? dualSystemPrompt(source, target, study) : systemPrompt(source, target, style) },
    {
      role: 'user',
      content: JSON.stringify({
        idioma_origem: normLang(source) || 'auto',
        ...(dual ? { idioma_apoio: normLang(target) || 'pt-BR', idioma_estudo: normLang(study) } : { idioma_destino: normLang(target) || 'pt-BR' }),
        glossario: glossary || {},
        contexto_anterior: context || [],
        total_de_falas: lines.length,
        falas: lines.map((texto, i) => ({ id: i + 1, texto })),
      }),
    },
  ];
  const maxTokens = Math.min(16384, dual ? 1800 + 80 * lines.length : 1500 + 40 * lines.length); // 8192 cortava lotes de 150 no modo 3 idiomas (13,8k)
  const { result, model } = await runModels(cfg, messages, maxTokens, (content) => {
    const translations = dual ? parseDualArray(content, lines.length) : parseJsonArray(content, lines.length);
    if (!translations.some(Boolean)) throw aiErr('ai_no_lines', { blocked: true });
    return translations;
  });
  return { translations: result, model };
}

// Fala longa (> 3 palavras) que voltou idêntica ao original = não traduzida
const normKey = (t) => String(t || '').toLowerCase().replace(/[^\p{L}\p{N}]+/gu, ' ').trim();
function validated(lines, out, source, target, study = '') {
  const same = (lang) => normLang(source) && normLang(source) !== 'auto' && normLang(source) === normLang(lang);
  const bad = (orig, t, lang) => !t || !String(t).trim() ||
    (!same(lang) && String(orig).trim().split(/\s+/).length > 3 && normKey(orig) === normKey(t));
  return lines.map((orig, i) => {
    const t = out[i];
    if (study) { // objetos {t: apoio, y: estudo}: os DOIS campos precisam existir e estar traduzidos
      return t && !bad(orig, t.t, target) && !bad(orig, t.y, study) ? t : null;
    }
    return bad(orig, t, target) ? null : t;
  });
}

// Um lote com cobertura de 100%: recusa → divide em sublotes; faltantes → 1 reenvio (provedor alternativo)
async function llmChunk(chain, lines, context, source, target, glossary, style, depth = 0, used = new Set(), study = '') {
  const primary = chain[0];
  const alts = chain.slice(1);
  let res = new Array(lines.length).fill(null);
  let fatal = false; // chave inválida / modelo inexistente: reenviar ao mesmo provedor só gastaria cota
  try {
    const r = await translateOnce(primary, lines, context, source, target, glossary, style, study);
    used.add(`${primary.provider} · ${r.model}`);
    res = validated(lines, r.translations, source, target, study);
  } catch (e) {
    if (e.status === 429 && depth === 0) primaryCooldownUntil = Date.now() + (e.retryAfter > 0 ? e.retryAfter : 60) * 1000;
    if (e.network) throw e;
    if (e.blocked && lines.length > 4 && depth < (e.misaligned ? 3 : 2)) {
      console.warn(`[Aiyori] ${primary.provider} ${e.misaligned ? 'desalinhou' : 'recusou'} o lote (${e.message}); dividindo em sublotes`);
      const mid = Math.floor(lines.length / 2);
      const left = await llmChunk(chain, lines.slice(0, mid), context, source, target, glossary, style, depth + 1, used, study);
      const ctx2 = [...(context || []), ...lines.slice(0, mid)].slice(-8);
      const right = await llmChunk(chain, lines.slice(mid), ctx2, source, target, glossary, style, depth + 1, used, study);
      return left.concat(right);
    }
    if (!used.lastErr) used.lastErr = e; // erro real do provedor principal (nunca trocado por um genérico)
    fatal = [400, 401, 403, 404].includes(e.status);
    console.warn(`[Aiyori] ${primary.provider} falhou no lote:`, e.message);
  }
  const missing = [];
  res.forEach((t, i) => { if (!t) missing.push(i); });
  if (!missing.length || (fatal && !alts.length)) return res;
  const retry = alts[0] || primary;
  const sub = missing.map((i) => lines[i]);
  console.info(`[Aiyori] reenviando ${sub.length} fala(s) faltante(s) para ${retry.provider}`);
  try {
    const r = await translateOnce(retry, sub, context, source, target, glossary, style, study);
    used.add(`${retry.provider} · ${r.model}`);
    const again = validated(sub, r.translations, source, target, study);
    missing.forEach((idx, k) => { if (again[k]) res[idx] = again[k]; });
  } catch (e) {
    if (!used.lastErr) used.lastErr = e;
    console.warn(`[Aiyori] reenvio em ${retry.provider} falhou:`, e.message);
  }
  return res;
}

const SAFE_BATCH = 50;
async function llmTranslate({ lines, context, source, target, glossary, style, study }) {
  const s = await getSettings();
  let chain = llmChain(s);
  if (chain.length > 1 && Date.now() < primaryCooldownUntil) chain = chain.slice(1); // principal em pausa (429)
  if (!chain.length) throw aiErr('not_configured', { notConfigured: true });
  const used = new Set();
  const st = style || s.translationStyle || 'learning';
  // sub-lotes de até SAFE_BATCH falas (modelos rápidos fundem/pulam falas em lotes grandes); ids globais preservados
  const translations = [];
  for (let i = 0; i < lines.length; i += SAFE_BATCH) {
    const part = lines.slice(i, i + SAFE_BATCH);
    const ctx = i ? lines.slice(Math.max(0, i - 8), i) : context;
    translations.push(...await llmChunk(chain, part, ctx, source, target, glossary, st, 0, used, study || ''));
  }
  if (!translations.some(Boolean)) throw used.lastErr || aiErr('ai_no_lines', { blocked: true });
  return { translations, provider: chain[0].provider, model: [...used].join(' + ') };
}

// Modo Estudante: explicação (literal + funcional + exemplo), provedor principal → alternativo
async function llmExplain({ word, sentence, translation, source, target, study_lang: studyLang, support_lang: supportLang }) {
  source = studyLang || source; // idioma da palavra clicada (linha de estudo)
  target = supportLang || target; // explicações sempre no idioma de apoio
  const chain = llmChain(await getSettings());
  if (!chain.length) throw aiErr('not_configured', { notConfigured: true });
  const messages = [
    { role: 'system', content: explainPrompt(source, target) },
    { role: 'user', content: JSON.stringify({ palavra_ou_expressao: word, frase_original: sentence, traducao_da_frase: translation }) },
  ];
  const parse = (content) => {
    const text = String(content || '').trim().replace(/^```(?:json)?\s*|\s*```$/gi, '');
    const a = text.indexOf('{'), b = text.lastIndexOf('}');
    if (a < 0 || b <= a) throw aiErr('ai_no_json', { blocked: true });
    const data = JSON.parse(escapeRawControlChars(text.slice(a, b + 1)));
    if (!data || !(data.traducao || data.funcional)) throw aiErr('ai_no_json', { blocked: true });
    const out = {};
    for (const k of ['traducao', 'literal', 'funcional', 'exemplo', 'exemplo_traducao']) out[k] = String(data[k] || '').trim();
    out.pronunciation = String(data.pronunciation || data.pronuncia || '').trim();
    out.traducao = out.traducao || out.funcional;
    out.nota = out.funcional; // compatibilidade com o Caderno
    return out;
  };
  let last = null;
  for (const cfg of chain) {
    try {
      const { result, model } = await runModels(cfg, messages, 900, parse);
      return { ...result, engine: `${cfg.provider} · ${model}` };
    } catch (e) {
      last = e;
      console.warn(`[Aiyori] explicação em ${cfg.provider} falhou:`, e.message);
    }
  }
  throw last;
}

// App Desktop respondendo de verdade? (ping curto; só usado DEPOIS que a IA falhou ou sem IA configurada)
async function desktopUp(timeoutMs = 800) {
  try {
    const j = await desktopFetch('/health', {}, timeoutMs);
    return !!(j && Array.isArray(j.pairs));
  } catch (_) { return false; }
}

// IA direta (HTTPS, sem tocar no 127.0.0.1) → App Desktop (/explain) só se a IA falhar/não existir e o app estiver no ar.
// Se a IA falhou e o app não ajudou, o erro devolvido é o da IA (nunca "app indisponível").
async function explain(payload) {
  let aiError = null;
  try {
    return await llmExplain(payload);
  } catch (e) {
    if (!e.notConfigured) { aiError = e; console.warn('[Aiyori] explicação pela IA falhou, tentando o app:', e.message); }
  }
  if (aiError && !(await desktopUp())) throw aiError;
  try {
    return await desktopFetch('/explain', {
      method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(payload),
    }, 60000);
  } catch (e) {
    throw aiError || e;
  }
}

// Banco unificado dos cartões (srs_engine.js): o mesmo usado pela aba "Cartões" e pelo popup
let cardStoreRef = null;
function cardStore() {
  if (!cardStoreRef) cardStoreRef = AiyoriSRS.createStore(chrome.storage.local, { cleaner: cleanTitle });
  return cardStoreRef;
}

// ★ no player: grava sempre nos cartões locais (baralho = título limpo da obra) e, se o App estiver aberto,
// também no Caderno dele (vocabulario.json)
async function vocabSave(item, tabTitle) {
  let localError = null;
  try {
    await cardStore().mutate(({ cards }) => {
      const deck = AiyoriSRS.deckFromTitle(tabTitle || item.titulo, cleanTitle);
      return { cards: AiyoriSRS.upsertFromVideo(cards, item, { deck }).cards };
    });
  } catch (e) { localError = e; }
  try {
    const r = await desktopFetch('/vocab/save', {
      method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(item),
    }, 8000);
    return { ok: true, where: 'app', item: r.item };
  } catch (e) {
    if (localError) throw localError;
    return { ok: true, where: 'local' };
  }
}

// =====================================================================================
// Voz Natural (Gemini TTS): usa a chave Gemini salva, devolve WAV (base64) e guarda num cache LRU local
// (IndexedDB). Qualquer falha vira um código curto e quem pediu cai na voz do navegador.
// =====================================================================================
const TTS_MODELS = ['gemini-3.8-flash-lite-tts', 'gemini-3.8-flash-tts', 'gemini-3.1-flash-tts-preview', 'gemini-2.5-flash-preview-tts'];
const TTS_MAX_CHARS = 600;
const TTS_CACHE_ITEMS = 200;
const TTS_CACHE_BYTES = 40 * 1024 * 1024;
let ttsCooldownUntil = 0; // pausa após 429

function bytesToBase64(bytes) {
  let bin = '';
  for (let i = 0; i < bytes.length; i += 0x8000) bin += String.fromCharCode.apply(null, bytes.subarray(i, i + 0x8000));
  return btoa(bin);
}

// PCM 16-bit mono (little-endian) → arquivo WAV; se a API já devolver WAV, passa direto
function toWav(bytes, mime) {
  if (bytes.length > 12 && String.fromCharCode(...bytes.subarray(0, 4)) === 'RIFF') return bytes;
  const rate = Number((/rate=(\d+)/i.exec(mime || '') || [])[1]) || 24000;
  const wav = new Uint8Array(44 + bytes.length);
  const view = new DataView(wav.buffer);
  const text = (at, value) => { for (let i = 0; i < value.length; i++) wav[at + i] = value.charCodeAt(i); };
  text(0, 'RIFF'); view.setUint32(4, 36 + bytes.length, true); text(8, 'WAVE'); text(12, 'fmt ');
  view.setUint32(16, 16, true); view.setUint16(20, 1, true); view.setUint16(22, 1, true);
  view.setUint32(24, rate, true); view.setUint32(28, rate * 2, true); view.setUint16(32, 2, true); view.setUint16(34, 16, true);
  text(36, 'data'); view.setUint32(40, bytes.length, true);
  wav.set(bytes, 44);
  return wav;
}

function ttsDb() {
  return new Promise((resolve, reject) => {
    const req = indexedDB.open('aiyori-tts', 1);
    req.onupgradeneeded = () => req.result.createObjectStore('audio', { keyPath: 'key' });
    req.onsuccess = () => resolve(req.result);
    req.onerror = () => reject(req.error);
  });
}
async function ttsStore(mode, fn) {
  const db = await ttsDb();
  try {
    return await new Promise((resolve, reject) => {
      const tx = db.transaction('audio', mode);
      const out = fn(tx.objectStore('audio'));
      tx.oncomplete = () => resolve(out && out.result);
      tx.onerror = tx.onabort = () => reject(tx.error);
    });
  } finally { db.close(); }
}

// remove os menos usados até caber nos limites
async function ttsPrune() {
  const all = await ttsStore('readonly', (s) => s.getAll());
  all.sort((a, b) => b.used - a.used);
  let bytes = 0;
  const drop = all.filter((item, i) => { bytes += item.wav.length; return i >= TTS_CACHE_ITEMS || bytes > TTS_CACHE_BYTES; });
  if (drop.length) await ttsStore('readwrite', (s) => { drop.forEach((item) => s.delete(item.key)); });
}

async function ttsClear() {
  const count = await ttsStore('readonly', (s) => s.count());
  await ttsStore('readwrite', (s) => { s.clear(); });
  return count || 0;
}

async function ttsRequest(model, voice, text, apiKey) {
  // os modelos 3.8 usam voiceConfig.voice; os anteriores, prebuiltVoiceConfig.voiceName
  const voiceConfig = model.startsWith('gemini-3.8') ? { voice } : { prebuiltVoiceConfig: { voiceName: voice } };
  const body = {
    contents: [{ role: 'user', parts: [{ text }] }],
    generationConfig: { responseModalities: ['AUDIO'], speechConfig: { voiceConfig } },
  };
  const j = await postJson(`https://generativelanguage.googleapis.com/v1beta/models/${model}:generateContent`, body, { 'x-goog-api-key': apiKey }, 30000, model);
  const parts = (((j.candidates || [])[0] || {}).content || {}).parts || [];
  const data = (parts.find((p) => p.inlineData && p.inlineData.data) || {}).inlineData;
  if (!data) throw aiErr('tts_failed');
  return toWav(Uint8Array.from(atob(data.data), (c) => c.charCodeAt(0)), data.mimeType);
}

async function ttsSynthesize(rawText, rawVoice) {
  const text = String(rawText || '').replace(/\s+/g, ' ').trim().slice(0, TTS_MAX_CHARS);
  const voice = /^[A-Za-z]{2,30}$/.test(rawVoice || '') ? rawVoice : 'Kore';
  if (!text) throw aiErr('tts_failed');
  const key = `${voice}\u0001${text}`;
  const hit = await ttsStore('readonly', (s) => s.get(key)).catch(() => null);
  if (hit) {
    ttsStore('readwrite', (s) => { s.put({ ...hit, used: Date.now() }); }).catch(() => {});
    return { audio: bytesToBase64(hit.wav), cached: true };
  }
  const apiKey = String(((await getSettings()).llmKeys || {}).gemini || '').trim();
  if (!apiKey) throw aiErr('tts_no_key');
  if (Date.now() < ttsCooldownUntil) throw aiErr('tts_rate');
  let last = aiErr('tts_failed');
  for (const model of TTS_MODELS) {
    try {
      const wav = await ttsRequest(model, voice, text, apiKey);
      await ttsStore('readwrite', (s) => { s.put({ key, wav, used: Date.now() }); }).then(ttsPrune).catch(() => {});
      return { audio: bytesToBase64(wav), cached: false };
    } catch (e) {
      if (e.status === 429) { ttsCooldownUntil = Date.now() + 60000; throw aiErr('tts_rate'); }
      if (e.network || e.status === 408) throw aiErr('tts_network');
      if (e.status === 401 || e.status === 403) throw aiErr('tts_no_key');
      last = aiErr('tts_failed'); // modelo indisponível/recusado: tenta o próximo
    }
  }
  throw last;
}

// Textos da interface do player/popup (locales/<lang>.json) com reserva em pt-BR
const localeCache = {};
async function loadLocaleFile(lang) {
  if (!localeCache[lang]) {
    try {
      const r = await fetch(chrome.runtime.getURL(`locales/${lang}.json`));
      localeCache[lang] = r.ok ? await r.json() : {};
    } catch (_) { localeCache[lang] = {}; }
  }
  return localeCache[lang];
}

// Ping ao App pedido pelo popup (`quick`): não pode segurar a interface
const QUICK_MS = 250; // ping rápido do App (popup/fase 2): nunca segura a interface

// Apoio: config do App (support_config.json) → arquivo empacotado na extensão
async function supportConfig(quick) {
  try { return await desktopFetch('/support', {}, quick ? QUICK_MS : 4000); } catch (_) { /* app fechado */ }
  try {
    const r = await fetch(chrome.runtime.getURL('support_config.json'));
    if (r.ok) return await r.json();
  } catch (_) { /* ignora */ }
  return {};
}

// App Desktop fechado (conexão recusada): chamadas automáticas (prefs, apoio, glossários) ficam 2 min sem tocar
// no 127.0.0.1. /health e ações do usuário (force) sempre tentam de novo.
let desktopDownUntil = 0;
async function desktopFetch(path, options = {}, timeoutMs = 240000) {
  const force = path === '/health' || (options.method && options.method !== 'GET') || options.force;
  if (!force && Date.now() < desktopDownUntil) throw aiErr('no_connection', { network: true, detail: 'desktop down (cached)' });
  const ctrl = new AbortController();
  const timer = setTimeout(() => ctrl.abort(), timeoutMs);
  try {
    // token opcional (config.json do app -> bridge.token); sem ele a ponte continua zero-configuração
    const token = String((await getSettings()).desktopToken || '').trim();
    const headers = { ...(options.headers || {}), ...(token ? { 'X-Aiyori-Token': token } : {}) };
    const { force: _f, ...fetchOpts } = options;
    let resp;
    try {
      resp = await fetch((await desktopUrl()) + path, { ...fetchOpts, headers, signal: ctrl.signal });
    } catch (e) {
      if (e && e.name !== 'AbortError') desktopDownUntil = Date.now() + 120000;
      throw e;
    }
    desktopDownUntil = 0;
    if (!resp.ok) {
      const txt = await resp.text();
      let apiCode = '';
      try { const d = JSON.parse(txt).detail; apiCode = (d && d.code) || ''; } catch (_) { /* ignora */ }
      throw aiErr('http', { detail: `HTTP ${resp.status}: ${txt.slice(0, 300)}`, apiCode });
    }
    return await resp.json();
  } finally {
    clearTimeout(timer);
  }
}

// =====================================================================================
// Glossário por obra — 100% sob demanda (só roda quando o usuário clica em "Gerar" no popup).
// App Desktop aberto → POST /glossary/generate (salva em glossarios/); senão modo standalone (celular/sem app):
// APIs públicas sem chave (AniList / TVMaze / Wikipedia, 4 s) + 1 chamada de IA → chrome.storage.local ("obra:<slug>").
// Mantido em sincronia com app/glossary_generator.py.
// =====================================================================================
const GLOSSARY_MAX = 35;
const PRONOUNS = new Set(['she/her', 'he/him', 'they/them']);
const SITE_RE = /\s*[|\-–—:]\s*(?:netflix|youtube|crunchyroll|prime video|amazon(?:\.[a-z.]+)?|primevideo|assistir|watch)\s*$/i;
const PREFIX_RE = /^\s*(?:\(\d+\)\s*)?(?:(?:amazon\.[a-z.]+|prime video)\s*:\s*)?(?:watch|assistir(?:\s+a)?|ver|regarder|ansehen)\s+(?:on\s+\w+\s*:?\s*)?/i;
const TRAIL_WATCH_RE = /\s+(?:online|on\s+(?:crunchyroll|netflix|prime video|amazon)|no\s+(?:crunchyroll|netflix|prime video)|dublado|legendado|sub(?:bed)?|dub(?:bed)?)\b.*$/i;
const EPISODE_RE = /[\s,:\-–—|(\[]*(?:\b[sS]\d{1,2}\s*[:.\-]?\s*[eE]\d{1,3}\b|\b[tT]\d{1,2}\s*[:.\-]?\s*[eE]\d{1,3}\b|\b(?:ep(?:isode|isódio|\.)?|episódio|folge|épisode|episodio)\s*\.?\s*\d+\b|\b[eE]\d{1,3}\b|\b(?:season|temporada|staffel|saison|stagione)\s*\d+\b|\b(?:cap(?:ítulo|\.)?|chapter)\s*\d+\b).*$/i;

function cleanTitle(raw) {
  let t = String(raw || '').replace(/\s+/g, ' ').trim();
  for (let i = 0; i < 3; i++) {
    const t2 = t.replace(SITE_RE, '').trim();
    if (t2 === t) break;
    t = t2;
  }
  t = t.replace(/^\s*(?:amazon\.[a-z.]+|prime video)\s*:\s*/i, '').replace(/^\(\d+\)\s*/, '').replace(PREFIX_RE, '').replace(EPISODE_RE, '').replace(TRAIL_WATCH_RE, '').replace(SITE_RE, '');
  return t.replace(/^[\s\-–—|:·,.]+|[\s\-–—|:·,.]+$/g, '').slice(0, 120).trim();
}

function obraSlug(title) {
  const base = String(title || '').toLowerCase().replace(/[^\p{L}\p{N}_\s-]/gu, '').trim().replace(/[\s_-]+/g, '-').slice(0, 60).replace(/^-+|-+$/g, '');
  return 'obra-' + (base || 'obra');
}
const SLUG_OK = /^[\p{L}\p{N}_-]+$/u;

async function httpJson(url, body) {
  const ctrl = new AbortController();
  const timer = setTimeout(() => ctrl.abort(), 4000);
  try {
    const r = await fetch(url, {
      method: body ? 'POST' : 'GET', credentials: 'omit', signal: ctrl.signal,
      headers: { Accept: 'application/json', ...(body ? { 'Content-Type': 'application/json' } : {}) },
      body: body ? JSON.stringify(body) : undefined,
    });
    return r.ok ? await r.json() : null;
  } catch (_) { return null; } finally { clearTimeout(timer); }
}

const plain = (html, n = 400) => String(html || '').replace(/<[^>]+>/g, ' ').replace(/\s+/g, ' ').trim().slice(0, n);
const ANILIST_Q = 'query($s:String){Media(search:$s,type:ANIME){title{romaji english native} description(asHtml:false) characters(sort:ROLE,perPage:20){edges{role node{name{full native} gender}}}}}';

async function fetchAnilist(title) {
  const media = ((await httpJson('https://graphql.anilist.co', { query: ANILIST_Q, variables: { s: title } }) || {}).data || {}).Media;
  if (!media) return null;
  const t = media.title || {};
  const characters = (((media.characters || {}).edges) || []).slice(0, 20)
    .filter((e) => e.node && e.node.name && e.node.name.full)
    .map((e) => ({ name: e.node.name.full, native: e.node.name.native || '', gender: e.node.gender || '', role: e.role || '' }));
  return { source: 'anilist', title: t.english || t.romaji || '', native: t.native || '', summary: plain(media.description), characters };
}

async function fetchTvmaze(title) {
  const d = await httpJson('https://api.tvmaze.com/singlesearch/shows?q=' + encodeURIComponent(title) + '&embed=cast');
  if (!d || !d.name) return null;
  const characters = (((d._embedded || {}).cast) || []).slice(0, 20).filter((c) => c.character && c.character.name)
    .map((c) => ({ name: c.character.name, native: '', gender: (c.person && c.person.gender) || '', role: '' }));
  return { source: 'tvmaze', title: d.name, native: '', summary: plain(d.summary), characters };
}

async function fetchWikipedia(title) {
  const d = await httpJson('https://en.wikipedia.org/api/rest_v1/page/summary/' + encodeURIComponent(title.replace(/ /g, '_')));
  if (!d || !d.extract || d.type === 'disambiguation') return null;
  return { source: 'wikipedia', title: d.title || '', native: '', summary: plain(d.extract), characters: [] };
}

async function collectContext(title, category) {
  const order = { anime: [fetchAnilist, fetchWikipedia], series: [fetchTvmaze, fetchWikipedia], general: [fetchWikipedia] }[category]
    || [fetchAnilist, fetchTvmaze, fetchWikipedia];
  const found = [];
  for (const fn of order) {
    const r = await fn(title).catch(() => null);
    if (r) { found.push(r); if (r.characters.length || fn === fetchWikipedia) break; }
  }
  return found;
}

function glossarySystemPrompt(target) {
  return `You build a SHORT subtitle-translation glossary for one work (movie, series, anime, game, channel...).
Target language of the subtitles: ${promptName(target)}.
Reply ONLY with a JSON object: {"termos": {"<original term>": "<fixed form in the target language>"}}.
RULES:
1. At most ${GLOSSARY_MAX} entries in total. Short keys and values (no explanations).
2. Character names, factions, places, techniques/spells, and recurring in-universe terms: keep the name as is ("Name": "Name") unless the target language has an established translation.
3. For up to 8 main characters whose gender is known, add a pronoun hint entry: "@Name": "she/her" or "he/him" or "they/them" (it counts toward the ${GLOSSARY_MAX}).
4. Use the provided subtitle terms only if they are really names/terms of the work. Skip common words.
5. ABSOLUTELY NO SPOILERS: no plot twists, deaths, betrayals, endings or future events anywhere. The synopsis is only to identify names and terms.
6. Output nothing but the JSON object.`;
}

function sanitizeTerms(raw, limit = GLOSSARY_MAX) {
  if (raw && typeof raw === 'object' && raw.termos && typeof raw.termos === 'object') raw = raw.termos;
  if (!raw || typeof raw !== 'object' || Array.isArray(raw)) return {};
  const out = {}, seen = new Set();
  for (const [k0, v0] of Object.entries(raw)) {
    if (typeof k0 !== 'string' || typeof v0 !== 'string') continue;
    const k = k0.trim(), v = v0.trim();
    if (!k || !v || k.length > 60 || v.length > 80 || /[\x00-\x1f\x7f]/.test(k + v)) continue;
    if (k.startsWith('@') && !PRONOUNS.has(v.toLowerCase())) continue;
    if (seen.has(k.toLowerCase())) continue;
    seen.add(k.toLowerCase());
    out[k] = v;
    if (Object.keys(out).length >= limit) break;
  }
  return out;
}

async function generateStandalone({ title, category, target, terms }) {
  const s = await getSettings();
  const chain = llmChain(s);
  if (!chain.length) throw aiErr('not_configured', { notConfigured: true });
  const contexts = await collectContext(title, category);
  const messages = [
    { role: 'system', content: glossarySystemPrompt(target) },
    { role: 'user', content: JSON.stringify({
      work: title,
      sources: contexts.map((c) => ({ source: c.source, title: c.title, native: c.native, summary: c.summary.slice(0, 350), characters: c.characters })),
      terms_from_subtitles: (terms || []).slice(0, GLOSSARY_MAX),
    }) },
  ];
  const parse = (content) => {
    const text = String(content || '').trim().replace(/^```(?:json)?\s*|\s*```$/gi, '');
    const a = text.indexOf('{'), b = text.lastIndexOf('}');
    if (a < 0 || b <= a) throw aiErr('ai_no_json', { blocked: true });
    const t = sanitizeTerms(JSON.parse(escapeRawControlChars(text.slice(a, b + 1))));
    if (!Object.keys(t).length) throw aiErr('ai_no_json', { blocked: true });
    return t;
  };
  let last = null;
  for (const cfg of chain) {
    try {
      const { result } = await runModels(cfg, messages, 1600, parse);
      const slug = obraSlug(title);
      if (!SLUG_OK.test(slug)) throw aiErr('gen_failed');
      await chrome.storage.local.set({ ['obra:' + slug]: { nome: title, termos: result, created: Date.now() } });
      return { slug: 'local:' + slug, name: title, count: Object.keys(result).length, where: 'local', sources: contexts.map((c) => c.source) };
    } catch (e) { last = e; }
  }
  throw aiErr('gen_failed', { detail: last && last.message });
}

async function generateGlossary(p) {
  const title = cleanTitle(p.title) || String(p.title || '').trim();
  if (!title) throw aiErr('gen_no_title');
  const category = ['auto', 'anime', 'series', 'general'].includes(p.category) ? p.category : 'auto';
  const target = normLang(p.target) || 'pt-BR';
  const terms = (Array.isArray(p.terms) ? p.terms : []).filter((x) => typeof x === 'string').slice(0, GLOSSARY_MAX);
  let desktopErr = null;
  try {
    const j = await desktopFetch('/glossary/generate', {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ title, category, target, local_terms: terms }),
    }, 90000);
    return { ...j, where: 'desktop' };
  } catch (e) { desktopErr = e; }
  if (llmChain(await getSettings()).length) return generateStandalone({ title, category, target, terms });
  throw desktopErr && desktopErr.apiCode ? aiErr(desktopErr.apiCode) : aiErr('not_configured', { notConfigured: true });
}

async function listLocalGlossaries() {
  const all = await chrome.storage.local.get(null);
  return Object.entries(all).filter(([k, v]) => k.startsWith('obra:') && v && v.termos)
    .map(([k, v]) => ({ slug: 'local:' + k.slice(5), name: v.nome || k.slice(5), created: v.created || 0 }))
    .sort((a, b) => b.created - a.created);
}

// =====================================================================================
// Captura de legendas na camada de rede (pega também o que o Web Worker do JASSUB baixa)
// + ponte entre frames (topo www.crunchyroll.com ↔ iframe do player).
// =====================================================================================
const SUB_URL_RE = /\.(ass|ssa|vtt|srt|ttml2?|dfxp)(\?|$|#)/i; // .ttml2/.dfxp = Prime Video
const YT_TIMEDTEXT_RE = /\/api\/timedtext/; // YouTube (json3 / srv3 / vtt)
const NETFLIX_HOST_RE = /(^|\.)nflxvideo\.net$/i; // Netflix: TTML sem extensão no caminho
const SUB_CT_RE = /xml|ttml|dfxp|text\/vtt|text\/plain/i;
const MAX_SUBS_PER_TAB = 60; // segmentos HLS de vários idiomas (TED etc.) não podem expulsar o arquivo completo
const processedUrls = new Map(); // "tabId|url" -> timestamp

function looksLikeSubtitle(text) {
  if (typeof text !== 'string' || !text) return false;
  const head = text.slice(0, 5000);
  return /\[Script Info\]|\[V4\+? Styles\]|^Dialogue:|WEBVTT/m.test(head) ||
    (/^\s*\{/.test(head) && /"events"\s*:/.test(head)) || // YouTube json3
    /<timedtext[\s>]|<transcript[\s>]/.test(head) || // YouTube srv1/srv2/srv3
    /<tt[\s>]|http:\/\/www\.w3\.org\/ns\/ttml/.test(head) || // TTML / DFXP (Netflix, Prime Video)
    /^\s*\d+\s*\r?\n\s*\d{1,2}:\d{2}:\d{2}[,.]\d{1,3}\s*-->/.test(head.replace(/^﻿/, ''));
}

function langFromUrl(url) {
  try {
    const u = new URL(url);
    if (YT_TIMEDTEXT_RE.test(u.pathname)) return u.searchParams.get('tlang') || u.searchParams.get('lang') || '';
  } catch (_) { /* segue */ }
  const m = String(url).match(/(?:^|[\/_.\-=])((?:pt|en|es|ja|fr|de|it|ru|ar)(?:[-_][A-Za-z0-9]{2,3})?)(?=[\/_.\-&?]|$)/);
  if (m) return m[1].replace('_', '-');
  // pasta idioma+região colados (Crunchyroll: /subtitles/ptbr/, /enus/, /jajp/)
  const g = String(url).match(/\/(pt|en|es|ja|fr|de|it|ko|zh|ru|ar)(br|pt|us|gb|es|la|mx|jp|kr|cn|tw|hk|fr|de|it|ru|me|sa)\//);
  return g ? `${g[1]}-${g[2].toUpperCase()}` : '';
}

async function getTabSubs(tabId) {
  const key = 'subs:' + tabId;
  const r = await chrome.storage.session.get(key);
  return r[key] || [];
}

// Guarda a legenda no estado da aba e envia para TODOS os frames dela.
async function storeAndBroadcast(tabId, sub) {
  if (tabId == null || tabId < 0 || !sub || !looksLikeSubtitle(sub.body)) return false;
  const key = 'subs:' + tabId;
  const list = (await getTabSubs(tabId)).filter((s) => s.url !== sub.url);
  // vk = vídeo (URL da aba) em que a legenda foi capturada: GET_CAPTURED_SUBTITLE só devolve as do vídeo atual
  let vk = '';
  try { vk = videoKey((await chrome.tabs.get(tabId)).url).key; } catch (_) { /* aba sem URL legível */ }
  const entry = { url: sub.url, body: sub.body, lang: sub.lang || langFromUrl(sub.url), source: sub.source || '', ts: Date.now(), vk };
  list.push(entry);
  const isSeg = (x) => /X-TIMESTAMP-MAP/i.test(x.body.slice(0, 400)) || /[?&](segment|seg|sq|part|chunk|frag)=-?\d+/i.test(x.url);
  while (list.length > MAX_SUBS_PER_TAB) {
    const i = list.findIndex(isSeg); // descarta primeiro o segmento mais antigo
    list.splice(i >= 0 && i < list.length - 1 ? i : 0, 1);
  }
  try {
    await chrome.storage.session.set({ [key]: list });
  } catch (e) {
    console.warn('[Aiyori] storage.session cheio, mantendo só a última legenda:', e.message);
    await chrome.storage.session.set({ [key]: [entry] }).catch(() => {});
  }
  chrome.tabs.sendMessage(tabId, { type: 'SUBTITLE_CAPTURED', ...entry }).catch(() => {});
  return true;
}

chrome.webRequest.onCompleted.addListener(
  async (details) => {
    // tabId -1 = requisições do próprio service worker (inclui o fetch abaixo) → evita loop
    if (details.tabId < 0) return;
    if (details.statusCode && (details.statusCode < 200 || details.statusCode >= 300)) return;
    let pathname, hostname;
    try { ({ pathname, hostname } = new URL(details.url)); } catch (_) { return; }
    const ct = ((details.responseHeaders || []).find((h) => /^content-type$/i.test(h.name)) || {}).value || '';
    const isNetflixText = NETFLIX_HOST_RE.test(hostname) && SUB_CT_RE.test(ct) && !/video|audio/i.test(ct);
    if (!SUB_URL_RE.test(pathname) && !YT_TIMEDTEXT_RE.test(pathname) && !isNetflixText) return;
    // dedupe por aba + URL só numa janela curta: após F5 a mesma URL assinada é baixada de novo e
    // precisa ser recapturada (o estado da aba foi limpo)
    const dedupeKey = details.tabId + '|' + details.url;
    const last = processedUrls.get(dedupeKey);
    if (last && Date.now() - last < 10000) return;
    processedUrls.set(dedupeKey, Date.now());
    if (processedUrls.size > 2000) processedUrls.clear();
    try {
      const resp = await fetch(details.url, { credentials: 'include' });
      if (!resp.ok) return;
      const body = await resp.text();
      const ok = await storeAndBroadcast(details.tabId, { url: details.url, body, source: 'webRequest' });
      if (ok) console.log('[Aiyori] legenda capturada via rede:', pathname);
    } catch (e) {
      console.warn('[Aiyori] falha ao baixar legenda capturada:', details.url, e.message);
    }
  },
  { urls: ['<all_urls>'] },
  ['responseHeaders']
);

// troca de vídeo (inclusive navegação SPA) → descarta legendas do vídeo anterior
const lastPathByTab = new Map();
function videoKey(url) {
  const u = new URL(url);
  const v = /youtube/.test(u.hostname) ? u.searchParams.get('v') || '' : '';
  return { key: u.origin + u.pathname + (v ? '?v=' + v : ''), v };
}
chrome.tabs.onUpdated.addListener(async (tabId, info) => {
  if (!info.url) return;
  let vk;
  try { vk = videoKey(info.url); } catch (_) { return; }
  const prev = lastPathByTab.get(tabId);
  lastPathByTab.set(tabId, vk.key);
  if (!prev || prev === vk.key) return; // mudanças só de #hash/?query não trocam o vídeo
  if (vk.v) {
    // YouTube (SPA): mantém só a legenda do novo vídeo, se ela já tiver chegado
    const list = (await getTabSubs(tabId)).filter((s) => s.url.includes('v=' + vk.v));
    chrome.storage.session.set({ ['subs:' + tabId]: list }).catch(() => {});
  } else {
    chrome.storage.session.remove('subs:' + tabId).catch(() => {});
  }
});
chrome.tabs.onRemoved.addListener((tabId) => {
  lastPathByTab.delete(tabId);
  chrome.storage.session.remove('subs:' + tabId).catch(() => {});
});

// =====================================================================================
// Preferências sincronizadas com o config.json do App Desktop (GET/POST /prefs):
//   hide_native_subtitles (Ocultar legenda nativa) · student_invert_subtitles (Original como legenda principal)
// Cada uma tem seu carimbo *_ts; vence quem mudou por último. App fechado = segue só local.
// =====================================================================================
const SYNCED_PREFS = [
  { key: 'hide_native_subtitles', ts: 'hide_native_ts', def: true, legacy: 'hideNativeSubs' },
  { key: 'student_invert_subtitles', ts: 'student_invert_ts', def: true },
  { key: 'study_lang', ts: 'study_ts', def: 'original', str: true },
];

async function syncPrefs(quick) {
  const r = await chrome.storage.local.get('settings');
  const st = r.settings || {};
  const local = {};
  for (const p of SYNCED_PREFS) {
    let v = st[p.key];
    if (v === undefined && p.legacy) v = st[p.legacy];
    local[p.key] = { value: v === undefined ? p.def : (p.str ? String(v) : !!v), ts: Number(st[p.ts]) || 0 };
  }
  const out = { ok: false, changed: false };
  for (const p of SYNCED_PREFS) out[p.key] = local[p.key].value;
  let app;
  try { app = await desktopFetch('/prefs', {}, quick ? QUICK_MS : 3000); } catch (_) { return out; }
  out.ok = true;
  const next = { ...st };
  const push = {};
  for (const p of SYNCED_PREFS) {
    const appTs = Number(app[p.ts]) || 0;
    const appVal = app[p.key] === undefined ? p.def : (p.str ? String(app[p.key]) : !!app[p.key]);
    if (appTs > local[p.key].ts && appVal !== local[p.key].value) {
      next[p.key] = appVal;
      next[p.ts] = appTs;
      out[p.key] = appVal;
      out.changed = true;
    } else if (local[p.key].ts > appTs) {
      push[p.key] = local[p.key].value;
      push[p.ts] = local[p.key].ts;
    }
  }
  if (out.changed) {
    delete next.hideNativeSubs;
    await chrome.storage.local.set({ settings: next }); // todas as abas aplicam via storage.onChanged
  }
  if (Object.keys(push).length) {
    try {
      await desktopFetch('/prefs', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(push) }, 3000);
    } catch (_) { /* app fechado */ }
  }
  return out;
}
syncPrefs().catch(() => {});

// Uma única vez: quem usava o antigo padrão de legenda (Arial) passa para a Google Sans; escolhas posteriores valem
async function migrateSubtitleFont() {
  const r = await chrome.storage.local.get(['settings', 'fontDefaultV2']);
  if (r.fontDefaultV2) return;
  const patch = { fontDefaultV2: true };
  if (r.settings && r.settings.fontFamily === 'Arial, Helvetica, sans-serif') {
    patch.settings = { ...r.settings, fontFamily: "'AySans', 'Segoe UI', sans-serif" };
  }
  await chrome.storage.local.set(patch);
}
migrateSubtitleFont().catch(() => {});

chrome.runtime.onMessage.addListener((msg, sender, sendResponse) => {
  if (!msg || typeof msg.type !== 'string') return false;

  if (msg.type === 'ta:syncPrefs') {
    syncPrefs(!!msg.quick).then(sendResponse, () => sendResponse({ ok: false, changed: false }));
    return true;
  }

  // Um frame (ex.: o topo) capturou legenda pelo interceptor → repassa para todos os frames da aba
  if (msg.type === 'ANIME_SUB_CAPTURED') {
    const tabId = sender.tab && sender.tab.id;
    getTabSubs(tabId).then((list) => {
      if (list.some((s) => s.url === msg.url && s.body.length === String(msg.body || '').length)) {
        sendResponse({ ok: true, duplicate: true });
        return;
      }
      storeAndBroadcast(tabId, { url: msg.url, body: msg.body, lang: msg.lang, source: msg.source || 'frame' })
        .then((ok) => sendResponse({ ok }));
    });
    return true;
  }

  // Qualquer frame pode pedir o que já foi capturado para a sua aba
  if (msg.type === 'GET_CAPTURED_SUBTITLE') {
    const tabId = sender.tab && sender.tab.id;
    let cur = '';
    try { cur = videoKey(sender.tab.url).key; } catch (_) { /* ignora */ }
    getTabSubs(tabId).then((all) => {
      const list = all.filter((s) => !cur || !s.vk || s.vk === cur); // nunca devolve legenda de outro episódio
      sendResponse({ subtitle: list[list.length - 1] || null, all: list });
    });
    return true;
  }

  // content.js trocou de vídeo (resetVideoSession): esquece as legendas da aba anteriores à troca
  if (msg.type === 'ta:resetTabSubs') {
    const tabId = sender.tab && sender.tab.id;
    if (tabId == null) return false;
    let cur = '';
    try { cur = videoKey(sender.tab.url).key; } catch (_) { /* ignora */ }
    getTabSubs(tabId).then((all) => {
      const since = Number(msg.since) || Date.now();
      const keep = all.filter((s) => (msg.keepYt ? s.url.includes('v=' + msg.keepYt) : (s.ts >= since || (cur && s.vk === cur))));
      return chrome.storage.session.set({ ['subs:' + tabId]: keep });
    }).then(() => sendResponse({ ok: true })).catch(() => sendResponse({ ok: false }));
    return true;
  }

  if (msg.type === 'ta:locale') {
    const lang = normLang(msg.lang) || 'pt-BR';
    Promise.all([loadLocaleFile(lang), loadLocaleFile('pt-BR')])
      .then(([strings, fallback]) => sendResponse({ ok: true, lang, strings, fallback }))
      .catch((e) => sendResponse({ ok: false, error: e.message, code: e.code || '' }));
    return true;
  }

  if (msg.type === 'ta:explain') {
    explain(msg.payload || {})
      .then((result) => sendResponse({ ok: true, result }))
      .catch((e) => sendResponse({ ok: false, error: e.message, code: e.code || '', status: e.status || null, network: !!e.network }));
    return true;
  }

  if (msg.type === 'ta:vocabSave') {
    vocabSave(msg.item || {}, (sender.tab && sender.tab.title) || '')
      .then((r) => sendResponse(r))
      .catch((e) => sendResponse({ ok: false, error: e.message, code: e.code || '' }));
    return true;
  }

  if (msg.type === 'ta:tts') {
    ttsSynthesize(msg.text, msg.voice)
      .then((r) => sendResponse({ ok: true, ...r }))
      .catch((e) => sendResponse({ ok: false, error: e.message, code: e.code || 'tts_failed' }));
    return true;
  }

  if (msg.type === 'ta:ttsClear') {
    ttsClear().then((n) => sendResponse({ ok: true, count: n })).catch((e) => sendResponse({ ok: false, error: e.message }));
    return true;
  }

  if (msg.type === 'ta:cardsMigrate') {
    cardStore().load()
      .then((d) => sendResponse({ ok: true, count: d.cards.length }))
      .catch((e) => sendResponse({ ok: false, error: e.message }));
    return true;
  }

  if (msg.type === 'ta:support') {
    supportConfig(!!msg.quick).then((support) => sendResponse({ ok: true, support })).catch(() => sendResponse({ ok: true, support: {} }));
    return true;
  }

  // <track src> de players HTML5. Só mesma origem do frame, URL de legenda/timedtext ou CDN de legenda;
  // cookies apenas na mesma origem; o retorno precisa parecer legenda (looksLikeSubtitle).
  if (msg.type === 'ta:fetchText') {
    (async () => {
      let target, frame;
      try { target = new URL(msg.url); frame = new URL(sender.url || (sender.tab && sender.tab.url) || ''); } catch (_) { throw aiErr('forbidden_url'); }
      if (!/^https?:$/.test(target.protocol)) throw aiErr('forbidden_url');
      const sameOrigin = target.origin === frame.origin;
      const subtitleLike = SUB_URL_RE.test(target.pathname) || YT_TIMEDTEXT_RE.test(target.pathname) || NETFLIX_HOST_RE.test(target.hostname);
      if (!sameOrigin && !subtitleLike) throw aiErr('forbidden_url');
      const r = await fetch(target.href, { credentials: sameOrigin ? 'include' : 'omit' });
      if (!r.ok) throw aiErr('http', { detail: 'HTTP ' + r.status });
      const text = await r.text();
      if (text.length > 8 * 1024 * 1024) throw aiErr('file_too_big');
      if (!looksLikeSubtitle(text)) throw aiErr('not_subtitle');
      return text;
    })()
      .then((text) => sendResponse({ ok: true, text }))
      .catch((e) => sendResponse({ ok: false, error: e.message, code: e.code || '' }));
    return true;
  }

  if (msg.type === 'ta:llmTranslate') {
    llmTranslate(msg.payload)
      .then((r) => sendResponse({ ok: true, ...r }))
      .catch((e) => sendResponse({
        ok: false, error: e.message, code: e.code || '', status: e.status || null, network: !!e.network, notConfigured: !!e.notConfigured,
      }));
    return true;
  }

  // "Testar IA" usa exatamente o mesmo llmTranslate (mesmo endpoint, payload e tratamento de erro) do botão do player
  if (msg.type === 'ta:llmTest') {
    getSettings().then((st) => llmTranslate({ lines: ["You gotta be kidding me!", "Whatever. I'm outta here."], source: 'en', target: normLang(st.targetLang) || 'pt-BR' }))
      .then((r) => sendResponse({ ok: true, sample: r.translations.join(' | '), provider: r.provider, model: r.model }))
      .catch((e) => sendResponse({
        ok: false, error: e.message, code: e.code || '', status: e.status || null, network: !!e.network, notConfigured: !!e.notConfigured,
      }));
    return true;
  }

  if (msg.type === 'ta:desktopTranslate') {
    desktopFetch('/translate', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(msg.payload),
    })
      .then((j) => sendResponse({ ok: true, translations: j.translations }))
      .catch((e) =>
        sendResponse({
          ok: false,
          error: e.message, code: e.code === 'http' ? 'http' : 'desktop_unavailable',
        })
      );
    return true;
  }

  // Vídeo inteiro (legenda capturada) → App Desktop → IA (Gemini/Groq) + glossário → falas prontas
  if (msg.type === 'ta:desktopEpisode') {
    desktopFetch('/translate-episode', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(msg.payload),
    }, 300000)
      .then((j) => sendResponse({ ok: true, cues: j.cues, vtt: j.vtt, engine: j.engine }))
      .catch((e) => sendResponse({ ok: false, error: e.message, code: e.code || '' }));
    return true;
  }

  if (msg.type === 'ta:desktopHealth') {
    // timeoutMs opcional (150–5000 ms): o popup pinga com 250 ms, a cadeia de fallback com 1 s
    const ms = Math.min(5000, Math.max(150, Number(msg.timeoutMs) || 5000));
    desktopFetch('/health', {}, ms)
      .then(async (j) => {
        // confere se quem respondeu é mesmo o Aiyori (e não outro app na mesma porta)
        if (!j || !Array.isArray(j.pairs)) throw aiErr('other_program', { detail: await desktopUrl() });
        sendResponse({ ok: true, info: j, url: await desktopUrl() });
      })
      .catch(async (e) => sendResponse({ ok: false, error: e.message, url: await desktopUrl() }));
    return true;
  }

  // Glossário por obra (sempre iniciado por clique do usuário no popup)
  if (msg.type === 'ta:glossaryGenerate') {
    generateGlossary(msg.payload || {})
      .then((r) => sendResponse({ ok: true, ...r }))
      .catch((e) => sendResponse({ ok: false, error: e.message, code: e.code || '' }));
    return true;
  }
  if (msg.type === 'ta:glossaryList') {
    listLocalGlossaries().then((list) => sendResponse({ ok: true, glossaries: list })).catch(() => sendResponse({ ok: true, glossaries: [] }));
    return true;
  }
  if (msg.type === 'ta:glossaryDelete') {
    (async () => {
      const slug = String(msg.slug || '');
      if (slug.startsWith('local:')) {
        const id = slug.slice(6);
        if (!id.startsWith('obra-') || !SLUG_OK.test(id)) throw aiErr('forbidden_url');
        await chrome.storage.local.remove('obra:' + id);
      } else {
        await desktopFetch('/glossary/' + encodeURIComponent(slug), { method: 'DELETE' }, 8000);
      }
    })().then(() => sendResponse({ ok: true })).catch((e) => sendResponse({ ok: false, error: e.message, code: e.code || '' }));
    return true;
  }
  // "Reutilizar glossário da obra" (opt-in): só PROCURA um glossário que o usuário já gerou e salvou; nunca gera
  if (msg.type === 'ta:obraFind') {
    (async () => {
      const title = cleanTitle(msg.raw);
      if (!title) return { title: '', found: '' };
      const slug = obraSlug(title);
      const local = await chrome.storage.local.get('obra:' + slug);
      if (local['obra:' + slug]) return { title, found: 'local:' + slug };
      try {
        const j = await desktopFetch('/glossaries', {}, 1500);
        if ((j.glossaries || []).some((g) => g.slug === slug)) return { title, found: slug };
      } catch (_) { /* app fechado */ }
      return { title, found: '' };
    })().then(sendResponse).catch(() => sendResponse({ title: '', found: '' }));
    return true;
  }
  if (msg.type === 'ta:cleanTitle') {
    sendResponse({ title: cleanTitle(msg.raw) });
    return false;
  }
  if (msg.type === 'ta:desktopGlossaries') {
    desktopFetch('/glossaries', {}, msg.quick ? QUICK_MS : 5000)
      .then((j) => sendResponse({ ok: true, glossaries: j.glossaries || [] }))
      .catch((e) => sendResponse({ ok: false, error: e.message, code: e.code || '' }));
    return true;
  }

  if (msg.type === 'ta:desktopGlossary') {
    desktopFetch('/glossary/' + encodeURIComponent(msg.slug), {}, 1500)
      .then((j) => sendResponse({ ok: true, terms: j.terms || {} }))
      .catch((e) => sendResponse({ ok: false, error: e.message, code: e.code || '' }));
    return true;
  }

  return false;
});

// Primeira execução: abre a página de boas-vindas uma única vez (idioma + chave grátis + teste de conexão)
chrome.runtime.onInstalled.addListener((details) => {
  if (details.reason === 'install') chrome.tabs.create({ url: chrome.runtime.getURL('welcome.html') }).catch(() => {});
});
