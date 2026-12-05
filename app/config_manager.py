"""Configuração persistente em C:\\TradutorAnime\\config.json (provedor de IA, chaves, modelo).

O mesmo formato é usado pelo botão Exportar/Importar da extensão, então um arquivo exportado
de um lado pode ser importado do outro:
{
  "llm": {"provider": "gemini", "model": "...", "base_url": "...", "keys": {"gemini": "..."}, "temperature": 0.3},
  "extension": {...}   # opcional, só a extensão usa
}
"""
from __future__ import annotations

import copy
import json
import os
import tempfile
import threading
from pathlib import Path

from app_paths import BASE_DIR

CONFIG_PATH = BASE_DIR / "config.json"

# Presets compatíveis com /chat/completions (padrão OpenAI)
PROVIDERS: dict[str, dict] = {
    "gemini": {
        "label": "Google Gemini (grátis)",
        "base_url": "https://generativelanguage.googleapis.com/v1beta/openai/",
        # Testado em 2026-11-18: os "flash" maiores (3.5/3.7/3.8) estavam dando 503/timeout por alta demanda;
        # os flash-lite responderam 150 falas em ~8 s com ótima qualidade.
        "model": "gemini-3.5-flash-lite",
        "fallback_models": ["gemini-flash-lite-latest", "gemini-3.1-flash-lite", "gemini-3.5-flash"],
    },
    "groq": {
        "label": "Groq (grátis / ultra-rápido)",
        "base_url": "https://api.groq.com/openai/v1",
        # llama-3.3-70b-versatile foi aposentado na Groq (404). gpt-oss-120b: 150 falas em ~8 s.
        # qwen3.8-27b recusa lotes de 150 no plano grátis ("Request too large") → só como último recurso.
        "model": "openai/gpt-oss-120b",
        "fallback_models": ["openai/gpt-oss-20b", "qwen/qwen3.8-27b"],
    },
    "openrouter": {
        "label": "OpenRouter (modelos :free)",
        "base_url": "https://openrouter.ai/api/v1",
        "model": "meta-llama/llama-3.3-70b-instruct:free",
    },
    "xai": {
        "label": "xAI Grok",
        "base_url": "https://api.x.ai/v1",
        "model": "grok-3-mini",
    },
    "offline": {
        "label": "100% Offline (Argos Translate, sem chave)",
        "base_url": "",
        "model": "",
    },
}

DEFAULT_CONFIG: dict = {
    "llm": {
        "provider": "offline",
        "base_url": "",
        "model": "",
        "keys": {k: "" for k in PROVIDERS if k != "offline"},
        "temperature": 0.3,
        "batch_size": 50,
        # estilo de tradução: "learning" = Aprendizado (Literal + Funcional, padrão) · "free" = Adaptação Livre
        "style": "learning",
    },
    # porta da ponte local usada pela extensão (8765 conflitava com outros apps)
    # token: opcional — se preenchido, a ponte exige o cabeçalho X-Aiyori-Token (vazio = zero-configuração)
    "bridge": {"port": 18765, "token": ""},
    # interface e idiomas padrão (pt-BR, en, es, ja, fr, de, it, ko, zh-CN, ru)
    # hide_native_subtitles: ocultar a legenda nativa do player (sincronizada com a extensão; vence o hide_native_ts mais novo)
    "ui": {"language": "pt-BR", "source_language": "en", "target_language": "pt-BR", "theme": "dark",  # "dark" | "nord"
           "hide_native_subtitles": True, "hide_native_ts": 0,
           # Modo Estudante: original como legenda principal (embaixo, maior) e tradução de apoio
           "student_invert_subtitles": True, "student_invert_ts": 0,
           # Idioma de estudo do Modo Estudante: "original" (idioma do vídeo) ou um dos 10 códigos; "Idioma de apoio" = target_language
           "study_lang": "original", "study_ts": 0},
    # contador de vídeos/arquivos traduzidos
    "stats": {"translated": 0},
    # tela de boas-vindas da primeira abertura do App
    "welcome_shown": False,
}

_lock = threading.Lock()


def _merge(base: dict, extra: dict) -> dict:
    out = copy.deepcopy(base)
    for k, v in (extra or {}).items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = _merge(out[k], v)
        else:
            out[k] = v
    return out


def load() -> dict:
    with _lock:
        if not CONFIG_PATH.exists():
            return copy.deepcopy(DEFAULT_CONFIG)
        try:
            data = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
        except Exception:
            return copy.deepcopy(DEFAULT_CONFIG)
        return _merge(DEFAULT_CONFIG, data)


