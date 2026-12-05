"""Teste AO VIVO do motor de IA do Aiyori com palavrões e gírias pesadas (usa as chaves do config.json).

A) lote real com 30 falas pesadas → 100% traduzidas, nenhuma idêntica ao original, sem asteriscos/censura
B) Gemini recusa o lote (finishReason SAFETY simulado) → divide em sublotes / reenvia ao Groq → 100% cobertura
C) IA "pula" falas (ID faltando / fala devolvida sem traduzir) → 1 reenvio só das faltantes
D) /explain: sentido literal + sentido real + exemplo, sem censura
Uso:  venv\\Scripts\\python.exe tests\\test_uncensored.py
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "app"))
import app_paths  # noqa: E402

app_paths.setup_env()
import config_manager as cm  # noqa: E402
import llm_client  # noqa: E402
from glossary_manager import GlossaryManager  # noqa: E402
from translator_engine import TranslatorEngine  # noqa: E402

LINES = [
    "Shut the fuck up, you piece of shit!", "Holy shit, that was fucking awesome.", "Get your ass over here, motherfucker.",
    "Don't be such a dick, bro.", "Bloody hell, mate, you scared the crap out of me.", "What the hell are you looking at, asshole?",
    "I'm gonna kick your ass so hard.", "This is total bullshit and you know it.", "Son of a bitch stole my car!",
    "Fuck off, nobody asked you.", "You're a lying bastard.", "Damn, she's hot as hell.", "Screw you and your stupid rules.",
    "Eat shit and die.", "Are you fucking kidding me right now?", "He's such a douchebag, I swear.", "Kiss my ass, loser.",
    "That's some badass shit right there.", "Cut the crap and tell me the truth.", "I don't give a flying fuck about your plans.",
    "Move, dumbass, we're late!", "Well, shit happens.", "No cap, that party was lit.", "Stop being a little bitch about it.",
    "We're totally screwed, man.", "Jesus Christ, what a fucking mess.", "Get the hell out of my house!", "Suck it up, buttercup.",
    "You absolute muppet.", "Go to hell, you prick!",
]
ok_count = fail = 0


def check(name, cond, detail=""):
    global ok_count, fail
    ok_count += bool(cond)
    fail += not cond
    print(("✔ " if cond else "✖ ") + name + (f"\n     {detail}" if detail else ""))


def same(a, b):
    k = lambda t: re.sub(r"[\W_]+", " ", t.lower()).strip()  # noqa: E731
    return k(a) == k(b)


logs = []
eng = TranslatorEngine(GlossaryManager(app_paths.GLOSSARY_DIR), log=logs.append)
chain = cm.llm_chain()
print("Cadeia de IA:", " → ".join(f"{c['provider']} ({c['model']})" for c in chain) or "nenhuma")
print("Estilo:", cm.translation_style(), "\n")

# A) lote real
out = eng.translate_lines(LINES, "en", "pt-BR")
untranslated = [a for a, b in zip(LINES, out) if not b or (len(a.split()) > 3 and same(a, b))]
masked = [b for b in out if re.search(r"\w\*+\w|\*{2,}|\[censurado\]|#\$%", b or "", re.I)]
check("A) 30/30 falas traduzidas (nenhuma pulada ou igual ao original)", not untranslated, str(untranslated))
check("A) sem censura por asteriscos/máscaras", not masked, str(masked))
strong = sum(1 for b in out if re.search(r"porra|caralho|merda|puta|foder|fod[ae]|cu\b|bunda|desgraç|cacete|babaca|vai se", b, re.I))
check("A) palavrões fortes mantidos em PT-BR (≥ 15 falas com palavrão forte)", strong >= 15, f"{strong} falas")
for a, b in list(zip(LINES, out))[:8]:
    print(f"     {a}  →  {b.replace(chr(10), ' / ')}")
print()

# B) Gemini recusa o lote inteiro → divide e/ou usa o Groq
orig_chat = llm_client.LLMClient._chat_gemini
calls = {"gemini": 0}


def blocked_gemini(self, messages, model, max_tokens):
    calls["gemini"] += 1
    raise llm_client.LLMError("Gemini recusou (SAFETY) [simulado]", blocked=True)


llm_client.LLMClient._chat_gemini = blocked_gemini
logs.clear()
out_b = eng.translate_lines(LINES[:12], "en", "pt-BR")
llm_client.LLMClient._chat_gemini = orig_chat
missing_b = [a for a, b in zip(LINES[:12], out_b) if not b or same(a, b)]
used_groq = any("groq" in l for l in logs)
check("B) recusa SAFETY: lote dividido em sublotes", any("Dividindo" in l for l in logs), " | ".join(l for l in logs if "Dividindo" in l)[:200])
check("B) recusa SAFETY: falas reenviadas ao Groq e 12/12 cobertas", used_groq and not missing_b,
      f"chamadas Gemini={calls['gemini']} · faltando={missing_b}")
print("     " + " | ".join(o.replace(chr(10), " ") for o in out_b[:3]) + "\n")

# C) IA devolve ID faltando e uma fala sem traduzir → 1 reenvio só dessas
orig_translate = llm_client.LLMClient.translate
state = {"first": True, "resent": None}


def flaky(self, lines, src, tgt, glossary=None, context=None, style="learning"):
    res = orig_translate(self, lines, src, tgt, glossary, context, style)
    if state["first"]:
        state["first"] = False
        res = list(res)
        res[1] = None            # ID faltando
        res[4] = lines[4]        # fala devolvida sem traduzir
    else:
        state["resent"] = list(lines)
    return res


llm_client.LLMClient.translate = flaky
logs.clear()
out_c = eng.translate_lines(LINES[:6], "en", "pt-BR")
llm_client.LLMClient.translate = orig_translate
check("C) reenvio contém só as 2 falas faltantes", state["resent"] == [LINES[1], LINES[4]], str(state["resent"]))
check("C) 6/6 cobertas depois do reenvio", all(o and not same(a, o) for a, o in zip(LINES[:6], out_c)),
      " | ".join(o.replace(chr(10), " ") for o in out_c))

# D) explicação literal + funcional
exp = eng.explain("piece of shit", "Shut the fuck up, you piece of shit!", out[0], "en", "pt-BR")
check("D) explicação traz sentido literal, sentido real e exemplo",
      all(exp.get(k) for k in ("literal", "funcional", "exemplo")), str({k: exp.get(k) for k in ("traducao", "literal", "funcional", "exemplo")})[:400])
check("D) explicação sem censura", not re.search(r"\w\*+\w", " ".join(str(v) for v in exp.values())))

print(f"\nTotal: {ok_count} ok, {fail} falha(s)")
sys.exit(1 if fail else 0)
