"""Testes do gerador de glossário por obra — 100% offline (HTTP e IA simulados, nenhuma cota gasta).

Uso:  venv\\Scripts\\python.exe tests\\test_glossary_generator.py     (ou pytest tests\\test_glossary_generator.py)
Cobre: limpeza de título (Crunchyroll/Netflix/YouTube), termos locais de .ass/.vtt, parsing AniList/TVMaze/Wikipedia,
slug obra-<slug> + sanitização de caminho, limite de 35 entradas, escrita atômica e endpoints da ponte.
"""
from __future__ import annotations

import json
import sys
import tempfile
import threading
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "app"))
import app_paths  # noqa: E402

app_paths.setup_env()
import glossary_generator as gg  # noqa: E402
from glossary_manager import GlossaryManager  # noqa: E402

ASS = """[Script Info]
Title: x
[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
Dialogue: 0,0:00:01.00,0:00:03.00,Default,Frieren,0,0,0,,{\\i1}We must leave, Himmel.{\\i0}
Dialogue: 0,0:00:04.00,0:00:06.00,Default,Fern,0,0,0,,Master Frieren, Stark is waiting.
Dialogue: 0,0:00:07.00,0:00:09.00,Default,Stark,0,0,0,,Then we go to the Eisen mountains, Frieren.
Dialogue: 0,0:00:10.00,0:00:12.00,Sign,Sign,0,0,0,,Welcome to the Eisen mountains
Dialogue: 0,0:00:13.00,0:00:15.00,Default,Frieren,0,0,0,,The Eisen road is long, Fern.
"""
VTT = """WEBVTT

00:00:01.000 --> 00:00:03.000
Thank you, Himmel the Hero.

00:00:04.000 --> 00:00:06.000
We trust Himmel the Hero again.

00:00:07.000 --> 00:00:09.000
Come on, Aura is near. Then Aura came.

00:00:10.000 --> 00:00:12.000
I think Aura is waiting.
"""


def test_clean_title():
    cases = {
        "Watch Frieren: Beyond Journey's End Episode 4 - The Journey - Crunchyroll": "Frieren: Beyond Journey's End",
        "Assistir Jujutsu Kaisen - Episódio 12 online": "Jujutsu Kaisen",
        "Frieren | Netflix": "Frieren",
        "Stranger Things S04E02 | Netflix": "Stranger Things",
        "(3) Solo Leveling Ep. 4 - YouTube": "Solo Leveling",
        "Watch Dandadan on Crunchyroll": "Dandadan",
        "Prime Video: The Boys - Season 3": "The Boys",
        "Cowboy Bebop": "Cowboy Bebop",
        "": "",
    }
    for raw, want in cases.items():
        got = gg.clean_title(raw)
        assert got == want, f"{raw!r} -> {got!r} (esperado {want!r})"


def test_extract_terms_ass_and_vtt():
    ass = gg.extract_terms(ASS)
    assert ass[:3] == ["Frieren", "Fern", "Stark"], ass  # coluna Name primeiro (Sign/Default ignorados)
    assert "Eisen" in ass  # recorrente no meio da frase
    vtt = gg.extract_terms(VTT)
    assert "Himmel" in vtt and "Aura" in vtt, vtt
    assert "Thank" not in vtt and "Come" not in vtt and "Then" not in vtt and "We" not in vtt, vtt
    big = "WEBVTT\n\n" + "\n".join(f"00:00:0{i % 9}.000 --> 00:00:0{i % 9 + 1}.000\nGo to Name{chr(65 + i % 26)}{chr(97 + i // 26)}x and Name{chr(65 + i % 26)}{chr(97 + i // 26)}x now\n" for i in range(80))
    assert len(gg.extract_terms(big)) <= gg.MAX_ENTRIES


def test_parse_apis():
    ani = gg.parse_anilist({"data": {"Media": {
        "title": {"romaji": "Sousou no Frieren", "english": "Frieren", "native": "葬送のフリーレン"},
        "description": "<p>An elf <b>mage</b>.</p>",
        "characters": {"edges": [{"role": "MAIN", "node": {"name": {"full": "Frieren", "native": "フリーレン"}, "gender": "Female"}},
                                 {"role": "SUPPORTING", "node": {"name": {"full": "Stark", "native": ""}, "gender": "Male"}}]}}}})
    assert ani["title"] == "Frieren" and ani["summary"] == "An elf mage ." or ani["summary"].startswith("An elf")
    assert [c["name"] for c in ani["characters"]] == ["Frieren", "Stark"] and ani["characters"][0]["role"] == "MAIN"
    assert gg.parse_anilist({"data": {"Media": None}}) is None and gg.parse_anilist(None) is None
    tv = gg.parse_tvmaze({"name": "The Boys", "summary": "<p>Supes.</p>", "_embedded": {"cast": [
        {"person": {"name": "Karl Urban", "gender": "Male"}, "character": {"name": "Billy Butcher"}}]}})
    assert tv["characters"] == [{"name": "Billy Butcher", "native": "", "gender": "Male", "role": ""}]
    assert gg.parse_tvmaze({}) is None
    wk = gg.parse_wikipedia({"title": "Hollow Knight", "extract": "A game.", "type": "standard"})
    assert wk["summary"] == "A game." and gg.parse_wikipedia({"type": "disambiguation", "extract": "x"}) is None


