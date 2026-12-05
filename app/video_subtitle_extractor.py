"""Faixas de legenda embutidas em vídeos (.mkv/.mp4/.webm/.mov/.avi).

Só usa o executável do ffmpeg (imageio-ffmpeg ou do PATH) — sem ffprobe:
  - probe_subtitle_tracks(): lista as faixas lendo o stderr de `ffmpeg -i`;
  - extract_track(): extrai uma faixa para .srt/.ass (pysubs2 lê ambos);
  - build_student_ass()/build_student_srt(): legenda bilíngue do Modo Estudante;
  - remux_with_subtitle(): novo .mkv com a legenda adicionada (`-c copy`, nunca sobrescreve o original).
"""
from __future__ import annotations

import re
import shutil
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable

_NO_WINDOW = 0x08000000 if sys.platform == "win32" else 0  # CREATE_NO_WINDOW: sem console piscando no .exe

VIDEO_EXTS = {".mkv", ".mp4", ".webm", ".mov", ".avi", ".m4v", ".ts"}
TEXT_CODECS = {"subrip", "srt", "ass", "ssa", "webvtt", "mov_text", "text", "subviewer", "microdvd", "jacosub",
               "realtext", "sami", "stl", "mpl2", "pjs", "vplayer"}
BITMAP_CODECS = {"hdmv_pgs_subtitle", "dvd_subtitle", "dvb_subtitle", "xsub", "dvb_teletext", "pgssub", "dvdsub"}

PROBE_TIMEOUT = 60
EXTRACT_TIMEOUT = 600
REMUX_TIMEOUT = 3600

# ISO 639-2 (forma B, usada pelo Matroska) → códigos do app
_ISO3_TO_APP = {
    "por": "pt-BR", "pob": "pt-BR", "pt": "pt-BR", "eng": "en", "en": "en", "spa": "es", "es": "es",
    "jpn": "ja", "ja": "ja", "fre": "fr", "fra": "fr", "fr": "fr", "ger": "de", "deu": "de", "de": "de",
    "ita": "it", "it": "it", "kor": "ko", "ko": "ko", "chi": "zh-CN", "zho": "zh-CN", "zh": "zh-CN",
    "rus": "ru", "ru": "ru",
}
_APP_TO_ISO3 = {"pt-BR": "por", "en": "eng", "es": "spa", "ja": "jpn", "fr": "fre", "de": "ger",
                "it": "ita", "ko": "kor", "zh-CN": "chi", "ru": "rus"}


class SubtitleToolError(RuntimeError):
    """Falha do ffmpeg (mensagem já curta e legível)."""


@dataclass
class SubtitleTrack:
    index: int            # índice absoluto do stream (0:N)
    sub_index: int        # posição entre as legendas (-map 0:s:N)
    codec: str
    lang: str = "und"
    title: str = ""
    default: bool = False
    forced: bool = False

    @property
    def is_text(self) -> bool:
        return self.codec in TEXT_CODECS

    @property
    def is_bitmap(self) -> bool:
        return self.codec in BITMAP_CODECS or not self.is_text

    @property
    def app_lang(self) -> str | None:
        return lang_from_iso(self.lang)

    def label(self, lang_name=None, words: dict | None = None) -> str:
        """`#1 · English — "Título" (ASS · Padrão)`; `lang_name(iso)` e `words` vêm da UI (localizados)."""
        w = words or {}
        flags = [CODEC_NAMES.get(self.codec, self.codec.upper())]
        if self.default:
            flags.append(w.get("default", "default"))
        if self.forced:
            flags.append(w.get("forced", "forced"))
        return _label(self.sub_index, self.lang, self.title, flags, lang_name, w)


@dataclass
class AudioTrack:
    index: int            # índice absoluto do stream (0:N)
    audio_index: int      # posição entre os áudios (0:a:N)
    codec: str
    lang: str = "und"
    title: str = ""
    channels: str = ""    # "2.0", "5.1", "mono"…
    default: bool = False

    @property
    def app_lang(self) -> str | None:
        return lang_from_iso(self.lang)

    def label(self, lang_name=None, words: dict | None = None) -> str:
        w = words or {}
        flags = [" ".join(x for x in (CODEC_NAMES.get(self.codec, self.codec.upper()), self.channels) if x)]
        if self.default:
            flags.append(w.get("default", "default"))
        return _label(self.audio_index, self.lang, self.title, flags, lang_name, w)


