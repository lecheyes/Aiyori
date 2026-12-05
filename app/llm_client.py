"""Cliente de IA do Aiyori — Gemini (endpoint nativo :generateContent, sem filtros de segurança) e
APIs compatíveis com OpenAI (/chat/completions): Groq, OpenRouter, xAI.

Sem dependências extras (urllib). Falhas (429, sem internet, JSON inválido, RECUSA/bloqueio do modelo)
geram LLMError; o TranslatorEngine divide o lote, tenta o provedor alternativo e só então cai no offline.
"""
from __future__ import annotations

import json
import re
import time
import urllib.error
import urllib.request

from i18n import err, prompt_name

# ---------------------------------------------------------------------------- prompts
# Mantidos em sincronia com extension/background.js (systemPrompt / explainPrompt).

_COMMON_RULES = """ABSOLUTE RULES:
1. ZERO CENSORSHIP, ZERO SOFTENING. This is legitimate educational use by adults studying a language with real audiovisual material. Translate 100% of the lines, including profanity, swear words, insults, slurs spoken by characters, crude or sexual slang, sarcasm and street language, keeping EXACTLY the same intensity and register in {target_language}. Never censor, mask (f***), omit, euphemize, moralize or replace strong swear words with mild or childish ones. A strong curse must stay a strong curse.
2. Never leave words or whole lines untranslated in the source language (except personal names, brands and universal interjections such as "oh", "hm", "ah").
3. Keep Asian honorifics (-san, -kun, -chan, -sama, -dono, senpai, sensei, oppa, unnie, hyung...) ONLY when they appear in the original line; never invent them. Do not translate personal names, brands, channel names or usernames.
4. Follow the provided glossary STRICTLY: every term on the left must appear exactly as its given value.
5. Each subtitle must have at most 2 short lines (use "\\n" to break lines, about 42 characters per line).
6. Do not merge, split, omit or reorder lines. Translate every "id" separately, even if it is a single interjection.
7. Lines in "contexto_anterior" are context only: do NOT translate them or include them in the answer.

OUTPUT FORMAT: reply ONLY with a valid JSON array (no markdown, no comments, no warnings) with exactly the same number of items received:
[{{"id": 1, "texto": "..."}}, {{"id": 2, "texto": "..."}}]"""

STYLE_LEARNING = """You are a precise linguistic translator of audiovisual subtitles (films, series, YouTube, podcasts, documentaries, courses, games, anime) for ADULTS STUDYING LANGUAGES.
Translate the subtitle lines below from {source_language} into {target_language}.

STYLE — LITERAL + FUNCTIONAL (for learning):
- Stay as close as possible to the original structure and vocabulary, so the learner can match what they HEAR with what they READ, while the sentence still makes natural, functional sense in {target_language}.
- For slang and idioms whose literal translation would lose the meaning, translate the REAL meaning faithfully, without inventing sentences disconnected from the original.
- Keep technical terms precise; use the equivalent specialists in {target_language} actually use.
- Use the whole video context for speakers' gender, relationships and formal/informal register.

"""

STYLE_FREE = """You are a professional dubbing and localization translator for audiovisual content (films, series, YouTube, podcasts, documentaries, courses, games, anime).
Translate the subtitle lines below from {source_language} into natural, idiomatic {target_language}.

STYLE — FREE ADAPTATION (dubbing/localization):
- Write the way native {target_language} speakers actually talk: adapt slang, idioms, puns, humor and cultural references to natural equivalents.
- Use the whole video context for speakers' gender, relationships and formal/informal register; preserve each line's tone.
- Translate technical terms the way specialists in {target_language} really say them.

"""

STYLES = {"learning": STYLE_LEARNING, "free": STYLE_FREE}
SYSTEM_PROMPT = STYLE_LEARNING + _COMMON_RULES  # padrão: Aprendizado (Literal + Funcional)