def test_slug_and_path_safety():
    with tempfile.TemporaryDirectory() as d:
        m = GlossaryManager(Path(d) / "glossarios")
        for title in ("Frieren", "../../Windows/System32", "Ação & Aventura!!", "a" * 300, "///", "日本語のタイトル"):
            s = m.obra_slug(title)
            assert s.startswith("obra-") and gg.re.fullmatch(r"[\w-]+", s) and len(s) <= 65, s
        for bad in ("../x", "obra-../x", "obra-a/b", "exemplo", "", "obra-a.json"):
            try:
                m.save_obra(bad, "x", {"a": "b"})
            except ValueError:
                continue
            raise AssertionError(f"slug inválido aceito: {bad!r}")
        assert m.load("../glossarios/../x").slug == ""
        assert not m.delete_obra("exemplo") and not m.delete_obra("../x")


def test_atomic_write_and_delete():
    with tempfile.TemporaryDirectory() as d:
        m = GlossaryManager(Path(d))
        errs = []

        def worker(n):
            try:
                for i in range(25):
                    m.save_obra("obra-teste", "Teste", {f"k{n}": f"v{i}"})
                    for _ in range(20):  # Windows pode negar a leitura durante o replace; o conteúdo nunca vem pela metade
                        try:
                            json.loads((Path(d) / "obra-teste.json").read_text(encoding="utf-8"))
                            break
                        except PermissionError:
                            continue
            except Exception as e:  # noqa: BLE001
                errs.append(e)

        ts = [threading.Thread(target=worker, args=(n,)) for n in range(4)]
        [t.start() for t in ts]
        [t.join() for t in ts]
        assert not errs, errs
        assert not list(Path(d).glob("*.tmp")), "sobrou arquivo temporário"
        assert m.load("obra-teste").name == "Teste"
        assert m.delete_obra("obra-teste") and not (Path(d) / "obra-teste.json").exists()


def test_sanitize_and_oversize():
    raw = {f"Nome{i}": f"Nome{i}" for i in range(80)}
    raw.update({"@Frieren": "she/her", "@Fern": "robot", "": "x", "long" * 30: "x", "ok": "a\nb", 5: "x", "dup": "1", "DUP": "2"})
    out = gg.sanitize_terms({"termos": raw})
    assert len(out) == gg.MAX_ENTRIES
    assert "@Fern" not in out and "ok" not in out and "" not in out
    only = gg.sanitize_terms({"@Frieren": "she/her", "@Fern": "robot", "dup": "1", "DUP": "2", "x": 3})
    assert only == {"@Frieren": "she/her", "dup": "1"}, only
    resp = "```json\n" + json.dumps({"termos": raw}) + "\n```"
    assert len(gg.parse_terms_response(resp)) == gg.MAX_ENTRIES


class FakeClient:
    def __init__(self, terms):
        self.terms, self.calls, self.messages = terms, 0, None

    def _run(self, messages, max_tokens, parse):
        self.calls += 1
        self.messages = messages
        return parse(json.dumps({"termos": self.terms}))


def test_generate_end_to_end_mocked():
    calls = []

    def fake_http(url, body=None, timeout=gg.TIMEOUT):
        calls.append(url)
        if "anilist" in url:
            return {"data": {"Media": {"title": {"english": "Frieren"}, "description": "x", "characters": {"edges": [
                {"role": "MAIN", "node": {"name": {"full": "Frieren", "native": ""}, "gender": "Female"}}]}}}}
        return None

    real = gg._http_json
    gg._http_json = fake_http
    try:
        with tempfile.TemporaryDirectory() as d:
            m = GlossaryManager(Path(d))
            terms = {"@Frieren": "she/her"}
            terms.update({f"T{i}": f"T{i}" for i in range(60)})
            client = FakeClient(terms)
            res = gg.generate(m, "Watch Frieren Episode 4 - Crunchyroll", "anime", "pt-BR", [client], ASS, ["Himmel"])
            assert client.calls == 1, "deve ser UMA única chamada de IA"
            assert res["slug"] == "obra-frieren" and res["count"] == gg.MAX_ENTRIES and "anilist" in res["sources"] and "subtitle" in res["sources"]
            data = json.loads((Path(d) / "obra-frieren.json").read_text(encoding="utf-8"))
            assert set(data) == {"nome", "honorificos", "termos"} and len(data["termos"]) == gg.MAX_ENTRIES
            assert "NO SPOILERS" in client.messages[0]["content"] and "Brazilian Portuguese" in client.messages[0]["content"]
            user = json.loads(client.messages[1]["content"])
            assert user["work"] == "Frieren" and "Himmel" in user["terms_from_subtitles"] and user["sources"][0]["source"] == "anilist"
            assert len(user["terms_from_subtitles"]) <= gg.MAX_ENTRIES
            assert calls and all(u.startswith("https://graphql.anilist.co") for u in calls), calls  # anime: AniList achou, não consulta o resto
            # as dicas de gênero "@Nome" nunca viram placeholder do Argos
            g = m.load("obra-frieren")
            assert g.terms.get("@Frieren") == "she/her" and not any("@" in p.pattern for p, _ in g._compiled)
            for bad in (lambda: gg.generate(m, "", "auto", "en", [client]), lambda: gg.generate(m, "X", "auto", "en", [])):
                try:
                    bad()
                except gg.GeneratorError as e:
                    assert e.code in ("gen_no_title", "not_configured")
                else:
                    raise AssertionError("deveria falhar")
    finally:
        gg._http_json = real


