"""Player Web Local de Estudo — 100% offline (sem cota de IA).

Gera um .mkv sintético (H.264 + AC3 + legenda .srt) com o ffmpeg do imageio-ffmpeg, cria uma sessão,
sobe a ponte real (create_app + uvicorn numa porta livre; o venv não tem httpx para o TestClient) e valida:
sessão/404/path traversal, remux para .mp4 + 206 Partial Content, cues alinhadas, página do player,
isenção de token só em /player/* e limpeza dos temporários.

Uso: venv\\Scripts\\python.exe tests\\test_local_player.py   (ou pytest, se instalado)
"""
from __future__ import annotations

import atexit
import json
import shutil
import socket
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "app"))

import app_paths  # noqa: E402

app_paths.setup_env()

import bridge_server  # noqa: E402
import config_manager  # noqa: E402
import local_player as lp  # noqa: E402
import video_subtitle_extractor as vse  # noqa: E402
from translator_engine import TranslatorEngine  # noqa: E402

_TMP = Path(tempfile.mkdtemp(prefix="aiyori-player-"))
atexit.register(shutil.rmtree, _TMP, True)
lp.REGISTRY.root = _TMP / "sessions"          # não mexe no cache real do usuário

_real_load = config_manager.load
_TOKEN = {"value": ""}


def _fake_load(*a, **kw):
    cfg = dict(_real_load(*a, **kw))
    cfg["bridge"] = {**(cfg.get("bridge") or {}), "token": _TOKEN["value"]}
    return cfg


config_manager.load = _fake_load

SRT = """1
00:00:00,200 --> 00:00:01,000
Hello there!

2
00:00:01,200 --> 00:00:01,900
How are you?
"""

_STATE: dict = {}


# ---------------------------------------------------------------------- infraestrutura
def make_video() -> Path:
    if "video" in _STATE:
        return _STATE["video"]
    (_TMP / "en.srt").write_text(SRT, encoding="utf-8")
    out = _TMP / "filme de teste ção.mkv"
    proc = vse._run([
        "-y", "-loglevel", "error",
        "-f", "lavfi", "-i", "testsrc=s=128x72:d=2:r=15",
        "-f", "lavfi", "-i", "sine=f=440:r=48000:d=2",
        "-i", str(_TMP / "en.srt"),
        "-map", "0:v", "-map", "1:a", "-map", "2:0",
        "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p", "-c:a", "ac3", "-c:s", "srt",
        "-metadata:s:s:0", "language=eng", str(out),
    ], 120)
    assert proc.returncode == 0 and out.exists(), vse._err_tail(proc)
    _STATE["video"] = out
    return out


def server_port() -> int:
    if "port" in _STATE:
        return _STATE["port"]
    import uvicorn

    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    app = bridge_server.create_app(None, None, lambda _m: None)   # engine/glossários não são usados por /player
    srv = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning", access_log=False))
    threading.Thread(target=srv.run, daemon=True).start()
    for _ in range(100):
        if srv.started:
            break
        time.sleep(0.05)
    assert srv.started, "uvicorn não subiu"
    _STATE["port"], _STATE["srv"] = port, srv
    return port


def get(path: str, headers: dict | None = None) -> tuple[int, dict, bytes]:
    req = urllib.request.Request(f"http://127.0.0.1:{server_port()}{path}", headers=headers or {})
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            return r.status, dict(r.headers), r.read()
    except urllib.error.HTTPError as e:
        return e.code, dict(e.headers), e.read()


class MockEngine(TranslatorEngine):
    def __init__(self):  # noqa: D401 - sem config/IA
        pass

    def translate_lines(self, texts, src, tgt, glossary_slug=None, progress=None, should_stop=None, **_kw):
        return [f"[{tgt}] {t}" for t in texts]


