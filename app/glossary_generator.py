"""Gerador de glossário por obra — 100% sob demanda (nunca roda sozinho).

Pipeline: (1) título limpo (editável pelo usuário) → (2) contexto sem chave: AniList / TVMaze / Wikipedia
(4 s cada, falha silenciosa) + varredura local da legenda → (3) UMA chamada de IA que devolve o schema do
glossary_manager (`termos`), no máximo MAX_ENTRIES entradas, sem spoilers → glossarios/obra-<slug>.json.

Convenção de gênero (sem campo novo no schema): `"@Nome": "she/her"` = dica de pronome só para a IA
(o glossary_manager ignora chaves com "@" ao proteger termos no Argos).
"""
from __future__ import annotations

import json
import re
import urllib.parse
import urllib.request
from collections import Counter

from i18n import err, prompt_name

MAX_ENTRIES = 35
TIMEOUT = 4  # segundos por API pública
PRONOUNS = {"she/her", "he/him", "they/them"}
CATEGORIES = ("auto", "anime", "series", "general")


class GeneratorError(Exception):
    def __init__(self, code: str, detail: str = ""):
        super().__init__(err(code, detail))
        self.code = code


# ----------------------------------------------------------------------------- 1) título
_SITE_RE = re.compile(
    r"\s*[|\-–—:]\s*(?:netflix|youtube|crunchyroll|prime video|amazon(?:\.[a-z.]+)?|primevideo|assistir|watch)\s*$", re.I)
_PREFIX_RE = re.compile(
    r"^\s*(?:\(\d+\)\s*)?(?:(?:amazon\.[a-z.]+|prime video)\s*:\s*)?(?:watch|assistir(?:\s+a)?|ver|regarder|ansehen)\s+(?:on\s+\w+\s*:?\s*)?", re.I)
_TRAIL_WATCH_RE = re.compile(
    r"\s+(?:online|on\s+(?:crunchyroll|netflix|prime video|amazon)|no\s+(?:crunchyroll|netflix|prime video)|dublado|legendado|sub(?:bed)?|dub(?:bed)?)\b.*$", re.I)
_EPISODE_RE = re.compile(
    r"[\s,:\-–—|(\[]*(?:\b[sS]\d{1,2}\s*[:.\-]?\s*[eE]\d{1,3}\b|\b[tT]\d{1,2}\s*[:.\-]?\s*[eE]\d{1,3}\b|"
    r"\b(?:ep(?:isode|isódio|\.)?|episódio|folge|épisode|episodio)\s*\.?\s*\d+\b|\b[eE]\d{1,3}\b|"
    r"\b(?:season|temporada|staffel|saison|stagione)\s*\d+\b|\b(?:cap(?:ítulo|\.)?|chapter)\s*\d+\b).*$", re.I)


def clean_title(raw: str) -> str:
    """'Watch Frieren Ep. 4 - Crunchyroll' → 'Frieren'. Remove ruídos de site, 'Assistir' e marcadores de episódio."""
    t = re.sub(r"\s+", " ", str(raw or "")).strip()
    t = re.sub(r"^\(\d+\)\s*", "", t)
    t = re.sub(r"^(?:amazon\.[a-z.]+|prime video)\s*:\s*", "", t, flags=re.I)  # contador de notificações do YouTube
    for _ in range(3):  # o sufixo do site pode vir depois de outro ("... | Netflix")
        t2 = _SITE_RE.sub("", t)
        if t2 == t:
            break
        t = t2.strip()
    t = _PREFIX_RE.sub("", t)
    t = _EPISODE_RE.sub("", t)
    t = _TRAIL_WATCH_RE.sub("", t)
    t = _SITE_RE.sub("", t)
    t = t.strip(" -–—|:·,.")
    return t[:120].strip()


