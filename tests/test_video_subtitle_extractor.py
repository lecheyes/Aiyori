"""Faixas de legenda embutidas em vídeo — ponta a ponta, 100% offline (sem cota de IA).

Gera um .mkv sintético com o ffmpeg do imageio-ffmpeg (vídeo + áudio mínimos + 2 legendas de texto),
lista/extrai as faixas, traduz com tradutor simulado (normal e Modo Estudante .ass/.srt) e remuxa.

Uso: venv\\Scripts\\python.exe tests\\test_video_subtitle_extractor.py   (ou pytest, se instalado)
"""
from __future__ import annotations

import atexit
import shutil
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "app"))

import pysubs2  # noqa: E402

import video_subtitle_extractor as vse  # noqa: E402
from translator_engine import TranslatorEngine  # noqa: E402

SRT_EN = """1
00:00:00,500 --> 00:00:01,500
Hello there!

2
00:00:01,800 --> 00:00:02,800
How are you?
"""

ASS_JA = """[Script Info]
ScriptType: v4.00+
PlayResX: 640
PlayResY: 360

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Default,Arial,20,&H00FFFFFF,&H000000FF,&H00000000,&H00000000,0,0,0,0,100,100,0,0,1,2,0,2,10,10,10,1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
Dialogue: 0,0:00:00.50,0:00:01.50,Default,,0,0,0,,{\\an8}こんにちは
Dialogue: 0,0:00:01.80,0:00:02.80,Default,,0,0,0,,元気？
"""

_TMP = Path(tempfile.mkdtemp(prefix="aiyori-vse-"))
atexit.register(shutil.rmtree, _TMP, True)
_VIDEO: Path | None = None


def make_video() -> Path:
    global _VIDEO
    if _VIDEO and _VIDEO.exists():
        return _VIDEO
    (_TMP / "en.srt").write_text(SRT_EN, encoding="utf-8")
    (_TMP / "ja.ass").write_text(ASS_JA, encoding="utf-8")
    out = _TMP / "sample video ção.mkv"   # espaço + acento no caminho
    proc = vse._run([
        "-y", "-loglevel", "error",
        "-f", "lavfi", "-i", "color=c=black:s=64x64:d=3:r=10",
        "-f", "lavfi", "-i", "anullsrc=r=8000:cl=mono",
        "-i", str(_TMP / "en.srt"), "-i", str(_TMP / "ja.ass"),
        "-map", "0:v", "-map", "1:a", "-map", "2:0", "-map", "3:0", "-t", "3",
        "-c:v", "mpeg4", "-c:a", "aac", "-c:s:0", "srt", "-c:s:1", "ass",
        "-metadata:s:s:0", "language=eng", "-metadata:s:s:0", "title=English",
        "-metadata:s:s:1", "language=jpn",
        str(out),
    ], 120)
    assert proc.returncode == 0 and out.exists(), vse._err_tail(proc)
    _VIDEO = out
    return out


class MockEngine(TranslatorEngine):
    """Só o que translate_video_track usa; tradução determinística, sem rede."""

    def __init__(self):  # noqa: D401 - não carrega config/IA
        self.calls: list[tuple[str, str]] = []

    def translate_lines(self, texts, src, tgt, glossary_slug=None, progress=None, should_stop=None, **_kw):
        self.calls.append((src, tgt))
        if progress:
            progress(1.0, "mock")
        return [f"[{tgt}] {t}" for t in texts]


# ---------------------------------------------------------------------- testes
def test_parse_bitmap_and_untagged():
    stderr = (
        "  Stream #0:0(eng): Video: h264\n"
        "  Stream #0:3[0x4](por): Subtitle: mov_text (tx3g / 0x67337874), 0 kb/s (default)\n"
        "      Metadata:\n        title           : Português\n"
        "  Stream #0:4: Subtitle: hdmv_pgs_subtitle (pgssub), 1920x1080\n"
    )
    tracks = vse.parse_ffmpeg_streams(stderr)
    assert [(t.index, t.sub_index, t.codec, t.lang) for t in tracks] == [
        (3, 0, "mov_text", "por"), (4, 1, "hdmv_pgs_subtitle", "und")]
    assert tracks[0].title == "Português" and tracks[0].default and tracks[0].is_text
    text, bitmap = vse.split_tracks(tracks)
    assert text == [tracks[0]] and bitmap == [tracks[1]] and tracks[1].is_bitmap
    assert "?" in tracks[1].label()


