"""Teste no navegador (Chromium + extensão real) da opção "Ocultar legenda nativa do player" (hide_native_subtitles).

Página local imita os players: <canvas> sobreposto ao vídeo (Crunchyroll), .ytp-caption-window-container (YouTube),
.player-timedtext (Netflix), .atvwebplayersdk-captions-overlay (Prime) e uma TextTrack HTML5 "showing";
a mesma página também roda dentro de um <iframe> (como o player da Crunchyroll).
Uso: python tests/test_native_toggle.py   (requer `pip install playwright` + `playwright install chromium`)
"""
from __future__ import annotations

import http.server
import json
import socketserver
import sys
import tempfile
import threading
from pathlib import Path

from playwright.sync_api import sync_playwright

EXT = str(Path(__file__).resolve().parent.parent / "extension")
PLAYER = """<!doctype html><meta charset=utf-8><body style="margin:0;background:#000">
<div id=wrap style="position:relative;width:640px;height:360px">
  <video id=v width=640 height=360 style="display:block;background:#222"></video>
  <canvas id=assCanvas width=640 height=360 style="position:absolute;left:0;top:0;width:640px;height:360px;pointer-events:none"></canvas>
  <div class="ytp-caption-window-container" style="position:absolute;bottom:20px;left:0;right:0;color:#fff">yt</div>
  <div class="player-timedtext" style="position:absolute;bottom:40px;left:0;right:0;color:#fff">nf</div>
  <div class="atvwebplayersdk-captions-overlay" style="position:absolute;bottom:60px;left:0;right:0;color:#fff">pv</div>
</div>
<script>
  const tt = document.getElementById('v').addTextTrack('subtitles', 'Native', 'en');
  tt.addCue(new VTTCue(0, 9999, 'native cue'));
  tt.mode = 'showing';
</script>"""
TAILWIND = """<!doctype html><meta charset=utf-8><body style="margin:0;background:#000">
<div id=wrap style="position:relative;width:640px;height:360px">
  <video id=v width=640 height=360 style="display:block;background:#222"></video>
  <div class="css-9x8z abs-sub" style="position:absolute;bottom:60px;left:0;right:0;text-align:center"><div class="css-k1"><span class="css-t9" id=dom style="color:#fff;background:#000">Hello, how are you?</span></div></div>
  <div class="css-ctrl" style="position:absolute;bottom:0;left:0;right:0;height:30px"><button id=btn style="width:80px;height:24px">Play</button><span id=ctl role=slider style="display:inline-block;width:100px">0:00</span></div>
</div>
<script>
  const tt = document.getElementById('v').addTextTrack('subtitles', 'Native', 'en');
  tt.addCue(new VTTCue(0, 9999, 'Hello, how are you?'));
  tt.mode = 'showing';
  window.__tt = tt;
</script>"""
PREVIEW = PLAYER.replace('<video id=v', '<ytd-video-preview><video id=v').replace('</video>', '</video></ytd-video-preview>')
SMALL = PLAYER.replace('width=640 height=360 style="display:block', 'width=200 height=100 style="display:block')
PAIR_CUES = [
    {"s": -1, "e": 9999, "t": "Fala A", "o": "Line A"},                       # 3ª na pilha da base → some (máx. 2 blocos)
    {"s": 0, "e": 9999, "t": "- Oi!\n- Tchau!", "o": "- Hi!\n- Bye!"},       # diálogo: mantém a quebra
    {"s": 0, "e": 9999, "t": "- Oi!\n- Tchau!", "o": "- Hi!\n- Bye!"},       # duplicata idêntica → removida
    {"s": -5, "e": 0.1, "t": "Velha", "o": "Old"},                            # <150 ms de acabar e já há fala nova → só a nova
    {"s": 0, "e": 9999, "t": "Fala F linha1\nlinha2", "o": "Line F one\ntwo"},  # \n artificial → espaço
    {"s": 0, "e": 9999, "t": "Placa", "o": "Sign", "pos": "top"},             # \an8 / estilo Top → container do topo
]
POP_CUES = [
    {"s": 0, "e": 9999, "t": "Placa no topo", "o": "Sign at the top", "pos": "top"},
    {"s": 0, "e": 9999, "t": "Olá, tudo bem?", "o": "Hello, how are you?"},
]
PAGES = {"/pop": PLAYER, "/study": PLAYER, "/tw": TAILWIND, "/pair": PLAYER, "/preview": PREVIEW, "/small": SMALL, "/watch": PLAYER, "/frame": "<!doctype html><body style=margin:0><iframe src='/player' width=700 height=420></iframe>",
         "/player": PLAYER}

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


