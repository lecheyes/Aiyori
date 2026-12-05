"""Caderno de Estudos (Modo Estudante): palavras/expressões salvas em vocabulario.json + exportação para o Anki."""
from __future__ import annotations

import json
import threading
import time
import uuid
from pathlib import Path

from app_paths import BASE_DIR

VOCAB_PATH = BASE_DIR / "vocabulario.json"
FIELDS = ("termo", "frase", "traducao", "traducao_frase", "literal", "nota", "exemplo", "exemplo_traducao",
          "idioma_origem", "idioma_destino", "pronunciacao", "fonte", "titulo", "tempo")
_lock = threading.Lock()


def _read() -> list[dict]:
    if not VOCAB_PATH.exists():
        return []
    try:
        data = json.loads(VOCAB_PATH.read_text(encoding="utf-8"))
        return data if isinstance(data, list) else data.get("itens", [])
    except Exception:
        return []


def _write(items: list[dict]) -> None:
    tmp = VOCAB_PATH.with_suffix(".tmp")
    tmp.write_text(json.dumps(items, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(VOCAB_PATH)


def save(item: dict) -> dict:
    """Salva (ou atualiza, se a mesma palavra+frase já existir) e devolve o item salvo."""
    clean = {k: str(item.get(k, "") or "").strip() for k in FIELDS}
    if not clean["termo"] and not clean["frase"]:
        raise ValueError("Nada para salvar (termo e frase vazios).")
    with _lock:
        items = _read()
        key = (clean["termo"].lower(), clean["frase"].lower())
        for existing in items:
            if (existing.get("termo", "").lower(), existing.get("frase", "").lower()) == key:
                existing.update({k: v for k, v in clean.items() if v})
                existing["atualizado"] = int(time.time())
                _write(items)
                return existing
        clean["id"] = uuid.uuid4().hex[:12]
        clean["criado"] = int(time.time())
        items.insert(0, clean)
        _write(items)
        return clean


def list_items(query: str = "", lang: str = "") -> list[dict]:
    q = (query or "").strip().lower()
    items = _read()
    if lang:
        items = [i for i in items if i.get("idioma_origem") == lang]
    if q:
        items = [i for i in items if any(q in str(i.get(k, "")).lower() for k in ("termo", "frase", "traducao", "nota"))]
    return items


def languages() -> list[str]:
    return sorted({i.get("idioma_origem", "") for i in _read() if i.get("idioma_origem")})


def delete(item_id: str) -> bool:
    with _lock:
        items = _read()
        kept = [i for i in items if i.get("id") != item_id]
        if len(kept) == len(items):
            return False
        _write(kept)
        return True


def export_anki(path: str | Path, items: list[dict] | None = None) -> Path:
    """TSV para o Anki (Arquivo › Importar): Frente = termo + frase · Verso = tradução, nota e exemplo · Tags."""
    def cell(text: str) -> str:
        return str(text or "").replace("\t", " ").replace("\r", "").replace("\n", "<br>")

    rows = ["#separator:tab", "#html:true", "#columns:Frente\tVerso\tPar\tTags"]
    for i in (items if items is not None else _read()):
        front = f"<b>{cell(i.get('termo'))}</b>"
        if i.get("frase"):
            front += f"<br><i>{cell(i.get('frase'))}</i>"
        back = [f"<b>{cell(i.get('traducao'))}</b>"]
        if i.get("pronunciacao"):
            back.append(f"🔊 {cell(i.get('pronunciacao'))}")
        if i.get("traducao_frase"):
            back.append(cell(i.get("traducao_frase")))
        if i.get("literal"):
            back.append(f"📖 {cell(i.get('literal'))}")
        if i.get("nota"):
            back.append(f"💡 {cell(i.get('nota'))}")
        if i.get("exemplo"):
            back.append(f"<i>{cell(i.get('exemplo'))}</i>" + (f" — {cell(i.get('exemplo_traducao'))}" if i.get("exemplo_traducao") else ""))
        study, support = i.get("idioma_origem", ""), i.get("idioma_destino", "")
        pair = f"{study}→{support}" if study and support else study
        tag_pair = f"{study}_{support}".replace(" ", "_") if study and support else study.replace(" ", "_")
        tags = " ".join(t for t in ("aiyori", tag_pair) if t)
        rows.append(f"{front}\t{'<br>'.join(back)}\t{cell(pair)}\t{tags}")
    path = Path(path)
    path.write_text("\n".join(rows) + "\n", encoding="utf-8")
    return path