def session() -> lp.PlayerSession:
    """Fluxo real do app: faixa embutida → translate_video_track (mock) → sessão do player."""
    if "sess" in _STATE and lp.REGISTRY.get(_STATE["sess"].sid):
        return _STATE["sess"]
    video = make_video()
    track = vse.probe_subtitle_tracks(video)[0]
    res = MockEngine().translate_video_track(video, track, "auto", "pt-BR", out_dir=_TMP / "out")
    sess = lp.REGISTRY.create(video, res["cues"], res["source"], "pt-BR", wait=True)
    _STATE["sess"] = sess
    return sess


# ---------------------------------------------------------------------- testes
def test_plan_media_rules():
    hevc = lp.parse_media_info(
        "  Duration: 00:01:30.50, start: 0.000000\n"
        "  Stream #0:0(jpn): Video: hevc (Main 10), yuv420p10le(tv, bt709), 1920x1080 (default)\n"
        "  Stream #0:1(jpn): Audio: eac3, 48000 Hz, 5.1(side), fltp (default)\n")
    assert (hevc.video_codec, hevc.audio_codec, hevc.ten_bit) == ("hevc", "eac3", True)
    assert abs(hevc.duration - 90.5) < 0.01
    assert lp.plan_media(Path("a.mkv"), hevc) == "transcode"
    h264 = lp.parse_media_info("  Stream #0:0: Video: h264 (High), yuv420p(progressive), 1280x720\n"
                               "  Stream #0:1(eng): Audio: aac (LC), 48000 Hz, stereo\n"
                               "  Stream #0:2(por): Audio: ac3, 48000 Hz, 5.1 (default)\n"
                               "  Stream #0:3: Video: mjpeg, yuvj420p, 300x300 (attached pic)\n")
    assert (h264.video_index, h264.audio_index, h264.audio_codec) == (0, 2, "ac3")   # áudio marcado como padrão
    assert lp.plan_media(Path("a.mkv"), h264) == "remux"
    assert lp.plan_media(Path("a.mp4"), h264) == "remux"          # AC3 não toca no navegador
    h264.audio_codec = "aac"
    assert lp.plan_media(Path("a.mp4"), h264) == "direct"
    h264.pix_fmt = "yuv420p10le"
    assert lp.plan_media(Path("a.mp4"), h264) == "transcode"      # H.264 10-bit
    args = lp.ffmpeg_args(Path("i.mkv"), Path("o.mp4"), hevc, "transcode")
    assert "libx264" in args and "ultrafast" in args and "+faststart" in args


def test_parse_range():
    assert lp.parse_range(None, 100) is None
    assert lp.parse_range("bytes=0-9", 100) == (0, 9)
    assert lp.parse_range("bytes=90-", 100) == (90, 99)
    assert lp.parse_range("bytes=-10", 100) == (90, 99)
    assert lp.parse_range("bytes=50-500", 100) == (50, 99)
    for bad in ("bytes=100-", "bytes=9-1", "items=0-1", "bytes=-0", "bytes=-"):
        try:
            lp.parse_range(bad, 100)
            raise AssertionError(bad)
        except ValueError:
            pass


def test_session_404_and_traversal():
    sess = session()
    assert lp.SID_RE.match(sess.sid)
    for path in ("/player/nao-existe-0123456789", "/player/api/AAAAAAAAAAAAAAAAAAAAAA/meta",
                 "/player/api/AAAAAAAAAAAAAAAAAAAAAA/video", "/player/api/AAAAAAAAAAAAAAAAAAAAAA/cues",
                 "/player/api/..%2F..%2Fconfig.json/meta", "/player/assets/..%2Fbridge_server.py",
                 "/player/assets/player.html", "/player/assets/%2E%2E%5Capp_paths.py"):
        status, _h, _b = get(path)
        assert status == 404, (path, status)
    assert lp.REGISTRY.get("../../etc/passwd") is None and lp.REGISTRY.get(str(make_video())) is None
    status, h, body = get(f"/player/{sess.sid}")
    assert status == 200 and b"/player/assets/player.js" in body
    assert "script-src 'self'" in h.get("content-security-policy", "")
    for name in ("player.js", "player.css"):
        assert get(f"/player/assets/{name}")[0] == 200


