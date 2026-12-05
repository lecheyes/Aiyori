"""Voz e Pronúncia (Chromium + extensão real): motores do popup, lista de vozes do navegador, Gemini TTS simulado
(PCM→WAV, cache, 429/sem chave → voz do navegador) e os ícones novos. Nada consome a cota da IA.
Uso: python -m pytest tests/test_tts.py
"""
from __future__ import annotations

import json
import sys
import tempfile
import threading
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
EXT = ROOT / "extension"

# vozes falsas (todas locais, como no Brave/Windows) e registro do que seria falado
FAKE_SPEECH = """(() => { window.__spoken = []; window.__voices = [
  {name: 'Microsoft Maria', lang: 'pt-BR', localService: true},
  {name: 'Microsoft Francisca Online (Natural)', lang: 'pt-BR', localService: true},
  {name: 'Microsoft Zira', lang: 'en-US', localService: true},
  {name: 'Microsoft Haruka', lang: 'ja-JP', localService: true}];
  speechSynthesis.getVoices = () => window.__voices;
  speechSynthesis.cancel = () => {};
  speechSynthesis.speak = (u) => window.__spoken.push({text: u.text, lang: u.lang, rate: u.rate, voice: u.voice && u.voice.name});
  window.SpeechSynthesisUtterance = class { constructor(t) { this.text = t; this.rate = 1; } };
})()"""

# fetch do background trocado por uma resposta do Gemini TTS: 0,05 s de PCM 24 kHz
FAKE_GEMINI = """(status) => { self.__calls = []; self.fetch = async (url, o) => {
  if (!String(url).includes('-tts')) throw new TypeError('offline');
  self.__calls.push({url: String(url), body: JSON.parse(o.body), key: o.headers['x-goog-api-key']});
  if (status !== 200) return new Response('limit', {status});
  const data = btoa(String.fromCharCode(...new Uint8Array(2400)));
  return new Response(JSON.stringify({candidates: [{content: {parts: [{inlineData: {mimeType: 'audio/L16;codec=pcm;rate=24000', data}}]}}]}), {status: 200});
}; }"""