@dataclass
class MediaTracks:
    subtitles: list[SubtitleTrack]
    audio: list[AudioTrack]


CODEC_NAMES = {"subrip": "SRT", "srt": "SRT", "ass": "ASS", "ssa": "SSA", "webvtt": "WebVTT", "mov_text": "MP4 Text",
               "hdmv_pgs_subtitle": "PGS", "dvd_subtitle": "VobSub", "dvb_subtitle": "DVB", "aac": "AAC",
               "ac3": "AC3", "eac3": "E-AC3", "dts": "DTS", "truehd": "TrueHD", "flac": "FLAC", "opus": "Opus",
               "vorbis": "Vorbis", "mp3": "MP3", "pcm_s16le": "PCM", "pcm_s24le": "PCM"}

# nomes amigáveis para idiomas fora dos 10 da interface (os 10 usam i18n.NATIVE)
ISO_NAMES = {"ara": "العربية", "hin": "हिन्दी", "tha": "ไทย", "vie": "Tiếng Việt", "ind": "Bahasa Indonesia",
             "may": "Bahasa Melayu", "msa": "Bahasa Melayu", "tur": "Türkçe", "pol": "Polski", "dut": "Nederlands",
             "nld": "Nederlands", "swe": "Svenska", "nor": "Norsk", "nob": "Norsk", "dan": "Dansk", "fin": "Suomi",
             "heb": "עברית", "gre": "Ελληνικά", "ell": "Ελληνικά", "cze": "Čeština", "ces": "Čeština",
             "hun": "Magyar", "rum": "Română", "ron": "Română", "ukr": "Українська", "fil": "Filipino",
             "tgl": "Tagalog", "cat": "Català", "hrv": "Hrvatski", "bul": "Български", "slo": "Slovenčina",
             "slk": "Slovenčina", "spa-419": "Español (Latinoamérica)", "es-419": "Español (Latinoamérica)"}


def language_name(iso: str | None, unknown: str = "?") -> str:
    """Nome legível de um código de idioma do contêiner (`eng`, `jpn`, `pt-BR`…)."""
    c = (iso or "").strip().lower()
    if not c or c in ("und", "unk", "mis", "zxx"):
        return unknown
    if c in ISO_NAMES:
        return ISO_NAMES[c]
    app = lang_from_iso(c)
    if app:
        try:
            import i18n
            return i18n.NATIVE.get(app, app)
        except Exception:  # pragma: no cover
            return app
    return c.upper()


def _label(pos: int, lang: str, title: str, flags: list[str], lang_name, words: dict) -> str:
    name = (lang_name or (lambda c: language_name(c, words.get("unknown", "?"))))(lang)
    head = f"#{pos + 1} · {name}"
    if title and title.strip().lower() != name.strip().lower():
        head += f" — “{title.strip()}”"
    return f"{head} ({' · '.join(f for f in flags if f)})"


@dataclass
class StudentStyle:
    """Estilo de uma linha do Modo Estudante (.ass). Cores em #RRGGBB."""
    size: int
    color: str
    bold: bool = False
    outline: float = 3.0
    shadow: float = 1.0
    font: str = "Arial"


DEFAULT_TRANSLATION_STYLE = StudentStyle(size=62, color="#FFFFFF", bold=True)
DEFAULT_ORIGINAL_STYLE = StudentStyle(size=48, color="#FFE38A")


# ---------------------------------------------------------------------- ffmpeg
def ffmpeg_exe() -> str:
    exe = shutil.which("ffmpeg")
    if exe:
        return exe
    try:
        import imageio_ffmpeg
        return imageio_ffmpeg.get_ffmpeg_exe()
    except Exception as e:  # pragma: no cover - ambiente sem ffmpeg
        raise SubtitleToolError(f"ffmpeg não encontrado ({e})") from e


def _run(args: list[str], timeout: int) -> subprocess.CompletedProcess:
    try:
        return subprocess.run([ffmpeg_exe(), "-hide_banner", *args], capture_output=True, timeout=timeout,
                              creationflags=_NO_WINDOW, stdin=subprocess.DEVNULL)
    except subprocess.TimeoutExpired as e:
        raise SubtitleToolError(f"ffmpeg timeout ({timeout}s)") from e