def test_remux_and_range_206():
    sess = session()
    assert sess.status == "ready", sess.error
    assert sess.mode == "remux"
    assert sess.stream_path.suffix == ".mp4" and sess.stream_path.parent == sess.workdir
    info = lp.analyze_media(sess.stream_path)
    assert (info.video_codec, info.audio_codec) == ("h264", "aac")
    size = sess.stream_path.stat().st_size
    status, h, body = get(f"/player/api/{sess.sid}/video", {"Range": "bytes=0-1023"})
    assert status == 206, status
    assert h.get("content-range") == f"bytes 0-1023/{size}" and h.get("accept-ranges") == "bytes"
    assert len(body) == 1024 and b"ftyp" in body[:16] and h.get("content-type") == "video/mp4"
    status, h, body = get(f"/player/api/{sess.sid}/video", {"Range": "bytes=-100"})
    assert status == 206 and len(body) == 100 and body == sess.stream_path.read_bytes()[-100:]
    status, h, _ = get(f"/player/api/{sess.sid}/video", {"Range": f"bytes={size}-"})
    assert status == 416 and h.get("content-range") == f"bytes */{size}"
    status, h, body = get(f"/player/api/{sess.sid}/video")
    assert status == 200 and len(body) == size


def test_meta_and_cues_aligned():
    sess = session()
    status, _h, body = get(f"/player/api/{sess.sid}/meta")
    meta = json.loads(body)
    assert status == 200 and meta["status"] == "ready" and meta["source_lang"] == "en"
    assert meta["target_lang"] == "pt-BR" and meta["cue_count"] == 2 and meta["token"] == ""
    assert meta["strings"]["pl_listen"] and "{pct}" in meta["strings"]["pl_preparing_pct"]
    status, _h, body = get(f"/player/api/{sess.sid}/cues")
    cues = json.loads(body)["cues"]
    assert status == 200 and [c["id"] for c in cues] == [1, 2]
    assert [(c["start"], c["end"]) for c in cues] == [(0.2, 1.0), (1.2, 1.9)]
    assert [c["original"] for c in cues] == ["Hello there!", "How are you?"]
    assert [c["translated"] for c in cues] == ["[pt-BR] Hello there!", "[pt-BR] How are you?"]


def test_token_only_exempts_player():
    sess = session()
    _TOKEN["value"] = "segredo-123"
    try:
        assert get("/vocab/list")[0] == 401
        assert get("/vocab/list", {"X-Aiyori-Token": "segredo-123"})[0] == 200
        status, _h, body = get(f"/player/api/{sess.sid}/meta")
        assert status == 200 and json.loads(body)["token"] == "segredo-123"
        assert get(f"/player/api/{sess.sid}/video", {"Range": "bytes=0-9"})[0] == 206
    finally:
        _TOKEN["value"] = ""


def test_close_cleans_temp():
    sess = session()
    workdir, stream = sess.workdir, sess.stream_path
    assert stream.exists()
    assert lp.REGISTRY.close(sess.sid)
    assert not workdir.exists() and not stream.exists()
    assert make_video().exists()                     # o vídeo original nunca é apagado
    assert get(f"/player/api/{sess.sid}/meta")[0] == 404
    assert not lp.REGISTRY.close(sess.sid)
    # close_all também limpa sessões ainda em preparo
    s2 = lp.REGISTRY.create(make_video(), [], "en", "pt-BR")
    lp.REGISTRY.close_all()
    assert lp.REGISTRY.get(s2.sid) is None and not s2.workdir.exists()


