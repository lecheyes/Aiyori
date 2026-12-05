"""Troca de episódio/vídeo sem F5 (extensão real no Chromium, tudo local e sem cota):

- player SPA local (/ep/<n>, history.pushState) que baixa a legenda do episódio DEPOIS da troca de rota (como a Crunchyroll);
- IA simulada local (OpenAI-compatível em /v1/chat/completions, provedor "groq" com base_url 127.0.0.1) com atraso por fala.

Cobre: reset completo da sessão (legenda antiga some na hora, replay do interceptor e do background não devolvem a legenda
do episódio anterior), race condition (resposta atrasada do vídeo A é descartada e não grava índice no vídeo B),
chave de cache por episódio + idioma de estudo/apoio + estilo, e Voltar (popstate) reativando o cache certo.
Uso: python tests/test_session_reset.py   (requer `pip install playwright` + `playwright install chromium`)
"""
from __future__ import annotations

import http.server
import json
import os
import socketserver
import sys
import tempfile
import threading
import time
from pathlib import Path

from playwright.sync_api import sync_playwright

EXT = os.environ.get("AIYORI_EXT") or str(Path(__file__).resolve().parent.parent / "extension")
SLOW = {"Episode three": 4.0}  # fala → segundos de atraso da IA simulada (race condition)

PLAYER = """<!doctype html><meta charset=utf-8><title>SPA player</title><body style="margin:0;background:#000">
<div id=wrap style="position:relative;width:640px;height:360px"><video id=v width=640 height=360 style="display:block;background:#222"></video></div>
<script>
  // igual a players SPA: troca a rota primeiro e só depois baixa a legenda do episódio novo
  async function loadSubs() {
    const n = location.pathname.split('/').pop();
    await new Promise((r) => setTimeout(r, 300));
    await fetch('/subs/ep' + n + '.vtt').then((r) => r.text());
  }
  window.go = (n) => { history.pushState({}, '', '/ep/' + n); loadSubs(); };
  addEventListener('popstate', loadSubs);
  loadSubs();
</script>"""
WORDS = {"1": "Episode one", "2": "Episode two", "3": "Episode three", "4": "Episode four"}

ok = bad = 0


def check(name, cond, detail=""):
    global ok, bad
    ok += bool(cond)
    bad += not cond
    print(("✔ " if cond else "✖ ") + name + (f"\n     {detail}" if detail and not cond else ""))


class H(http.server.BaseHTTPRequestHandler):
    def _send(self, code, body, ctype):
        data = body.encode()
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Access-Control-Allow-Origin", "*")
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        path = self.path.split("?")[0]
        if path.startswith("/ep/"):
            return self._send(200, PLAYER, "text/html; charset=utf-8")
        if path.startswith("/subs/ep") and path.endswith(".vtt"):
            n = path[len("/subs/ep"):-4]
            return self._send(200, f"WEBVTT\n\n00:00:00.000 --> 02:46:40.000\n{WORDS.get(n, 'Episode x')} line\n", "text/vtt")
        self._send(404, "", "text/plain")

    def do_POST(self):  # IA simulada (formato /chat/completions)
        body = json.loads(self.rfile.read(int(self.headers.get("Content-Length", "0"))) or b"{}")
        user = json.loads(next(m["content"] for m in body["messages"] if m["role"] == "user"))
        falas = user["falas"]
        for f in falas:
            for k, delay in SLOW.items():
                if k in f["texto"]:
                    time.sleep(delay)
        tgt = user.get("idioma_destino") or user.get("idioma_apoio") or "pt-BR"
        if "idioma_estudo" in user:
            out = [{"id": f["id"], "support": f"[{tgt}] {f['texto']}", "study": f"[{user['idioma_estudo']}] {f['texto']}"} for f in falas]
        else:
            out = [{"id": f["id"], "texto": f"[{tgt}] {f['texto']}"} for f in falas]
        self._send(200, json.dumps({"choices": [{"message": {"content": json.dumps(out)}, "finish_reason": "stop"}]}), "application/json")

    def log_message(self, *a):
        pass


