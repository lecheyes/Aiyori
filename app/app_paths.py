"""Caminhos do Aiyori — funcionam rodando via Python (.py) e empacotado (Aiyori.exe / PyInstaller)."""
from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

APP_NAME = "Aiyori"
APP_VERSION = "1.0.0"

FROZEN = bool(getattr(sys, "frozen", False))
if FROZEN:
    # dados do usuário (config.json, glossarios/, cache/, models/) ficam ao lado do Aiyori.exe
    BASE_DIR = Path(os.path.dirname(sys.executable)).resolve()
else:
    BASE_DIR = Path(__file__).resolve().parent.parent

MODELS_DIR = BASE_DIR / "models"
ARGOS_DIR = MODELS_DIR / "argos"
ARGOS_PACKAGES_DIR = ARGOS_DIR / "packages"
WHISPER_DIR = MODELS_DIR / "whisper"
GLOSSARY_DIR = BASE_DIR / "glossarios"
CACHE_DIR = BASE_DIR / "cache"
TMP_DIR = CACHE_DIR / "tmp"


def resource_path(name: str) -> Path:
    """Arquivos embutidos no executável (icone.ico, logo.png): sys._MEIPASS no .exe, app/ no .py."""
    base = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent))
    p = base / name
    return p if p.exists() else Path(__file__).resolve().parent / name


def player_ui_dir() -> Path:
    """HTML/CSS/JS do Player Web Local de Estudo (`app/player_ui` no .py, `_MEIPASS/player_ui` no .exe)."""
    return resource_path("player_ui")


def _silence_streams() -> None:
    """Sem console (--noconsole) sys.stdout/stderr são None e quebram uvicorn/tqdm/print."""
    if sys.stdout is None:
        sys.stdout = open(os.devnull, "w", encoding="utf-8")
    if sys.stderr is None:
        sys.stderr = open(os.devnull, "w", encoding="utf-8")


def _no_console_subprocesses() -> None:
    """Toda chamada subprocess (ffmpeg, yt-dlp, powershell) sem abrir janela preta no Windows."""
    if sys.platform != "win32" or getattr(subprocess.Popen, "_aiyori_patched", False):
        return
    original_init = subprocess.Popen.__init__

    def patched_init(self, *args, **kwargs):
        kwargs["creationflags"] = kwargs.get("creationflags", 0) | subprocess.CREATE_NO_WINDOW
        original_init(self, *args, **kwargs)

    subprocess.Popen.__init__ = patched_init
    subprocess.Popen._aiyori_patched = True


def setup_env() -> None:
    """Cria as pastas e aponta argostranslate/HuggingFace para dentro do projeto (portátil)."""
    _silence_streams()
    _no_console_subprocesses()
    for d in (ARGOS_PACKAGES_DIR, ARGOS_DIR / "cache", WHISPER_DIR, GLOSSARY_DIR, CACHE_DIR, TMP_DIR):
        d.mkdir(parents=True, exist_ok=True)
    # Lidos pelo argostranslate.settings no momento do import
    os.environ.setdefault("ARGOS_PACKAGES_DIR", str(ARGOS_PACKAGES_DIR))
    os.environ.setdefault("XDG_CACHE_HOME", str(ARGOS_DIR / "cache"))
    os.environ.setdefault("XDG_DATA_HOME", str(ARGOS_DIR))
    os.environ.setdefault("ARGOS_DEVICE_TYPE", "cpu")
    os.environ.setdefault("HF_HUB_DISABLE_TELEMETRY", "1")
    os.environ.setdefault("HF_HUB_DISABLE_SYMLINKS_WARNING", "1")
    os.environ.setdefault("HF_HUB_DISABLE_PROGRESS_BARS", "1")