STATE_JS = """() => {
  const q = (s) => document.querySelector(s);
  const v = q('#v');
  const sub = q('.ta-sub');
  return {
    cls: document.documentElement.classList.contains('aiyori-hide-native'),
    canvas: getComputedStyle(q('#assCanvas')).opacity,
    yt: getComputedStyle(q('.ytp-caption-window-container')).opacity,
    nf: getComputedStyle(q('.player-timedtext')).opacity,
    pv: getComputedStyle(q('.atvwebplayersdk-captions-overlay')).opacity,
    track: v.textTracks[0].mode,
    bottom: sub ? sub.style.bottom : null,
    cc: !!q('.ta-native') && q('.ta-native').classList.contains('ta-on'),
    ccVisible: !!q('.ta-native') && q('.ta-native').style.display !== 'none',
  };
}"""


def open_panel(target):
    if not target.evaluate("() => !!document.querySelector('.ta-panel.ta-open')"):
        target.click(".ta-logo")
        target.wait_for_selector(".ta-panel.ta-open")


def hidden(s):
    return s["cls"] and s["canvas"] == "0" and s["yt"] == "0" and s["nf"] == "0" and s["pv"] == "0" and s["track"] == "hidden"


def shown(s):
    return (not s["cls"]) and s["canvas"] == "1" and s["yt"] == "1" and s["nf"] == "1" and s["pv"] == "1" and s["track"] == "showing"


def sw_get(sw):
    return sw.evaluate("() => chrome.storage.local.get('settings').then(r => r.settings)")