# Modo Estudante: explicação detalhada de uma palavra/expressão no contexto da cena (sem censura)
EXPLAIN_PROMPT = """You are a frank language tutor for ADULT learners. The learner is watching a video in {source_language}; their own language is {target_language}.
Explain the selected word or expression exactly as it is used in the given subtitle line. Profanity, insults and crude slang must be explained honestly and uncensored, with the real-life equivalent of the same intensity — never soften, mask or moralize.
Reply ONLY with a compact JSON object (no markdown), all explanations written in {target_language}.
The field "pronunciation" is a lean pronunciation guide for the selected word/expression in {source_language}: for non-Latin scripts (Japanese, Chinese, Korean, Russian...) give the reading/romanization (hiragana + romaji, pinyin with tone marks, Revised Romanization, Latin transliteration) followed by an approximate phonetic guide written for a native speaker of {target_language}; for Latin-alphabet languages give the IPA between slashes followed by an intuitive phonetic respelling adapted to the sounds of {target_language} (example: English "really" for a Portuguese speaker -> /ˈrɪəli/ · "rí-â-li"). Max ~80 characters; empty string if unsure.
{{"traducao": "short equivalent in this context", "pronunciation": "reading/IPA + phonetic guide", "literal": "literal meaning, word by word", "funcional": "real/functional meaning in this scene (slang, idiom or swear word) and the real equivalent native speakers of {target_language} would use", "exemplo": "one short natural everyday example sentence in {source_language}", "exemplo_traducao": "translation of the example into {target_language}"}}"""


# Ponte de 3 idiomas (Caso C do Modo Estudante): uma única chamada devolve apoio + estudo por id
STYLE_DUAL = """You are a precise linguistic translator of audiovisual subtitles (films, series, YouTube, podcasts, documentaries, courses, games, anime) for ADULTS STUDYING LANGUAGES.
Translate EACH subtitle line from {source_language} into TWO languages at once:
- "support": {support_language} (the learner's own language)
- "study": {study_language} (the language the learner is studying)

STYLE — LITERAL + FUNCTIONAL (for learning): stay close to the original structure and vocabulary so the learner can match what they HEAR with what they READ, while each sentence still makes natural, functional sense. Translate the REAL meaning of slang and idioms in BOTH languages. Both fields must translate the SAME original line; never copy one field into the other.

"""
_DUAL_OUTPUT = """OUTPUT FORMAT: reply ONLY with a valid JSON array (no markdown, no comments, no warnings) with exactly the same number of items received; EVERY item must contain both fields:
[{{"id": 1, "support": "...", "study": "..."}}, {{"id": 2, "support": "...", "study": "..."}}]"""


def dual_system_prompt(src: str, support: str, study: str) -> str:
    rules = _COMMON_RULES.split("OUTPUT FORMAT")[0]
    return (STYLE_DUAL + rules + _DUAL_OUTPUT).format(
        source_language=prompt_name(src), support_language=prompt_name(support), study_language=prompt_name(study),
        target_language=f"{prompt_name(support)} and {prompt_name(study)}")


def system_prompt(src: str, tgt: str, style: str = "learning") -> str:
    head = STYLES.get(style or "learning", STYLE_LEARNING)
    return (head + _COMMON_RULES).format(target_language=prompt_name(tgt), source_language=prompt_name(src))


# ---------------------------------------------------------------------------- Gemini nativo
GEMINI_HOST = "generativelanguage.googleapis.com"
# Sem filtros: legendas reais têm palavrões e violência; o bloqueio padrão do Gemini corta falas.
GEMINI_SAFETY = [
    {"category": c, "threshold": "BLOCK_NONE"}
    for c in (
        "HARM_CATEGORY_HARASSMENT",
        "HARM_CATEGORY_HATE_SPEECH",
        "HARM_CATEGORY_SEXUALLY_EXPLICIT",
        "HARM_CATEGORY_DANGEROUS_CONTENT",
        "HARM_CATEGORY_CIVIC_INTEGRITY",
    )
]
BLOCK_REASONS = {"SAFETY", "RECITATION", "PROHIBITED_CONTENT", "BLOCKLIST", "SPII", "IMAGE_SAFETY", "LANGUAGE"}