def make_dual_audio_mp4() -> Path:
    """MP4 que o navegador já toca (H.264 + AAC), com 2 áudios: jpn 48 kHz (padrão) e eng 44,1 kHz."""
    out = _TMP / "dual audio.mp4"
    if out.exists():
        return out
    proc = vse._run([
        "-y", "-loglevel", "error", "-f", "lavfi", "-i", "testsrc=s=128x72:d=2:r=15",
        "-f", "lavfi", "-i", "sine=f=440:r=48000:d=2", "-f", "lavfi", "-i", "sine=f=660:r=44100:d=2",
        "-map", "0:v", "-map", "1:a", "-map", "2:a", "-c:v", "libx264", "-preset", "ultrafast",
        "-pix_fmt", "yuv420p", "-c:a", "aac", "-metadata:s:a:0", "language=jpn", "-metadata:s:a:1", "language=eng",
        "-disposition:a:0", "default", "-disposition:a:1", "0", str(out)], 120)
    assert proc.returncode == 0, vse._err_tail(proc)
    return out


def test_dual_audio_choice_forces_remux():
    video = make_dual_audio_mp4()
    media = vse.probe_media(video)
    assert [(a.index, a.lang) for a in media.audio] == [(1, "jpn"), (2, "eng")]
    plain = lp.REGISTRY.create(video, [], "ja", "pt-BR", wait=True)
    assert plain.status == "ready" and plain.mode == "direct"           # áudio padrão: serve direto
    chosen = lp.REGISTRY.create(video, [], "ja", "pt-BR", wait=True, audio_stream_index=2)
    assert chosen.status == "ready", chosen.error
    assert chosen.mode == "remux" and chosen.stream_path.parent == chosen.workdir
    out = vse.probe_media(chosen.stream_path)
    assert [a.lang for a in out.audio] == ["eng"]                       # só a faixa escolhida
    stderr = vse._run(["-i", str(chosen.stream_path)], 30).stderr.decode("utf-8", "replace")
    assert "44100 Hz" in stderr and "48000 Hz" not in stderr
    status, h, _b = get(f"/player/api/{chosen.sid}/video", {"Range": "bytes=0-1023"})
    assert status == 206
    bad = lp.REGISTRY.create(video, [], "ja", "pt-BR", wait=True, audio_stream_index=9)
    assert bad.status == "error" and "audio stream 9" in bad.error
    for s in (plain, chosen, bad):
        lp.REGISTRY.close(s.sid)
    assert video.exists()


def test_external_subtitle_session():
    video = make_video()
    sub = _TMP / "externa.en.srt"
    sub.write_text(SRT.replace("Hello there!", "Good morning!"), encoding="utf-8")
    res = MockEngine().translate_external_subtitle(video, sub, "auto", "pt-BR", out_dir=_TMP / "out-ext")
    assert res["source"] == "en"
    sess = lp.REGISTRY.create(video, res["cues"], res["source"], "pt-BR", wait=True)
    try:
        status, _h, body = get(f"/player/api/{sess.sid}/cues")
        cues = json.loads(body)["cues"]
        assert status == 200 and [(c["original"], c["translated"]) for c in cues] == [
            ("Good morning!", "[pt-BR] Good morning!"), ("How are you?", "[pt-BR] How are you?")]
        assert get(f"/player/{sess.sid}")[0] == 200
    finally:
        lp.REGISTRY.close(sess.sid)


if __name__ == "__main__":
    order = ["test_plan_media_rules", "test_parse_range", "test_session_404_and_traversal",
             "test_remux_and_range_206", "test_meta_and_cues_aligned", "test_token_only_exempts_player",
             "test_dual_audio_choice_forces_remux", "test_external_subtitle_session", "test_close_cleans_temp"]
    failed = 0
    for name in order:
        try:
            globals()[name]()
            print(f"OK   {name}")
        except Exception as e:  # noqa: BLE001
            failed += 1
            print(f"FAIL {name}: {type(e).__name__}: {e}")
    if "srv" in _STATE:
        _STATE["srv"].should_exit = True
    print(f"{len(order) - failed}/{len(order)} passaram")
    sys.exit(1 if failed else 0)
