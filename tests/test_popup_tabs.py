"""Popup em 4 abas (Chromium + extensão real): navegação, switches, prévia ao vivo, sincronia, 2 cliques p/ apagar cache, i18n."""
from __future__ import annotations

import json
import tempfile
from pathlib import Path

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parent.parent
EXT = str(ROOT / "extension")


def test_locale_parity():
    base = json.loads((ROOT / "extension/locales/pt-BR.json").read_text(encoding="utf-8"))
    for f in (ROOT / "extension/locales").glob("*.json"):
        d = json.loads(f.read_text(encoding="utf-8"))
        assert set(d) == set(base), (f.name, set(base) ^ set(d))


def test_popup_has_no_inner_html():
    assert "innerHTML" not in (ROOT / "extension/popup.js").read_text(encoding="utf-8")


def test_popup_tabs():
    with sync_playwright() as p:
        ctx = p.chromium.launch_persistent_context(tempfile.mkdtemp(prefix="aiyori-popup-"), headless=False, args=[
            "--headless=new", f"--disable-extensions-except={EXT}", f"--load-extension={EXT}"])
        sw = ctx.service_workers[0] if ctx.service_workers else ctx.wait_for_event("serviceworker")
        ext_id = sw.url.split("/")[2]
        pg = ctx.new_page()
        pg.goto(f"chrome-extension://{ext_id}/popup.html?full=1")
        pg.wait_for_selector("#tabbtn-player")
        pg.wait_for_timeout(500)
        vis = lambda: pg.evaluate("() => [...document.querySelectorAll('[role=tabpanel]')].filter(e => !e.hidden).map(e => e.id)")
        assert vis() == ["tab-player"]
        assert pg.evaluate("() => document.querySelectorAll('[role=tab]').length") == 4
        pg.focus("#tabbtn-player")
        pg.keyboard.press("ArrowRight")
        assert vis() == ["tab-glossary"] and pg.evaluate("() => document.activeElement.id") == "tabbtn-glossary"
        pg.keyboard.press("End")
        assert vis() == ["tab-ai"]
        # nenhum checkbox "quadrado": todos são switches
        assert pg.evaluate("() => [...document.querySelectorAll('input[type=checkbox]')].every(c => c.classList.contains('switch'))")
        # IA: Avançado fechado; App só com pipeline=desktop; modelo personalizado
        assert pg.evaluate("() => !document.getElementById('advanced').open")
        pg.click("#advanced > summary")
        pg.select_option("#pipeline", "extension")
        assert pg.evaluate("() => document.getElementById('appBox').hidden")
        pg.select_option("#pipeline", "desktop")
        assert not pg.evaluate("() => document.getElementById('appBox').hidden")
        pg.select_option("#llmProvider", "groq")
        pg.select_option("#llmModelSel", "__custom__")
        assert pg.is_visible("#llmModel")
        # cache: 2 cliques, volta em 4 s
        pg.click("#btnClearAll")
        armed = pg.evaluate("() => document.getElementById('btnClearAll').classList.contains('armed')")
        pg.wait_for_timeout(4300)
        assert armed and not pg.evaluate("() => document.getElementById('btnClearAll').classList.contains('armed')")
        pg.click("#btnClearAll")
        pg.click("#btnClearAll")  # 2º clique apaga e o aviso aparece na própria aba
        pg.wait_for_function("document.getElementById('dataStatus').textContent.length > 0")
        assert pg.is_visible("#dataStatus")
        # Aparência: prévia ao vivo, unidades, nudge e restaurar
        pg.click("#tabbtn-look")
        assert pg.evaluate("() => document.getElementById('preview').getBoundingClientRect().height") == 48
        pg.evaluate("() => { const e = document.getElementById('textColor'); e.value = '#ff0000'; e.dispatchEvent(new Event('input')); }")
        assert pg.evaluate("() => getComputedStyle(document.getElementById('previewText')).color") == "rgb(255, 0, 0)"
        assert pg.inner_text("#textColorHex") == "#FF0000"
        pg.click("[data-nudge='0.5']")
        pg.click("[data-nudge='0.5']")
        assert pg.inner_text("[data-for=offset]") == "+1.0 s"
        pg.click("[data-nudge='-0.5']")
        assert pg.inner_text("[data-for=offset]") == "+0.5 s"
        pg.click("[data-nudge='0']")
        assert pg.inner_text("[data-for=offset]") == "0.0 s"
        assert pg.inner_text("[data-for=outlineWidth]").endswith("px") and pg.inner_text("[data-for=bgOpacity]").endswith("%")
        pg.click("#btnResetLook")
        assert pg.evaluate("() => document.getElementById('textColor').value") == "#ffffff"
        ctx.close()
