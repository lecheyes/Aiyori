"""Release anti-vazamento (usado por 5_Gerar_Release_v1.bat). Versão = APP_VERSION de app/app_paths.py.

1. Ressincroniza dist/Aiyori/ (3_Gerar_Portatil.bat /syncOnly) e regera os pacotes mobile.
2. Varredura: chaves de API (AIza, gsk_, sk-), "keys" não vazio, vocabulario.json não vazio, obra-*.json
   em dist/ e dentro dos .zip — qualquer achado aborta com erro vermelho.
3. Gera dist/release/Aiyori-v<versão>-Windows.zip, copia os zips mobile com sufixo e cria SHA256SUMS.txt.
"""
from __future__ import annotations

import hashlib
import json
import re
import shutil
import subprocess
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def read_version(default: str = "1.0.0") -> str:
    """Versão única = APP_VERSION em app/app_paths.py (lida por regex: roda isolado, sem importar app/)."""
    try:
        m = re.search(r'^APP_VERSION\s*=\s*["\']([^"\']+)["\']',
                      (ROOT / "app" / "app_paths.py").read_text(encoding="utf-8"), re.M)
        return m.group(1) if m else default
    except OSError:
        return default


def manifest_version() -> str:
    try:
        return json.loads((ROOT / "extension" / "manifest.json").read_text(encoding="utf-8")).get("version", "")
    except (OSError, ValueError):
        return ""


VERSION = read_version()
DIST = ROOT / "dist" / "Aiyori"
MOBILE = ROOT / "dist" / "mobile"
REL = ROOT / "dist" / "release"
KEY_RE = re.compile(rb"(AIza[0-9A-Za-z_\-]{30,}|gsk_[0-9A-Za-z]{20,}|sk-[0-9A-Za-z_\-]{20,})")
TEXT_EXT = {".json", ".js", ".html", ".css", ".md", ".txt", ".bat", ".py", ".tsv"}
SKIP_TOP = {"_internal", "models"}  # bibliotecas/modelos: binários grandes, sem dados do usuário
RED, GREEN, END = "\033[91m", "\033[92m", "\033[0m"
problems: list[str] = []


def run(cmd: list[str]) -> None:
    print("  $", " ".join(cmd))
    r = subprocess.run(cmd, cwd=ROOT, shell=False)
    if r.returncode != 0:
        fail(f"comando falhou ({r.returncode}): {' '.join(cmd)}")


def fail(msg: str) -> None:
    print(f"{RED}[ERRO] {msg}{END}")
    sys.exit(1)


def check_blob(name: str, data: bytes) -> None:
    base = name.replace("\\", "/").rsplit("/", 1)[-1].lower()
    if re.fullmatch(r"obra-.*\.json", base):
        problems.append(f"{name}: glossário pessoal obra-*.json")
    if re.fullmatch(r"aiyori-cards.*\.(json|tsv|txt)", base):
        problems.append(f"{name}: backup pessoal dos cartões")
    if base == "vocabulario.json":
        try:
            if json.loads(data.decode("utf-8-sig") or "[]") != []:
                problems.append(f"{name}: vocabulario.json não está vazio")
        except Exception:
            problems.append(f"{name}: vocabulario.json inválido")
    if base == "config.json":
        try:
            keys = (json.loads(data.decode("utf-8-sig")).get("llm") or {}).get("keys")
            if keys:
                problems.append(f"{name}: \"keys\" não vazio")
        except Exception:
            problems.append(f"{name}: config.json inválido")
    if Path(base).suffix in TEXT_EXT:
        m = KEY_RE.search(data)
        if m:
            problems.append(f"{name}: possível chave de API ({m.group(0)[:6].decode(errors='replace')}…)")


def scan_dir(root: Path) -> int:
    n = 0
    for p in root.rglob("*"):
        if not p.is_file():
            continue
        rel = p.relative_to(root)
        if rel.parts and rel.parts[0] in SKIP_TOP:
            continue
        n += 1
        if p.stat().st_size > 16 * 1024 * 1024 and p.suffix.lower() not in TEXT_EXT:
            continue
        check_blob(str(rel), p.read_bytes())
    return n


def scan_zip(path: Path) -> int:
    n = 0
    with zipfile.ZipFile(path) as z:
        for info in z.infolist():
            if info.is_dir():
                continue
            parts = info.filename.split("/")
            if len(parts) > 1 and parts[1] in SKIP_TOP:
                continue
            n += 1
            if info.file_size > 16 * 1024 * 1024:
                continue
            check_blob(f"{path.name}:{info.filename}", z.read(info))
    return n


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def main() -> int:
    mv = manifest_version()
    if mv != VERSION:
        fail(f"Versão divergente: app/app_paths.py = {VERSION}, extension/manifest.json = {mv or '?'}")
    print("1/3 Sincronizando dist/Aiyori e pacotes mobile ...")
    if not (DIST / "Aiyori.exe").exists():
        fail("dist/Aiyori/Aiyori.exe não existe: rode 3_Gerar_Portatil.bat antes.")
    run(["cmd", "/c", str(ROOT / "3_Gerar_Portatil.bat"), "/syncOnly"])
    run(["cmd", "/c", str(ROOT / "4_Empacotar_Mobile.bat"), "/nopause"])

    print("2/3 Varredura anti-vazamento ...")
    mobile_zips = sorted(MOBILE.glob("*.zip"))
    if len(mobile_zips) < 2:
        fail("pacotes mobile ausentes em dist/mobile.")
    total = scan_dir(DIST) + sum(scan_zip(z) for z in mobile_zips)

    if problems:
        for pr in problems:
            print(f"{RED}[VAZAMENTO] {pr}{END}")
        fail(f"{len(problems)} problema(s) — release abortado.")
    if "--scan-only" in sys.argv:
        print(f"{GREEN}[OK] varredura limpa ({total} arquivos); --scan-only: sem empacotar.{END}")
        return 0

    print("3/3 Empacotando release ...")
    if REL.exists():
        shutil.rmtree(REL)
    REL.mkdir(parents=True)
    win = REL / f"Aiyori-v{VERSION}-Windows.zip"
    with zipfile.ZipFile(win, "w", zipfile.ZIP_DEFLATED) as z:
        for p in sorted(DIST.rglob("*")):
            if p.is_file():
                z.write(p, ("Aiyori/" + p.relative_to(DIST).as_posix()))
    total += scan_zip(win)
    for z in mobile_zips:
        shutil.copy2(z, REL / f"{z.stem}-v{VERSION}.zip")

    if problems:
        for pr in problems:
            print(f"{RED}[VAZAMENTO] {pr}{END}")
        shutil.rmtree(REL, ignore_errors=True)
        fail(f"{len(problems)} problema(s) — release abortado e removido.")

    lines = [f"{sha256(p)}  {p.name}" for p in sorted(REL.glob("*.zip"))]
    (REL / "SHA256SUMS.txt").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"{GREEN}[OK] varredura limpa ({total} arquivos). Release em {REL}{END}")
    print("\n".join(lines))
    return 0


if __name__ == "__main__":
    sys.exit(main())