def test_probe_two_text_tracks():
    tracks = vse.probe_subtitle_tracks(make_video())
    assert len(tracks) == 2, tracks
    en, ja = tracks
    assert (en.sub_index, en.lang, en.codec, en.is_text, en.title) == (0, "eng", "subrip", True, "English")
    assert (ja.sub_index, ja.lang, ja.codec, ja.is_text) == (1, "jpn", "ass", True)
    assert en.index != ja.index and en.app_lang == "en" and ja.app_lang == "ja"


def test_extract_specific_track():
    video = make_video()
    ja = vse.probe_subtitle_tracks(video)[1]
    out = vse.extract_track(video, ja, _TMP / "ext")
    assert out.suffix == ".ass"
    subs = pysubs2.load(str(out))
    assert [e.plaintext for e in subs] == ["こんにちは", "元気？"]
    assert subs[0].start == 500 and subs[1].end == 2800
    assert "\\an8" in subs[0].text   # metadados ASS preservados
    en = vse.extract_track(video, vse.probe_subtitle_tracks(video)[0], _TMP / "ext")
    assert en.suffix == ".srt" and [e.plaintext for e in pysubs2.load(str(en))] == ["Hello there!", "How are you?"]


def test_translate_simple():
    eng = MockEngine()
    video = make_video()
    en = vse.probe_subtitle_tracks(video)[0]
    res = eng.translate_video_track(video, en, "auto", "pt-BR", out_dir=_TMP / "out1")
    assert eng.calls == [("en", "pt-BR")]   # "auto" vira o idioma da faixa
    subs = pysubs2.load(str(res["subtitle"]))
    assert [e.plaintext for e in subs] == ["[pt-BR] Hello there!", "[pt-BR] How are you?"]
    assert subs[0].start == 500 and res["original"].exists() and res["mkv"] is None


def test_student_ass_two_styles():
    eng = MockEngine()
    video = make_video()
    ja = vse.probe_subtitle_tracks(video)[1]
    res = eng.translate_video_track(video, ja, "ja", "pt-BR", student=True, student_format="ass",
                                    original_on_top=True, out_dir=_TMP / "out2")
    subs = pysubs2.load(str(res["subtitle"]))
    assert (subs.info["PlayResX"], subs.info["PlayResY"]) == ("1920", "1080")
    assert set(subs.styles) >= {"Translation", "Original"}
    tr, orig = subs.styles["Translation"], subs.styles["Original"]
    assert tr.alignment == orig.alignment == 2                  # empilhadas na base, nada no topo
    assert tr.fontsize != orig.fontsize and tr.primarycolor != orig.primarycolor
    assert [e.text for e in subs] == ["{\\rOriginal}こんにちは\\N{\\rTranslation}[pt-BR] こんにちは",
                                      "{\\rOriginal}元気？\\N{\\rTranslation}[pt-BR] 元気？"]   # 1 evento/fala
    # ordem invertida: tradução em cima
    res2 = eng.translate_video_track(video, ja, "ja", "pt-BR", student=True, original_on_top=False,
                                     out_dir=_TMP / "out2b")
    first = pysubs2.load(str(res2["subtitle"]))[0].text
    assert first.startswith("{\\rTranslation}[pt-BR]") and first.endswith("{\\rOriginal}こんにちは")


def test_student_srt_bilingual():
    eng = MockEngine()
    video = make_video()
    en = vse.probe_subtitle_tracks(video)[0]
    res = eng.translate_video_track(video, en, "en", "es", student=True, student_format="srt",
                                    original_on_top=True, out_dir=_TMP / "out3")
    assert res["subtitle"].suffix == ".srt"
    raw = res["subtitle"].read_text(encoding="utf-8")
    blocks = [b.splitlines() for b in raw.strip().split("\n\n")]
    assert len(blocks) == 2
    assert blocks[0][1] == "00:00:00,500 --> 00:00:01,500"
    assert "Hello there!" in blocks[0][2] and blocks[0][3] == "[es] Hello there!"


