"""Testes dos endpoints da ponte FastAPI do Aiyori (/health, /translate, /translate-episode, /explain, /vocab/*, /support).

Uso:  venv\\Scripts\\python.exe tests\\test_api.py           (usa a IA configurada em config.json, se houver)
      venv\\Scripts\\python.exe tests\\test_api.py --offline (força tradução/explicação offline)
O servidor sobe numa porta livre e o Caderno usa um arquivo temporário (o vocabulario.json real não é tocado).
"""
from __future__ import annotations

import json
import socket
import sys
import tempfile
import time
import urllib.error
import urllib.request
from pathlib import Path

APP = Path(__file__).resolve().parent.parent / "app"
sys.path.insert(0, str(APP))

import app_paths  # noqa: E402

app_paths.setup_env()

import bridge_server  # noqa: E402
import config_manager  # noqa: E402
import vocab_manager  # noqa: E402
from glossary_manager import GlossaryManager  # noqa: E402
from translator_engine import TranslatorEngine  # noqa: E402

OFFLINE = "--offline" in sys.argv
results: list[tuple[str, bool, str]] = []


def check(name: str, cond: bool, detail: str = "") -> None:
    results.append((name, bool(cond), detail))


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def call(port: int, path: str, body=None, method=None, timeout=120):
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(f"http://127.0.0.1:{port}{path}", data=data, method=method or ("POST" if data else "GET"),
                                 headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.status, json.loads(r.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        return e.code, {"detail": e.read().decode("utf-8", "replace")}


def main() -> int:
    tmp = Path(tempfile.mkdtemp(prefix="aiyori-test-"))
    vocab_manager.VOCAB_PATH = tmp / "vocabulario.json"
    if OFFLINE:
        config_manager.active_llm = lambda cfg=None: None

    port = free_port()
    bridge_server.configured_port = lambda: port
    logs: list[str] = []
    g = GlossaryManager(app_paths.GLOSSARY_DIR)
    eng = TranslatorEngine(g, log=logs.append)
    srv = bridge_server.BridgeServer(eng, g, logs.append)
    assert srv.start(), "servidor não subiu"
    for _ in range(50):
        try:
            call(port, "/health", timeout=2)
            break
        except Exception:
            time.sleep(0.2)

    try:
        st, h = call(port, "/health")
        check("/health responde como Aiyori", st == 200 and h.get("app") == "Aiyori", str(h))

        # /translate offline (Argos) — sempre disponível
        t0 = time.time()
        st, r = call(port, "/translate", {"texts": ["Hello, how are you?", "Thank you very much!"],
                                          "source": "en", "target": "pt-BR", "allow_llm": False})
        tr = r.get("translations", [])
        check("/translate offline (en→pt-BR)", st == 200 and len(tr) == 2 and all(tr) and tr[0] != "Hello, how are you?",
              f"{tr} ({time.time() - t0:.1f}s)")

        # /translate pelo motor configurado (IA, se houver chave) para outro idioma de destino
        st, r = call(port, "/translate", {"texts": ["You gotta be kidding me!", "Let's grab some coffee."],
                                          "source": "en", "target": "es", "allow_llm": True})
        tr = r.get("translations", [])
        check(f"/translate {'offline' if OFFLINE or not config_manager.active_llm() else 'IA'} (en→es)",
              st == 200 and len(tr) == 2 and all(tr), str(tr))

        # /translate-episode: legenda inteira (VTT) → falas com original (o) e tradução (t)
        vtt = "WEBVTT\n\n00:00:01.000 --> 00:00:02.500\nWhere are you going?\n\n00:00:03.000 --> 00:00:04.000\nHome.\n"
        st, r = call(port, "/translate-episode", {"content": vtt, "format": "vtt", "source": "en", "target": "pt-BR"})
        cues = r.get("cues", [])
        check("/translate-episode devolve t + o (legenda dupla)",
              st == 200 and len(cues) == 2 and cues[0].get("o") == "Where are you going?" and cues[0].get("t"), str(cues)[:200])

        # /explain (Modo Estudante): IA no idioma de destino, ou tradução offline
        st, r = call(port, "/explain", {"word": "kidding", "sentence": "You gotta be kidding me!",
                                        "translation": "Você só pode estar brincando!", "source": "en", "target": "pt-BR"})
        check(f"/explain ({r.get('engine', '?')})", st == 200 and r.get("traducao"), json.dumps(r, ensure_ascii=False)[:220])
        st, r = call(port, "/explain", {"word": "  "})
        check("/explain rejeita palavra vazia (400)", st == 400, str(st))

        # Caderno de Estudos
        item = {"termo": "kidding", "frase": "You gotta be kidding me!", "traducao": "brincando",
                "idioma_origem": "en", "idioma_destino": "pt-BR", "nota": "gíria"}
        st, r = call(port, "/vocab/save", item)
        saved = r.get("item", {})
        check("/vocab/save cria item com id", st == 200 and saved.get("id"), str(r)[:160])
        st, r = call(port, "/vocab/save", {**item, "nota": "atualizado"})
        st2, lst = call(port, "/vocab/list")
        check("/vocab/save não duplica (atualiza)", st == 200 and len(lst.get("items", [])) == 1
              and lst["items"][0].get("nota") == "atualizado", str(lst)[:160])
        call(port, "/vocab/save", {"termo": "ねこ", "frase": "ねこがいる", "idioma_origem": "ja"})
        st, lst = call(port, "/vocab/list?lang=ja")
        check("/vocab/list filtra por idioma", st == 200 and [i["termo"] for i in lst["items"]] == ["ねこ"], str(lst)[:160])
        st, lst = call(port, "/vocab/list?q=kidd")
        check("/vocab/list busca por texto", st == 200 and len(lst["items"]) == 1)
        st, _ = call(port, "/vocab/save", {"termo": "", "frase": ""})
        check("/vocab/save rejeita item vazio (400)", st == 400, str(st))
        anki = vocab_manager.export_anki(tmp / "anki.tsv")
        rows = anki.read_text(encoding="utf-8").splitlines()
        check("Exportar para Anki (.tsv)", rows[0] == "#separator:tab" and len(rows) == 5 and rows[-1].count("\t") == 3, rows[-1][:120])  # Frente, Verso, Par (estudo→apoio), Tags
        st, _ = call(port, f"/vocab/{saved.get('id')}", method="DELETE")
        st2, lst = call(port, "/vocab/list")
        check("DELETE /vocab/{id}", st == 200 and len(lst["items"]) == 1, str(lst)[:120])

        st, sup = call(port, "/support")
        check("/support devolve as chaves do support_config.json",
              st == 200 and set(sup) >= {"pix_chave", "link_apoio_br", "link_apoio_global", "link_github"}, str(sup))

        # /prefs: "Ocultar legenda nativa" sincronizada com a extensão (config.json temporário; vence o ts mais novo)
        real_cfg = config_manager.CONFIG_PATH
        config_manager.CONFIG_PATH = tmp / "config.json"
        try:
            st, p0 = call(port, "/prefs")
            check("GET /prefs padrão = ocultar (true)", st == 200 and p0["hide_native_subtitles"] is True, str(p0))
            st, p1 = call(port, "/prefs", {"hide_native_subtitles": False, "hide_native_ts": 2000})
            st, p2 = call(port, "/prefs", {"hide_native_subtitles": True, "hide_native_ts": 1000})  # mais antigo: ignorado
            saved_ui = json.loads((tmp / "config.json").read_text(encoding="utf-8"))["ui"]
            check("POST /prefs grava no config.json e ignora alteração mais antiga",
                  p1["hide_native_subtitles"] is False and p2["hide_native_subtitles"] is False
                  and saved_ui["hide_native_subtitles"] is False and saved_ui["hide_native_ts"] == 2000, str(saved_ui))
            st, p3 = call(port, "/prefs", {"student_invert_subtitles": False, "student_invert_ts": 3000})
            saved_ui = json.loads((tmp / "config.json").read_text(encoding="utf-8"))["ui"]
            check("POST /prefs: student_invert_subtitles (padrão true) sincroniza sem mexer na legenda nativa",
                  p0["student_invert_subtitles"] is True and p3["student_invert_subtitles"] is False
                  and saved_ui["student_invert_ts"] == 3000 and saved_ui["hide_native_subtitles"] is False, str(saved_ui))
        finally:
            config_manager.CONFIG_PATH = real_cfg
    finally:
        srv.stop()

    width = max(len(n) for n, _, _ in results)
    for name, ok, detail in results:
        print(f"{'✔' if ok else '✖'} {name.ljust(width)}  {'' if ok else detail}")
        if ok and detail and ("explain" in name or "IA" in name or "es)" in name):
            print(f"    ↳ {detail[:200]}")
    fails = sum(1 for _, ok, _ in results if not ok)
    print(f"\nTotal: {len(results) - fails} ok, {fails} falha(s)")
    return 1 if fails else 0


if __name__ == "__main__":
    raise SystemExit(main())
