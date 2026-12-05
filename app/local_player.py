"""Player Web Local de Estudo: sessões em memória + preparo de mídia + rotas /player/* da ponte.

Segurança: nenhuma rota recebe caminho de disco. O navegador só conhece o `sid` (128 bits aleatórios,
capacidade de acesso) e os assets fixos de `player_ui/` (whitelist). As rotas /player/* ficam fora do
middleware de token porque <video src> não manda cabeçalhos; o `/meta` devolve o token (se houver) para o
JS chamar /explain e /vocab/save.
"""
from __future__ import annotations

import atexit
import re
import secrets
import shutil
import subprocess
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Iterable, Iterator

from fastapi import HTTPException, Request   # nível de módulo: as anotações das rotas são strings (__future__)
from fastapi.responses import HTMLResponse, Response, StreamingResponse

import app_paths
from video_subtitle_extractor import _NO_WINDOW, ffmpeg_exe

SID_RE = re.compile(r"^[A-Za-z0-9_-]{16,64}$")
MAX_SESSIONS = 8
CHUNK = 256 * 1024
ANALYZE_TIMEOUT = 60

DIRECT_EXTS = {".mp4", ".m4v", ".webm"}
VIDEO_OK = {"h264", "vp9", "av1"}          # tocam no Chrome/Edge/Brave/Firefox (h264 só 8-bit)
AUDIO_COPY = {"aac", "mp3", "opus", "flac"}  # cabem em .mp4 e tocam no navegador
AUDIO_OK_DIRECT = AUDIO_COPY | {"vorbis"}
ASSETS = {"player.css": "text/css; charset=utf-8", "player.js": "application/javascript; charset=utf-8"}
UI_KEYS = ("pl_preparing", "pl_preparing_pct", "pl_transcoding", "pl_error", "pl_settings",
           "pl_show_aid", "pl_blur_aid", "pl_autopause", "pl_invert", "pl_shortcuts", "pl_listen", "pl_save",
           "pl_saved", "pl_explaining", "pl_no_tts", "pl_close", "pl_literal",
           "pl_sc_prev_next", "pl_sc_repeat", "pl_sc_autopause", "pl_sc_aid", "pl_sc_blur", "pl_fullscreen",
           "pl_no_cues")


# ---------------------------------------------------------------------- análise de mídia
@dataclass
class MediaInfo:
    video_codec: str = ""
    video_index: int | None = None
    pix_fmt: str = ""
    audio_codec: str = ""
    audio_index: int | None = None
    duration: float = 0.0
    audio_streams: dict[int, str] = field(default_factory=dict)   # índice absoluto → codec

    def select_audio(self, index: int) -> None:
        """Usa a faixa de áudio `index` (índice absoluto do stream, ex. 0:2) em vez da padrão."""
        if index not in self.audio_streams:
            raise ValueError(f"audio stream {index} not found")
        self.audio_index, self.audio_codec = index, self.audio_streams[index]

    @property
    def ten_bit(self) -> bool:
        return bool(re.search(r"(10|12)(le|be)", self.pix_fmt))


_STREAM_RE = re.compile(r"^\s*Stream #\d+:(\d+)(?:\[[^\]]*\])?(?:\([^)]*\))?:\s*(Video|Audio):\s*(.*)$")


def parse_media_info(stderr: str) -> MediaInfo:
    info = MediaInfo()
    audio_default = False
    m = re.search(r"Duration:\s*(\d+):(\d+):(\d+(?:\.\d+)?)", stderr)
    if m:
        info.duration = int(m.group(1)) * 3600 + int(m.group(2)) * 60 + float(m.group(3))
    for line in stderr.splitlines():
        s = _STREAM_RE.match(line)
        if not s:
            continue
        idx, kind, rest = int(s.group(1)), s.group(2), s.group(3)
        codec = re.split(r"[\s,(]", rest.strip(), maxsplit=1)[0].lower()
        if kind == "Video" and info.video_index is None and "attached pic" not in rest:
            info.video_codec, info.video_index = codec, idx
            pf = re.search(r",\s*((?:yuv|yuvj|nv|p0|gray|rgb|bgr)\w*)", rest)
            info.pix_fmt = pf.group(1) if pf else ""
        if kind == "Audio":
            info.audio_streams[idx] = codec
        if kind == "Audio" and (info.audio_index is None or ("(default)" in rest and not audio_default)):
            info.audio_codec, info.audio_index = codec, idx   # 1ª faixa de áudio, ou a marcada como padrão
            audio_default = "(default)" in rest
    return info