def test_http_failure_is_silent():
    real_open = gg.urllib.request.urlopen

    def boom(*a, **k):
        raise TimeoutError("lento")

    gg.urllib.request.urlopen = boom
    try:
        assert gg._http_json("https://api.tvmaze.com/x") is None
        assert gg.collect_context("Qualquer", "auto") == []
    finally:
        gg.urllib.request.urlopen = real_open


def test_bridge_endpoint():
    import socket
    import time
    import urllib.error
    import urllib.request

    import bridge_server
    import config_manager
    from translator_engine import TranslatorEngine

    def call(port, path, body=None, method=None, headers=None):
        data = json.dumps(body).encode() if body is not None else None
        req = urllib.request.Request(f"http://127.0.0.1:{port}{path}", data=data, method=method or ("POST" if data else "GET"),
                                     headers={"Content-Type": "application/json", **(headers or {})})
        try:
            with urllib.request.urlopen(req, timeout=20) as r:
                return r.status, json.loads(r.read().decode("utf-8")), dict(r.headers)
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read().decode("utf-8") or "{}"), dict(e.headers)

    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    real_port, real_chain, real_http, real_load = bridge_server.configured_port, config_manager.llm_chain, gg._http_json, config_manager.load
    bridge_server.configured_port = lambda: port
    gg._http_json = lambda *a, **k: None
    config_manager.llm_chain = lambda cfg=None: []
    with tempfile.TemporaryDirectory() as d:
        m = GlossaryManager(Path(d))
        srv = bridge_server.BridgeServer(TranslatorEngine(m, log=lambda _m: None), m, lambda _m: None)
        try:
            assert srv.start(), "servidor não subiu"
            for _ in range(50):
                try:
                    call(port, "/health")
                    break
                except Exception:
                    time.sleep(0.2)
            st, body, _ = call(port, "/glossary/generate", {"title": "Frieren"})
            assert st == 400 and body["detail"]["code"] == "not_configured", (st, body)  # sem IA: nada é gerado
            m.save_obra("obra-x", "X", {"A": "A"})
            assert any(g["slug"] == "obra-x" for g in call(port, "/glossaries")[1]["glossaries"])
            assert call(port, "/glossary/exemplo", method="DELETE")[0] == 404  # só obra-* pode ser excluído
            assert call(port, "/glossary/obra-x", method="DELETE")[0] == 200 and not (Path(d) / "obra-x.json").exists()
            # CORS: extensão e 127.0.0.1 sim; site qualquer não
            _, _, h = call(port, "/health", headers={"Origin": "https://evil.example"})
            assert "access-control-allow-origin" not in {k.lower() for k in h}, h
            _, _, h = call(port, "/health", headers={"Origin": "chrome-extension://" + "a" * 32})
            assert "access-control-allow-origin" in {k.lower() for k in h}, h
            # token opcional (config.json -> bridge.token)
            cfg = real_load()
            cfg = {**cfg, "bridge": {**cfg.get("bridge", {}), "token": "segredo"}}
            config_manager.load = lambda: cfg
            assert call(port, "/glossaries")[0] == 401 and call(port, "/health")[0] == 200
            assert call(port, "/glossaries", headers={"X-Aiyori-Token": "segredo"})[0] == 200
        finally:
            config_manager.load = real_load
            bridge_server.configured_port, config_manager.llm_chain, gg._http_json = real_port, real_chain, real_http
            try:
                srv.stop()
            except Exception:
                pass


def main() -> int:
    tests = [(n, f) for n, f in sorted(globals().items()) if n.startswith("test_") and callable(f)]
    fails = 0
    for name, fn in tests:
        try:
            fn()
            print(f"✔ {name}")
        except Exception as e:  # noqa: BLE001
            fails += 1
            print(f"✖ {name}: {type(e).__name__}: {e}")
    print(f"\nTotal: {len(tests) - fails} ok, {fails} falha(s)")
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