class LLMError(Exception):
    def __init__(self, message: str, status: int | None = None, retry_after: float | None = None,
                 network: bool = False, blocked: bool = False, misaligned: bool = False):
        super().__init__(message)
        self.misaligned = misaligned  # ids fundidos/repetidos: o lote é dividido e refeito (nunca desloca vizinhos)
        self.status = status
        self.retry_after = retry_after
        self.network = network
        self.blocked = blocked  # o modelo recusou/bloqueou (finishReason SAFETY etc.) ou respondeu vazio

    @property
    def rate_limited(self) -> bool:
        return self.status == 429


def build_messages(lines: list[str], src: str, tgt: str, glossary: dict[str, str] | None,
                   context: list[str] | None, style: str = "learning"):
    payload = {
        "idioma_origem": src,
        "idioma_destino": tgt,
        "glossario": glossary or {},
        "contexto_anterior": context or [],
        "total_de_falas": len(lines),
        "falas": [{"id": i + 1, "texto": t} for i, t in enumerate(lines)],
    }
    return [
        {"role": "system", "content": system_prompt(src, tgt, style)},
        {"role": "user", "content": json.dumps(payload, ensure_ascii=False)},
    ]


def build_messages_dual(lines: list[str], src: str, support: str, study: str, glossary: dict[str, str] | None,
                        context: list[str] | None):
    payload = {
        "idioma_origem": src,
        "idioma_apoio": support,
        "idioma_estudo": study,
        "glossario": glossary or {},
        "contexto_anterior": context or [],
        "total_de_falas": len(lines),
        "falas": [{"id": i + 1, "texto": t} for i, t in enumerate(lines)],
    }
    return [
        {"role": "system", "content": dual_system_prompt(src, support, study)},
        {"role": "user", "content": json.dumps(payload, ensure_ascii=False)},
    ]


_DUAL_RE = re.compile(r'\{\s*"id"\s*:\s*"?(\d+)"?\s*,\s*"support"\s*:\s*"((?:[^"\\]|\\.)*)"\s*,\s*"study"\s*:\s*"((?:[^"\\]|\\.)*)"\s*\}', re.DOTALL)


def check_alignment(out: list, count: int, expected: int, seen: set, dup: bool) -> None:
    """Anti-efeito dominó: JSON completo com ids renumerados (só faltam os últimos), repetidos ou itens a mais
    indica falas fundidas/deslocadas → nada é aproveitado e quem chama divide o lote."""
    ids = [i for i in seen if 1 <= i <= expected]
    tail_gap = count < expected and ids and max(ids) == len(ids) < expected
    if dup or count > expected or len(seen) != count or (tail_gap and expected > 3):
        raise LLMError(err("ai_misaligned"), blocked=True, misaligned=True)


def parse_dual_array(content: str, expected: int) -> list[dict | None]:
    """Lista posicional de {"t": apoio, "y": estudo}; None se faltar o id OU qualquer um dos dois campos (anti-falas puladas)."""
    text = re.sub(r"^```(?:json)?\s*|\s*```$", "", content.strip(), flags=re.IGNORECASE)
    start, end = text.find("["), text.rfind("]")
    data = None
    if start >= 0 and end > start:
        try:
            data = json.loads(text[start:end + 1], strict=False)
        except json.JSONDecodeError:
            data = None
    complete = data is not None
    if data is None:
        data = []
        for m in _DUAL_RE.finditer(text):
            try:
                data.append({"id": int(m.group(1)), "support": json.loads('"' + m.group(2) + '"', strict=False),
                             "study": json.loads('"' + m.group(3) + '"', strict=False)})
            except json.JSONDecodeError:
                continue
        if not data:
            raise LLMError(err("ai_no_json"))
    if isinstance(data, dict):
        data = data.get("falas") or data.get("items") or []
    out: list[dict | None] = [None] * expected
    seen: set = set()
    dup = False
    objs = [item for item in data if isinstance(item, dict)]
    for item in objs:
        try:
            idx = int(item.get("id"))
        except (TypeError, ValueError):
            continue
        if idx in seen:  # id repetido = resposta embaralhada
            dup = True
            if 1 <= idx <= expected:
                out[idx - 1] = None
            continue
        seen.add(idx)
        sup, stu = item.get("support"), item.get("study")
        if 1 <= idx <= expected and isinstance(sup, str) and isinstance(stu, str) and sup.strip() and stu.strip():
            out[idx - 1] = {"t": sup.replace("\\n", "\n").strip(), "y": stu.replace("\\n", "\n").strip()}
    if complete:
        check_alignment(out, len(objs), expected, seen, dup)
    return out