def analyze_media(path: Path) -> MediaInfo:
    proc = subprocess.run([ffmpeg_exe(), "-hide_banner", "-i", str(path)], capture_output=True,
                          timeout=ANALYZE_TIMEOUT, creationflags=_NO_WINDOW, stdin=subprocess.DEVNULL)
    return parse_media_info((proc.stderr or b"").decode("utf-8", "replace"))


def plan_media(path: Path, info: MediaInfo) -> str:
    """'direct' | 'remux' | 'transcode'."""
    video_ok = info.video_codec in VIDEO_OK and not (info.video_codec == "h264" and info.ten_bit)
    if not info.video_codec:
        return "transcode"
    if (path.suffix.lower() in DIRECT_EXTS and video_ok
            and (not info.audio_codec or info.audio_codec in AUDIO_OK_DIRECT)):
        return "direct"
    return "remux" if video_ok else "transcode"


def ffmpeg_args(src: Path, dst: Path, info: MediaInfo, mode: str) -> list[str]:
    args = ["-hide_banner", "-y", "-nostats", "-progress", "pipe:1", "-loglevel", "error", "-i", str(src),
            "-map", f"0:{info.video_index}" if info.video_index is not None else "0:v:0"]
    if info.audio_index is not None:
        args += ["-map", f"0:{info.audio_index}"]
    if mode == "transcode":
        args += ["-c:v", "libx264", "-preset", "ultrafast", "-crf", "23", "-pix_fmt", "yuv420p"]
    else:
        args += ["-c:v", "copy"]
        if info.video_codec == "h264":
            args += ["-tag:v", "avc1"]
    if info.audio_index is not None:
        if mode != "transcode" and info.audio_codec in AUDIO_COPY:
            args += ["-c:a", "copy"]
        else:
            args += ["-c:a", "aac", "-b:a", "192k", "-ac", "2"]
    return args + ["-sn", "-dn", "-movflags", "+faststart", str(dst)]


# ---------------------------------------------------------------------- sessões
@dataclass
class PlayerSession:
    sid: str
    video_path: Path
    title: str
    source_lang: str
    target_lang: str
    cues: list[dict]
    workdir: Path
    stream_path: Path | None = None
    status: str = "preparing"     # preparing | ready | error
    mode: str = ""                # direct | remux | transcode
    progress: float = 0.0
    error: str = ""
    created: float = field(default_factory=time.time)
    _proc: subprocess.Popen | None = field(default=None, repr=False)
    _closed: bool = field(default=False, repr=False)

    def meta(self) -> dict:
        return {"title": self.title, "source_lang": self.source_lang, "target_lang": self.target_lang,
                "status": self.status, "mode": self.mode, "progress": round(self.progress, 3),
                "error": self.error, "cue_count": len(self.cues)}


def normalize_cues(cues: Iterable) -> list[dict]:
    """Aceita (início ms, fim ms, original, tradução) ou dicts; devolve segundos, ordenados, com id."""
    out = []
    for c in cues or []:
        if isinstance(c, dict):
            s, e = c.get("start", 0), c.get("end", 0)
            o, t = c.get("original", ""), c.get("translated", "")
            if c.get("ms", True) and not isinstance(s, float):
                s, e = s / 1000, e / 1000
        else:
            s, e, o, t = c[0] / 1000, c[1] / 1000, c[2], c[3]
        o, t = str(o or "").strip(), str(t or "").strip()
        if (o or t) and e > s >= 0:
            out.append({"start": round(float(s), 3), "end": round(float(e), 3), "original": o, "translated": t})
    out.sort(key=lambda c: (c["start"], c["end"]))
    for i, c in enumerate(out, 1):
        c["id"] = i
    return out