def test_icons():
    Image = pytest.importorskip("PIL.Image")
    manifest = json.loads((EXT / "manifest.json").read_text(encoding="utf-8-sig"))
    for size in (16, 32, 48, 128):
        assert manifest["icons"][str(size)] == f"icons/icon{size}.png" == manifest["action"]["default_icon"][str(size)]
        img = Image.open(EXT / "icons" / f"icon{size}.png").convert("RGBA")
        assert img.size == (size, size) and img.getpixel((0, 0))[3] < 40 and img.getpixel((size // 2, size // 2))[3] == 255
    assert {(s, s) for s in (16, 32, 48, 64, 128, 256)} <= set(Image.open(ROOT / "app" / "icone.ico").info["sizes"])


def test_no_inner_html():
    for name in ("tts_manager.js", "popup.js", "cards.js"):
        assert "innerHTML" not in (EXT / name).read_text(encoding="utf-8"), name


def test_voice_engines():
    sync_api = pytest.importorskip("playwright.sync_api")
    with sync_api.sync_playwright() as p:
        ctx = p.chromium.launch_persistent_context(tempfile.mkdtemp(prefix="aiyori-tts-"), headless=False, args=[
            "--headless=new", f"--disable-extensions-except={EXT}", f"--load-extension={EXT}", "--autoplay-policy=no-user-gesture-required"])
        sw = ctx.service_workers[0] if ctx.service_workers else ctx.wait_for_event("serviceworker")
        base = f"chrome-extension://{sw.url.split('/')[2]}"
        sw.evaluate("() => chrome.storage.local.set({settings: {desktopPort: 1, uiLang: 'pt-BR', ttsEngine: 'browser'}})")
        sw.evaluate(FAKE_GEMINI, 200)
        errors: list[str] = []
        page = ctx.new_page()
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.add_init_script(FAKE_SPEECH)
        page.goto(base + "/popup.html?full=1")
        page.wait_for_timeout(900)
        settings = lambda: sw.evaluate("() => chrome.storage.local.get('settings').then(r => r.settings)")
        ask = lambda msg: page.evaluate("(m) => chrome.runtime.sendMessage(m)", msg)
        groups = lambda: page.eval_on_selector_all("#ttsVoice optgroup", "g => g.map(x => [x.label, [...x.children].map(o => o.value)])")

        assert page.eval_on_selector_all("#ttsEngine option", "o => o.map(x => [x.value, x.textContent])") == [
            ["native", "Navegador"], ["gemini", "Voz Natural (Gemini TTS)"]]
        assert page.input_value("#ttsEngine") == "native" and page.is_visible("#ttsLocalNote") and not page.is_visible("#ttsGeminiVoice")
        # "Original do vídeo" sem vídeo: todas as vozes continuam disponíveis
        g = groups()
        assert len(g) == 1 and g[0][0] == "Outros idiomas disponíveis" and len(g[0][1]) == 4, g
        assert page.eval_on_selector("#ttsVoice", "s => s.options[0].value") == ""
        # idioma de estudo escolhido: o grupo principal é o dele, o resto fica em "Outros"
        page.select_option("#study_lang", "ja")
        g = groups()
        assert g[0] == ["日本語", ["Microsoft Haruka"]] and len(g[1][1]) == 3, g
        # vozes que chegam depois (voiceschanged) entram na lista e escondem a nota quando há voz online
        page.evaluate("() => { window.__voices.push({name: 'Google US English', lang: 'en-US', localService: false}); speechSynthesis.dispatchEvent(new Event('voiceschanged')); }")
        assert "Google US English" in page.inner_text("#ttsVoice") and not page.is_visible("#ttsLocalNote")
        # Automática = voz "Natural" antes da SAPI5; Testar voz usa idioma de estudo e velocidade
        page.select_option("#study_lang", "pt-BR")
        page.select_option("#ttsRate", "0.8")
        page.click("#btnTestVoice")
        page.wait_for_timeout(200)
        spoken = page.evaluate("() => window.__spoken.at(-1)")
        assert spoken["voice"].endswith("(Natural)") and spoken["lang"] == "pt-BR" and abs(spoken["rate"] - 0.8) < 1e-6, spoken

        # Gemini: salva a escolha, mostra timbres e aviso
        page.select_option("#ttsEngine", "gemini")
        page.wait_for_timeout(200)
        assert settings()["ttsEngine"] == "gemini" and page.is_visible("#ttsGeminiVoice") and not page.is_visible("#ttsVoice")
        voices = page.eval_on_selector_all("#ttsGeminiVoice option", "o => o.map(x => x.value)")
        assert {"Puck", "Charon", "Kore", "Fenrir", "Aoede"} <= set(voices) and page.is_visible("#btnClearTts")
        # sem chave → código próprio e voz do navegador
        assert ask({"type": "ta:tts", "text": "olá", "voice": "Puck"})["code"] == "tts_no_key"
        before = page.evaluate("() => window.__spoken.length")
        page.click("#btnTestVoice")
        page.wait_for_function("() => document.getElementById('ttsStatus').textContent.includes('chave Gemini')")
        assert page.evaluate("() => window.__spoken.length") == before + 1
        # com chave: PCM vira WAV, segunda chamada vem do cache, limpar zera
        sw.evaluate("() => chrome.storage.local.get('settings').then(r => chrome.storage.local.set({settings: {...r.settings, llmKeys: {gemini: 'test-key'}}}))")
        first = ask({"type": "ta:tts", "text": "olá mundo", "voice": "Puck"})
        second = ask({"type": "ta:tts", "text": "olá mundo", "voice": "Puck"})
        calls = sw.evaluate("() => self.__calls")
        assert first["ok"] and not first["cached"] and second["cached"] and first["audio"] == second["audio"] and len(calls) == 1
        assert first["audio"].startswith("UklGR")  # "RIFF"
        assert calls[0]["key"] == "test-key" and calls[0]["body"]["generationConfig"]["responseModalities"] == ["AUDIO"]
        played = page.evaluate("() => AiyoriTTS.speak('olá mundo', 'pt-BR', {ttsEngine: 'gemini', ttsGeminiVoice: 'Puck', ttsRate: 0.8})")
        assert played == {"engine": "gemini"}, played
        assert ask({"type": "ta:ttsClear"})["count"] == 1 and ask({"type": "ta:ttsClear"})["count"] == 0
        # 429 e sem internet → voz do navegador, sem erro
        for status, code in ((429, "tts_rate"),):
            sw.evaluate(FAKE_GEMINI, status)
            r = page.evaluate("() => AiyoriTTS.speak('outra frase', 'en', {ttsEngine: 'gemini', ttsRate: 1})")
            assert r == {"engine": "native", "fallback": code}, r
        sw.evaluate("() => { self.fetch = async () => { throw new TypeError('offline'); }; ttsCooldownUntil = 0; }")
        r = page.evaluate("() => AiyoriTTS.speak('mais uma', 'en', {ttsEngine: 'gemini'})")
        assert r == {"engine": "native", "fallback": "tts_network"}, r
        assert not errors, errors
        ctx.close()


def test_player_popover_uses_gemini():
    sync_api = pytest.importorskip("playwright.sync_api")
    sys.path.insert(0, str(ROOT / "tests"))
    import socketserver

    import test_native_toggle as player

    srv = socketserver.ThreadingTCPServer(("127.0.0.1", 0), player.H)
    srv.daemon_threads = True
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{srv.server_address[1]}"
    with sync_api.sync_playwright() as p:
        ctx = p.chromium.launch_persistent_context(tempfile.mkdtemp(prefix="aiyori-tts-player-"), headless=False, args=[
            "--headless=new", f"--disable-extensions-except={EXT}", f"--load-extension={EXT}"])
        sw = ctx.service_workers[0] if ctx.service_workers else ctx.wait_for_event("serviceworker")
        sw.evaluate("(s) => chrome.storage.local.set(s)", {
            "settings": {"desktopPort": 1, "pipeline": "extension", "engine": "chrome", "studentMode": True,
                         "ttsEngine": "gemini", "ttsGeminiVoice": "Aoede", "llmKeys": {"gemini": "test-key"}},
            f"pg:{base}/watch:pt-BR:learning": "tr:test:0",
            "tr:test:0": {"cues": [{"s": 0, "e": 9999, "t": "Olá", "o": "Hello there"}], "source": "en"}})
        sw.evaluate(FAKE_GEMINI, 200)
        sw.evaluate("""() => chrome.scripting.registerContentScripts([
          {id: 't-iso', matches: ['http://127.0.0.1/*'], js: ['content.js'], css: ['styles.css'], runAt: 'document_idle'}])""")
        page = ctx.new_page()
        errors: list[str] = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.goto(base + "/watch")
        page.wait_for_selector(".ta-sub .ta-bulb", timeout=15000)
        page.click(".ta-sub .ta-bulb")
        page.click(".ta-pop-sentence")
        page.wait_for_timeout(800)
        calls = [c for c in sw.evaluate("() => self.__calls")]
        assert len(calls) == 1 and calls[0]["body"]["contents"][0]["parts"][0]["text"] == "Hello there", calls
        assert "Aoede" in json.dumps(calls[0]["body"]) and not errors, errors
        ctx.close()
    srv.shutdown()