def test_remux_keeps_originals():
    eng = MockEngine()
    video = make_video()
    size_before = video.stat().st_size
    en = vse.probe_subtitle_tracks(video)[0]
    res = eng.translate_video_track(video, en, "en", "pt-BR", student=True, out_dir=_TMP / "out4", remux=True)
    mkv = res["mkv"]
    assert mkv and mkv.exists() and mkv != video and mkv.suffix == ".mkv"
    assert video.stat().st_size == size_before    # original intacto
    tracks = vse.probe_subtitle_tracks(mkv)
    assert [(t.lang, t.codec) for t in tracks] == [("eng", "subrip"), ("jpn", "ass"), ("por", "ass")]
    assert tracks[2].default and not tracks[0].default
    # faixas originais extraem iguais às de entrada
    ja = pysubs2.load(str(vse.extract_track(mkv, tracks[1], _TMP / "ext2")))
    assert [e.plaintext for e in ja] == ["こんにちは", "元気？"]
    new = pysubs2.load(str(vse.extract_track(mkv, tracks[2], _TMP / "ext2")))
    assert set(new.styles) >= {"Original", "Translation"} and "\\rTranslation" in new[0].text
    # segundo remux não sobrescreve o primeiro
    mkv2 = vse.remux_with_subtitle(video, res["subtitle"], lang="pt-BR")
    assert mkv2 != mkv and mkv2.exists()


SIGN_ASS = """[Script Info]
ScriptType: v4.00+
PlayResX: 640
PlayResY: 360

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Default,Arial,20,&H00FFFFFF,&H000000FF,&H00000000,&H00000000,0,0,0,0,100,100,0,0,1,2,0,2,10,10,10,1
Style: Sign,Arial,20,&H00FFFFFF,&H000000FF,&H00000000,&H00000000,0,0,0,0,100,100,0,0,1,1,0,8,10,10,10,1
Style: Original,Arial,16,&H00FFFFFF,&H000000FF,&H00000000,&H00000000,0,0,0,0,100,100,0,0,1,1,0,2,10,10,10,1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
Dialogue: 0,0:00:00.50,0:00:01.50,Default,,0,0,0,,Hello there!
Dialogue: 0,0:00:00.50,0:00:02.00,Default,,0,0,0,,{\\pos(320,50)\\fs30\\bord2}TOKYO STATION
Dialogue: 0,0:00:00.50,0:00:02.00,Default,,0,0,0,,{\\p1\\pos(10,20)}m 0 0 l 100 0 100 50{\\p0}
Dialogue: 0,0:00:01.00,0:00:02.00,Sign,,0,0,0,,Closed today
Dialogue: 0,0:00:01.00,0:00:02.00,Original,,0,0,0,,{\\move(0,0,640,360)}Moving sign
Dialogue: 0,0:00:01.60,0:00:02.50,Default,,0,0,0,,How are you?
"""


def test_parse_audio_tracks_and_labels():
    stderr = (
        "  Stream #0:0: Video: h264 (High), yuv420p, 1920x1080\n"
        "  Stream #0:1(jpn): Audio: aac (LC), 48000 Hz, 5.1(side), fltp (default)\n"
        "      Metadata:\n        title           : Japonês original\n"
        "  Stream #0:2(eng): Audio: eac3, 48000 Hz, stereo, fltp\n"
        "  Stream #0:3(eng): Subtitle: ass (ssa) (default)\n"
        "      Metadata:\n        title           : Full Subs\n"
        "  Stream #0:4: Subtitle: subrip (srt) (forced)\n"
    )
    media = vse.parse_ffmpeg_media(stderr)
    assert [(a.index, a.audio_index, a.codec, a.lang, a.channels, a.default) for a in media.audio] == [
        (1, 0, "aac", "jpn", "5.1", True), (2, 1, "eac3", "eng", "2.0", False)]
    assert media.audio[0].title == "Japonês original" and len(media.subtitles) == 2
    w = {"default": "Padrão", "forced": "Forçada", "unknown": "Idioma desconhecido"}
    assert media.subtitles[0].label(words=w) == "#1 · English — “Full Subs” (ASS · Padrão)"
    assert media.subtitles[1].label(words=w) == "#2 · Idioma desconhecido (SRT · Forçada)"
    assert media.audio[0].label(words=w) == "#1 · 日本語 — “Japonês original” (AAC 5.1 · Padrão)"
    assert media.audio[1].label(words=w) == "#2 · English (E-AC3 2.0)"
    assert vse.language_name("ara") == "العربية" and vse.language_name("xyz") == "XYZ"