class PlayerRegistry:
    def __init__(self, root: Path | None = None):
        self.root = Path(root) if root else app_paths.TMP_DIR / "player"
        self._sessions: dict[str, PlayerSession] = {}
        self._lock = threading.Lock()

    # ------------------------------------------------------------ ciclo de vida
    def create(self, video: str | Path, cues: Iterable, source_lang: str, target_lang: str,
               title: str | None = None, *, transcode: bool = True, wait: bool = False,
               audio_stream_index: int | None = None) -> PlayerSession:
        """`audio_stream_index` = índice absoluto da faixa de áudio (vídeos dual-audio); None = a padrão."""
        video = Path(video).resolve()
        if not video.is_file():
            raise FileNotFoundError(str(video))
        sid = secrets.token_urlsafe(16)
        workdir = self.root / sid
        workdir.mkdir(parents=True, exist_ok=True)
        sess = PlayerSession(sid=sid, video_path=video, title=title or video.stem, source_lang=source_lang,
                             target_lang=target_lang, cues=normalize_cues(cues), workdir=workdir)
        with self._lock:
            self._sessions[sid] = sess
            extra = sorted(self._sessions.values(), key=lambda s: s.created)[:-MAX_SESSIONS]
        for old in extra:
            self.close(old.sid)
        th = threading.Thread(target=self._prepare, args=(sess, transcode, audio_stream_index), daemon=True, name=f"player-{sid[:6]}")
        th.start()
        if wait:
            th.join()
        return sess

    def get(self, sid: str) -> PlayerSession | None:
        if not isinstance(sid, str) or not SID_RE.match(sid):
            return None
        with self._lock:
            return self._sessions.get(sid)

    def close(self, sid: str) -> bool:
        with self._lock:
            sess = self._sessions.pop(sid, None)
        if not sess:
            return False
        sess._closed = True
        proc = sess._proc
        if proc and proc.poll() is None:
            try:
                proc.kill()
                proc.wait(5)
            except Exception:
                pass
        for _ in range(10):   # Windows: o arquivo pode ficar preso alguns ms depois do kill
            shutil.rmtree(sess.workdir, ignore_errors=True)
            if not sess.workdir.exists():
                break
            time.sleep(0.2)
        return True

    def close_all(self) -> None:
        with self._lock:
            sids = list(self._sessions)
        for sid in sids:
            self.close(sid)
        shutil.rmtree(self.root, ignore_errors=True)

    # ------------------------------------------------------------ preparo
    def _prepare(self, sess: PlayerSession, transcode: bool, audio_stream_index: int | None = None) -> None:
        try:
            info = analyze_media(sess.video_path)
            default_audio = info.audio_index
            if audio_stream_index is not None:
                info.select_audio(int(audio_stream_index))
            mode = plan_media(sess.video_path, info)
            if mode == "direct" and info.audio_index != default_audio:
                mode = "remux"   # o navegador sempre toca a faixa padrão: remux leve só com a faixa escolhida
            sess.mode = mode
            if mode == "direct":
                sess.stream_path, sess.progress, sess.status = sess.video_path, 1.0, "ready"
                return
            if mode == "transcode" and not transcode:
                raise RuntimeError(f"needs_transcode:{info.video_codec or '?'}")
            dst = sess.workdir / "stream.mp4"
            log = sess.workdir / "ffmpeg.log"
            with open(log, "wb") as errf:
                proc = subprocess.Popen([ffmpeg_exe(), *ffmpeg_args(sess.video_path, dst, info, mode)],
                                        stdout=subprocess.PIPE, stderr=errf, stdin=subprocess.DEVNULL,
                                        creationflags=_NO_WINDOW)
                sess._proc = proc
                for raw in proc.stdout:   # -progress pipe:1 → "out_time_us=123456"
                    m = re.match(rb"out_time_(?:us|ms)=(\d+)", raw)
                    if m and info.duration > 0:
                        sess.progress = min(0.99, int(m.group(1)) / 1e6 / info.duration)
                rc = proc.wait()
            if sess._closed:
                return
            if rc != 0 or not dst.exists() or dst.stat().st_size == 0:
                tail = log.read_text("utf-8", "replace").strip().splitlines()[-3:] if log.exists() else []
                raise RuntimeError(" | ".join(tail)[:300] or f"ffmpeg exit {rc}")
            sess.stream_path, sess.progress, sess.status = dst, 1.0, "ready"
        except Exception as e:  # noqa: BLE001
            if not sess._closed:
                sess.status, sess.error = "error", str(e)[:300]


REGISTRY = PlayerRegistry()
atexit.register(REGISTRY.close_all)


