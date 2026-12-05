"""Modo Estudante multi-idiomas (estudo + apoio): plano A/B/S/C, tradução de 3 idiomas em lote único (parsing +
anti-falas puladas), prefs study_lang e exportação Anki estudo→apoio. Offline: nada consome cota da IA.
Uso: python tests/test_study.py
"""
from __future__ import annotations

import json
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "app"))

import config_manager  # noqa: E402
import llm_client  # noqa: E402
import vocab_manager  # noqa: E402
from glossary_manager import GlossaryManager  # noqa: E402
from translator_engine import TranslatorEngine, study_plan  # noqa: E402

ok = bad = 0


def check(name, cond, detail=""):
    global ok, bad
    ok += bool(cond)
    bad += not cond
    print(("✔ " if cond else "✖ ") + name + (f"\n     {detail}" if detail else ""))


# ---------------------------------------------------------------- plano A/B/S/C
check("Plano A: study original / igual ao idioma do vídeo / src auto",
      study_plan("en", "pt-BR", "original") == "A" and study_plan("en", "pt-BR", "en") == "A" and study_plan("auto", "pt-BR", "ru") == "A")
check("Plano B: estudo ≠ original e apoio = idioma do vídeo", study_plan("en", "en", "ru") == "B")
check("Plano S: estudo = apoio (1 tradução)", study_plan("en", "pt-BR", "pt-BR") == "S")
check("Plano C: ponte de 3 idiomas (en → ru + pt-BR)", study_plan("en", "pt-BR", "ru") == "C")

# ---------------------------------------------------------------- prompts
sp = llm_client.dual_system_prompt("en", "pt-BR", "ru")
check("Prompt de 3 idiomas cita apoio, estudo e o formato id/support/study",
      "Brazilian Portuguese" in sp and "Russian" in sp and '"support"' in sp and '"study"' in sp and "ZERO CENSORSHIP" in sp)
ex = llm_client.EXPLAIN_PROMPT.format(source_language="Russian", target_language="Brazilian Portuguese")
check("Prompt de explicação pede 'pronunciation' (romanização + guia no idioma de apoio)", '"pronunciation"' in ex and "romanization" in ex and "IPA" in ex)

# ---------------------------------------------------------------- parse_dual_array + anti-falas puladas
good = json.dumps([{"id": 1, "support": "Olá", "study": "Привет"}, {"id": 2, "support": "Tchau", "study": "Пока"}], ensure_ascii=False)
r = llm_client.parse_dual_array(good, 2)
check("parse_dual_array: id → {t: apoio, y: estudo}", r == [{"t": "Olá", "y": "Привет"}, {"t": "Tchau", "y": "Пока"}], str(r))
partial = json.dumps([{"id": 1, "support": "Olá", "study": "Привет"}, {"id": 2, "support": "Tchau"}, {"id": 4, "support": "x", "study": "y"}], ensure_ascii=False)
r = llm_client.parse_dual_array(partial, 3)
check("Campo faltando (ou id fora da faixa) = fala pulada (None)", r[0] and r[1] is None and r[2] is None, str(r))
trunc = good[:-12]  # resposta cortada: aproveita os itens completos
r = llm_client.parse_dual_array(trunc, 2)
check("Resposta truncada: aproveita os itens completos", r[0] == {"t": "Olá", "y": "Привет"}, str(r))
try:
    llm_client.parse_dual_array("sem json", 1)
    check("Sem JSON → LLMError", False)
except llm_client.LLMError:
    check("Sem JSON → LLMError", True)


# ---------------------------------------------------------------- _llm_dual_chunk: reenvio só das faltantes, sem pular nenhuma
class FakeClient:
    provider = "fake"

    def __init__(self, answers):
        self.answers, self.calls = answers, []

    def translate_dual(self, lines, src, support, study, terms, context):
        self.calls.append(list(lines))
        return [self.answers.get(t) for t in lines]


eng = TranslatorEngine(GlossaryManager(ROOT / "glossarios"), log=lambda *_: None)
lines = ["Hello there my friend", "I really mean it, man", "Whatever"]
c1 = FakeClient({lines[0]: {"t": "Olá, meu amigo", "y": "Привет, мой друг"},
                 lines[1]: {"t": "I really mean it, man", "y": "Я серьёзно, чувак"},  # apoio não traduzido → inválida
                 lines[2]: None})
c2 = FakeClient({lines[1]: {"t": "Estou falando sério, cara", "y": "Я серьёзно, чувак"}, lines[2]: {"t": "Tanto faz", "y": "Неважно"}})
out = eng._llm_dual_chunk(lines, [], [c1, c2], "en", "pt-BR", "ru", {})
check("Lote único de 3 idiomas + reenvio só das faltantes/não traduzidas ao provedor alternativo",
      all(out) and len(c1.calls) == 1 and c2.calls == [[lines[1], lines[2]]], str(out))
check("Cada fala traz apoio E estudo", all(o["t"] and o["y"] for o in out), str(out))

# ---------------------------------------------------------------- prefs study_lang (config.json temporário)
tmp = Path(tempfile.mkdtemp(prefix="aiyori-study-"))
real_cfg = config_manager.CONFIG_PATH
config_manager.CONFIG_PATH = tmp / "config.json"
try:
    p = config_manager.prefs()
    check("study_lang padrão = 'original'", p["study_lang"] == "original" and p["study_ts"] == 0, str(p))
    p = config_manager.set_pref("study_lang", "ru", 1234)
    check("set_pref('study_lang') grava valor + carimbo", p["study_lang"] == "ru" and p["study_ts"] == 1234, str(p))
    p = config_manager.set_pref("study_lang", "klingon", 1235)
    check("Idioma inválido volta para 'original'", p["study_lang"] == "original", str(p))
finally:
    config_manager.CONFIG_PATH = real_cfg

# ---------------------------------------------------------------- Anki: frente = estudo, verso = apoio (+ pronúncia) e par
vocab_manager.VOCAB_PATH = tmp / "vocabulario.json"
vocab_manager.save({"termo": "привет", "frase": "Привет, мир", "traducao": "olá", "traducao_frase": "Olá, mundo",
                    "pronunciacao": "privét · \"pri-viét\"", "idioma_origem": "ru", "idioma_destino": "pt-BR"})
tsv = vocab_manager.export_anki(tmp / "anki.tsv").read_text(encoding="utf-8").splitlines()
row = tsv[-1].split("\t")
check("Anki: cabeçalho com coluna Par", tsv[2] == "#columns:Frente\tVerso\tPar\tTags", tsv[2])
check("Anki: Frente = texto no idioma de estudo, Verso = apoio + pronúncia",
      "привет" in row[0] and "Привет, мир" in row[0] and "olá" in row[1] and "Olá, mundo" in row[1] and "pri-viét" in row[1], str(row))
check("Anki: par ru→pt-BR como coluna e tag limpa", row[2] == "ru→pt-BR" and "ru_pt-BR" in row[3].split(), str(row))

print(f"\nTotal: {ok} ok, {bad} falha(s)")
sys.exit(1 if bad else 0)
