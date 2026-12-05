"""Alinhamento 1:1 das falas da IA (app/llm_client.py): parse sempre por id; falas fundidas, ids repetidos ou itens a
mais geram LLMError(misaligned=True) para o lote ser dividido e refeito — nunca desloca as falas vizinhas. Offline."""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "app"))

import pytest  # noqa: E402

import llm_client as L  # noqa: E402


def items(ids):
    return json.dumps([{"id": i, "texto": f"T{i}"} for i in ids])


def test_out_of_order_and_gap_keep_ids():
    assert L.parse_json_array(json.dumps([{"id": 2, "texto": "B"}, {"id": 1, "texto": "A"}]), 2) == ["A", "B"]
    assert L.parse_json_array(items([1, 2, 4, 5]), 5) == ["T1", "T2", None, "T4", "T5"]


@pytest.mark.parametrize("ids", [[1, 2, 3, 4], [1, 2, 2, 3, 4], [1, 2, 3, 4, 5, 6]])
def test_merged_duplicated_or_extra_ids_are_rejected(ids):
    with pytest.raises(L.LLMError) as e:
        L.parse_json_array(items(ids), 5)
    assert e.value.misaligned and e.value.blocked


def test_truncated_response_keeps_complete_ids_only():
    out = L.parse_json_array('[{"id": 1, "texto": "A"}, {"id": 2, "tex', 4)
    assert out == ["A", None, None, None]


def test_dual_duplicate_id_rejected():
    body = json.dumps([{"id": 1, "support": "a", "study": "b"}, {"id": 1, "support": "c", "study": "d"}, {"id": 2, "support": "e", "study": "f"}])
    with pytest.raises(L.LLMError):
        L.parse_dual_array(body, 3)