# ---------------------------------------------------------------------- HTTP Range
def parse_range(header: str | None, size: int) -> tuple[int, int] | None:
    """`bytes=a-b` / `bytes=a-` / `bytes=-n` → (início, fim inclusivo). None = sem Range. ValueError = 416."""
    if not header:
        return None
    m = re.match(r"^\s*bytes=(\d*)-(\d*)\s*$", header)
    if not m or (not m.group(1) and not m.group(2)):
        raise ValueError("bad range")
    a, b = m.group(1), m.group(2)
    if a:
        start = int(a)
        end = min(int(b), size - 1) if b else size - 1
    else:
        n = int(b)
        if n == 0:
            raise ValueError("empty suffix")
        start, end = max(0, size - n), size - 1
    if start >= size or start > end:
        raise ValueError("unsatisfiable")
    return start, end


def iter_file(path: Path, start: int, end: int, chunk: int = CHUNK) -> Iterator[bytes]:
    with open(path, "rb") as f:
        f.seek(start)
        left = end - start + 1
        while left > 0:
            data = f.read(min(chunk, left))
            if not data:
                break
            left -= len(data)
            yield data


# ---------------------------------------------------------------------- rotas
def _ui_strings() -> dict:
    import config_manager
    import i18n

    lang = (config_manager.load().get("ui") or {}).get("language") or "pt-BR"
    tr = i18n.I18n(lang)
    return {k: tr.t(k) for k in UI_KEYS}


def register_routes(app, registry: PlayerRegistry | None = None) -> None:
    reg = registry or REGISTRY
    sec = {"Cache-Control": "no-store", "Referrer-Policy": "no-referrer", "X-Content-Type-Options": "nosniff",
           "X-Frame-Options": "DENY"}

    def ui_dir() -> Path:
        return app_paths.player_ui_dir()

    def session_or_404(sid: str) -> PlayerSession:
        sess = reg.get(sid)
        if not sess:
            raise HTTPException(404, "session not found")
        return sess

    @app.get("/player/assets/{name}")
    def player_asset(name: str):
        if name not in ASSETS:
            raise HTTPException(404, "not found")
        return Response((ui_dir() / name).read_bytes(), media_type=ASSETS[name], headers=sec)

    @app.get("/player/{sid}")
    def player_page(sid: str):
        if not reg.get(sid):
            return HTMLResponse("<!doctype html><meta charset=utf-8><title>Aiyori</title><p>404</p>",
                                status_code=404, headers=sec)
        csp = ("default-src 'none'; script-src 'self'; style-src 'self'; img-src 'self' data:; "
               "media-src 'self'; connect-src 'self'; base-uri 'none'; form-action 'none'")
        return HTMLResponse((ui_dir() / "player.html").read_text(encoding="utf-8"),
                            headers={**sec, "Content-Security-Policy": csp})

    @app.get("/player/api/{sid}/meta")
    def player_meta(sid: str):
        import config_manager

        sess = session_or_404(sid)
        token = str((config_manager.load().get("bridge") or {}).get("token") or "").strip()
        return {**sess.meta(), "token": token, "strings": _ui_strings()}

    @app.get("/player/api/{sid}/cues")
    def player_cues(sid: str):
        return {"cues": session_or_404(sid).cues}

    @app.get("/player/api/{sid}/video")
    def player_video(sid: str, request: Request):
        sess = session_or_404(sid)
        if sess.status != "ready" or not sess.stream_path:
            raise HTTPException(409, sess.status)
        path = sess.stream_path
        size = path.stat().st_size
        mime = "video/webm" if path.suffix.lower() == ".webm" else "video/mp4"
        base = {**sec, "Accept-Ranges": "bytes"}
        try:
            rng = parse_range(request.headers.get("range"), size)
        except ValueError:
            return Response(status_code=416, headers={**base, "Content-Range": f"bytes */{size}"})
        if rng is None:
            return StreamingResponse(iter_file(path, 0, size - 1), media_type=mime,
                                     headers={**base, "Content-Length": str(size)})
        a, b = rng
        return StreamingResponse(iter_file(path, a, b), status_code=206, media_type=mime,
                                 headers={**base, "Content-Range": f"bytes {a}-{b}/{size}",
                                          "Content-Length": str(b - a + 1)})
