"""Transcrição offline com faster-whisper + extração de áudio (yt-dlp/FFmpeg) + captura WASAPI loopback."""
from __future__ import annotations

import queue
import shutil
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Callable

import numpy as np

from app_paths import TMP_DIR, WHISPER_DIR
from translator_engine import SubEntry

Progress = Callable[[float, str], None] | None
WHISPER_MODELS = ("tiny", "base", "small", "medium", "large-v3")
_NO_WINDOW = 0x08000000 if sys.platform == "win32" else 0


# ---------------------------------------------------------------------------- modelo Whisper
class WhisperEngine:
    def __init__(self, model_size: str = "small", device: str = "auto"):
        self.model_size = model_size
        self.device = device
        self.model = None
        self._lock = threading.Lock()

    def load(self, log: Callable[[str], None] = print):
        if self.model is not None:
            return self.model
        from faster_whisper import WhisperModel

        device = self.device
        if device == "auto":
            try:
                import ctranslate2

                device = "cuda" if ctranslate2.get_cuda_device_count() > 0 else "cpu"
            except Exception:
                device = "cpu"
        compute_type = "float16" if device == "cuda" else "int8"
        kwargs = dict(device=device, compute_type=compute_type, download_root=str(WHISPER_DIR))
        try:
            self.model = WhisperModel(self.model_size, local_files_only=True, **kwargs)
        except Exception:
            log(f"Baixando modelo Whisper '{self.model_size}' (somente na primeira vez)…")
            self.model = WhisperModel(self.model_size, **kwargs)
        log(f"Whisper '{self.model_size}' carregado ({device}/{compute_type}).")
        return self.model

    def transcribe_file(
        self,
        audio_path: str | Path,
        language: str | None = None,
        task: str = "transcribe",
        progress: Progress = None,
        should_stop: Callable[[], bool] | None = None,
    ) -> tuple[list[SubEntry], str]:
        model = self.load()
        segments, info = model.transcribe(
            str(audio_path),
            language=language,
            task=task,
            beam_size=5,
            vad_filter=True,
            vad_parameters=dict(min_silence_duration_ms=500),
            condition_on_previous_text=False,
        )
        duration = max(1.0, float(getattr(info, "duration", 0) or 1.0))
        out: list[SubEntry] = []
        for seg in segments:  # gerador: a transcrição acontece durante a iteração
            if should_stop and should_stop():
                raise InterruptedError("Cancelado pelo usuário.")
            text = seg.text.strip()
            if text:
                out.append(SubEntry(seg.start, seg.end, text))
            if progress:
                progress(min(1.0, seg.end / duration), f"Transcrevendo {_hms(seg.end)} / {_hms(duration)}")
        detected = "en" if task == "translate" else (info.language or language or "en")
        return out, detected

    def transcribe_array(self, audio: np.ndarray, language: str | None = None, task: str = "transcribe") -> str:
        model = self.load()
        with self._lock:
            segments, _info = model.transcribe(
                audio,
                language=language,
                task=task,
                beam_size=1,
                vad_filter=True,
                vad_parameters=dict(min_silence_duration_ms=300),
                condition_on_previous_text=False,
                without_timestamps=True,
            )
            return " ".join(s.text.strip() for s in segments).strip()


def _hms(sec: float) -> str:
    sec = int(sec)
    return f"{sec // 3600:02d}:{sec % 3600 // 60:02d}:{sec % 60:02d}"


# ---------------------------------------------------------------------------- mídia
def ffmpeg_exe() -> str:
    exe = shutil.which("ffmpeg")
    if exe:
        return exe
    import imageio_ffmpeg

    return imageio_ffmpeg.get_ffmpeg_exe()


def download_audio(url: str, out_dir: Path = TMP_DIR, progress: Progress = None) -> tuple[Path, str]:
    """Baixa só o áudio de um link (sites sem DRM) com yt-dlp. Retorna (arquivo, título)."""
    import yt_dlp

    out_dir.mkdir(parents=True, exist_ok=True)

    def hook(d):
        if progress and d.get("status") == "downloading":
            total = d.get("total_bytes") or d.get("total_bytes_estimate") or 0
            if total:
                progress(d.get("downloaded_bytes", 0) / total, "Baixando áudio…")

    opts = {
        "format": "bestaudio/best",
        "outtmpl": str(out_dir / "%(id)s.%(ext)s"),
        "noplaylist": True,
        "quiet": True,
        "no_warnings": True,
        "ffmpeg_location": ffmpeg_exe(),
        "progress_hooks": [hook],
    }
    with yt_dlp.YoutubeDL(opts) as ydl:
        info = ydl.extract_info(url, download=True)
        path = Path(ydl.prepare_filename(info))
    title = info.get("title") or path.stem
    return path, title


def extract_audio(src: str | Path, dst_wav: Path | None = None) -> Path:
    """Converte qualquer vídeo/áudio para WAV 16 kHz mono (formato ideal para o Whisper)."""
    src = Path(src)
    dst_wav = dst_wav or (TMP_DIR / f"{src.stem}.16k.wav")
    dst_wav.parent.mkdir(parents=True, exist_ok=True)
    cmd = [ffmpeg_exe(), "-y", "-hide_banner", "-loglevel", "error", "-i", str(src),
           "-vn", "-ac", "1", "-ar", "16000", "-c:a", "pcm_s16le", str(dst_wav)]
    res = subprocess.run(cmd, capture_output=True, text=True, creationflags=_NO_WINDOW)
    if res.returncode != 0:
        raise RuntimeError(f"FFmpeg falhou: {res.stderr.strip()[:500]}")
    return dst_wav