def _err_tail(proc: subprocess.CompletedProcess) -> str:
    txt = (proc.stderr or b"").decode("utf-8", "replace").strip().splitlines()
    return " | ".join(txt[-3:])[:300] or f"ffmpeg exit {proc.returncode}"


# ---------------------------------------------------------------------- inspeção
_STREAM_RE = re.compile(r"^\s*Stream #\d+:(\d+)(?:\[[^\]]*\])?(?:\(([^)]*)\))?:\s*(\w+):\s*(.*)$")
_TITLE_RE = re.compile(r"^\s+title\s*:\s*(.*)$", re.I)


def _channels(rest: str) -> str:
    m = re.search(r"Hz,\s*([^,]+)", rest)
    if not m:
        return ""
    lay = m.group(1).strip()
    base = re.match(r"(\d+\.\d+)", lay)
    return {"mono": "1.0", "stereo": "2.0"}.get(lay, base.group(1) if base else lay)


def parse_ffmpeg_media(stderr: str) -> MediaTracks:
    """Lê legendas e áudios de UMA saída de `ffmpeg -i` (sem rodar o ffmpeg duas vezes)."""
    subs: list[SubtitleTrack] = []
    audio: list[AudioTrack] = []
    current = None
    for line in stderr.splitlines():
        m = _STREAM_RE.match(line)
        if m:
            idx, lang, kind, rest = m.groups()
            current = None
            kind = kind.lower()
            codec = re.split(r"[\s,(]", rest.strip(), maxsplit=1)[0].lower()
            lang = (lang or "und").strip().lower() or "und"
            if kind == "subtitle":
                current = SubtitleTrack(index=int(idx), sub_index=len(subs), codec=codec, lang=lang,
                                        default="(default)" in rest, forced="(forced)" in rest)
                subs.append(current)
            elif kind == "audio":
                current = AudioTrack(index=int(idx), audio_index=len(audio), codec=codec, lang=lang,
                                     channels=_channels(rest), default="(default)" in rest)
                audio.append(current)
            continue
        if re.match(r"^\s*(Chapter|Input|Output|Stream mapping|At least)", line):
            current = None
            continue
        t = _TITLE_RE.match(line)
        if t and current is not None and not current.title:
            current.title = t.group(1).strip()
    return MediaTracks(subs, audio)


def parse_ffmpeg_streams(stderr: str) -> list[SubtitleTrack]:
    """Só as faixas de legenda (compatibilidade)."""
    return parse_ffmpeg_media(stderr).subtitles


def probe_media(video: str | Path) -> MediaTracks:
    video = Path(video)
    if not video.is_file():
        raise FileNotFoundError(str(video))
    proc = _run(["-i", str(video)], PROBE_TIMEOUT)  # sem saída: exit 1 é esperado
    stderr = (proc.stderr or b"").decode("utf-8", "replace")
    if "Invalid data found" in stderr or "No such file" in stderr:
        raise SubtitleToolError(_err_tail(proc))
    return parse_ffmpeg_media(stderr)


def probe_subtitle_tracks(video: str | Path) -> list[SubtitleTrack]:
    return probe_media(video).subtitles


def split_tracks(tracks: Iterable[SubtitleTrack]) -> tuple[list[SubtitleTrack], list[SubtitleTrack]]:
    """(faixas de texto, faixas bitmap PGS/VobSub)."""
    tracks = list(tracks)
    return [t for t in tracks if t.is_text], [t for t in tracks if not t.is_text]


def lang_from_iso(code: str | None) -> str | None:
    if not code:
        return None
    c = code.strip().lower()
    return _ISO3_TO_APP.get(c) or _ISO3_TO_APP.get(c.split("-")[0])


def iso3_from_app(code: str | None) -> str:
    return _APP_TO_ISO3.get(code or "", "und")