# ----------------------------------------------------------------------------- 2a) varredura local da legenda
_STOP = {w.lower() for w in (
    "The A An And But Or If So Then That This These Those What When Where Who Why How Yes No Not Now Just Well Oh Hey Hello Please "
    "Thank Thanks Sorry Okay Ok Let Lets Its Ill Ive Im Dont Cant Wont You Your We Our They Their He His She Her It Is Are Was Were "
    "Be Do Does Did Have Has Had Will Would Can Could Should May Might Must Mr Mrs Ms Dr Sir Lord Lady Sensei Senpai Mom Dad "
    "Monday Tuesday Wednesday Thursday Friday Saturday Sunday January February March April May June July August September October "
    "November December I Me My Mine Him Them Us There Here Come Go Get Got Look See Listen Wait Stop Right Good Great Sure Yeah "
    "Tomorrow Today Tonight Never Always Maybe Still Even Only Also Too Very Much Many Some Any All One Two Three First Last "
    "O Os As Um Uma Mas Que Não Sim Eu Tu Ele Ela Nós Vós Eles Elas Meu Minha Seu Sua El La Los Las Un Una Pero Que Si Yo Tú"
).split()}
_CAP_RE = re.compile(r"(?<![\w'’])[A-ZÀ-Ý][\w'’-]{2,}(?:\s[A-ZÀ-Ý][\w'’-]{2,}){0,2}")
_ASS_TAG_RE = re.compile(r"\{[^}]*\}")
_TIMING_RE = re.compile(r"-->|^\d+$|^WEBVTT|^NOTE\b|^STYLE\b")


def _subtitle_lines(content: str) -> tuple[list[str], list[str]]:
    """(falas de texto, nomes da coluna Name/Actor do .ass)."""
    texts: list[str] = []
    names: list[str] = []
    if "[Events]" in content or re.search(r"^Dialogue:", content, re.M):
        fmt: list[str] = []
        for raw in content.splitlines():
            line = raw.strip()
            if line.lower().startswith("format:") and "text" in line.lower() and "start" in line.lower():
                fmt = [c.strip().lower() for c in line.split(":", 1)[1].split(",")]
            elif line.startswith("Dialogue:"):
                cols = len(fmt) or 10
                parts = line.split(":", 1)[1].lstrip().split(",", cols - 1)
                if len(parts) < cols:
                    continue
                if fmt:
                    for key in ("name", "actor"):
                        if key in fmt:
                            nm = parts[fmt.index(key)].strip()
                            if nm and nm.lower() not in ("default", "narrator", "sign", "signs", "title", "op", "ed", "note"):
                                names.append(nm)
                texts.append(_ASS_TAG_RE.sub("", parts[-1]).replace("\\N", " ").replace("\\n", " ").strip())
    else:
        for raw in content.splitlines():
            line = re.sub(r"<[^>]+>", "", raw).strip()
            if line and not _TIMING_RE.search(line):
                texts.append(line)
    return texts, names


def extract_terms(content: str, limit: int = MAX_ENTRIES) -> list[str]:
    """Nomes do .ass + termos capitalizados mais recorrentes no meio das frases (0 tokens). Máx. `limit`."""
    if not content:
        return []
    texts, names = _subtitle_lines(content)
    counts: Counter[str] = Counter()
    for line in texts:
        for m in _CAP_RE.finditer(line):
            term = m.group(0).strip(" -'’")
            start = m.start()
            before = line[:start].rstrip()
            sentence_start = start == 0 or before == "" or before[-1:] in ".!?…:-–\"“«¿¡"
            words = term.split()
            if len(words) == 1 and (sentence_start or term.lower() in _STOP):
                continue  # palavra comum só maiúscula por começar a frase
            if all(w.lower() in _STOP for w in words):
                continue
            counts[term] += 1
    out: list[str] = []
    seen: set[str] = set()
    for nm, _ in Counter(names).most_common():
        if nm.lower() not in seen:
            seen.add(nm.lower())
            out.append(nm)
    for term, n in counts.most_common():
        if n >= 2 and term.lower() not in seen:
            seen.add(term.lower())
            out.append(term)
    return [t[:60] for t in out[:limit]]