def test_probe_dual_audio():
    (_TMP / "da.srt").write_text(SRT_EN, encoding="utf-8")
    out = _TMP / "dual audio.mkv"
    proc = vse._run([
        "-y", "-loglevel", "error", "-f", "lavfi", "-i", "color=c=black:s=64x64:d=2:r=10",
        "-f", "lavfi", "-i", "sine=f=440:r=48000:d=2", "-f", "lavfi", "-i", "sine=f=660:r=44100:d=2",
        "-i", str(_TMP / "da.srt"), "-map", "0:v", "-map", "1:a", "-map", "2:a", "-map", "3:0",
        "-c:v", "mpeg4", "-c:a", "aac", "-c:s", "srt", "-ac:a:1", "2",
        "-metadata:s:a:0", "language=jpn", "-metadata:s:a:1", "language=eng", "-metadata:s:a:1", "title=Dub",
        "-disposition:a:0", "default", "-disposition:a:1", "0", str(out)], 120)
    assert proc.returncode == 0, vse._err_tail(proc)
    media = vse.probe_media(out)
    assert [(a.lang, a.codec) for a in media.audio] == [("jpn", "aac"), ("eng", "aac")]
    assert media.audio[0].default and not media.audio[1].default and media.audio[1].title == "Dub"
    assert media.audio[0].channels == "1.0" and media.audio[1].channels == "2.0"
    assert len(media.subtitles) == 1 and vse.probe_subtitle_tracks(out) == media.subtitles


def test_student_ass_preserves_signs():
    eng = MockEngine()
    sub = _TMP / "signs.ja.ass"   # legenda externa; ".ja" no nome → idioma de origem
    sub.write_text(SIGN_ASS, encoding="utf-8")
    res = eng.translate_external_subtitle(make_video(), sub, "auto", "pt-BR", student=True, out_dir=_TMP / "out5",
                                          original_on_top=False)
    assert res["source"] == "ja" and res["original"] == sub
    assert eng.calls == [("ja", "pt-BR")]
    out = pysubs2.load(str(res["subtitle"]))
    assert (out.info["PlayResX"], out.info["PlayResY"]) == ("1920", "1080")
    texts = [e.text for e in out]
    # placas copiadas uma única vez, intactas e escaladas 640×360 → 1920×1080 (×3)
    assert texts.count("{\\pos(960,150)\\fs90\\bord6}TOKYO STATION") == 1
    assert texts.count("{\\p1\\pos(30,60)}m 0 0 l 300 0 300 150{\\p0}") == 1
    assert texts.count("{\\move(0,0,1920,1080)}Moving sign") == 1
    assert texts.count("Closed today") == 1
    signs = [e for e in out if "\\r" not in e.text]
    assert len(signs) == 4
    assert out.styles["Sign"].fontsize == 60 and out.styles["Sign"].alignment == 8   # estilo da placa mantido
    assert [e.style for e in signs if e.text.endswith("Moving sign")] == ["Sign-Original"]  # sem colidir
    # falas: 1 evento cada, tradução em cima; placas não foram traduzidas nem duplicadas como fala
    dialog = [e.text for e in out if "\\r" in e.text]
    assert dialog == ["{\\rTranslation}[pt-BR] Hello there!\\N{\\rOriginal}Hello there!",
                      "{\\rTranslation}[pt-BR] How are you?\\N{\\rOriginal}How are you?"]
    assert [c[2] for c in res["cues"]] == ["Hello there!", "How are you?"]   # player: só falas


def test_external_srt_cues():
    eng = MockEngine()
    sub = _TMP / "external.srt"
    sub.write_bytes(SRT_EN.replace("\n", "\r\n").encode("utf-8-sig"))   # como o Bloco de Notas salva
    res = eng.translate_external_subtitle(make_video(), sub, "en", "es", out_dir=_TMP / "out6")
    assert [(c[0], c[1], c[2], c[3]) for c in res["cues"]] == [
        (500, 1500, "Hello there!", "[es] Hello there!"), (1800, 2800, "How are you?", "[es] How are you?")]
    assert res["subtitle"].suffix == ".srt" and res["mkv"] is None