# ---------------------------------------------------------------------- extração
def extract_track(video: str | Path, track: SubtitleTrack, out_dir: str | Path) -> Path:
    """Extrai a faixa para .ass (ass/ssa, preserva estilos) ou .srt (demais formatos de texto)."""
    if not track.is_text:
        raise SubtitleToolError(f"faixa bitmap ({track.codec}) não pode ser extraída como texto")
    video = Path(video)
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    as_ass = track.codec in ("ass", "ssa")
    out = out_dir / f"{_safe_stem(video.stem)}.track{track.sub_index}{'.ass' if as_ass else '.srt'}"
    out.unlink(missing_ok=True)
    proc = _run(["-y", "-loglevel", "error", "-i", str(video), "-map", f"0:s:{track.sub_index}",
                 "-c:s", "ass" if as_ass else "srt", str(out)], EXTRACT_TIMEOUT)
    if proc.returncode != 0 or not out.exists() or out.stat().st_size == 0:
        out.unlink(missing_ok=True)
        raise SubtitleToolError(_err_tail(proc))
    return out


# ---------------------------------------------------------------------- Modo Estudante
Cue = tuple[int, int, str, str]   # (início ms, fim ms, original, tradução)


def _clean(text: str) -> str:
    text = re.sub(r"\{[^}]*\}", "", text or "")
    text = text.replace("\\N", "\n").replace("\\n", "\n").replace("\\h", " ")
    return "\n".join(ln.strip() for ln in text.splitlines() if ln.strip())


def _ass_color(hex_rgb: str):
    import pysubs2
    h = hex_rgb.lstrip("#")
    return pysubs2.Color(int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16), 0)


def _ass_style(st: StudentStyle, alignment: int):
    import pysubs2
    return pysubs2.SSAStyle(fontname=st.font, fontsize=st.size, primarycolor=_ass_color(st.color),
                            outlinecolor=pysubs2.Color(0, 0, 0, 0), backcolor=pysubs2.Color(0, 0, 0, 96),
                            bold=st.bold, outline=st.outline, shadow=st.shadow, alignment=alignment,
                            marginl=60, marginr=60, marginv=40)


PLAY_RES = (1920, 1080)
SIGN_TAG_RE = re.compile(r"\\(?:pos|move|org)\s*\(|\\p[1-9]")
SIGN_STYLE_RE = re.compile(r"sign|typeset|^ts(?:$|[\s_-])|screen|title|note|insert", re.I)


def is_sign_event(ev) -> bool:
    """Placa/typesetting: posicionada (`\\pos`, `\\move`, `\\org`), desenho (`\\p1..9`) ou estilo de placa."""
    return bool(SIGN_TAG_RE.search(ev.text or "") or SIGN_STYLE_RE.search(ev.style or ""))


def source_play_res(subs) -> tuple[float, float]:
    """Resolução de script do .ass de origem (regras do libass quando falta um dos lados)."""
    def num(k):
        try:
            return float(subs.info.get(k) or 0)
        except ValueError:
            return 0.0
    x, y = num("PlayResX"), num("PlayResY")
    if not x and not y:
        return 384.0, 288.0
    if not x:
        x = 1280.0 if y == 1024 else y * 4 / 3
    if not y:
        y = 1024.0 if x == 1280 else x * 3 / 4
    return x, y


def _fmt(v: float) -> str:
    return f"{v:.2f}".rstrip("0").rstrip(".") if v != int(v) else str(int(v))


def _scale_drawing(body: str, sx: float, sy: float) -> str:
    flip = [0]

    def sub(m):
        k = flip[0]
        flip[0] ^= 1
        return _fmt(float(m.group(0)) * (sx if k == 0 else sy))
    return re.sub(r"-?\d+(?:\.\d+)?", sub, body)


