"""Executa os testes que são scripts (Python e Node), cada um num processo próprio.
Os que precisam do App (FastAPI) usam o Python do venv, quando existir."""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
VENV = ROOT / "venv" / "Scripts" / "python.exe"
APP_PY = str(VENV) if VENV.exists() else sys.executable


def run(cmd: list[str]) -> None:
    r = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True, encoding="utf-8", errors="replace",
                       env={**os.environ, "PYTHONIOENCODING": "utf-8"}, timeout=600)
    assert r.returncode == 0, (r.stdout + r.stderr)[-4000:]


@pytest.mark.parametrize("script, args", [
    ("test_api.py", ["--offline"]),   # nunca gasta cota da IA
    ("test_study.py", []),
    ("test_glossary_generator.py", []),
    ("test_video_subtitle_extractor.py", []),
    ("test_local_player.py", []),
])
def test_app_script(script, args):
    run([APP_PY, str(ROOT / "tests" / script), *args])


def test_version_consistent():
    """APP_VERSION (app/app_paths.py) = extension/manifest.json = tools (lidos por regex)."""
    import json
    import re

    app_v = re.search(r'^APP_VERSION\s*=\s*"([^"]+)"', (ROOT / "app" / "app_paths.py").read_text("utf-8"), re.M)
    man_v = json.loads((ROOT / "extension" / "manifest.json").read_text("utf-8"))["version"]
    assert app_v and app_v.group(1) == man_v
    for tool in ("empacotar_mobile.py", "gerar_release.py"):
        assert "VERSION = read_version()" in (ROOT / "tools" / tool).read_text("utf-8"), tool


def test_embed_detect_script():
    pytest.importorskip("playwright")
    run([sys.executable, str(ROOT / "tests" / "test_embed_detect.py")])


@pytest.mark.skipif(not shutil.which("node"), reason="node não encontrado")
@pytest.mark.parametrize("script", ["test_parsers.mjs", "test_study.mjs", "test_ai_fallback.mjs", "test_srs.mjs"])
def test_node_script(script):
    run(["node", str(ROOT / "tests" / script)])