# ----------------------------------------------------------------------------- 2b) APIs públicas (sem chave)
def _http_json(url: str, body: dict | None = None, timeout: float = TIMEOUT):
    """GET/POST JSON com timeout curto. Qualquer falha → None (silenciosa)."""
    try:
        data = json.dumps(body).encode("utf-8") if body is not None else None
        req = urllib.request.Request(url, data=data, method="POST" if data else "GET", headers={
            "Content-Type": "application/json", "Accept": "application/json", "User-Agent": "Aiyori/1.5"})
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return json.loads(resp.read().decode("utf-8", "replace"))
    except Exception:
        return None


def _plain(html: str, limit: int = 400) -> str:
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", html or "")).strip()[:limit]


_ANILIST_Q = ("query($s:String){Media(search:$s,type:ANIME){title{romaji english native} description(asHtml:false) "
              "characters(sort:ROLE,perPage:20){edges{role node{name{full native} gender}}}}}")


def parse_anilist(data) -> dict | None:
    media = ((data or {}).get("data") or {}).get("Media")
    if not media:
        return None
    t = media.get("title") or {}
    chars = []
    for edge in ((media.get("characters") or {}).get("edges") or [])[:20]:
        node = edge.get("node") or {}
        nm = node.get("name") or {}
        if nm.get("full"):
            chars.append({"name": nm["full"], "native": nm.get("native") or "", "gender": node.get("gender") or "",
                          "role": edge.get("role") or ""})
    return {"source": "anilist", "title": t.get("english") or t.get("romaji") or "", "native": t.get("native") or "",
            "summary": _plain(media.get("description")), "characters": chars}


def parse_tvmaze(data) -> dict | None:
    if not isinstance(data, dict) or not data.get("name"):
        return None
    chars = []
    for c in ((data.get("_embedded") or {}).get("cast") or [])[:20]:
        ch, person = c.get("character") or {}, c.get("person") or {}
        if ch.get("name"):
            chars.append({"name": ch["name"], "native": "", "gender": person.get("gender") or "", "role": ""})
    return {"source": "tvmaze", "title": data["name"], "native": "", "summary": _plain(data.get("summary")), "characters": chars}


def parse_wikipedia(data) -> dict | None:
    if not isinstance(data, dict) or not data.get("extract") or data.get("type") == "disambiguation":
        return None
    return {"source": "wikipedia", "title": data.get("title") or "", "native": "", "summary": _plain(data.get("extract")),
            "characters": []}


def fetch_anilist(title: str):
    return parse_anilist(_http_json("https://graphql.anilist.co", {"query": _ANILIST_Q, "variables": {"s": title}}))


def fetch_tvmaze(title: str):
    return parse_tvmaze(_http_json("https://api.tvmaze.com/singlesearch/shows?q=" + urllib.parse.quote(title) + "&embed=cast"))


def fetch_wikipedia(title: str):
    return parse_wikipedia(_http_json(
        "https://en.wikipedia.org/api/rest_v1/page/summary/" + urllib.parse.quote(title.replace(" ", "_"), safe="")))


def collect_context(title: str, category: str = "auto") -> list[dict]:
    """Primeira fonte que responder, na ordem da categoria (+ Wikipedia como complemento quando faltar)."""
    order = {"anime": [fetch_anilist, fetch_wikipedia], "series": [fetch_tvmaze, fetch_wikipedia],
             "general": [fetch_wikipedia]}.get(category, [fetch_anilist, fetch_tvmaze, fetch_wikipedia])
    found = []
    for fn in order:
        r = fn(title)
        if r:
            found.append(r)
            if r["characters"] or fn is fetch_wikipedia:
                break
    return found


# ----------------------------------------------------------------------------- 3) IA (1 chamada)
def system_prompt(target: str) -> str:
    return f"""You build a SHORT subtitle-translation glossary for one work (movie, series, anime, game, channel...).
Target language of the subtitles: {prompt_name(target)}.
Reply ONLY with a JSON object: {{"termos": {{"<original term>": "<fixed form in the target language>"}}}}.
RULES:
1. At most {MAX_ENTRIES} entries in total. Short keys and values (no explanations).
2. Character names, factions, places, techniques/spells, and recurring in-universe terms: keep the name as is ("Name": "Name") unless the target language has an established translation.
3. For up to 8 main characters whose gender is known, add a pronoun hint entry: "@Name": "she/her" or "he/him" or "they/them" (it counts toward the {MAX_ENTRIES}).
4. Use the provided subtitle terms only if they are really names/terms of the work. Skip common words.
5. ABSOLUTELY NO SPOILERS: no plot twists, deaths, betrayals, endings or future events anywhere. The synopsis is only to identify names and terms.
6. Output nothing but the JSON object."""


