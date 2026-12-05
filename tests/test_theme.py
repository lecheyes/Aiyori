"""Temas Dark/Nord e abertura do popup (Chromium + extensão real): dimensões antes do JS, padrão "dark", troca ao vivo
em popup, cartões, boas-vindas e player, exportar/importar e trabalho pesado só depois do primeiro quadro.
Uso: python -m pytest tests/test_theme.py
"""
from __future__ import annotations

import json
import socketserver
import sys
import tempfile
import threading
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
EXT = ROOT / "extension"
DARK_BG, NORD_BG = "rgb(14, 17, 22)", "rgb(46, 52, 64)"


def test_critical_css_and_boot_order():
    html = (EXT / "popup.html").read_text(encoding="utf-8")
    # CSS crítico inline vem ANTES de qualquer script (sem a caixa minúscula na 1ª pintura); theme_boot.js antes do theme.css
    assert html.index("html, body { width:390px; min-height:520px; margin:0; background:#0E1116; }") < html.index('src="theme_boot.js"') < html.index('href="theme.css"')
    for name in ("cards.html", "welcome.html"):
        page = (EXT / name).read_text(encoding="utf-8")
        assert page.index('src="theme_boot.js"') < page.index('href="theme.css"'), name
    assert "innerHTML" not in (EXT / "theme_boot.js").read_text(encoding="utf-8")


def test_themes_in_browser():
    sync_api = pytest.importorskip("playwright.sync_api")
    sys.path.insert(0, str(ROOT / "tests"))
    import test_native_toggle as player

    srv = socketserver.ThreadingTCPServer(("127.0.0.1", 0), player.H)
    srv.daemon_threads = True
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{srv.server_address[1]}"
    with sync_api.sync_playwright() as p:
        ctx = p.chromium.launch_persistent_context(tempfile.mkdtemp(prefix="aiyori-theme-"), headless=False, args=[
            "--headless=new", f"--disable-extensions-except={EXT}", f"--load-extension={EXT}"])
        sw = ctx.service_workers[0] if ctx.service_workers else ctx.wait_for_event("serviceworker")
        ext = f"chrome-extension://{sw.url.split('/')[2]}"
        sw.evaluate("(s) => chrome.storage.local.set(s)", {
            "settings": {"desktopPort": 1, "uiLang": "pt-BR", "pipeline": "extension", "engine": "chrome", "studentMode": True},
            f"pg:{base}/watch:pt-BR:learning": "tr:test:0",
            "tr:test:0": {"cues": [{"s": 0, "e": 9999, "t": "Olá", "o": "Hello there"}], "source": "en"}})
        errors: list[str] = []
        ctx.on("page", lambda pg: pg.on("pageerror", lambda e: errors.append(str(e))))

        # sem JavaScript do popup (só HTML + CSS) o tamanho já é o final
        bare = ctx.new_page()
        bare.route("**/popup.js", lambda route: route.fulfill(body="", content_type="text/javascript"))
        bare.goto(ext + "/popup.html")
        box = bare.evaluate("() => ({w: document.documentElement.offsetWidth, h: document.documentElement.offsetHeight, t: document.documentElement.dataset.theme})")
        assert box["w"] == 390 and box["h"] >= 500 and box["t"] == "dark", box
        bare.close()

        popup = ctx.new_page()
        # conta o que o popup pede antes do primeiro quadro: nada de vozes, abas ou App
        popup.add_init_script("""(() => { window.__early = []; let painted = false;
          requestAnimationFrame(() => { painted = true; });
          const log = (n) => { if (!painted) window.__early.push(n); };
          const voices = speechSynthesis.getVoices.bind(speechSynthesis); speechSynthesis.getVoices = () => { log('voices'); return voices(); };
          if (window.chrome && chrome.runtime) { const send = chrome.runtime.sendMessage.bind(chrome.runtime); chrome.runtime.sendMessage = (m) => { log(m.type); return send(m); };
            const q = chrome.tabs.query.bind(chrome.tabs); chrome.tabs.query = (a) => { log('tabs'); return q(a); }; } })()""")
        popup.goto(ext + "/popup.html?full=1")
        popup.wait_for_selector("body[data-ready]")
        popup.wait_for_timeout(700)
        assert popup.evaluate("() => window.__early") == [], popup.evaluate("() => window.__early")
        bg = lambda pg: pg.evaluate("() => getComputedStyle(document.body).backgroundColor")
        theme = lambda: sw.evaluate("() => chrome.storage.local.get('uiTheme').then(r => r.uiTheme || '')")
        assert bg(popup) == DARK_BG and theme() == ""

        others = []
        for name in ("cards.html", "welcome.html"):
            pg = ctx.new_page()
            pg.goto(f"{ext}/{name}")
            pg.wait_for_timeout(500)
            assert bg(pg) == DARK_BG, name
            others.append(pg)
        video = ctx.new_page()
        sw.evaluate("""() => chrome.scripting.registerContentScripts([
          {id: 't-iso', matches: ['http://127.0.0.1/*'], js: ['content.js'], css: ['styles.css'], runAt: 'document_idle'}])""")
        video.goto(base + "/watch")
        video.wait_for_selector(".ta-sub .ta-bulb", timeout=15000)
        panel = lambda: video.evaluate("() => [document.querySelector('.ta-root').dataset.theme, getComputedStyle(document.querySelector('.ta-panel')).backgroundColor, getComputedStyle(document.querySelector('.ta-pop')).backgroundColor]")
        assert panel() == ["dark", "rgba(14, 17, 22, 0.94)", "rgba(14, 17, 22, 0.94)"], panel()

        # pílula do cabeçalho → tudo muda sem recarregar
        popup.bring_to_front()
        popup.click("#themePill [data-theme-set=nord]")
        popup.wait_for_timeout(500)
        assert theme() == "nord" and bg(popup) == NORD_BG
        assert [bg(pg) for pg in others] == [NORD_BG, NORD_BG]
        assert panel() == ["nord", "rgba(46, 52, 64, 0.92)", "rgba(46, 52, 64, 0.92)"], panel()
        popup.click("#tabbtn-look")
        pressed = lambda: popup.eval_on_selector_all("[data-theme-set][aria-pressed=true]", "b => b.map(x => x.dataset.themeSet)")
        assert pressed() == ["nord", "nord"]
        popup.click("#tab-look [data-theme-set=dark]")
        popup.wait_for_timeout(400)
        assert theme() == "dark" and pressed() == ["dark", "dark"] and panel()[0] == "dark"

        # exportar inclui o tema; importar aplica
        popup.click("#tabbtn-ai")
        with popup.expect_download() as d:
            popup.click("#btnExport")
        data = json.loads(Path(d.value.path()).read_text(encoding="utf-8"))
        assert data["ui"]["theme"] == "dark" and data["extension"]["uiTheme"] == "dark", data["ui"]
        data["ui"]["theme"] = data["extension"]["uiTheme"] = "nord"
        popup.set_input_files("#importFile", files=[{"name": "c.json", "mimeType": "application/json", "buffer": json.dumps(data).encode()}])
        popup.wait_for_timeout(800)
        assert theme() == "nord" and "uiTheme" not in sw.evaluate("() => chrome.storage.local.get('settings').then(r => r.settings)")

        # reabrir: o tema já vem no primeiro quadro (cache síncrono)
        again = ctx.new_page()
        again.route("**/popup.js", lambda route: route.fulfill(body="", content_type="text/javascript"))
        again.goto(ext + "/popup.html")
        assert again.evaluate("() => document.documentElement.dataset.theme") == "nord"
        assert not errors, errors
        ctx.close()
    srv.shutdown()