# ---------------------------------------------------------------------------- tempo real (WASAPI loopback)
class LoopbackTranscriber(threading.Thread):
    """Captura o áudio que está tocando no Windows e entrega frases transcritas via callback."""

    def __init__(
        self,
        engine: WhisperEngine,
        on_text: Callable[[str, str], None],
        language: str | None = "ja",
        task: str = "transcribe",
        log: Callable[[str], None] = print,
        max_chunk_s: float = 7.0,
        silence_s: float = 0.6,
    ):
        super().__init__(daemon=True)
        self.engine = engine
        self.on_text = on_text
        self.language = language
        self.task = task
        self.log = log
        self.max_chunk_s = max_chunk_s
        self.silence_s = silence_s
        self._stop_event = threading.Event()
        self._q: queue.Queue[bytes] = queue.Queue()
        self._work: queue.Queue[np.ndarray] = queue.Queue(maxsize=4)

    def stop(self):
        self._stop_event.set()

    # -------------------------------------------------- captura
    def _open_stream(self):
        import pyaudiowpatch as pyaudio

        pa = pyaudio.PyAudio()
        wasapi = pa.get_host_api_info_by_type(pyaudio.paWASAPI)
        speakers = pa.get_device_info_by_index(wasapi["defaultOutputDevice"])
        if not speakers.get("isLoopbackDevice"):
            for lb in pa.get_loopback_device_info_generator():
                if speakers["name"] in lb["name"]:
                    speakers = lb
                    break
            else:
                pa.terminate()
                raise RuntimeError("Dispositivo de loopback WASAPI não encontrado.")
        channels = int(speakers["maxInputChannels"]) or 2
        rate = int(speakers["defaultSampleRate"])

        def callback(in_data, _frames, _time, _status):
            self._q.put(in_data)
            return (None, pyaudio.paContinue)

        stream = pa.open(
            format=pyaudio.paInt16,
            channels=channels,
            rate=rate,
            input=True,
            input_device_index=speakers["index"],
            frames_per_buffer=int(rate * 0.03),
            stream_callback=callback,
        )
        self.log(f"Capturando áudio de: {speakers['name']} ({rate} Hz, {channels} canais)")
        return pa, stream, rate, channels

    def run(self):
        try:
            self.engine.load(self.log)
            pa, stream, rate, channels = self._open_stream()
        except Exception as e:
            self.log(f"[ERRO] Tempo real: {e}")
            return

        worker = threading.Thread(target=self._transcribe_loop, daemon=True)
        worker.start()
        buf: list[np.ndarray] = []
        buf_len = 0
        silence = 0.0
        has_speech = False
        noise_floor = 0.003
        try:
            stream.start_stream()
            while not self._stop_event.is_set():
                try:
                    data = self._q.get(timeout=0.2)
                except queue.Empty:
                    # sem áudio tocando: fecha o que estiver pendente
                    if has_speech and buf:
                        self._flush(buf, rate)
                    buf, buf_len, has_speech, silence = [], 0, False, 0.0
                    continue
                pcm = np.frombuffer(data, dtype=np.int16).astype(np.float32) / 32768.0
                if channels > 1:
                    pcm = pcm.reshape(-1, channels).mean(axis=1)
                dur = len(pcm) / rate
                rms = float(np.sqrt(np.mean(pcm * pcm))) if len(pcm) else 0.0
                noise_floor = 0.995 * noise_floor + 0.005 * min(rms, 0.05)
                speaking = rms > max(0.008, noise_floor * 2.5)

                buf.append(pcm)
                buf_len += len(pcm)
                if speaking:
                    has_speech = True
                    silence = 0.0
                else:
                    silence += dur

                total_s = buf_len / rate
                if has_speech and (silence >= self.silence_s or total_s >= self.max_chunk_s):
                    self._flush(buf, rate)
                    buf, buf_len, has_speech, silence = [], 0, False, 0.0
                elif not has_speech and total_s > 1.0:
                    buf, buf_len = buf[-5:], sum(len(b) for b in buf[-5:])  # mantém só um pré-roll curto
        finally:
            try:
                stream.stop_stream()
                stream.close()
                pa.terminate()
            except Exception:
                pass
            self._work.put(None)  # encerra o worker
            self.log("Captura em tempo real encerrada.")

    def _flush(self, buf: list[np.ndarray], rate: int):
        audio = np.concatenate(buf)
        if rate != 16000:
            n = int(len(audio) * 16000 / rate)
            audio = np.interp(np.linspace(0, len(audio) - 1, n), np.arange(len(audio)), audio).astype(np.float32)
        try:
            self._work.put_nowait(audio)
        except queue.Full:
            pass  # CPU atrasada: descarta o trecho para não acumular atraso

    def _transcribe_loop(self):
        while True:
            audio = self._work.get()
            if audio is None:
                return
            try:
                t0 = time.time()
                text = self.engine.transcribe_array(audio, self.language, self.task)
                if text and not self._stop_event.is_set():
                    lang = "en" if self.task == "translate" else (self.language or "en")
                    self.on_text(text, lang)
                    if time.time() - t0 > self.max_chunk_s:
                        self.log("[AVISO] Transcrição mais lenta que o áudio — use um modelo menor (tiny/base).")
            except Exception as e:
                self.log(f"[ERRO] Whisper: {e}")
