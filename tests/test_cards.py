"""Mini-Anki local no navegador (Chromium + extensão real): motor SM-2 (node), botão do popup, revisão por teclado,
Cloze, criar/excluir, backup .json/.tsv, ★ do player no banco unificado e empacotamento.
Uso: python -m pytest tests/test_cards.py
"""
from __future__ import annotations

import json
import shutil
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
EXT = ROOT / "extension"
NEW_FILES = ["cards.html", "cards.js", "srs_engine.js", "tts_manager.js"]


@pytest.mark.skipif(not shutil.which("node"), reason="node não encontrado")
def test_srs_engine():
    r = subprocess.run(["node", str(ROOT / "tests" / "test_srs.mjs")], capture_output=True, text=True, encoding="utf-8")
    assert r.returncode == 0, r.stdout + r.stderr


def test_no_inner_html_and_same_permissions():
    for name in ("cards.js", "cards.html", "srs_engine.js", "tts_manager.js"):
        assert "innerHTML" not in (EXT / name).read_text(encoding="utf-8"), name
    manifest = json.loads((EXT / "manifest.json").read_text(encoding="utf-8-sig"))
    assert manifest["permissions"] == ["storage", "unlimitedStorage", "webRequest", "scripting"]


def test_packages_include_cards():
    r = subprocess.run([sys.executable, str(ROOT / "tools" / "empacotar_mobile.py")], capture_output=True, cwd=ROOT)
    assert r.returncode == 0, r.stderr
    for z in ("Aiyori-Android-Chromium.zip", "Aiyori-Android-Firefox.zip"):
        with zipfile.ZipFile(ROOT / "dist" / "mobile" / z) as f:
            assert set(NEW_FILES) <= set(f.namelist()), z
            if "Firefox" in z:
                m = json.loads(f.read("manifest.json"))
                assert m["background"]["scripts"] == ["srs_engine.js", "background.js"]
                assert m["browser_specific_settings"]["gecko_android"]  # sem ela o Android recusa


def test_release_scan_flags_personal_backup():
    sys.path.insert(0, str(ROOT / "tools"))
    import gerar_release as g

    g.problems.clear()
    g.check_blob("extension/aiyori-cards-2026-01-01.json", b"{}")
    g.check_blob("extension/cards.js", (EXT / "cards.js").read_bytes())
    assert len(g.problems) == 1
    g.problems.clear()