def scale_ass_text(text: str, sx: float, sy: float) -> str:
    """Escala posições/tamanhos de um evento .ass (tags e desenhos) da resolução de origem para a nova."""
    if sx == 1 and sy == 1:
        return text

    def pair(args: str, n: int) -> str:
        vals = [a.strip() for a in args.split(",")]
        out = []
        for i, v in enumerate(vals):
            try:
                out.append(_fmt(float(v) * (sx if i % 2 == 0 else sy)) if i < n else v)
            except ValueError:
                out.append(v)
        return ",".join(out)

    def clip(m):
        args = m.group(2)
        parts = args.split(",")
        if len(parts) == 4:
            return f"\\{m.group(1)}({pair(args, 4)})"
        head, draw = (parts[0] + ",", ",".join(parts[1:])) if len(parts) == 2 else ("", args)
        return f"\\{m.group(1)}({head}{_scale_drawing(draw, sx, sy)})"

    def block(tags: str) -> str:
        tags = re.sub(r"\\(pos|org)\(([^)]*)\)", lambda m: f"\\{m.group(1)}({pair(m.group(2), 2)})", tags)
        tags = re.sub(r"\\move\(([^)]*)\)", lambda m: f"\\move({pair(m.group(1), 4)})", tags)
        tags = re.sub(r"\\(i?clip)\(([^)]*)\)", clip, tags)
        tags = re.sub(r"\\fs(?![a-z])(-?\d+(?:\.\d+)?)", lambda m: f"\\fs{_fmt(float(m.group(1)) * sy)}", tags)
        tags = re.sub(r"\\fsp(-?\d+(?:\.\d+)?)", lambda m: f"\\fsp{_fmt(float(m.group(1)) * sx)}", tags)
        for tag, f in (("xbord", sx), ("ybord", sy), ("xshad", sx), ("yshad", sy), ("bord", sy), ("shad", sy)):
            tags = re.sub(rf"\\{tag}(-?\d+(?:\.\d+)?)", lambda m, f=f, tag=tag: f"\\{tag}{_fmt(float(m.group(1)) * f)}",
                          tags)
        return tags

    out, drawing = [], False
    for piece in re.split(r"(\{[^}]*\})", text):
        if piece.startswith("{") and piece.endswith("}"):
            out.append(block(piece))
            p = re.findall(r"\\p(\d+)", piece)
            if p:
                drawing = int(p[-1]) > 0
        else:
            out.append(_scale_drawing(piece, sx, sy) if drawing and piece else piece)
    return "".join(out)


def _ass_escape(text: str) -> str:
    return _clean(text).replace("{", "(").replace("}", ")").replace("\n", "\\N")


def build_student_ass(cues: Iterable[Cue], out_path: str | Path, *, original_on_top: bool = True,
                      translation_style: StudentStyle | None = None,
                      original_style: StudentStyle | None = None, source=None) -> Path:
    """`.ass` bilíngue (1920×1080) legível no VLC/MPV.

    Cada fala vira UM evento na base com as duas línguas empilhadas (`{\\rTranslation}…\\N{\\rOriginal}…`),
    então nada é jogado para o topo em cima das placas. `source` (SSAFile .ass de origem): as placas/typesetting
    são copiadas uma única vez, intactas, só escaladas para 1080p, com o estilo original."""
    import pysubs2

    subs = pysubs2.SSAFile()
    subs.info["PlayResX"], subs.info["PlayResY"] = str(PLAY_RES[0]), str(PLAY_RES[1])
    subs.info["ScaledBorderAndShadow"] = "yes"
    subs.info["WrapStyle"] = "0"
    subs.info["Title"] = "Aiyori — Modo Estudante"
    subs.styles = {
        "Translation": _ass_style(translation_style or DEFAULT_TRANSLATION_STYLE, 2),
        "Original": _ass_style(original_style or DEFAULT_ORIGINAL_STYLE, 2),
    }
    if source is not None:
        srcx, srcy = source_play_res(source)
        sx, sy = PLAY_RES[0] / srcx, PLAY_RES[1] / srcy
        renamed: dict[str, str] = {}
        for ev in source:
            if ev.is_comment or not is_sign_event(ev):
                continue
            name = ev.style if ev.style in source.styles else "Default"
            if name not in renamed:
                new_name = f"Sign-{name}" if name in subs.styles else name
                st = (source.styles.get(name) or pysubs2.SSAStyle()).copy()
                st.fontsize *= sy
                st.outline *= sy
                st.shadow *= sy
                st.spacing *= sx
                st.marginl, st.marginr, st.marginv = (round(st.marginl * sx), round(st.marginr * sx),
                                                      round(st.marginv * sy))
                subs.styles[new_name] = st
                renamed[name] = new_name
            sign = ev.copy()
            sign.style = renamed[name]
            sign.text = scale_ass_text(ev.text, sx, sy)
            sign.marginl, sign.marginr, sign.marginv = (round(ev.marginl * sx), round(ev.marginr * sx),
                                                        round(ev.marginv * sy))
            subs.append(sign)
    for start, end, orig, tr in cues:
        o, t = _ass_escape(orig), _ass_escape(tr)
        lines = [("Original", o), ("Translation", t)] if original_on_top else [("Translation", t), ("Original", o)]
        text = "\\N".join(f"{{\\r{style}}}{txt}" for style, txt in lines if txt)
        if text:
            subs.append(pysubs2.SSAEvent(start=int(start), end=int(end), style="Original", layer=1, text=text))
    subs.sort()
    out_path = Path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    subs.save(str(out_path), encoding="utf-8", format_="ass")
    return out_path