def main() -> int:
    srv = socketserver.ThreadingTCPServer(("127.0.0.1", 0), H)  # conexão ociosa do navegador não trava as demais
    srv.daemon_threads = True
    port = srv.server_address[1]
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{port}"
    udd = tempfile.mkdtemp(prefix="aiyori-pw-")
    with sync_playwright() as p:
        ctx = p.chromium.launch_persistent_context(udd, headless=False, args=[
            "--headless=new", f"--disable-extensions-except={EXT}", f"--load-extension={EXT}"])
        sw = ctx.service_workers[0] if ctx.service_workers else ctx.wait_for_event("serviceworker")
        cues = [{"s": 0, "e": 9999, "t": "Olá, tudo bem?", "o": "Hello, how are you?"}]
        seed = {"settings": {"pipeline": "extension", "engine": "chrome", "desktopPort": 1}}
        for path in ("/tw", "/watch", "/frame", "/player", "/preview", "/small", "/pair", "/pop"):  # no iframe a chave da página pode ser a do topo
            seed[f"pg:{base}{path}:pt-BR:learning"] = "tr:test" + path + ":0"  # ":0" = hash do glossário vazio
            seed["tr:test" + path + ":0"] = {"cues": PAIR_CUES if path == "/pair" else POP_CUES if path == "/pop" else cues, "source": "en"}
        sw.evaluate("(s) => chrome.storage.local.set(s)", seed)
        # content_scripts do manifest cobrem só os players; em 127.0.0.1 registra como "Ativar neste site" faria
        sw.evaluate("""() => chrome.scripting.registerContentScripts([
          {id: 't-main', matches: ['http://127.0.0.1/*'], js: ['interceptor.js'], runAt: 'document_start', allFrames: true, matchOriginAsFallback: true, world: 'MAIN'},
          {id: 't-iso', matches: ['http://127.0.0.1/*'], js: ['content.js'], css: ['styles.css'], runAt: 'document_idle', allFrames: true, matchOriginAsFallback: true}])""")

        # ---- página com o player direto
        page = ctx.new_page()
        page.goto(base + "/watch")
        page.wait_for_function("document.documentElement.classList.contains('aiyori-hide-native')", timeout=15000)
        page.wait_for_timeout(400)
        s = page.evaluate(STATE_JS)
        check("Padrão (true): Crunchyroll canvas/YouTube/Netflix/Prime ocultos + track.mode=hidden", hidden(s), str(s))
        check("Padrão: overlay Aiyori na base (bottom 6%) e botão CC ativo", s["bottom"] == "6%" and s["cc"] and s["ccVisible"], str(s))

        page.mouse.click(320, 200)
        page.keyboard.press("Alt+n")
        page.wait_for_timeout(500)
        s = page.evaluate(STATE_JS)
        check("Atalho N desliga: legendas nativas restauradas + track.mode=showing", shown(s), str(s))
        check("Desligado: overlay Aiyori sobe para bottom 16%", s["bottom"] == "16%" and not s["cc"], str(s))
        st = sw.evaluate("() => chrome.storage.local.get('settings').then(r => r.settings)")
        check("Preferência salva em chrome.storage.local (hide_native_subtitles=false + ts)",
              st.get("hide_native_subtitles") is False and st.get("hide_native_ts", 0) > 0, json.dumps(st)[:200])

        # player recria o canvas (blindagem MutationObserver) depois de religar pelo botão CC
        open_panel(page)
        page.click(".ta-native")
        page.wait_for_timeout(400)
        page.evaluate("""() => { const old = document.getElementById('assCanvas'); const c = old.cloneNode();
            c.removeAttribute('style'); c.style.cssText = 'position:absolute;left:0;top:0;width:640px;height:360px';
            old.replaceWith(c); }""")
        page.wait_for_timeout(150)
        s = page.evaluate(STATE_JS)
        check("Botão CC religa e canvas recriado pelo player é ocultado na hora (MutationObserver)", hidden(s) and s["bottom"] == "6%", str(s))

        # popup/outra aba mudam o storage → aplica sem F5
        sw.evaluate("() => chrome.storage.local.get('settings').then(r => chrome.storage.local.set({settings: {...r.settings, hide_native_subtitles: false, hide_native_ts: Date.now()}}))")
        page.wait_for_timeout(400)
        s = page.evaluate(STATE_JS)
        check("Switch do popup (storage) desliga em tempo real, sem F5", shown(s), str(s))

        # ---- Modo Estudante: inverter destaque (student_invert_subtitles, padrão true) — botão ⇅, atalho I e popup
        DUAL = """() => { const sub = document.querySelector('.ta-sub'); const kids = [...sub.querySelector('.aiyori-cue').children];
            const fs = (c) => parseFloat(getComputedStyle(sub.querySelector(c)).fontSize);
            return {inv: sub.classList.contains('aiyori-student-inverted'), order: kids.map(k => k.className),
                    ratio: Math.round(fs('.ta-tr') / fs('.ta-orig') * 100) / 100, origColor: getComputedStyle(sub.querySelector('.ta-orig')).color,
                    words: sub.querySelectorAll('.ta-orig .ta-word').length, bulb: !!sub.querySelector('.ta-orig .ta-bulb'),
                    btn: !!document.querySelector('.ta-invert.ta-on'), btnVis: document.querySelector('.ta-invert').style.display !== 'none'}; }"""
        sw.evaluate("() => chrome.storage.local.get('settings').then(r => chrome.storage.local.set({settings: {...r.settings, studentMode: true}}))")
        page.wait_for_timeout(400)
        d = page.evaluate(DUAL)
        check("Invertido (padrão): tradução ~70% em cima + original 100% branco embaixo, palavras clicáveis + 💡",
              d["inv"] and d["order"] == ["ta-tr", "ta-orig"] and 0.65 <= d["ratio"] <= 0.75 and d["origColor"] == "rgb(255, 255, 255)"
              and d["words"] >= 3 and d["bulb"] and d["btn"] and d["btnVis"], str(d))
        page.mouse.click(320, 200)
        page.keyboard.press("Alt+i")
        page.wait_for_timeout(400)
        d = page.evaluate(DUAL)
        st = sw.evaluate("() => chrome.storage.local.get('settings').then(r => r.settings)")
        check("Atalho I volta ao padrão: original ~70% em cima + tradução 100% embaixo (salvo no storage)",
              not d["inv"] and d["order"] == ["ta-orig", "ta-tr"] and d["ratio"] >= 1.35 and not d["btn"]
              and st.get("student_invert_subtitles") is False and st.get("student_invert_ts", 0) > 0, str(d))
        open_panel(page)
        page.click(".ta-invert")
        page.wait_for_timeout(400)
        d1 = page.evaluate(DUAL)
        sw.evaluate("() => chrome.storage.local.get('settings').then(r => chrome.storage.local.set({settings: {...r.settings, student_invert_subtitles: false, student_invert_ts: Date.now()}}))")
        page.wait_for_timeout(400)
        d2 = page.evaluate(DUAL)
        check("Botão ⇅ inverte e switch do popup (storage) desfaz em tempo real, sem F5",
              d1["inv"] and d1["order"] == ["ta-tr", "ta-orig"] and not d2["inv"] and d2["order"] == ["ta-orig", "ta-tr"], f"{d1} | {d2}")
        s = page.evaluate(STATE_JS)
        check("Ocultação da legenda nativa intacta com o Modo Estudante (opção desligada continua mostrando a nativa)", shown(s), str(s))
        sw.evaluate("() => chrome.storage.local.get('settings').then(r => chrome.storage.local.set({settings: {...r.settings, studentMode: false}}))")

        # ---- player dentro de iframe (como a Crunchyroll)
        sw.evaluate("() => chrome.storage.local.get('settings').then(r => chrome.storage.local.set({settings: {...r.settings, hide_native_subtitles: true, hide_native_ts: Date.now()}}))")
        page2 = ctx.new_page()
        page2.goto(base + "/frame")
        fr = None
        for _ in range(60):
            fr = next((f for f in page2.frames if f.url.endswith("/player")), None)
            if fr:
                break
            page2.wait_for_timeout(100)
        fr.wait_for_function("document.documentElement.classList.contains('aiyori-hide-native')", timeout=15000)
        page2.wait_for_timeout(300)
        s1 = fr.evaluate(STATE_JS)
        open_panel(fr)
        fr.click(".ta-native")
        page2.wait_for_timeout(500)
        s2 = fr.evaluate(STATE_JS)
        fr.click(".ta-native")
        page2.wait_for_timeout(500)
        s3 = fr.evaluate(STATE_JS)
        check("Iframe: botão CC esconde → restaura → esconde o <canvas> nativo na hora",
              hidden(s1) and shown(s2) and hidden(s3), f"{s1['canvas']}→{s2['canvas']}→{s3['canvas']}")
        page2.screenshot(path=str(Path(udd) / "iframe.png"))

        # ---- logo minimizável + mini-painel (único controle) e ciclo de vida do overlay
        p3 = ctx.new_page()
        p3.goto(base + "/watch")
        p3.wait_for_function("document.documentElement.classList.contains('aiyori-hide-native')", timeout=15000)
        p3.mouse.move(5, 5)
        p3.wait_for_timeout(500)
        LOGO = """() => { const l = document.querySelector('.ta-logo'); const r = l.getBoundingClientRect(); const v = document.getElementById('v').getBoundingClientRect();
            const vis = (sel) => { const e = document.querySelector(sel); return !!e && e.getBoundingClientRect().width > 0; };
            return {w: Math.round(r.width), h: Math.round(r.height), opacity: getComputedStyle(l).opacity, border: getComputedStyle(l).borderTopColor,
                    img: (l.querySelector('img') || {}).src || '', imgOk: !!(l.querySelector('img') && l.querySelector('img').naturalWidth > 0),
                    rightGap: Math.round(v.right - r.right), active: l.classList.contains('ta-active'), dot: getComputedStyle(l.querySelector('.ta-dot')).backgroundColor,
                    oldPill: !!document.querySelector('.ta-study, .ta-native, .ta-invert') && (vis('.ta-study') || vis('.ta-native') || vis('.ta-invert') || vis('.ta-btn')),
                    panelOpen: !!document.querySelector('.ta-panel.ta-open'), panelW: Math.round(document.querySelector('.ta-panel').getBoundingClientRect().width)}; }"""
        d = p3.evaluate(LOGO)
        check("Minimizado (padrão): só a logo 36px com borda #88C0D0, opacidade 0.28, canto superior direito, ícone carregado",
              d["w"] == 36 and d["h"] == 36 and d["opacity"] == "0.28" and d["border"] == "rgb(136, 192, 208)" and 8 <= d["rightGap"] <= 16
              and d["imgOk"] and "icons/icon48.png" in d["img"] and not d["oldPill"] and not d["panelOpen"], str(d))
        check("Bolinha de status verde com tradução ativa", d["active"] and d["dot"] == "rgb(163, 190, 140)", str(d))
        p3.hover(".ta-logo")
        p3.wait_for_timeout(350)
        check("Hover na logo: opacidade volta a 1.0", p3.evaluate(LOGO)["opacity"] == "1", "")
        p3.click(".ta-logo")
        p3.wait_for_timeout(200)
        d = p3.evaluate(LOGO)
        rows = p3.evaluate("() => [...document.querySelectorAll('.ta-tgl')].map(e => e.querySelector('kbd').textContent)")
        check("Clique na logo abre o mini-painel (210px) com Traduzir/Ocultar + toggles Alt+D, Alt+I, Alt+N",
              d["panelOpen"] and d["panelW"] == 210 and rows == ["Alt+D", "Alt+I", "Alt+N"] and p3.is_visible(".ta-btn") and p3.is_visible(".ta-min"), f"{d} {rows}")
        p3.click(".ta-min")
        p3.wait_for_timeout(150)
        a1 = p3.evaluate(LOGO)["panelOpen"]
        p3.click(".ta-logo"); p3.wait_for_timeout(100)
        a2 = p3.evaluate(LOGO)["panelOpen"]
        p3.click(".ta-logo"); p3.wait_for_timeout(100)
        a3 = p3.evaluate(LOGO)["panelOpen"]
        p3.click(".ta-logo"); p3.wait_for_timeout(100)
        p3.mouse.click(300, 250)
        p3.wait_for_timeout(150)
        a4 = p3.evaluate(LOGO)["panelOpen"]
        check("Minimiza com —, ao clicar de novo na logo e ao clicar fora do painel", not a1 and a2 and not a3 and not a4, f"{a1} {a2} {a3} {a4}")
        p3.keyboard.press("Alt+d"); p3.wait_for_timeout(250)
        k1 = sw_get(sw)["studentMode"]
        p3.keyboard.press("Alt+d"); p3.wait_for_timeout(250)
        check("Atalho D continua funcionando com o painel minimizado", k1 is True and sw_get(sw)["studentMode"] is False, "")

        STATE3 = """() => ({cls: document.documentElement.classList.contains('aiyori-hide-native'), rootDisp: (document.querySelector('.ta-root') || {style: {}}).style.display,
            sub: (document.querySelector('.ta-sub') || {textContent: ''}).textContent, subDisp: (document.querySelector('.ta-sub') || {style: {}}).style.display,
            panel: !!document.querySelector('.ta-panel.ta-open'), pop: !!document.querySelector('.ta-pop.ta-show')})"""
        p3.evaluate("() => { const l = document.querySelector('.ta-logo'); l.click(); }")
        p3.wait_for_timeout(200)
        p3.evaluate("() => { document.getElementById('v').style.display = 'none'; }")  # <video> some
        p3.wait_for_timeout(1600)
        g = p3.evaluate(STATE3)
        check("<video> oculto: legenda limpa, container/logo/painel ocultos e classe aiyori-hide-native removida",
              not g["cls"] and g["rootDisp"] == "none" and g["sub"] == "" and not g["panel"] and not g["pop"], str(g))
        p3.evaluate("() => { document.getElementById('v').style.display = 'block'; }")
        p3.wait_for_timeout(1800)
        g = p3.evaluate(STATE3)
        check("<video> volta: overlay e ocultação da legenda nativa retornam (cache do episódio relido)", g["cls"] and g["rootDisp"] != "none", str(g))
        p3.evaluate("() => history.pushState({}, '', '/home')")  # rota SPA sem <video> novo → estado antigo some
        p3.wait_for_timeout(900)
        g = p3.evaluate(STATE3)
        dot = p3.evaluate("() => document.querySelector('.ta-logo').classList.contains('ta-active')")
        check("Rota SPA (pushState) para outra página: cues antigos descartados, classe removida, status cinza",
              not g["cls"] and g["sub"] == "" and not dot, str(g) + f" active={dot}")
        p3.evaluate("() => history.pushState({}, '', '/watch')")
        p3.wait_for_timeout(1500)
        g = p3.evaluate(STATE3)
        check("Voltando ao episódio: tradução e ocultação religam", g["cls"], str(g))

        # miniatura de preview (ytd-video-preview) e vídeo pequeno (<250x150) são ignorados
        res = []
        for path in ("/preview", "/small"):
            pv = ctx.new_page()
            pv.goto(base + path)
            pv.wait_for_timeout(2500)
            res.append(pv.evaluate("() => ({root: !!document.querySelector('.ta-root'), cls: document.documentElement.classList.contains('aiyori-hide-native')})"))
            pv.close()
        check("Preview em hover (ytd-video-preview) e vídeo pequeno: nenhum overlay montado", all(not r["root"] and not r["cls"] for r in res), str(res))
        # ---- renderização pareada por fala (.aiyori-cue), container do topo, quebras e filtros anti-sobreposição
        sw.evaluate("() => chrome.storage.local.get('settings').then(r => chrome.storage.local.set({settings: {...r.settings, studentMode: true, student_invert_subtitles: true, hide_native_subtitles: true}}))")
        p4 = ctx.new_page()
        p4.goto(base + "/pair")
        p4.wait_for_function("document.querySelectorAll('.ta-sub .aiyori-cue').length > 0", timeout=15000)
        p4.wait_for_timeout(500)
        PAIR = """() => {
          const box = (el) => el ? [...el.querySelectorAll('.aiyori-cue')].map(c => ({
            kids: [...c.children].map(k => k.className), tr: c.querySelector('.ta-tr').textContent,
            orig: c.querySelector('.ta-orig') ? c.querySelector('.ta-orig').textContent.replace('💡', '') : null})) : [];
          const [bot, top] = document.querySelectorAll('.ta-sub');
          const cs = getComputedStyle(bot), r = (el) => el.getBoundingClientRect();
          const cues = bot.querySelectorAll('.aiyori-cue');
          return {bottom: box(bot), top: box(top), gap: cs.rowGap, maxW: cs.maxWidth, lh: cs.lineHeight, fs: cs.fontSize, wrap: cs.textWrap,
                  topCss: top.style.top, topDisp: top.style.display, botDisp: bot.style.display,
                  topY: r(top).top, botY: r(bot).top, sep: cues.length > 1 ? r(cues[1]).top - r(cues[0]).bottom : null,
                  vidW: r(document.getElementById('v')).width, subW: r(bot).width};
        }"""
        d = p4.evaluate(PAIR)
        trs = [c["tr"] for c in d["bottom"]]
        check("Pares isolados: cada fala é um .aiyori-cue com apoio + principal juntos (invertido: tradução em cima, original embaixo)",
              len(d["bottom"]) == 2 and all(c["kids"] == ["ta-tr", "ta-orig"] for c in d["bottom"]), str(d))
        check("Filtros: duplicata removida, fala de troca (<150 ms) descartada e no máximo 2 blocos na base (mais recentes)",
              trs == ["- Oi!\n- Tchau!", "Fala F linha1 linha2"] and "Velha" not in trs and "Fala A" not in trs, str(trs))
        check("Quebras: \\n artificial vira espaço, mas o diálogo com '- ' mantém a quebra", "Fala F linha1 linha2" in trs and trs[0].count("\n") == 1, str(trs))
        check("Container com gap 10px entre falas e separação visível", d["gap"] == "10px" and d["sep"] is not None and d["sep"] >= 8, str(d))
        check("pos 'top' (\\an8 / estilo Top): vai para o container do topo (top 5%), acima da base",
              [c["tr"] for c in d["top"]] == ["Placa"] and d["topCss"] == "5%" and d["topDisp"] == "flex" and d["topY"] < d["botY"], str(d))
        check("Tipografia: line-height 1.28, text-wrap balance e largura máx. 84% (92% em tela estreita)",
              abs(float(d["lh"][:-2]) / float(d["fs"][:-2]) - 1.28) < 0.02 and d["wrap"] == "balance" and d["subW"] <= d["vidW"] * 0.85, str(d))
        # ---- players HTML5 genéricos: textTrack showing → hidden (cues preservados) + legenda DOM do site (classes dinâmicas)
        p5 = ctx.new_page()
        p5.goto(base + "/tw")
        p5.wait_for_function("document.documentElement.classList.contains('aiyori-hide-native')", timeout=15000)
        p5.wait_for_function("document.querySelector('[data-aiyori-native-sub]')", timeout=8000)
        GEN = """() => {
          const vis = (el) => { const cs = getComputedStyle(el); return cs.visibility !== 'hidden' && cs.opacity !== '0'; };
          const mk = document.querySelector('[data-aiyori-native-sub]');
          return {mode: window.__tt.mode, cues: window.__tt.cues.length, mark: !!mk, markIsVideo: !!mk && (mk.contains(document.getElementById('v')) || mk.id === 'v'),
                  markHasButton: !!mk && !!mk.querySelector('button,[role=slider]'), domVisible: vis(document.getElementById('dom')) && !mk, video: vis(document.getElementById('v')),
                  btn: vis(document.getElementById('btn')), ctl: vis(document.getElementById('ctl')), markHidden: !!mk && !vis(mk)};
        }"""
        g = p5.evaluate(GEN)
        check("HTML5 genérico: textTrack 'showing' vira 'hidden' e mantém os cues", g["mode"] == "hidden" and g["cues"] == 1, str(g))
        check("Fallback por texto: caixa da legenda do site marcada e oculta, sem esconder <video> nem controles",
              g["mark"] and g["markHidden"] and not g["markIsVideo"] and not g["markHasButton"] and g["video"] and g["btn"] and g["ctl"], str(g))
        p5.mouse.click(320, 200)
        p5.keyboard.press("Alt+n")
        p5.wait_for_timeout(700)
        g = p5.evaluate(GEN)
        check("Alt+N: textTrack volta a 'showing', marca removida e legenda do site visível de novo",
              g["mode"] == "showing" and not g["mark"] and g["domVisible"], str(g))
        p5.keyboard.press("Alt+n")
        p5.wait_for_timeout(900)
        g = p5.evaluate(GEN)
        check("Alt+N de novo: oculta outra vez (hidden + marca)", g["mode"] == "hidden" and g["mark"] and g["markHidden"], str(g))
        # ---- Modo Estudante multi-idiomas: study_lang=ru → a linha interativa é a do idioma de estudo, a outra é o apoio
        sw.evaluate("() => chrome.storage.local.get('settings').then(r => chrome.storage.local.set({settings: {...r.settings, studentMode: true, study_lang: 'ru', student_invert_subtitles: false}}))")
        sw.evaluate("(s) => chrome.storage.local.set(s)", {
            f"pg:{base}/study:pt-BR:learning:ru": "tr:test/study:0",
            "tr:test/study:0": {"cues": [{"s": 0, "e": 9999, "t": "Olá, mundo", "o": "Hello, world", "y": "Привет, мир"}], "source": "en", "target": "pt-BR", "study": "ru"}})
        p6 = ctx.new_page()
        p6.goto(base + "/study")
        p6.wait_for_function("document.querySelectorAll('.ta-sub .aiyori-cue').length > 0", timeout=15000)
        d6 = p6.evaluate("""() => { const c = document.querySelector('.ta-sub .aiyori-cue');
          return {study: c.querySelector('.ta-orig').textContent.replace('💡', ''), words: [...c.querySelectorAll('.ta-orig .ta-word')].map(w => w.textContent), support: c.querySelector('.ta-tr').textContent}; }""")
        check("Estudo ru + apoio pt-BR: linha interativa = idioma de estudo (palavras clicáveis), outra linha = apoio",
              d6["study"] == "Привет, мир" and d6["words"] == ["Привет", "мир"] and d6["support"] == "Olá, mundo", str(d6))
        # ---- popover 💡: flip para baixo (legenda do topo), clamp dentro do player e 🔊 sempre visível (sem vozes, study_lang original)
        sw.evaluate("() => chrome.storage.local.get('settings').then(r => chrome.storage.local.set({settings: {...r.settings, studentMode: true, study_lang: 'original', student_invert_subtitles: false}}))")
        p7 = ctx.new_page()
        p7.add_init_script("""(() => { const spoken = []; window.__spoken = spoken;
          window.speechSynthesis.getVoices = () => [];
          window.speechSynthesis.speak = (u) => spoken.push({text: u.text, lang: u.lang}); })()""")
        p7.goto(base + "/pop")
        p7.wait_for_function("document.querySelectorAll('.ta-sub-top .ta-bulb').length > 0", timeout=15000)
        POP = """() => { const pop = document.querySelector('.ta-pop'), root = document.querySelector('.ta-root'), a = document.querySelector('.ta-sub-top .ta-bulb');
          const r = pop.getBoundingClientRect(), rr = root.getBoundingClientRect(), ar = a.getBoundingClientRect();
          return {shown: pop.classList.contains('ta-show'), top: r.top - rr.top, bottom: r.bottom - rr.top, left: r.left - rr.left, right: r.right - rr.left,
                  rootH: rr.height, rootW: rr.width, anchorTop: ar.top - rr.top, anchorBottom: ar.bottom - rr.top, flip: pop.dataset.flip,
                  head: !!pop.querySelector('.ta-pop-head .ta-pop-speak'), sentence: !!pop.querySelector('.ta-pop-sentence'), replay: !!pop.querySelector('.ta-pop-replay'),
                  aria: [...pop.querySelectorAll('.ta-pop-speak, .ta-pop-act')].every(b => b.getAttribute('aria-label'))}; }"""
        p7.click(".ta-sub-top .ta-bulb")
        p7.wait_for_selector(".ta-pop.ta-show")
        p7.wait_for_timeout(1500)  # resposta (erro/offline) → 2ª chamada de positionPopover
        d7 = p7.evaluate(POP)
        check("Popover de legenda do topo (top≈5%): abre ABAIXO da linha (flip) sem cortar", d7["flip"] == "below" and d7["top"] >= d7["anchorBottom"] - 1 and d7["top"] >= 12, str(d7))
        check("Clamp: popover inteiro dentro do player com margem de 12px",
              d7["top"] >= 12 - 1 and d7["left"] >= 12 - 1 and d7["bottom"] <= d7["rootH"] - 12 + 1 and d7["right"] <= d7["rootW"] - 12 + 1, str(d7))
        check("🔊 (palavra), 🔊 Ouvir frase e ↺ Ouvir no vídeo visíveis com study_lang=original e getVoices()=[] (com aria-label)",
              d7["head"] and d7["sentence"] and d7["replay"] and d7["aria"], str(d7))
        errs = []
        p7.on("pageerror", lambda e: errs.append(str(e)))
        for sel in (".ta-pop-sentence", ".ta-pop-head .ta-pop-speak", ".ta-pop-replay"):
            p7.click(sel)
        p7.wait_for_timeout(200)
        check("Cliques em 🔊 palavra / 🔊 frase / ↺ vídeo (sem vozes) não quebram e o popover continua aberto",
              not errs and p7.evaluate("() => document.querySelector('.ta-pop').classList.contains('ta-show')"), str(errs))
        ctx.close()
    srv.shutdown()
    print(f"\nTotal: {ok} ok, {bad} falha(s)")
    return 1 if bad else 0


def test_native_toggle():
    assert main() == 0


if __name__ == "__main__":
    sys.exit(main())