def test_cards_in_browser(tmp_path):
    sync_api = pytest.importorskip("playwright.sync_api")
    legacy = [
        {"id": "a1", "criado": 1700000000, "termo": "kidding", "frase": "You gotta be kidding me", "traducao": "brincando",
         "idioma_origem": "en", "idioma_destino": "pt-BR", "titulo": "Frieren - Netflix"},
        {"id": "a2", "criado": 1700000100, "termo": "", "frase": "I'm outta here", "traducao_frase": "Fui",
         "idioma_origem": "en", "idioma_destino": "pt-BR", "titulo": ""},
    ]
    with sync_api.sync_playwright() as p:
        ctx = p.chromium.launch_persistent_context(tempfile.mkdtemp(prefix="aiyori-cards-"), headless=False, args=[
            "--headless=new", f"--disable-extensions-except={EXT}", f"--load-extension={EXT}"])
        sw = ctx.service_workers[0] if ctx.service_workers else ctx.wait_for_event("serviceworker")
        base = f"chrome-extension://{sw.url.split('/')[2]}"
        errors: list[str] = []
        ctx.on("page", lambda pg: pg.on("pageerror", lambda e: errors.append(str(e))))
        # desktopPort 1: o teste nunca fala com o App Desktop real (não grava no vocabulario.json do usuário)
        sw.evaluate("(v) => chrome.storage.local.set({vocab: v, settings: {desktopPort: 1, uiLang: 'pt-BR'}})", legacy)
        store = lambda: sw.evaluate("() => chrome.storage.local.get(['srsCards', 'vocab', 'vocabLegacyBackup', 'srsSettings'])")

        popup = ctx.new_page()
        popup.goto(base + "/popup.html?full=1")
        popup.wait_for_function("() => document.getElementById('cardsCount').textContent === '2'", timeout=10000)
        data = store()
        assert "vocab" not in data and len(data["vocabLegacyBackup"]) == 2
        assert sorted(c["deck"] for c in data["srsCards"]) == ["Frieren", "Geral"]

        with ctx.expect_page() as info:
            popup.click("#btnCards")
        page = info.value
        page.wait_for_selector("body[data-ready]")
        before = len(ctx.pages)
        popup.bring_to_front()
        popup.click("#btnCards")  # já aberta: foca em vez de duplicar
        popup.wait_for_timeout(700)
        assert len(ctx.pages) == before
        page.bring_to_front()

        counts = lambda: [page.inner_text(f"#{i}") for i in ("cNew", "cLearning", "cReview")]
        grades = lambda: page.eval_on_selector_all(".grades small", "e => e.map(x => x.textContent)")
        assert counts() == ["2", "0", "0"]
        page.keyboard.press("3")  # antes de virar não avalia
        assert counts() == ["2", "0", "0"]
        page.keyboard.press("Space")
        assert grades() == ["1m", "6m", "10m", "4d"]
        page.keyboard.press("3")
        page.wait_for_function("() => document.getElementById('cLearning').textContent === '1'")
        page.wait_for_selector(".show")
        page.keyboard.press("Enter")
        page.keyboard.press("4")
        page.wait_for_function("() => document.getElementById('cNew').textContent === '0'")
        page.wait_for_selector(".show")  # etapa de 10 min entra pelo learn ahead
        page.click(".show")
        page.click(".grades [data-grade='3']")
        page.wait_for_selector("#study .message")
        cards = store()["srsCards"]
        assert sorted((c["state"], c["interval"]) for c in cards) == [("review", 1), ("review", 4)]

        # criar Cloze com passo fora do learn ahead → contagem regressiva + "Antecipar revisão"
        page.click("#options > summary")
        page.fill("#optLearn", "45, 90")
        page.press("#optLearn", "Tab")
        page.click("#tabbtn-manage")
        page.fill("#fDeck", "Meu baralho")
        page.fill("#fFront", "I {{c1::would}} rather stay")
        page.fill("#fBack", "Prefiro ficar")
        page.select_option("#fLang", "en")
        page.click("#cardForm button[type=submit]")
        page.wait_for_function("() => document.querySelectorAll('#cardList li').length === 3")
        page.fill("#fFront", "I {{c1::would}} rather stay")
        page.fill("#fBack", "Prefiro ficar")
        page.click("#cardForm button[type=submit]")
        page.wait_for_function("() => document.getElementById('formStatus').textContent.includes('igual')")
        page.click("#tabbtn-review")
        page.wait_for_selector("#study .front")
        assert page.inner_text("#study .front") == "I [...] rather stay"
        page.click(".show")
        assert page.inner_text("#study .front") == "I would rather stay" and page.inner_text("#study .cloze") == "would"
        page.keyboard.press("r")
        page.keyboard.press("1")
        page.wait_for_selector(".ahead")
        assert "44:" in page.inner_text("#waitTimer") or "45:00" in page.inner_text("#waitTimer")
        page.click(".ahead")
        page.wait_for_selector("#study .front")

        # exportar → apagar (2 cliques) → importar de volta com progresso; TSV deduplicado
        page.click("#tabbtn-io")
        with page.expect_download() as d:
            page.click("#btnExportJson")
        backup = tmp_path / "aiyori-cards.json"
        d.value.save_as(backup)
        saved = json.loads(backup.read_text(encoding="utf-8"))
        assert saved["_format"] == "aiyori-cards-v1" and len(saved["cards"]) == 3 and saved["settings"]["learningSteps"] == [45, 90]
        with page.expect_download() as d:
            page.click("#btnExportTsv")
        tsv = tmp_path / "anki.tsv"
        d.value.save_as(tsv)
        page.click("#tabbtn-manage")
        page.fill("#search", "rather")
        assert page.eval_on_selector_all("#cardList li", "e => e.length") == 1
        page.click("#cardList .del")
        assert len(store()["srsCards"]) == 3
        page.click("#cardList .del")
        page.wait_for_function("() => document.querySelectorAll('#cardList li').length === 0")
        page.click("#tabbtn-io")
        page.set_input_files("#importCards", str(backup))
        page.wait_for_function("() => document.getElementById('importStatus').textContent.includes('Importados: 1')")
        assert [c for c in store()["srsCards"] if c["deck"] == "Meu baralho"][0]["state"] == "learning"
        page.set_input_files("#importCards", str(tsv))
        page.wait_for_function("() => document.getElementById('importStatus').textContent.includes('Ignorados: 3')")

        # ★ do player (mesma mensagem do content.js) → banco unificado, baralho = título limpo da aba
        page.evaluate("""async () => { document.title = 'Dungeon Meshi - Crunchyroll';
            return chrome.runtime.sendMessage({type: 'ta:vocabSave', item: {termo: 'ねこ', frase: 'ねこがいる', traducao: 'gato',
              idioma_origem: 'ja', idioma_destino: 'pt-BR'}}); }""")
        page.wait_for_function("() => document.querySelectorAll('#deckSelect option[value=\"Dungeon Meshi\"]').length === 1")
        cat = [c for c in store()["srsCards"] if c["front"] == "ねこ"][0]
        assert cat["deck"] == "Dungeon Meshi" and cat["state"] == "new" and cat["back"] == "gato"

        # celular: sem rolagem horizontal em nenhuma visão, inclusive no idioma de rótulos mais longos
        page.set_viewport_size({"width": 360, "height": 740})
        sw.evaluate("() => chrome.storage.local.get('settings').then(r => chrome.storage.local.set({settings: {...r.settings, uiLang: 'ru'}}))")
        page.wait_for_function("() => document.documentElement.lang === 'ru'")
        for view in ("review", "manage", "io"):
            page.click(f"#tabbtn-{view}")
            assert page.evaluate("() => document.documentElement.scrollWidth <= innerWidth"), view
        popup.bring_to_front()
        popup.set_viewport_size({"width": 390, "height": 580})
        sw.evaluate("() => chrome.storage.local.set({popupWelcomeShown: true})")
        popup.goto(base + "/popup.html")
        for lang in ("pt-BR", "ru", "de", "fr"):
            popup.select_option("#uiLang", lang)
            popup.wait_for_timeout(400)
            assert popup.evaluate("() => [...document.querySelectorAll('header > *')].every(e => e.getBoundingClientRect().right <= 391)"), lang
        assert not errors, errors
        ctx.close()
