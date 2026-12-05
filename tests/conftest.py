"""`pytest` na raiz roda a suíte inteira: os testes em formato de script entram por test_scripts.py."""
import importlib.util

import pytest

# test_api/test_study: scripts executados via test_scripts.py (um deles encerra o processo ao ser importado).
# test_uncensored: AO VIVO (consome a cota da IA do usuário) — só rode manualmente.
collect_ignore = ["test_api.py", "test_study.py", "test_uncensored.py"]


def pytest_collection_modifyitems(items):
    if importlib.util.find_spec("fastapi"):
        return
    for item in items:
        if item.name == "test_bridge_endpoint":  # coberto pelo script completo, com o Python do venv
            item.add_marker(pytest.mark.skip(reason="fastapi ausente neste Python"))
