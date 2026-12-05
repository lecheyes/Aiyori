"""Idiomas do Aiyori: os 10 idiomas da interface/tradução, normalização de códigos e textos da UI (locales/*.json)."""
from __future__ import annotations

import json
from pathlib import Path

from app_paths import resource_path

# (código, nome nativo) — usados tanto em "Idioma do App" quanto em "Traduzir para"
LANGUAGES: list[tuple[str, str]] = [
    ("pt-BR", "Português (Brasil)"),
    ("en", "English"),
    ("es", "Español"),
    ("ja", "日本語"),
    ("fr", "Français"),
    ("de", "Deutsch"),
    ("it", "Italiano"),
    ("ko", "한국어"),
    ("zh-CN", "简体中文"),
    ("ru", "Русский"),
]
CODES = [c for c, _ in LANGUAGES]
NATIVE = dict(LANGUAGES)

# Nome do idioma para o prompt da IA ({target_language})
PROMPT_NAMES = {
    "pt-BR": "Brazilian Portuguese",
    "en": "English",
    "es": "Spanish (neutral Latin American)",
    "ja": "Japanese",
    "fr": "French",
    "de": "German",
    "it": "Italian",
    "ko": "Korean",
    "zh-CN": "Simplified Chinese",
    "ru": "Russian",
}

DEFAULT_UI = "pt-BR"


def norm(code: str | None) -> str:
    """'pt'/'pt_br'/'PT-BR' → 'pt-BR'; 'zh'/'zh-cn' → 'zh-CN'; desconhecido volta como veio."""
    if not code:
        return ""
    c = str(code).strip().replace("_", "-")
    low = c.lower()
    if low in ("auto", ""):
        return low
    if low.startswith("pt"):
        return "pt-BR"
    if low.startswith("zh"):
        return "zh-CN"
    base = low.split("-")[0]
    return base if base in CODES else c


def argos_code(code: str | None) -> str:
    """Código usado pelos pacotes do Argos Translate."""
    c = norm(code)
    return {"pt-BR": "pt", "zh-CN": "zh"}.get(c, c)


def prompt_name(code: str | None) -> str:
    c = norm(code)
    if c in ("", "auto"):
        return "the original language of the video (detect it)"
    return PROMPT_NAMES.get(c, c or "English")


class I18n:
    """Textos da interface. Ordem de busca: idioma escolhido → pt-BR → en → a própria chave."""

    def __init__(self, lang: str = DEFAULT_UI):
        self.folder = resource_path("locales")
        self._cache: dict[str, dict] = {}
        self.lang = DEFAULT_UI
        self.set(lang)

    def _load(self, lang: str) -> dict:
        if lang not in self._cache:
            path = Path(self.folder) / f"{lang}.json"
            try:
                self._cache[lang] = json.loads(path.read_text(encoding="utf-8"))
            except Exception:
                self._cache[lang] = {}
        return self._cache[lang]

    def set(self, lang: str) -> None:
        lang = norm(lang)
        self.lang = lang if lang in CODES else DEFAULT_UI

    def t(self, key: str, **kw) -> str:
        for lang in (self.lang, DEFAULT_UI, "en"):
            value = self._load(lang).get(key)
            if value:
                try:
                    return value.format(**kw) if kw else value
                except (KeyError, IndexError, ValueError):
                    return value
        return key


_ERR_I18N: I18n | None = None


def err(code: str, detail: str = "") -> str:
    """Mensagem de erro traduzida (chave `e_<code>` em locales/<idioma>.json) no idioma do app; `detail` é diagnóstico."""
    global _ERR_I18N
    try:
        import config_manager

        lang = config_manager.load().get("ui", {}).get("language", DEFAULT_UI)
    except Exception:
        lang = DEFAULT_UI
    if _ERR_I18N is None:
        _ERR_I18N = I18n(lang)
    _ERR_I18N.set(lang)
    text = _ERR_I18N.t("e_" + code)
    if text == "e_" + code:
        text = code
    return f"{text} ({detail})" if detail else text