def _srt_time(ms: int) -> str:
    ms = max(0, int(ms))
    h, ms = divmod(ms, 3_600_000)
    m, ms = divmod(ms, 60_000)
    s, ms = divmod(ms, 1000)
    return f"{h:02d}:{m:02d}:{s:02d},{ms:03d}"


def build_student_srt(cues: Iterable[Cue], out_path: str | Path, *, original_on_top: bool = True,
                      original_color: str | None = "#FFE38A") -> Path:
    """`.srt` bilíngue: cada bloco tem a fala original e a tradução (original colorido via <font>)."""
    blocks = []
    for start, end, orig, tr in cues:
        o, t = " ".join(_clean(orig).splitlines()), " ".join(_clean(tr).splitlines())
        if not (o or t):
            continue
        if o and original_color:
            o = f'<font color="{original_color}">{o}</font>'
        lines = [x for x in ((o, t) if original_on_top else (t, o)) if x]
        blocks.append(f"{len(blocks) + 1}\n{_srt_time(start)} --> {_srt_time(end)}\n" + "\n".join(lines) + "\n")
    out_path = Path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text("\n".join(blocks), encoding="utf-8")
    return out_path


# ---------------------------------------------------------------------- remux
def _free_path(p: Path) -> Path:
    if not p.exists():
        return p
    for n in range(2, 1000):
        cand = p.with_name(f"{p.stem}-{n}{p.suffix}")
        if not cand.exists():
            return cand
    raise SubtitleToolError("sem nome livre para o .mkv")


def remux_with_subtitle(video: str | Path, sub_path: str | Path, out_path: str | Path | None = None, *,
                        lang: str | None = None, title: str = "Aiyori", make_default: bool = True) -> Path:
    """Novo `.mkv` = streams originais (`-c copy`) + a legenda nova. Nunca sobrescreve o vídeo de entrada."""
    video, sub_path = Path(video), Path(sub_path)
    existing = probe_subtitle_tracks(video)
    out = Path(out_path) if out_path else video.with_name(f"{video.stem}.aiyori.mkv")
    if out.suffix.lower() != ".mkv":
        out = out.with_suffix(".mkv")
    if out.resolve() == video.resolve():
        raise SubtitleToolError("o arquivo de saída não pode ser o próprio vídeo")
    out = _free_path(out)
    out.parent.mkdir(parents=True, exist_ok=True)

    args = ["-y", "-loglevel", "error", "-i", str(video), "-i", str(sub_path),
            "-map", "0:v?", "-map", "0:a?", "-map", "0:s?", "-map", "0:t?", "-map", "1:0", "-c", "copy"]
    for t in existing:   # Matroska não aceita mov_text (mp4) nem webvtt cru → converte só essas faixas
        if t.codec in ("mov_text", "webvtt", "text"):
            args += [f"-c:s:{t.sub_index}", "srt"]
    n = len(existing)
    args += [f"-metadata:s:s:{n}", f"language={iso3_from_app(lang) if lang else 'und'}",
             f"-metadata:s:s:{n}", f"title={title}"]
    if make_default:
        for t in existing:
            args += [f"-disposition:s:{t.sub_index}", "-default"]
        args += [f"-disposition:s:{n}", "default"]
    args.append(str(out))
    proc = _run(args, REMUX_TIMEOUT)
    if proc.returncode != 0 or not out.exists() or out.stat().st_size == 0:
        out.unlink(missing_ok=True)
        raise SubtitleToolError(_err_tail(proc))
    return out


def _safe_stem(name: str) -> str:
    return re.sub(r'[\\/:*?"<>|]+', "_", name).strip()[:100] or "video"
