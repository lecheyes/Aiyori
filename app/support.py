"""Apoio ao projeto (não-invasivo): lê support_config.json (ao lado do .exe) e conta vídeos traduzidos."""
from __future__ import annotations

import json
from pathlib import Path

from app_paths import BASE_DIR, resource_path

SUPPORT_PATH = BASE_DIR / "support_config.json"
DEFAULT = {
    "pix_chave": "",
    "pix_nome": "",
    "link_apoio_br": "",
    "link_apoio_global": "",
    "link_github": "",
}
BANNER_EVERY = 5  # banner discreto a cada 5 vídeos traduzidos


def load() -> dict:
    data = dict(DEFAULT)
    if not SUPPORT_PATH.exists():
        try:
            SUPPORT_PATH.write_text(json.dumps(DEFAULT, ensure_ascii=False, indent=2), encoding="utf-8")
        except Exception:
            pass
    try:
        data.update({k: str(v) for k, v in json.loads(SUPPORT_PATH.read_text(encoding="utf-8")).items() if k in DEFAULT})
    except Exception:
        pass
    return data


def qr_path() -> Path | None:
    """QR Code do Pix (app/pix_qr.png ou pix_qr.png ao lado do .exe), se existir."""
    for p in (BASE_DIR / "pix_qr.png", resource_path("pix_qr.png")):
        if p.exists():
            return p
    return None


def safe_https(url: str) -> str:
    """Só links https:// são abertos (support_config.json é editável)."""
    url = (url or "").strip()
    return url if url.lower().startswith("https://") else ""


def has_content(cfg: dict) -> bool:
    return bool(cfg.get("pix_chave") or any(safe_https(cfg.get(k, "")) for k in ("link_apoio_br", "link_apoio_global", "link_github")))


def open_https(url: str) -> None:
    import webbrowser
    u = safe_https(url)
    if u:
        webbrowser.open(u)