def _atomic_write(path: Path, text: str) -> None:
    """Escreve em arquivo temporário na mesma pasta e troca com os.replace (nunca deixa config.json pela metade)."""
    path = Path(path)
    fd, tmp = tempfile.mkstemp(prefix=path.name + ".", suffix=".tmp", dir=str(path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(text)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def save(cfg: dict) -> Path:
    with _lock:
        # preserva chaves extras (ex.: bloco "extension" importado)
        current = {}
        if CONFIG_PATH.exists():
            try:
                current = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
            except Exception:
                current = {}
        data = _merge(current, cfg)
        _atomic_write(CONFIG_PATH, json.dumps(data, ensure_ascii=False, indent=2))
        return CONFIG_PATH


def export_to(path: str | Path) -> Path:
    path = Path(path)
    data = load()
    if CONFIG_PATH.exists():
        try:
            data = _merge(json.loads(CONFIG_PATH.read_text(encoding="utf-8")), data)
        except Exception:
            pass
    data["_format"] = "aiyori-config-v1"
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    return path


def import_from(path: str | Path) -> dict:
    data = json.loads(Path(path).read_text(encoding="utf-8-sig"))
    if not isinstance(data, dict) or "llm" not in data:
        raise ValueError("Arquivo não parece uma configuração do Aiyori (falta o bloco 'llm').")
    data.pop("_format", None)
    save(data)
    return load()


# Preferências sincronizadas com a extensão (cada uma com seu carimbo em ms; vence o mais novo)
SYNCED_PREFS = {"hide_native_subtitles": "hide_native_ts", "student_invert_subtitles": "student_invert_ts"}
# Preferências de texto sincronizadas do mesmo jeito (valor + carimbo em ms)
STRING_PREFS = {"study_lang": "study_ts"}
STUDY_CODES = ("original", "pt-BR", "en", "es", "ja", "fr", "de", "it", "ko", "zh-CN", "ru")


def clean_study(value) -> str:
    v = str(value or "original").strip()
    return v if v in STUDY_CODES else "original"


def prefs(cfg: dict | None = None) -> dict:
    ui = (cfg or load()).get("ui", {})
    out = {}
    for key, ts in SYNCED_PREFS.items():
        out[key] = bool(ui.get(key, True))
        out[ts] = int(ui.get(ts) or 0)
    for key, ts in STRING_PREFS.items():
        out[key] = clean_study(ui.get(key))
        out[ts] = int(ui.get(ts) or 0)
    return out


def set_pref(key: str, value: bool, ts: int | None = None) -> dict:
    """Grava uma preferência sincronizada no config.json (ts em ms, igual ao Date.now() da extensão)."""
    import time
    ts = int(ts if ts is not None else time.time() * 1000)
    if key in STRING_PREFS:
        save({"ui": {key: clean_study(value), STRING_PREFS[key]: ts}})
        return prefs()
    if key not in SYNCED_PREFS:
        raise KeyError(key)
    save({"ui": {key: bool(value), SYNCED_PREFS[key]: ts}})
    return prefs()


def hide_native(cfg: dict | None = None) -> dict:
    p = prefs(cfg)
    return {"hide_native_subtitles": p["hide_native_subtitles"], "hide_native_ts": p["hide_native_ts"]}


def set_hide_native(value: bool, ts: int | None = None) -> dict:
    set_pref("hide_native_subtitles", value, ts)
    return hide_native()


def active_llm(cfg: dict | None = None) -> dict | None:
    """Retorna {provider, base_url, model, api_key, temperature, batch_size} ou None se offline/sem chave."""
    cfg = cfg or load()
    llm = cfg.get("llm", {})
    provider = llm.get("provider", "offline")
    if provider == "offline":
        return None
    preset = PROVIDERS.get(provider, {})
    base_url = (llm.get("base_url") or preset.get("base_url") or "").strip()
    model = (llm.get("model") or preset.get("model") or "").strip()
    key = (llm.get("keys", {}).get(provider) or "").strip()
    if not (base_url and model and key):
        return None
    return {
        "provider": provider,
        "base_url": base_url,
        "model": model,
        "api_key": key,
        "temperature": float(llm.get("temperature", 0.3)),
        "batch_size": max(10, min(300, int(llm.get("batch_size", 50)))),
        # modelos reserva do preset (usados se o principal estiver aposentado/sobrecarregado)
        # (inclui o modelo do preset: cobre config.json salvo com um modelo já aposentado)
        "fallback_models": list(dict.fromkeys(
            m for m in [preset.get("model", "")] + preset.get("fallback_models", []) if m and m != model
        )),
        "style": translation_style(cfg),
    }


def translation_style(cfg: dict | None = None) -> str:
    style = ((cfg or load()).get("llm", {}) or {}).get("style", "learning")
    return style if style in ("learning", "free") else "learning"


def llm_chain(cfg: dict | None = None) -> list[dict]:
    """Provedor escolhido primeiro e, em seguida, os outros provedores que têm chave salva (ex.: Groq).
    Usado para reenviar lotes recusados/bloqueados ou falas que voltaram faltando."""
    cfg = cfg or load()
    chain = []
    first = active_llm(cfg)
    if first:
        chain.append(first)
    keys = cfg.get("llm", {}).get("keys", {}) or {}
    for prov, preset in PROVIDERS.items():
        if prov == "offline" or (first and prov == first["provider"]) or not str(keys.get(prov, "")).strip():
            continue
        if not first:
            break  # modo 100% offline escolhido: não usa IA nenhuma
        chain.append({
            "provider": prov,
            "base_url": preset["base_url"],
            "model": preset["model"],
            "api_key": str(keys[prov]).strip(),
            "temperature": first["temperature"],
            "batch_size": first["batch_size"],
            "fallback_models": [m for m in preset.get("fallback_models", []) if m != preset["model"]],
            "style": first["style"],
        })
    return chain