_ITEM_RE = re.compile(r'\{\s*"id"\s*:\s*"?(\d+)"?\s*,\s*"(?:texto|text)"\s*:\s*"((?:[^"\\]|\\.)*)"\s*\}', re.DOTALL)


def parse_json_array(content: str, expected: int) -> list[str | None]:
    """Extrai o array JSON da resposta; devolve lista posicional (None onde o id faltou)."""
    text = content.strip()
    text = re.sub(r"^```(?:json)?\s*|\s*```$", "", text, flags=re.IGNORECASE)
    start, end = text.find("["), text.rfind("]")
    data = None
    if start >= 0 and end > start:
        try:
            data = json.loads(text[start:end + 1], strict=False)  # tolera quebras de linha cruas nas strings
        except json.JSONDecodeError:
            data = None
    complete = data is not None
    if data is None:
        # resposta truncada/quebrada: aproveita todos os itens {"id": N, "texto": "..."} completos
        data = []
        for m in _ITEM_RE.finditer(text):
            try:
                data.append({"id": int(m.group(1)), "texto": json.loads('"' + m.group(2) + '"', strict=False)})
            except json.JSONDecodeError:
                continue
        if not data:
            raise LLMError(err("ai_no_json"))
    if isinstance(data, dict):
        data = data.get("falas") or data.get("items") or []
    out: list[str | None] = [None] * expected
    if data and all(isinstance(item, str) for item in data) and len(data) != expected:
        raise LLMError(err("ai_misaligned"), blocked=True, misaligned=True)  # sem id: só aceita 1:1 exato
    seen: set = set()
    dup = False
    for pos, item in enumerate(data):
        if isinstance(item, dict):
            idx = item.get("id")
            txt = item.get("texto") or item.get("text") or item.get("traducao")
        else:
            idx, txt = pos + 1, item
        try:
            idx = int(idx)
        except (TypeError, ValueError):
            continue
        if idx in seen:  # id repetido = resposta embaralhada
            dup = True
            if 1 <= idx <= expected:
                out[idx - 1] = None
            continue
        seen.add(idx)
        if 1 <= idx <= expected and isinstance(txt, str) and txt.strip():
            out[idx - 1] = txt.replace("\\n", "\n").strip()
    if complete:
        check_alignment(out, len(data), expected, seen, dup)
    return out


# Erros que fazem o cliente tentar o próximo modelo da lista (modelo aposentado, sobrecarga, timeout)
_TRY_NEXT_STATUS = {404, 408, 429, 500, 502, 503, 504}


