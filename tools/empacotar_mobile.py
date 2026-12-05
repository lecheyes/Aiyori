"""Gera os pacotes da extensão para celular em dist/mobile/ (usado por 4_Empacotar_Mobile.bat).

  Aiyori-Android-Chromium.zip  cópia limpa de extension/ (Quetta, Mises e outros Chromium Android com suporte a extensões; Firefox Android é o recomendado)
  Aiyori-Android-Firefox.zip   igual, com manifest.json adaptado ao Firefox (gecko id + background.scripts);
                               o extension/manifest.json original NÃO é alterado.
Os zips usam "/" nos caminhos internos (o Compress-Archive do PowerShell 5 grava "\\" e quebra no Firefox).
"""
from __future__ import annotations

import json
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
EXT = ROOT / "extension"
OUT = ROOT / "dist" / "mobile"
def read_version(default: str = "1.0.0") -> str:
    """Versão única = APP_VERSION em app/app_paths.py (lida por regex: roda isolado, sem importar app/)."""
    import re
    try:
        m = re.search(r'^APP_VERSION\s*=\s*["\']([^"\']+)["\']',
                      (ROOT / "app" / "app_paths.py").read_text(encoding="utf-8"), re.M)
        return m.group(1) if m else default
    except OSError:
        return default


VERSION = read_version()
SKIP_DIRS = {"__pycache__", "node_modules", ".git"}
SKIP_SUFFIXES = {".bak", ".map", ".tmp", ".log"}


def files() -> list[Path]:
    out = []
    for p in sorted(EXT.rglob("*")):
        rel = p.relative_to(EXT)
        if not p.is_file() or any(part in SKIP_DIRS for part in rel.parts) or p.suffix.lower() in SKIP_SUFFIXES or p.name.lower().startswith("aiyori-cards"):
            continue
        out.append(p)
    return out


def firefox_manifest() -> str:
    m = json.loads((EXT / "manifest.json").read_text(encoding="utf-8-sig"))
    m.pop("minimum_chrome_version", None)
    m["version"] = VERSION
    bg = m.get("background") or {}
    script = bg.get("service_worker") or "background.js"
    m["background"] = {"scripts": ["srs_engine.js", script]}  # sem importScripts no Firefox
    m["browser_specific_settings"] = {"gecko": {
        "id": "aiyori@local.app",
        "strict_min_version": "128.0",  # world: "MAIN" nos content_scripts exige Firefox 128+
        # texto das legendas é enviado ao provedor de IA escolhido pelo usuário (AMO: websiteContent)
        "data_collection_permissions": {"required": ["websiteContent"]},
    },
        # sem esta chave o Firefox trata a extensão como só de computador; 142 = 1º Android com o consentimento acima
        "gecko_android": {"strict_min_version": "142.0"},
    }
    return json.dumps(m, ensure_ascii=False, indent=2) + "\n"


def build(name: str, manifest_override: str | None = None) -> Path:
    target = OUT / name
    if target.exists():
        target.unlink()
    with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED) as z:
        for p in files():
            arc = p.relative_to(EXT).as_posix()
            if arc == "manifest.json" and manifest_override is not None:
                z.writestr(arc, manifest_override)
            else:
                z.write(p, arc)
    return target


def main() -> int:
    if not (EXT / "manifest.json").exists():
        print("[ERRO] extension/manifest.json não encontrado.")
        return 1
    OUT.mkdir(parents=True, exist_ok=True)
    for z in (build("Aiyori-Android-Chromium.zip"), build("Aiyori-Android-Firefox.zip", firefox_manifest())):
        print(f"  {z.relative_to(ROOT)}  ({z.stat().st_size // 1024} KB)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