def build_user_payload(title: str, contexts: list[dict], sub_terms: list[str]) -> str:
    compact = []
    for c in contexts:
        compact.append({
            "source": c["source"], "title": c.get("title"), "native": c.get("native"), "summary": (c.get("summary") or "")[:350],
            "characters": [{"name": x["name"], "native": x.get("native", ""), "gender": x.get("gender", ""), "role": x.get("role", "")}
                           for x in c.get("characters", [])[:20]],
        })
    return json.dumps({"work": title, "sources": compact, "terms_from_subtitles": sub_terms[:MAX_ENTRIES]}, ensure_ascii=False)


def sanitize_terms(raw, limit: int = MAX_ENTRIES) -> dict[str, str]:
    """Só str→str curtas, sem controle/quebra de linha, sem duplicatas, no máximo `limit` entradas."""
    if isinstance(raw, dict) and isinstance(raw.get("termos"), dict):
        raw = raw["termos"]
    if not isinstance(raw, dict):
        return {}
    out: dict[str, str] = {}
    seen: set[str] = set()
    for k, v in raw.items():
        if not isinstance(k, str) or not isinstance(v, str):
            continue
        k, v = k.strip(), v.strip()
        if not k or not v or len(k) > 60 or len(v) > 80:
            continue
        if re.search(r"[\x00-\x1f\x7f]", k + v):
            continue
        if k.startswith("@") and v.lower() not in PRONOUNS:
            continue
        if k.lower() in seen:
            continue
        seen.add(k.lower())
        out[k] = v
        if len(out) >= limit:
            break
    return out


def parse_terms_response(content: str) -> dict[str, str]:
    text = re.sub(r"^```(?:json)?\s*|\s*```$", "", (content or "").strip(), flags=re.I)
    a, b = text.find("{"), text.rfind("}")
    if a < 0 or b <= a:
        raise ValueError("no json")
    terms = sanitize_terms(json.loads(text[a:b + 1], strict=False))
    if not terms:
        raise ValueError("empty")
    return terms


def synthesize(title: str, contexts: list[dict], sub_terms: list[str], target: str, clients) -> dict[str, str]:
    """1 chamada (com reserva de modelo/provedor só se falhar). `clients` = lista de LLMClient."""
    from llm_client import LLMError

    messages = [{"role": "system", "content": system_prompt(target)},
                {"role": "user", "content": build_user_payload(title, contexts, sub_terms)}]
    last: Exception | None = None
    for client in clients:
        try:
            return client._run(messages, 1600, parse_terms_response)
        except (LLMError, ValueError) as e:
            last = e
    raise GeneratorError("gen_failed", str(last)[:120] if last else "")


def generate(manager, title: str, category: str, target: str, clients, subtitle: str = "",
             local_terms: list[str] | None = None) -> dict:
    """Orquestra tudo e salva obra-<slug>.json. Só é chamado por ação explícita do usuário."""
    title = clean_title(title) or str(title or "").strip()
    if not title:
        raise GeneratorError("gen_no_title")
    if not clients:
        raise GeneratorError("not_configured")
    category = category if category in CATEGORIES else "auto"
    sub_terms = [t for t in (local_terms or []) if isinstance(t, str) and t.strip()][:MAX_ENTRIES]
    if subtitle:
        for t in extract_terms(subtitle):
            if t not in sub_terms:
                sub_terms.append(t)
    sub_terms = sub_terms[:MAX_ENTRIES]
    contexts = collect_context(title, category)
    terms = synthesize(title, contexts, sub_terms, target, clients)
    slug = manager.obra_slug(title)
    manager.save_obra(slug, title, terms)
    return {"slug": slug, "name": title, "count": len(terms),
            "sources": [c["source"] for c in contexts] + (["subtitle"] if sub_terms else [])}