class LLMClient:
    def __init__(
        self,
        base_url: str,
        api_key: str,
        model: str,
        temperature: float = 0.3,
        timeout: float = 60,
        fallback_models: list[str] | None = None,
        log=None,
        provider: str | None = None,
    ):
        self.base_url = base_url.rstrip("/")
        self.url = self.base_url + "/chat/completions"
        self.api_key = api_key
        self.models = [model] + [m for m in (fallback_models or []) if m and m != model]
        self.model = model
        self.temperature = temperature
        self.timeout = timeout
        self.log = log or (lambda _m: None)
        self.used_model = None
        self.provider = provider or ("gemini" if GEMINI_HOST in base_url else "openai")
        self.native_gemini = self.provider == "gemini"

    # ------------------------------------------------------------ HTTP
    def _post(self, url: str, body: dict, headers: dict) -> dict:
        req = urllib.request.Request(url, data=json.dumps(body).encode("utf-8"), method="POST", headers={
            "Content-Type": "application/json",
            # Sem User-Agent próprio o Cloudflare da Groq bloqueia o "Python-urllib" (erro 1010)
            "User-Agent": "Aiyori/1.5",
            **headers,
        })
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                return json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as e:
            detail = ""
            try:
                detail = e.read().decode("utf-8", "replace")[:300]
            except Exception:
                pass
            retry = e.headers.get("Retry-After") if e.headers else None
            try:
                retry = float(retry) if retry else None
            except ValueError:
                retry = None
            raise LLMError(err("http", f"HTTP {e.code}: {detail}"), status=e.code, retry_after=retry) from e
        except TimeoutError as e:
            raise LLMError(err("timeout", f"{int(self.timeout)} s"), status=408) from e
        except (urllib.error.URLError, OSError) as e:
            if isinstance(getattr(e, "reason", None), TimeoutError):
                raise LLMError(err("timeout", f"{int(self.timeout)} s"), status=408) from e
            raise LLMError(err("no_connection", str(e)), network=True) from e

    def _chat_gemini(self, messages: list[dict], model: str, max_tokens: int | None) -> str:
        """Endpoint nativo do Gemini com safetySettings BLOCK_NONE em todas as categorias."""
        system = "\n\n".join(m["content"] for m in messages if m["role"] == "system")
        contents = [{"role": "user" if m["role"] == "user" else "model", "parts": [{"text": m["content"]}]}
                    for m in messages if m["role"] != "system"]
        body = {
            "contents": contents,
            "safetySettings": GEMINI_SAFETY,
            "generationConfig": {"temperature": self.temperature, "responseMimeType": "application/json"},
        }
        if system:
            body["systemInstruction"] = {"parts": [{"text": system}]}
        if max_tokens:
            body["generationConfig"]["maxOutputTokens"] = max_tokens
        model_path = model if model.startswith("models/") else f"models/{model}"
        root = self.base_url.split("/v1beta")[0] if "/v1beta" in self.base_url else f"https://{GEMINI_HOST}"
        data = self._post(f"{root}/v1beta/{model_path}:generateContent", body, {"x-goog-api-key": self.api_key})
        feedback = (data.get("promptFeedback") or {}).get("blockReason")
        if feedback:
            raise LLMError(err("blocked", str(feedback)), blocked=True)
        cands = data.get("candidates") or []
        if not cands:
            raise LLMError(err("blocked", "no candidates"), blocked=True)
        reason = cands[0].get("finishReason", "")
        text = "".join(p.get("text", "") for p in (cands[0].get("content") or {}).get("parts", []) if not p.get("thought"))
        if reason in BLOCK_REASONS and not text.strip():
            raise LLMError(err("blocked", str(reason)), blocked=True)
        if not text.strip():
            raise LLMError(err("blocked", reason or "empty"), blocked=True)
        if reason in BLOCK_REASONS:
            self.log(f"[IA] Gemini cortou a resposta ({reason}); aproveitando o que veio.")
        return text

    def _chat_openai(self, messages: list[dict], model: str, max_tokens: int | None) -> str:
        body = {"model": model, "messages": messages, "temperature": self.temperature, "stream": False}
        if max_tokens:
            body["max_tokens"] = max_tokens
        data = self._post(self.url, body, {"Authorization": f"Bearer {self.api_key}", "X-Title": "Aiyori"})
        try:
            choice = data["choices"][0]
            content = (choice.get("message") or {}).get("content") or ""
        except (KeyError, IndexError, TypeError) as e:
            raise LLMError(err("ai_bad_response", str(data)[:300])) from e
        if choice.get("finish_reason") == "content_filter" and not content.strip():
            raise LLMError(err("blocked", "content_filter"), blocked=True)
        if not content.strip():
            raise LLMError(err("blocked", "empty"), blocked=True)
        return content

    def chat(self, messages: list[dict], model: str | None = None, max_tokens: int | None = None) -> str:
        model = model or self.model
        if self.native_gemini:
            return self._chat_gemini(messages, model, max_tokens)
        return self._chat_openai(messages, model, max_tokens)

    # ------------------------------------------------------------ tarefas
    def translate(
        self,
        lines: list[str],
        src: str,
        tgt: str,
        glossary: dict[str, str] | None = None,
        context: list[str] | None = None,
        style: str = "learning",
    ) -> list[str | None]:
        """Lista posicional (None onde a fala não voltou). Recusa/bloqueio → LLMError(blocked=True)."""
        messages = build_messages(lines, src, tgt, glossary, context, style)
        # Sem max_tokens explícito a Groq corta a resposta em ~2-3k tokens (finish_reason=length)
        max_tokens = min(8192, 1500 + 40 * len(lines))

        def parse(content: str):
            result = parse_json_array(content, len(lines))
            if not any(result):
                raise LLMError(err("ai_no_lines"), blocked=True)
            return result

        return self._run(messages, max_tokens, parse)

    def translate_dual(self, lines: list[str], src: str, support: str, study: str,
                       glossary: dict[str, str] | None = None, context: list[str] | None = None) -> list[dict | None]:
        """Caso C: 1 chamada → [{"t": apoio, "y": estudo}|None]. Recusa/vazio → LLMError(blocked=True)."""
        messages = build_messages_dual(lines, src, support, study, glossary, context)
        max_tokens = min(8192, 1800 + 80 * len(lines))

        def parse(content: str):
            result = parse_dual_array(content, len(lines))
            if not any(result):
                raise LLMError(err("ai_no_lines"), blocked=True)
            return result

        return self._run(messages, max_tokens, parse)

    def explain(self, word: str, sentence: str, translation: str, src: str, tgt: str) -> dict:
        """Modo Estudante: sentido literal + sentido real/funcional + exemplo, no idioma do usuário."""
        messages = [
            {"role": "system", "content": EXPLAIN_PROMPT.format(source_language=prompt_name(src), target_language=prompt_name(tgt))},
            {"role": "user", "content": json.dumps(
                {"palavra_ou_expressao": word, "frase_original": sentence, "traducao_da_frase": translation},
                ensure_ascii=False)},
        ]

        def parse(content: str) -> dict:
            text = re.sub(r"^```(?:json)?\s*|\s*```$", "", content.strip(), flags=re.IGNORECASE)
            i, j = text.find("{"), text.rfind("}")
            if i < 0 or j <= i:
                raise LLMError(err("ai_no_json"), blocked=True)
            data = json.loads(text[i:j + 1], strict=False)
            if not isinstance(data, dict) or not (data.get("traducao") or data.get("funcional")):
                raise LLMError(err("ai_no_json"), blocked=True)
            out = {k: str(data.get(k, "") or "").strip()
                   for k in ("traducao", "literal", "funcional", "exemplo", "exemplo_traducao")}
            out["pronunciation"] = str(data.get("pronunciation") or data.get("pronuncia") or "").strip()
            out["traducao"] = out["traducao"] or out["funcional"]
            out["nota"] = out["funcional"]  # compatibilidade com o Caderno/versões anteriores
            return out

        return self._run(messages, 900, parse)

    def _run(self, messages: list[dict], max_tokens: int, parse):
        """Modelo principal → modelos reserva (aposentado 404, sobrecarga 503, timeout, 429).
        Recusas (blocked) sobem direto: quem chama divide o lote ou troca de provedor."""
        last: LLMError | None = None
        for model in self.models:
            try:
                try:
                    content = self.chat(messages, model, max_tokens)
                except LLMError as e:
                    if e.network:
                        time.sleep(1.5)  # falha de conexão pontual: tenta mais uma vez
                        content = self.chat(messages, model, max_tokens)
                    elif e.rate_limited and e.retry_after is not None and e.retry_after <= 8:
                        time.sleep(e.retry_after)
                        content = self.chat(messages, model, max_tokens)
                    else:
                        raise
                try:
                    result = parse(content)
                except LLMError:
                    raise
                except ValueError as e:
                    raise LLMError(f"{model}: {e}") from e
                self.used_model = model
                return result
            except LLMError as e:
                last = e
                if e.network or e.blocked:
                    raise
                if e.status is not None and e.status not in _TRY_NEXT_STATUS:
                    raise  # 400/401/403: chave ou requisição inválida
                if model != self.models[-1]:
                    self.log(f"[IA] {model} falhou ({str(e)[:90]}). Tentando {self.models[self.models.index(model) + 1]}…")
        raise last or LLMError(err("no_model"))

    def test(self, target: str = "pt-BR") -> str:
        out = self.translate(["You gotta be kidding me, senpai!", "Whatever. I'm outta here."], "en", target)
        return f"[{self.used_model}] " + " | ".join(t or "?" for t in out)