def test_locale_parity():
    import json
    import re
    loc = ROOT / "app" / "locales"
    files = sorted(loc.glob("*.json"))
    assert len(files) == 10, files
    data = {f.stem: json.loads(f.read_text(encoding="utf-8")) for f in files}
    ref = data["pt-BR"]
    ph = lambda s: sorted(re.findall(r"\{(\w+)\}", s))  # noqa: E731
    for lang, d in data.items():
        missing = sorted(set(ref) - set(d))
        extra = sorted(set(d) - set(ref))
        assert not missing and not extra, (lang, missing[:5], extra[:5])
        bad = [k for k in ref if ph(ref[k]) != ph(d[k])]
        assert not bad, (lang, bad[:5])


def _dialog(tracks, audio, bitmap=()):
    import customtkinter as ctk

    import i18n
    import main

    tr = i18n.I18n("pt-BR")

    class Fake(ctk.CTk):
        def t(self, k, **kw):
            return tr.t(k, **kw)

    root = Fake()
    root.withdraw()
    _ORIG_DESTROY = root.destroy

    def destroy():   # cancela os after() pendentes (grab/ícone) para não poluir a saída com "invalid command"
        for aid in root.tk.call("after", "info"):
            root.tk.call("after", "cancel", aid)
        _ORIG_DESTROY()

    root.destroy = destroy
    win = main.App._ask_video_track(root, "video de teste.mkv", tracks, list(bitmap), lambda _v: None,
                                    audio=audio, context="English → Português · Offline (Argos)")
    return root, win, tr


def test_dialog_progressive_disclosure():
    media = vse.parse_ffmpeg_media(
        "  Stream #0:1(jpn): Audio: aac, 48000 Hz, stereo (default)\n"
        "  Stream #0:2(eng): Audio: aac, 48000 Hz, stereo\n"
        "  Stream #0:3(eng): Subtitle: subrip (srt) (default)\n"
        "  Stream #0:4(por): Subtitle: ass (ssa)\n")
    root, win, tr = _dialog(media.subtitles, media.audio[:1])
    try:
        vt = win._vt
        assert vt.audio_menu is None                                    # 1 áudio → sem menu
        vt.player.set(True)
        vt.export.set(False)
        vt.student.set(False)
        vt.refresh()
        assert vt.export_box.winfo_manager() == "" and vt.student_box.winfo_manager() == ""
        assert vt.cta.cget("text") == tr.t("vt_cta_player") and vt.cta.cget("state") == "normal"
        assert vt.warn.winfo_manager() == ""
        vt.export.set(True)
        vt.refresh()
        assert vt.export_box.winfo_manager() == "pack" and vt.student_box.winfo_manager() == ""
        assert vt.cta.cget("text") == tr.t("vt_cta_both")
        vt.student.set(True)
        vt.refresh()
        assert vt.student_box.winfo_manager() == "pack"
        vt.player.set(False)
        vt.refresh()
        assert vt.cta.cget("text") == tr.t("vt_cta_save")
        vt.export.set(False)
        vt.refresh()
        assert vt.cta.cget("state") == "disabled" and vt.warn.cget("text") == tr.t("vt_need_dest")
        assert vt.warn.winfo_manager() == "pack" and vt.export_box.winfo_manager() == ""
    finally:
        root.destroy()
    root, win, tr = _dialog(media.subtitles, media.audio)
    try:
        assert win._vt.audio_menu is not None and win._vt.audio_menu.winfo_manager() == "pack"   # 2 áudios
        assert win._vt.audio_menu.get().startswith("#1 · 日本語")
    finally:
        root.destroy()


def test_dialog_external_subtitle_source():
    root, win, tr = _dialog([], [])
    try:
        vt = win._vt
        vt.player.set(True)
        vt.refresh()
        assert vt.cta.cget("state") == "disabled" and vt.warn.cget("text") == tr.t("vt_need_source")
        vt.set_external(str(_TMP / "filme.srt"))
        assert vt.sub_menu.get() == "📄 filme.srt" and vt.cta.cget("state") == "normal"
        vt.set_external(None)                                          # cancelar o seletor mantém a escolha
        assert vt.sub_menu.get() == "📄 filme.srt"
    finally:
        root.destroy()


if __name__ == "__main__":
    tests = [(n, f) for n, f in sorted(globals().items()) if n.startswith("test_") and callable(f)]
    failed = 0
    for name, fn in tests:
        try:
            fn()
            print(f"OK   {name}")
        except Exception as e:  # noqa: BLE001
            failed += 1
            print(f"FAIL {name}: {type(e).__name__}: {e}")
    print(f"{len(tests) - failed}/{len(tests)} passaram")
    sys.exit(1 if failed else 0)
