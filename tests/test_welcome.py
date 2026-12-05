"""Boas-vindas e "Sobre & Apoie" (Chromium + extensão real): welcome só na instalação, interface principal sem apelos,
apoio apenas quando configurado (popup, cartões, boas-vindas) e flag welcome_shown do App.
Uso: python -m pytest tests/test_welcome.py
"""
from __future__ import annotations

import json
import re
import sys
import tempfile
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
EXT = ROOT / "extension"

# support_config.json preenchido (o App Desktop "fechado")
FAKE_SUPPORT = """() => { const real = self.fetch.bind(self); self.fetch = async (url, o) => {
  if (String(url).includes('support_config.json')) return new Response(JSON.stringify({pix_chave: 'pix@exemplo', pix_nome: 'Teste',
    link_apoio_br: 'https://example.com/br', link_apoio_global: 'https://example.com/global', link_github: 'https://example.com/repo'}));
  if (String(url).startsWith('http://127.0.0.1')) throw new TypeError('offline');
  return real(url, o); }; }"""


def test_defaults_and_install_only():
    sys.path.insert(0, str(ROOT / "app"))
    import config_manager

    assert config_manager.DEFAULT_CONFIG["welcome_shown"] is False
    background = (EXT / "background.js").read_text(encoding="utf-8")
    assert len(re.findall(r"welcome\.html", background)) == 1
    assert "if (details.reason === 'install') chrome.tabs.create({ url: chrome.runtime.getURL('welcome.html') })" in background
    main = (ROOT / "app" / "main.py").read_text(encoding="utf-8")
    assert "_show_support_banner" not in main and 'cm.save({"welcome_shown": True})' in main
    for name in ("welcome.js", "support_ui.js", "popup.js", "cards.js"):
        assert "innerHTML" not in (EXT / name).read_text(encoding="utf-8"), name


@pytest.mark.parametrize("configured", [False, True])
def test_welcome_and_support(configured):
    sync_api = pytest.importorskip("playwright.sync_api")
    with sync_api.sync_playwright() as p:
        ctx = p.chromium.launch_persistent_context(tempfile.mkdtemp(prefix="aiyori-welcome-"), headless=False, args=[
            "--headless=new", f"--disable-extensions-except={EXT}", f"--load-extension={EXT}"])
        sw = ctx.service_workers[0] if ctx.service_workers else ctx.wait_for_event("serviceworker")
        ext = f"chrome-extension://{sw.url.split('/')[2]}"
        sw.evaluate("() => chrome.storage.local.set({settings: {desktopPort: 1, uiLang: 'pt-BR'}})")
        if configured:
            sw.evaluate(FAKE_SUPPORT)
        errors: list[str] = []
        ctx.on("page", lambda pg: pg.on("pageerror", lambda e: errors.append(str(e))))

        # boas-vindas
        w = ctx.new_page()
        w.on("pageerror", lambda e: errors.append(str(e)))
        w.goto(ext + "/welcome.html")
        w.wait_for_timeout(900)
        assert w.inner_text("h1").replace(" ", "").replace("\n", "") == "Aiyoriv1.0.0"
        assert w.eval_on_selector_all(".steps li", "e => e.length") == 3 and w.is_visible("#btnStart")
        assert not w.is_visible("#apiKey")  # configuração opcional, recolhida
        w.click("#setup > summary")
        assert w.is_visible("#apiKey")
        assert w.is_visible("#supportCard") is configured
        if configured:
            hrefs = w.eval_on_selector_all("#supportBody a", "a => a.map(x => x.href)")
            assert hrefs == ["https://example.com/br", "https://example.com/repo"] and "pix@exemplo" in w.inner_text("#supportBody"), hrefs
            w.select_option("#uiLang", "en")
            w.wait_for_timeout(400)
            assert w.eval_on_selector_all("#supportBody a", "a => a.map(x => x.textContent)") == ["Ko-fi", "★ GitHub"]
            w.click("#supportDismiss")
            assert not w.is_visible("#supportCard")
            w.reload()
            w.wait_for_timeout(700)
            assert not w.is_visible("#supportCard")
        w.fill("#apiKey", "test-key") if w.is_visible("#apiKey") else (w.click("#setup > summary"), w.fill("#apiKey", "test-key"))
        with w.expect_event("close"):
            w.click("#btnStart")
        saved = sw.evaluate("() => chrome.storage.local.get('settings').then(r => r.settings)")
        assert saved["llmKeys"]["gemini"] == "test-key" and saved["llmProvider"] == "gemini"

        # popup: nada de apoio no cabeçalho nem na aba Player; link no rodapé abre o cartão
        popup = ctx.new_page()
        popup.set_viewport_size({"width": 390, "height": 580})
        sw.evaluate("() => chrome.storage.local.set({popupWelcomeShown: true})")
        popup.goto(ext + "/popup.html")
        popup.wait_for_selector("body[data-ready]")
        popup.wait_for_timeout(900)
        assert popup.eval_on_selector_all("#btnSupport, #supportBox", "e => e.length") == 0
        assert popup.eval_on_selector("#tab-player", "e => e.textContent.includes('♥')") is False
        popup.click("#lnkAbout")
        popup.wait_for_timeout(300)
        assert popup.is_visible("#aboutCard") and "v1.0.0" in popup.inner_text("#aboutCard")
        assert popup.is_visible("#aboutSupport") is configured
        assert popup.eval_on_selector("#tab-ai", "e => e.lastElementChild.id") == "aboutCard"

        # cartões: pílula discreta + modal
        cards = ctx.new_page()
        cards.goto(ext + "/cards.html")
        cards.wait_for_selector("body[data-ready]")
        cards.wait_for_timeout(900)
        assert cards.is_visible("#btnSupport") is configured
        if configured:
            cards.click("#btnSupport")
            assert cards.is_visible("#supportDialog") and cards.eval_on_selector_all("#supportLinks a", "a => a.length") >= 1
            cards.click("#supportClose")
            assert not cards.is_visible("#supportDialog")
        assert not errors, errors
        ctx.close()