STATUS = "(m) => chrome.tabs.query({}).then(ts => chrome.tabs.sendMessage(ts.find(t => (t.url||'').includes('/ep/')).id, m, {frameId: 0})).catch(e => ({err: String(e)}))"
TEXTS = "() => [...document.querySelectorAll('.ta-sub .aiyori-cue')].map(c => c.textContent)"


def main() -> int:
    srv = socketserver.ThreadingTCPServer(("127.0.0.1", 0), H)
    srv.daemon_threads = True
    port = srv.server_address[1]
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{port}"
    udd = tempfile.mkdtemp(prefix="aiyori-pw-session-")
    with sync_playwright() as p:
        ctx = p.chromium.launch_persistent_context(udd, headless=False, args=[
            "--headless=new", f"--disable-extensions-except={EXT}", f"--load-extension={EXT}"])
        sw = ctx.service_workers[0] if ctx.service_workers else ctx.wait_for_event("serviceworker")
        sw.evaluate("(s) => chrome.storage.local.set({settings: s})", {
            "pipeline": "extension", "llmProvider": "groq", "llmBaseUrl": base + "/v1", "llmModel": "mock",
            "llmKeys": {"groq": "test"}, "targetLang": "pt-BR", "sourceLang": "en", "desktopPort": 1, "studentMode": False})
        sw.evaluate("""() => chrome.scripting.registerContentScripts([
          {id: 't-main', matches: ['http://127.0.0.1/*'], js: ['interceptor.js'], runAt: 'document_start', allFrames: true, matchOriginAsFallback: true, world: 'MAIN'},
          {id: 't-iso', matches: ['http://127.0.0.1/*'], js: ['content.js'], css: ['styles.css'], runAt: 'document_idle', allFrames: true, matchOriginAsFallback: true}])""")
        msg = lambda m: sw.evaluate(STATUS, m) or {}  # noqa: E731
        page = ctx.new_page()
        page.goto(base + "/ep/1")
        page.wait_for_function("document.querySelector('.ta-logo')", timeout=15000)
        for _ in range(30):
            if msg({"type": "ta:status"}).get("tracks"):
                break
            page.wait_for_timeout(200)

        # ---- episódio 1 traduzido
        r = msg({"type": "ta:pretranslate"})
        s1 = msg({"type": "ta:status"})
        page.wait_for_timeout(300)
        check("Ep. 1 traduzido pela IA simulada", r.get("ok") and page.evaluate(TEXTS) == ["[pt-BR] Episode one line"], f"{r} {page.evaluate(TEXTS)}")

        # ---- troca de episódio sem F5: some na hora, replay não traz o ep. 1 de volta
        page.evaluate("go(2)")
        page.wait_for_timeout(600)
        s2 = msg({"type": "ta:status"})
        check("Ep. 1 → 2 (pushState): legenda antiga some na hora e o episódio novo é reconhecido",
              page.evaluate(TEXTS) == [] and not s2.get("active") and s2.get("page", "").endswith("/ep/2"), str(s2))
        page.evaluate("() => window.postMessage({type: 'TA_REPLAY_REQUEST'}, '*')")
        page.wait_for_timeout(800)
        urls = [t["url"] for t in msg({"type": "ta:status"}).get("tracks", [])]
        check("Reset: replay do interceptor/background não devolve a legenda do ep. 1", urls and all("ep2" in u for u in urls), str(urls))
        r = msg({"type": "ta:pretranslate"})
        s2 = msg({"type": "ta:status"})
        page.wait_for_timeout(300)
        check("Ep. 2 traduzido com chave própria (≠ ep. 1)", r.get("ok") and s2.get("key") != s1.get("key")
              and page.evaluate(TEXTS) == ["[pt-BR] Episode two line"], f"{s1.get('key')} | {s2.get('key')} | {page.evaluate(TEXTS)}")

        # ---- race condition: tradução lenta do ep. 3 + troca para o ep. 4 no meio
        page.evaluate("go(3)")
        page.wait_for_timeout(900)
        sw.evaluate("""(m) => { self.__race = null; chrome.tabs.query({}).then(ts => chrome.tabs.sendMessage(ts.find(t => (t.url||'').includes('/ep/')).id, m, {frameId: 0}))
          .then(r => { self.__race = r; }, e => { self.__race = {err: String(e)}; }); }""", {"type": "ta:pretranslate"})
        page.wait_for_timeout(1200)
        busy = msg({"type": "ta:status"}).get("busy")
        page.evaluate("go(4)")
        page.wait_for_timeout(800)
        r4 = msg({"type": "ta:pretranslate"})  # o ep. 4 não espera a tradução antiga (busy liberado)
        for _ in range(40):
            if sw.evaluate("() => self.__race"):
                break
            page.wait_for_timeout(250)
        late = sw.evaluate("() => self.__race") or {}
        page.wait_for_timeout(400)
        s4 = msg({"type": "ta:status"})
        idx = sw.evaluate("(b) => chrome.storage.local.get(null).then(a => Object.entries(a).filter(([k]) => k.startsWith('pg:' + b + '/ep/')))", base)
        idx4 = [v for k, v in idx if "/ep/4:" in k]
        idx3 = [v for k, v in idx if "/ep/3:" in k]
        check("Race: tradução do ep. 3 em andamento quando o vídeo trocou", busy is True)
        check("Race: resposta atrasada do ep. 3 é descartada (stale), sem índice gravado", late.get("stale") is True and not idx3, f"{late} {idx3}")
        check("Race: ep. 4 traduz na hora e mostra só a fala do ep. 4", r4.get("ok") and page.evaluate(TEXTS) == ["[pt-BR] Episode four line"]
              and idx4 == [s4.get("key")], f"{r4} {page.evaluate(TEXTS)} {idx4} {s4.get('key')}")

        # ---- chave de cache: episódio + idioma de estudo/apoio + estilo
        sw.evaluate("() => chrome.storage.local.get('settings').then(r => chrome.storage.local.set({settings: {...r.settings, translationStyle: 'free'}}))")
        page.wait_for_timeout(500)
        gone_style = page.evaluate(TEXTS) == []
        msg({"type": "ta:pretranslate"})
        k_free = msg({"type": "ta:status"}).get("key", "")
        sw.evaluate("() => chrome.storage.local.get('settings').then(r => chrome.storage.local.set({settings: {...r.settings, translationStyle: 'learning', study_lang: 'es'}}))")
        page.wait_for_timeout(500)
        gone_study = page.evaluate(TEXTS) == []
        msg({"type": "ta:pretranslate"})
        k_es = msg({"type": "ta:status"}).get("key", "")
        sw.evaluate("() => chrome.storage.local.get('settings').then(r => chrome.storage.local.set({settings: {...r.settings, study_lang: 'original', targetLang: 'es'}}))")
        page.wait_for_timeout(500)
        msg({"type": "ta:pretranslate"})
        k_tgt = msg({"type": "ta:status"}).get("key", "")
        keys = {s4.get("key"), k_free, k_es, k_tgt}
        check("Cache: estilo, idioma de estudo e de apoio mudam a chave (nada reaproveitado do par antigo)",
              gone_style and gone_study and len(keys) == 4 and ":free:" in k_free and "+es" in k_es and "en>es" in k_tgt, str(keys))
        check("Cache: episódios diferentes nunca compartilham chave tr:", s1.get("key") != s2.get("key") != s4.get("key"))
        sw.evaluate("() => chrome.storage.local.get('settings').then(r => chrome.storage.local.set({settings: {...r.settings, targetLang: 'pt-BR'}}))")
        page.wait_for_timeout(500)

        # ---- Voltar (popstate) → ep. 2 do cache, sem misturar
        page.go_back()  # /ep/3
        page.go_back()  # /ep/2
        page.wait_for_timeout(1200)
        sb = msg({"type": "ta:status"})
        check("Voltar (popstate) → ep. 2 reativado do cache com a chave do ep. 2", sb.get("page", "").endswith("/ep/2") and sb.get("key") == s2.get("key")
              and page.evaluate(TEXTS) == ["[pt-BR] Episode two line"], f"{sb.get('page')} {sb.get('key')} {page.evaluate(TEXTS)}")
        check("Um único overlay no DOM após 5 trocas", page.evaluate("() => document.querySelectorAll('.ta-root').length") == 1)
        ctx.close()
    srv.shutdown()
    print(f"\nTotal: {ok} ok, {bad} falha(s)")
    return 1 if bad else 0


def test_session_reset():
    assert main() == 0


if __name__ == "__main__":
    sys.exit(main())
