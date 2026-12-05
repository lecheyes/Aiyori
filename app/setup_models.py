"""Baixa os modelos offline (executado pelo 1_Instalar_Dependencias.bat).

Uso: python app/setup_models.py [--whisper small] [--sem-whisper]
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import app_paths  # noqa: E402

app_paths.setup_env()

from glossary_manager import GlossaryManager  # noqa: E402
from translator_engine import DEFAULT_PAIRS, TranslatorEngine  # noqa: E402


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--whisper", default="small", help="tiny | base | small | medium | large-v3")
    ap.add_argument("--sem-whisper", action="store_true")
    args = ap.parse_args()

    engine = TranslatorEngine(GlossaryManager(app_paths.GLOSSARY_DIR))
    engine.ensure_packages(DEFAULT_PAIRS)
    print("Pacotes argostranslate instalados:", ", ".join(engine.installed_pairs()) or "nenhum")
    print("Teste en->pt:", engine.translate_text("Hello, how are you?", "en", "pt"))

    if not args.sem_whisper:
        from whisper_engine import WhisperEngine

        WhisperEngine(args.whisper, device="cpu").load()
        print(f"Modelo Whisper '{args.whisper}' pronto em {app_paths.WHISPER_DIR}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