@pytest.mark.parametrize("theme", ["dark", "nord"])
def test_popup_first_open(theme):
    sync_api = pytest.importorskip("playwright.sync_api")
    with sync_api.sync_playwright() as p:
        ctx = p.chromium.launch_persistent_context(tempfile.mkdtemp(prefix="aiyori-pw-welcome-"), headless=False, args=[
            "--headless=new", f"--disable-extensions-except={EXT}", f"--load-extension={EXT}"])
        sw = ctx.service_workers[0] if ctx.service_workers else ctx.wait_for_event("serviceworker")
        ext = f"chrome-extension://{sw.url.split('/')[2]}"
        sw.evaluate("(t) => chrome.storage.local.set({uiTheme: t, settings: {desktopPort: 1, uiLang: 'pt-BR'}})", theme)
        sw.evaluate(FAKE_SUPPORT)
        errors: list[str] = []
        flag = lambda: sw.evaluate("() => chrome.storage.local.get('popupWelcomeShown').then(r => r.popupWelcomeShown === true)")

        def open_popup():
            pg = ctx.new_page()
            pg.on("pageerror", lambda e: errors.append(str(e)))
            pg.set_viewport_size({"width": 390, "height": 580})  # tamanho real da janela do popup
            pg.goto(ext + "/popup.html")
            pg.wait_for_selector("body[data-ready]")
            pg.bring_to_front()
            return pg

        # primeira abertura: tela cheia da janela, sem redimensionar, abas bloqueadas
        pg = open_popup()
        start = time.monotonic()
        box = pg.evaluate("() => { const v = document.getElementById('welcomeView').getBoundingClientRect(); return [v.width, v.height, document.documentElement.offsetWidth]; }")
        assert box == [390, 580, 390], box
        assert pg.is_visible("#pwStart") and "v1.0.0" in pg.inner_text("#pwTitle") and not flag()
        assert pg.evaluate("() => document.querySelector('main').inert && document.querySelector('.tabs').inert")
        pg.wait_for_selector("#pwSupport:not([hidden])")
        height = pg.evaluate("() => document.querySelector('.pw-box').offsetHeight")
        assert height + 36 <= 500, f"conteúdo não cabe em 390x500: {height}"  # 36 = respiro da tela
        # cursor no cartão de apoio pausa; ao sair, retoma e termina sozinho
        pg.hover("#pwSupport h3")
        scale = "() => getComputedStyle(document.getElementById('pwProgress')).transform"
        pg.wait_for_timeout(200)
        frozen = pg.evaluate(scale)
        pg.wait_for_timeout(4000)
        assert pg.evaluate(scale) == frozen and pg.is_visible("#welcomeView") and not flag()
        pg.mouse.move(5, 5)
        pg.wait_for_selector("#welcomeView", state="hidden", timeout=6000)
        assert flag() and time.monotonic() - start > 4 and not pg.evaluate("() => document.querySelector('main').inert")
        assert pg.is_visible("#tabbtn-player") and pg.is_visible("#btnTranslate")
        pg.close()

        # segunda abertura: direto nas abas, desde o primeiro quadro
        pg = open_popup()
        assert not pg.is_visible("#welcomeView") and not pg.evaluate("() => document.documentElement.classList.contains('pw-pending')")
        # rever → "Começar" fecha na hora
        pg.click("#lnkAbout")
        pg.click("#btnReplayWelcome")
        assert pg.is_visible("#welcomeView")
        pg.click("#pwStart")
        pg.wait_for_selector("#welcomeView", state="hidden", timeout=1500)
        pg.close()

        # sem interação: avança em ~3,5 s
        sw.evaluate("() => chrome.storage.local.set({popupWelcomeShown: false})")
        pg = open_popup()
        pg.mouse.move(5, 5)
        t0 = time.monotonic()
        pg.wait_for_selector("#welcomeView", state="hidden", timeout=8000)
        assert 2.5 <= time.monotonic() - t0 <= 6 and flag()
        pg.close()

        # exportar/importar preserva a flag; página inteira (importação) não mostra boas-vindas
        sw.evaluate("() => chrome.storage.local.set({popupWelcomeShown: false})")
        full = ctx.new_page()
        full.goto(ext + "/popup.html?full=1")
        full.wait_for_selector("body[data-ready]")
        assert not full.is_visible("#welcomeView")
        full.click("#tabbtn-ai")
        with full.expect_download() as d:
            full.click("#btnExport")
        data = json.loads(Path(d.value.path()).read_text(encoding="utf-8"))
        assert data["extension"]["popupWelcomeShown"] is False
        data["extension"]["popupWelcomeShown"] = True
        full.set_input_files("#importFile", files=[{"name": "c.json", "mimeType": "application/json", "buffer": json.dumps(data).encode()}])
        full.wait_for_timeout(800)
        assert flag() and "popupWelcomeShown" not in sw.evaluate("() => chrome.storage.local.get('settings').then(r => r.settings)")
        assert not errors, errors
        ctx.close()
