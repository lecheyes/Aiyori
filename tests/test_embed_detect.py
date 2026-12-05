"""Teste no navegador (Chromium + extensão real): <video> dentro de Shadow DOM, TextTrack criada por script
(sem <track src>) e player dentro de <iframe> — cada frame responde ao ta:status com o seu próprio estado.
Uso: python tests/test_embed_detect.py   (requer playwright + chromium)
"""
from __future__ import annotations

import http.server
import socketserver
import sys
import tempfile
import threading
from pathlib import Path

from playwright.sync_api import sync_playwright

EXT = str(Path(__file__).resolve().parent.parent / "extension")
SHADOW = """<!doctype html><meta charset=utf-8><body style="margin:0;background:#000">
<div id=host style="width:640px;height:360px"></div>
<script>
  const root = document.getElementById('host').attachShadow({mode: 'open'});
  root.innerHTML = '<video id=v width=640 height=360 style="display:block;background:#222"></video>';
  const tt = root.getElementById('v').addTextTrack('subtitles', 'EN', 'en');
  tt.mode = 'hidden';
  for (let i = 0; i < 3; i++) tt.addCue(new VTTCue(i * 2, i * 2 + 1.5, 'Hello number ' + i));
</script>"""
OUTER = "<!doctype html><body><h1>sem video aqui</h1><iframe src='/shadow' width=700 height=420 style='border:0'></iframe>"
PAGES = {"/shadow": SHADOW, "/outer": OUTER}
ok = bad = 0


def check(name, cond, detail=""):
    global ok, bad
    ok += bool(cond)
    bad += not cond
    print(("✔ " if cond else "✖ ") + name + (f"\n     {detail}" if detail else ""))


class H(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        body = PAGES.get(self.path.split("?")[0], "").encode()
        self.send_response(200 if body else 404)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *a):
        pass


STATUS_ALL = """async () => {
  const [tab] = await chrome.tabs.query({url: 'http://127.0.0.1/*'});
  const res = await chrome.scripting.executeScript({target: {tabId: tab.id, allFrames: true}, func: () => 1});
  const out = [];
  for (const r of res) {
    const st = await chrome.tabs.sendMessage(tab.id, {type: 'ta:status'}, {frameId: r.frameId}).catch(() => null);
    out.push({frameId: r.frameId, st: st && {hasVideo: st.hasVideo, videoEls: st.videoEls, nativeTracks: st.nativeTracks, tracks: st.tracks.length, top: st.top}});
  }
  return out;
}"""


def main() -> int:
    srv = socketserver.ThreadingTCPServer(("127.0.0.1", 0), H)
    base = f"http://127.0.0.1:{srv.server_address[1]}"
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    udd = tempfile.mkdtemp(prefix="aiyori-pw-")
    with sync_playwright() as p:
        ctx = p.chromium.launch_persistent_context(udd, headless=False, args=[
            "--headless=new", f"--disable-extensions-except={EXT}", f"--load-extension={EXT}"])
        sw = ctx.service_workers[0] if ctx.service_workers else ctx.wait_for_event("serviceworker")
        sw.evaluate("""() => chrome.scripting.registerContentScripts([
          {id: 't-main', matches: ['http://127.0.0.1/*'], js: ['interceptor.js'], runAt: 'document_start', allFrames: true, matchOriginAsFallback: true, world: 'MAIN'},
          {id: 't-iso', matches: ['http://127.0.0.1/*'], js: ['content.js'], css: ['styles.css'], runAt: 'document_idle', allFrames: true, matchOriginAsFallback: true}])""")

        page = ctx.new_page()
        page.goto(base + "/shadow")
        page.wait_for_timeout(2500)
        top = page.evaluate("() => 1") and sw.evaluate(STATUS_ALL)
        st = top[0]["st"] if top else None
        check("Shadow DOM: <video> dentro de shadowRoot é detectado", bool(st) and st["hasVideo"] and st["videoEls"] == 1, str(top))
        check("TextTrack criada por script (sem URL): cues viram faixa capturada", bool(st) and st["tracks"] >= 1 and st["nativeTracks"] == 1, str(top))

        page.close()
        page2 = ctx.new_page()
        page2.goto(base + "/outer")
        page2.wait_for_timeout(3000)
        res = sw.evaluate(STATUS_ALL)
        frames = {r["frameId"]: r["st"] for r in res}
        main_st = next((r["st"] for r in res if r["st"] and r["st"]["top"]), None)
        child = next((r["st"] for r in res if r["st"] and not r["st"]["top"]), None)
        check("Frame principal responde ao status mesmo sem <video> (hasVideo=false)", bool(main_st) and not main_st["hasVideo"], str(res))
        check("Frame do <iframe> responde com o vídeo e a legenda (o popup escolhe este)", bool(child) and child["hasVideo"] and child["tracks"] >= 1, str(res))
        ctx.close()
    srv.shutdown()
    print(f"\nTotal: {ok} ok, {bad} falha(s)")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
