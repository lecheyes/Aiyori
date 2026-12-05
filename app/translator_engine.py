"""Aiyori — tradução de legendas: IA contextual (LLM grátis) com fallback 100% offline (Argos Translate).

Idiomas: pt-BR, en, es, ja, fr, de, it, ko, zh-CN, ru. Offline: pares X->en->Y por pivô via inglês.
"""
from __future__ import annotations

import re
import textwrap
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Iterable

from app_paths import CACHE_DIR
from glossary_manager import GlossaryManager

SAFE_BATCH = 50  # falas por requisição à IA (lotes maiores desalinham em modelos rápidos)
from i18n import argos_code, err, norm

Progress = Callable[[float, str], None] | None

DEFAULT_PAIRS: tuple[tuple[str, str], ...] = (("en", "pt"), ("ja", "en"))
MAX_LINE = 42


# ---------------------------------------------------------------------------- Modo Estudante: idioma de estudo + apoio
def study_plan(src: str, support: str, study: str | None) -> str:
    """Quais traduções o vídeo precisa (mantido em sincronia com studyPlan() do extension/content.js):
    A = fluxo atual (original → apoio) · B = só original → estudo (apoio já é o idioma do vídeo)
    S = estudo igual ao apoio (1 tradução; a linha de apoio vira o original) · C = ponte de 3 idiomas (1 chamada, 2 campos)."""
    src, support = norm(src) or "auto", norm(support) or "pt-BR"
    study = (study or "original").strip()
    study = "original" if study in ("", "original") else (norm(study) or "original")
    if study == "original" or src in ("", "auto") or study == src:
        return "A"
    if support == src:
        return "B"
    if study == support:
        return "S"
    return "C"


# ---------------------------------------------------------------------------- utilidades de texto
def wrap_two_lines(text: str, width: int = MAX_LINE) -> str:
    """Máximo de 2 linhas por legenda, quebrando perto do meio."""
    t = " ".join(str(text).split())
    if len(t) <= width:
        return t
    lines = textwrap.wrap(t, width)
    if len(lines) <= 2:
        return "\n".join(lines)
    mid = len(t) // 2
    left, right = t.rfind(" ", 0, mid + 1), t.find(" ", mid)
    if left < 0 and right < 0:
        return t
    cut = right if left < 0 else left if right < 0 else (left if mid - left <= right - mid else right)
    return t[:cut] + "\n" + t[cut + 1:]


def _fmt_srt_time(seconds: float) -> str:
    ms = max(0, int(round(seconds * 1000)))
    h, ms = divmod(ms, 3_600_000)
    m, ms = divmod(ms, 60_000)
    s, ms = divmod(ms, 1000)
    return f"{h:02d}:{m:02d}:{s:02d},{ms:03d}"


@dataclass
class SubEntry:
    start: float
    end: float
    text: str


def write_srt(entries: Iterable[SubEntry], path: Path, wrap: bool = True) -> Path:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    blocks = []
    for i, e in enumerate(entries, 1):
        text = wrap_two_lines(e.text) if wrap else e.text
        if not text.strip():
            continue
        blocks.append(f"{len(blocks) + 1}\n{_fmt_srt_time(e.start)} --> {_fmt_srt_time(e.end)}\n{text}\n")
    path.write_text("\n".join(blocks), encoding="utf-8")
    return path


# ---------------------------------------------------------------------------- motor
class TranslatorEngine:
    def __init__(self, glossaries: GlossaryManager, log: Callable[[str], None] = print):
        self.glossaries = glossaries
        self.log = log
        self._lock = threading.Lock()
        self._translations: dict[tuple[str, str], object] = {}
        self._memo: dict[tuple[str, str, str], str] = {}
        self._llm_cooldown_until = 0.0
        self._install_tried: set[tuple[str, str]] = set()
        self._install_lock = threading.Lock()

    # ------------------------------------------------------------ IA contextual (LLM) + fallback offline
    def llm_status(self) -> str:
        import config_manager

        cfg = config_manager.active_llm()
        if not cfg:
            return "Offline (Argos Translate)"
        return f"{config_manager.PROVIDERS.get(cfg['provider'], {}).get('label', cfg['provider'])} · {cfg['model']}"

    def translate_lines(
        self,
        texts: list[str],
        src: str,
        tgt: str,
        glossary_slug: str | None = None,
        progress: Progress = None,
        should_stop: Callable[[], bool] | None = None,
        use_llm: bool = True,
        style: str | None = None,
    ) -> list[str]:
        """Vídeo inteiro: IA em lotes (≤150 falas) com cobertura de 100%:
        recusa/bloqueio → divide o lote; falas faltando ou sem tradução → 1 reenvio só delas (provedor alternativo,
        se houver chave); o que ainda faltar → Argos offline."""
        import config_manager
        from llm_client import LLMClient

        src, tgt = norm(src) or "auto", norm(tgt) or "pt-BR"
        chain = config_manager.llm_chain() if use_llm else []
        style = style if style in ("learning", "free") else config_manager.translation_style()
        if chain and time.time() < self._llm_cooldown_until:
            chain = chain[1:]  # provedor principal em pausa por limite (429): usa o alternativo, se houver
            if not chain:
                self.log("[IA] Em pausa por limite de requisições — usando Argos offline.")
        if not chain:
            return self.translate_batch(texts, src, tgt, glossary_slug, progress, should_stop=should_stop)

        clients = [LLMClient(c["base_url"], c["api_key"], c["model"], c["temperature"], provider=c["provider"],
                             fallback_models=c["fallback_models"], log=self.log) for c in chain]
        glossary = self.glossaries.load(glossary_slug)
        size = min(SAFE_BATCH, chain[0]["batch_size"])  # modelos rápidos fundem/pulam falas em lotes grandes
        n = len(texts)
        results: list[str | None] = [None] * n
        clean = [" ".join(str(t).split()) for t in texts]
        for start in range(0, n, size):
            if should_stop and should_stop():
                raise InterruptedError("Cancelado pelo usuário.")
            chunk = clean[start:start + size]
            if progress:
                progress(start / max(1, n), f"IA ({chain[0]['provider']}): lote {start // size + 1}/{(n + size - 1) // size}")
            context = clean[max(0, start - 8):start]
            out = self._llm_chunk(chunk, context, clients, src, tgt, glossary.terms, style)
            for i, t in enumerate(out):
                if t:
                    results[start + i] = wrap_two_lines(t)
            got = sum(1 for t in out if t)
            self.log(f"[IA] {got}/{len(chunk)} falas traduzidas pela IA no lote {start // size + 1}.")
            missing = [start + i for i in range(len(chunk)) if results[start + i] is None]
            if missing:
                self.log(f"[IA] {len(missing)} fala(s) ainda sem tradução → Argos offline.")
                fb = self.translate_batch([texts[i] for i in missing], src, tgt, glossary_slug, should_stop=should_stop)
                for i, t in zip(missing, fb):
                    results[i] = t
            if progress:
                progress(min(1.0, (start + len(chunk)) / max(1, n)), f"Traduzido {start + len(chunk)}/{n}")
        return [r or "" for r in results]

    def translate_lines_dual(
        self,
        texts: list[str],
        src: str,
        support: str,
        study: str,
        glossary_slug: str | None = None,
        progress: Progress = None,
        should_stop: Callable[[], bool] | None = None,
        use_llm: bool = True,
    ) -> tuple[list[str], list[str]]:
        """Caso C: (apoio[], estudo[]) com UMA chamada por lote de IA (≤150 falas, 2 campos por id).
        Falas sem algum dos dois campos → reenvio; o que faltar vai para o Argos (cada idioma separado, pivô via inglês)."""
        import config_manager
        from llm_client import LLMClient

        src, support, study = norm(src) or "auto", norm(support) or "pt-BR", norm(study) or "en"
        chain = config_manager.llm_chain() if use_llm else []
        if chain and time.time() < self._llm_cooldown_until:
            chain = chain[1:]
        n = len(texts)
        sup: list[str | None] = [None] * n
        stu: list[str | None] = [None] * n
        clean = [" ".join(str(t).split()) for t in texts]
        if chain:
            clients = [LLMClient(c["base_url"], c["api_key"], c["model"], c["temperature"], provider=c["provider"],
                                 fallback_models=c["fallback_models"], log=self.log) for c in chain]
            glossary = self.glossaries.load(glossary_slug)
            size = min(SAFE_BATCH, chain[0]["batch_size"])  # modelos rápidos fundem/pulam falas em lotes grandes
            for start in range(0, n, size):
                if should_stop and should_stop():
                    raise InterruptedError("Cancelado pelo usuário.")
                chunk = clean[start:start + size]
                if progress:
                    progress(start / max(1, n), f"IA ({chain[0]['provider']}): lote {start // size + 1}/{(n + size - 1) // size}")
                out = self._llm_dual_chunk(chunk, clean[max(0, start - 8):start], clients, src, support, study, glossary.terms)
                for i, item in enumerate(out):
                    if item:
                        sup[start + i] = wrap_two_lines(item["t"])
                        stu[start + i] = wrap_two_lines(item["y"])
                self.log(f"[IA] {sum(1 for o in out if o)}/{len(chunk)} falas (apoio + estudo) pela IA no lote {start // size + 1}.")
        for target, dest in ((support, sup), (study, stu)):
            missing = [i for i, v in enumerate(dest) if v is None]
            if missing:
                self.log(f"[IA] {len(missing)} fala(s) → Argos offline ({src}→{target}).")
                fb = self.translate_batch([texts[i] for i in missing], src, target, glossary_slug, should_stop=should_stop)
                for i, t in zip(missing, fb):
                    dest[i] = t
        return [v or "" for v in sup], [v or "" for v in stu]

    def _dual_validated(self, chunk: list[str], out: list[dict | None], src: str, support: str, study: str) -> list[dict | None]:
        res: list[dict | None] = []
        for orig, item in zip(chunk, out):
            ok = bool(item and str(item.get("t", "")).strip() and str(item.get("y", "")).strip())
            if ok:
                for field, lang in (("t", support), ("y", study)):
                    same = src not in ("", "auto") and argos_code(src) == argos_code(lang)
                    if not same and self._untranslated(orig, item[field]):
                        ok = False
            res.append(item if ok else None)
        return res

    def _llm_dual_chunk(self, chunk, context, clients, src, support, study, terms, depth: int = 0) -> list[dict | None]:
        from llm_client import LLMError

        primary, alts = clients[0], clients[1:]
        res: list[dict | None] = [None] * len(chunk)
        try:
            res = self._dual_validated(chunk, primary.translate_dual(chunk, src, support, study, terms, context), src, support, study)
        except LLMError as e:
            if e.rate_limited:
                self._llm_cooldown_until = time.time() + (e.retry_after or 60)
            if e.blocked and len(chunk) > 4 and depth < (3 if getattr(e, "misaligned", False) else 2):
                mid = len(chunk) // 2
                self.log(f"[IA] {primary.provider} recusou o lote de 3 idiomas ({e}). Dividindo em 2 sublotes…")
                left = self._llm_dual_chunk(chunk[:mid], context, clients, src, support, study, terms, depth + 1)
                right = self._llm_dual_chunk(chunk[mid:], (context + chunk[:mid])[-8:], clients, src, support, study, terms, depth + 1)
                return left + right
            self.log(f"[IA] {primary.provider} falhou no lote de 3 idiomas ({str(e)[:120]}).")
        missing = [i for i, t in enumerate(res) if t is None]
        if not missing:
            return res
        retry = alts[0] if alts else primary
        sub = [chunk[i] for i in missing]
        self.log(f"[IA] Reenviando {len(sub)} fala(s) faltante(s) (apoio + estudo) para {retry.provider}…")
        try:
            again = self._dual_validated(sub, retry.translate_dual(sub, src, support, study, terms, context), src, support, study)
            for k, i in enumerate(missing):
                if again[k]:
                    res[i] = again[k]
        except LLMError as e:
            if e.rate_limited and retry is primary:
                self._llm_cooldown_until = time.time() + (e.retry_after or 60)
            self.log(f"[IA] Reenvio em {retry.provider} falhou ({str(e)[:120]}).")
        return res

    @staticmethod
    def _untranslated(original: str, translated: str) -> bool:
        """Fala longa (> 3 palavras) que voltou idêntica ao original = não foi traduzida."""
        def key(t: str) -> str:
            return re.sub(r"[\W_]+", " ", str(t).lower()).strip()
        return len(str(original).split()) > 3 and key(original) == key(translated)

    def _validated(self, chunk: list[str], out: list[str | None], src: str, tgt: str) -> list[str | None]:
        same_lang = src not in ("", "auto") and argos_code(src) == argos_code(tgt)
        res: list[str | None] = []
        for orig, t in zip(chunk, out):
            if not t or not str(t).strip() or (not same_lang and self._untranslated(orig, t)):
                res.append(None)
            else:
                res.append(t)
        return res

    def _llm_chunk(self, chunk, context, clients, src, tgt, terms, style, depth: int = 0) -> list[str | None]:
        """Um lote pela IA, com divisão em sublotes quando o modelo recusa e 1 reenvio das falas faltantes."""
        from llm_client import LLMError

        primary, alts = clients[0], clients[1:]
        res: list[str | None] = [None] * len(chunk)
        try:
            res = self._validated(chunk, primary.translate(chunk, src, tgt, terms, context, style), src, tgt)
        except LLMError as e:
            if e.rate_limited:
                self._llm_cooldown_until = time.time() + (e.retry_after or 60)
            if e.blocked and len(chunk) > 4 and depth < (3 if getattr(e, "misaligned", False) else 2):
                mid = len(chunk) // 2
                self.log(f"[IA] {primary.provider} recusou/bloqueou o lote ({e}). Dividindo em 2 sublotes…")
                left = self._llm_chunk(chunk[:mid], context, clients, src, tgt, terms, style, depth + 1)
                right = self._llm_chunk(chunk[mid:], (context + chunk[:mid])[-8:], clients, src, tgt, terms, style, depth + 1)
                return left + right
            self.log(f"[IA] {primary.provider} falhou no lote ({str(e)[:120]}).")
        missing = [i for i, t in enumerate(res) if t is None]
        if not missing:
            return res
        # 1 reenvio só com as falas faltantes/não traduzidas — de preferência no provedor alternativo
        retry = alts[0] if alts else primary
        sub = [chunk[i] for i in missing]
        self.log(f"[IA] Reenviando {len(sub)} fala(s) faltante(s) para {retry.provider}…")
        try:
            again = self._validated(sub, retry.translate(sub, src, tgt, terms, context, style), src, tgt)
            for k, i in enumerate(missing):
                if again[k]:
                    res[i] = again[k]
        except LLMError as e:
            if e.rate_limited and retry is primary:
                self._llm_cooldown_until = time.time() + (e.retry_after or 60)
            self.log(f"[IA] Reenvio em {retry.provider} falhou ({str(e)[:120]}).")
        return res

    # ------------------------------------------------------------ pacotes
    @staticmethod
    def installed_pairs() -> list[str]:
        try:
            import argostranslate.package as pkg

            return sorted({f"{p.from_code}->{p.to_code}" for p in pkg.get_installed_packages()})
        except Exception:
            return []

    def ensure_packages(self, pairs: Iterable[tuple[str, str]] = DEFAULT_PAIRS, log: Callable[[str], None] = print) -> None:
        """Baixa (uma única vez) os pacotes offline do argostranslate."""
        import argostranslate.package as pkg

        installed = {(p.from_code, p.to_code) for p in pkg.get_installed_packages()}
        missing = [p for p in pairs if p not in installed]
        if not missing:
            log("Pacotes de idioma já instalados: " + ", ".join(f"{a}->{b}" for a, b in pairs))
            return
        log("Atualizando índice de pacotes do argostranslate…")
        pkg.update_package_index()
        available = pkg.get_available_packages()
        for src, tgt in missing:
            cand = next((p for p in available if p.from_code == src and p.to_code == tgt), None)
            if cand is None:
                log(f"[AVISO] Pacote {src}->{tgt} não encontrado no índice.")
                continue
            log(f"Baixando pacote {src}->{tgt} (v{getattr(cand, 'package_version', '?')})…")
            pkg.install_from_path(cand.download())
            log(f"Pacote {src}->{tgt} instalado.")
        self._translations.clear()

    def ensure_target(self, tgt: str, src: str = "en", log: Callable[[str], None] = print) -> None:
        """Baixa os pacotes offline necessários para traduzir src -> tgt (pivô via inglês)."""
        a, b = argos_code(src if src != "auto" else "en"), argos_code(tgt)
        pairs = set(DEFAULT_PAIRS)
        if a != b:
            if a != "en":
                pairs.add((a, "en"))
            if b != "en":
                pairs.add(("en", b))
        self.ensure_packages(sorted(pairs), log=log)

    # ------------------------------------------------------------ Modo Estudante
    def explain(self, word: str, sentence: str, translation: str, src: str, tgt: str) -> dict:
        """Modo Estudante: sentido literal + sentido real/funcional + exemplo (IA, sem censura).
        Provedor principal → alternativo; sem IA, devolve a tradução offline da palavra."""
        import config_manager
        from llm_client import LLMClient, LLMError

        src, tgt = norm(src) or "en", norm(tgt) or "pt-BR"
        chain = config_manager.llm_chain()
        if chain and time.time() < self._llm_cooldown_until:
            chain = chain[1:]
        for cfg in chain:
            client = LLMClient(cfg["base_url"], cfg["api_key"], cfg["model"], cfg["temperature"], timeout=45,
                               provider=cfg["provider"], fallback_models=cfg["fallback_models"], log=self.log)
            try:
                result = client.explain(word, sentence, translation, src, tgt)
                result["engine"] = f"{cfg['provider']} · {client.used_model}"
                return result
            except LLMError as e:
                if e.rate_limited and cfg is chain[0]:
                    self._llm_cooldown_until = time.time() + (e.retry_after or 60)
                self.log(f"[IA] Explicação em {cfg['provider']} falhou ({str(e)[:90]}).")
        try:
            word_tr = self.translate_text(word, src, tgt)
        except Exception:
            word_tr = ""
        return {"traducao": word_tr, "literal": "", "funcional": "", "nota": "", "exemplo": "",
                "exemplo_traducao": "", "engine": "offline"}

    # ------------------------------------------------------------ tradução
    def _get_translation(self, src: str, tgt: str):
        key = (src, tgt)
        if key in self._translations:
            return self._translations[key]
        import argostranslate.translate as tr

        langs = {lang.code: lang for lang in tr.get_installed_languages()}
        if src not in langs or tgt not in langs:
            raise RuntimeError(err("pair_missing", f"{src}->{tgt}"))
        translation = langs[src].get_translation(langs[tgt])
        if translation is None and src != "en" and tgt != "en" and "en" in langs:
            first = langs[src].get_translation(langs["en"])
            second = langs["en"].get_translation(langs[tgt])
            if first is not None and second is not None:
                translation = _Pivot(first, second)
        if translation is None:
            raise RuntimeError(err("no_path", f"{src}->{tgt}"))
        self._translations[key] = translation
        return translation

    def translate_text(self, text: str, src: str, tgt: str) -> str:
        src = argos_code(src if src and src != "auto" else "en")
        tgt = argos_code(tgt)
        if src == tgt or not text.strip():
            return text
        memo_key = (src, tgt, text)
        if memo_key in self._memo:
            return self._memo[memo_key]
        try:
            translation = self._get_translation(src, tgt)
        except RuntimeError:
            # idioma de destino novo (ex.: es, fr, ko): baixa o pacote offline uma única vez e tenta de novo
            if (src, tgt) in self._install_tried:
                raise
            self._install_tried.add((src, tgt))
            self.log(f"Baixando idioma offline {src}->{tgt} (só na primeira vez)…")
            with self._install_lock:
                self.ensure_target(tgt, src, log=self.log)
            self._translations.pop((src, tgt), None)
            translation = self._get_translation(src, tgt)
        with self._lock:
            out = translation.translate(text)
        self._memo[memo_key] = out
        return out

    def translate_batch(
        self,
        texts: list[str],
        src: str,
        tgt: str,
        glossary_slug: str | None = None,
        progress: Progress = None,
        wrap: bool = True,
        should_stop: Callable[[], bool] | None = None,
    ) -> list[str]:
        glossary = self.glossaries.load(glossary_slug)
        results: list[str] = []
        total = max(1, len(texts))
        for i, raw in enumerate(texts):
            if should_stop and should_stop():
                raise InterruptedError("Cancelado pelo usuário.")
            clean = " ".join(str(raw).split())
            if not clean:
                results.append("")
                continue
            protected, mapping = GlossaryManager.protect(clean, glossary)
            try:
                translated = self.translate_text(protected, src, tgt)
            except RuntimeError:
                raise
            except Exception:
                translated = protected
            out = GlossaryManager.restore(translated, mapping)
            results.append(wrap_two_lines(out) if wrap else out)
            if progress and (i % 5 == 0 or i == len(texts) - 1):
                progress((i + 1) / total, f"Traduzindo {i + 1}/{len(texts)}")
        return results

    # ------------------------------------------------------------ arquivos de legenda
    def translate_subtitle_file(
        self,
        path: str | Path,
        src: str,
        tgt: str,
        glossary_slug: str | None = None,
        out_dir: Path = CACHE_DIR,
        progress: Progress = None,
    ) -> Path:
        path = Path(path)
        content = _read_text(path)
        fmt = _detect_format(content, path.suffix)
        out_text = self.translate_subtitle_content(content, fmt, src, tgt, glossary_slug, progress)
        ext = {"ass": ".ass", "ssa": ".ass", "vtt": ".vtt"}.get(fmt, ".srt")
        out_path = Path(out_dir) / f"{path.stem}.{tgt}{ext}"
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(out_text, encoding="utf-8")
        return out_path

    def translate_video_track(
        self,
        video: str | Path,
        track,
        src: str,
        tgt: str,
        glossary_slug: str | None = None,
        *,
        student: bool = False,
        student_format: str = "ass",
        original_on_top: bool = True,
        out_dir: Path = CACHE_DIR,
        remux: bool = False,
        progress: Progress = None,
        should_stop: Callable[[], bool] | None = None,
    ) -> dict:
        """Extrai uma faixa de legenda embutida no vídeo, traduz (normal ou Modo Estudante) e, se pedido,
        gera um `.mkv` novo com a faixa adicionada. Devolve {"subtitle", "original", "mkv", "cues", "source"}
        (cues = [(início ms, fim ms, original, tradução)], usadas pelo Player Web Local de Estudo)."""
        import video_subtitle_extractor as vse
        from app_paths import TMP_DIR

        video = Path(video)
        out_dir = Path(out_dir)
        out_dir.mkdir(parents=True, exist_ok=True)
        if src == "auto":
            src = track.app_lang or "en"
        prog = progress or (lambda _p, _m: None)
        prog(0.02, "extract")
        tmp = vse.extract_track(video, track, TMP_DIR)
        try:
            content = _read_text(tmp)
            original = out_dir / f"{vse._safe_stem(video.stem)}.{track.app_lang or track.lang}.original{tmp.suffix}"
            original.write_text(content, encoding="utf-8")
            res = self._video_subtitle_job(video, content, _detect_format(content, tmp.suffix), src, tgt,
                                           glossary_slug, student=student, student_format=student_format,
                                           original_on_top=original_on_top, out_dir=out_dir, remux=remux,
                                           prog=prog, should_stop=should_stop)
            return {**res, "original": original}
        finally:
            tmp.unlink(missing_ok=True)

    def translate_external_subtitle(
        self,
        video: str | Path,
        sub_path: str | Path,
        src: str,
        tgt: str,
        glossary_slug: str | None = None,
        *,
        student: bool = False,
        student_format: str = "ass",
        original_on_top: bool = True,
        out_dir: Path = CACHE_DIR,
        remux: bool = False,
        progress: Progress = None,
        should_stop: Callable[[], bool] | None = None,
    ) -> dict:
        """Vídeo + legenda externa (.srt/.ass/.vtt): mesmo pipeline (IA/Argos/glossário) e mesmo retorno de
        `translate_video_track` — as cues abrem o Player de Estudo e/ou viram arquivos exportados."""
        import video_subtitle_extractor as vse

        video, sub_path = Path(video), Path(sub_path)
        if not sub_path.is_file():
            raise FileNotFoundError(str(sub_path))
        out_dir = Path(out_dir)
        out_dir.mkdir(parents=True, exist_ok=True)
        if src == "auto":   # "filme.ja.srt" / "filme.eng.ass" → idioma pelo nome; senão inglês
            src = vse.lang_from_iso(Path(sub_path.stem).suffix.lstrip(".")) or "en"
        prog = progress or (lambda _p, _m: None)
        prog(0.02, "extract")
        content = _read_text(sub_path)
        res = self._video_subtitle_job(video, content, _detect_format(content, sub_path.suffix), src, tgt,
                                       glossary_slug, student=student, student_format=student_format,
                                       original_on_top=original_on_top, out_dir=out_dir, remux=remux,
                                       prog=prog, should_stop=should_stop)
        return {**res, "original": sub_path}

    def _video_subtitle_job(self, video: Path, content: str, fmt: str, src: str, tgt: str,
                            glossary_slug: str | None, *, student: bool, student_format: str,
                            original_on_top: bool, out_dir: Path, remux: bool, prog,
                            should_stop: Callable[[], bool] | None) -> dict:
        import pysubs2

        import video_subtitle_extractor as vse

        if should_stop and should_stop():
            raise InterruptedError("canceled")
        stem = vse._safe_stem(video.stem)
        is_ass = fmt in ("ass", "ssa")
        sub_prog = lambda p, m: prog(0.05 + p * (0.8 if remux else 0.93), m)  # noqa: E731
        subs = pysubs2.SSAFile.from_string(content, format_=_pysubs_fmt(fmt))
        live = [e for e in subs if not e.is_comment and not _is_drawing(e.text) and e.plaintext.strip()]
        signs = {id(e) for e in live if is_ass and vse.is_sign_event(e)}
        dialog = [e for e in live if id(e) not in signs]
        # Modo Estudante: placas ficam intactas (copiadas pelo build_student_ass); tradução simples traduz tudo
        events = dialog if student else live
        translated = self.translate_lines([e.plaintext.replace("\n", " ") for e in events], src, tgt,
                                          glossary_slug, sub_prog, should_stop)
        tr_of = {id(e): t for e, t in zip(events, translated)}
        cues = [(e.start, e.end, e.plaintext, tr_of.get(id(e), "")) for e in dialog]   # player: só falas
        if not student:
            for ev, new in zip(events, translated):   # mesmo tratamento de translate_subtitle_content
                lead = re.match(r"^(\{[^}]*\})+", ev.text)
                ev.plaintext = new
                if lead and is_ass:
                    ev.text = lead.group(0) + ev.text
            out = out_dir / f"{stem}.{tgt}{'.ass' if is_ass else '.srt'}"
            out.write_text(subs.to_string(_pysubs_fmt(fmt)), encoding="utf-8")
        elif student_format == "srt":
            out = vse.build_student_srt(cues, out_dir / f"{stem}.{src}-{tgt}.student.srt",
                                        original_on_top=original_on_top)
        else:
            out = vse.build_student_ass(cues, out_dir / f"{stem}.{src}-{tgt}.student.ass",
                                        original_on_top=original_on_top, source=subs if is_ass else None)
        mkv = None
        if remux:
            if should_stop and should_stop():
                raise InterruptedError("canceled")
            prog(0.9, "remux")
            mkv = vse.remux_with_subtitle(video, out, lang=tgt,
                                          title=f"Aiyori {tgt}" + (" (student)" if student else ""))
        prog(1.0, "done")
        return {"subtitle": out, "mkv": mkv, "cues": cues, "source": src}

    def translate_subtitle_content(
        self,
        content: str,
        fmt: str | None,
        src: str,
        tgt: str,
        glossary_slug: str | None = None,
        progress: Progress = None,
    ) -> str:
        import pysubs2

        fmt = fmt or _detect_format(content, "")
        subs = pysubs2.SSAFile.from_string(content, format_=_pysubs_fmt(fmt))
        events = [e for e in subs if not e.is_comment and not _is_drawing(e.text) and e.plaintext.strip()]
        texts = [e.plaintext.replace("\n", " ") for e in events]
        translated = self.translate_lines(texts, src, tgt, glossary_slug, progress)
        for ev, new in zip(events, translated):
            lead = re.match(r"^(\{[^}]*\})+", ev.text)
            ev.plaintext = new
            if lead and fmt in ("ass", "ssa"):
                ev.text = lead.group(0) + ev.text
        return subs.to_string(_pysubs_fmt(fmt))

    def translate_episode(
        self,
        content: str,
        fmt: str | None,
        src: str,
        tgt: str,
        glossary_slug: str | None = None,
        skip_signs: bool = True,
        style: str | None = None,
        study: str | None = None,
    ) -> dict:
        """Vídeo inteiro vindo da extensão: .ass/.vtt/.srt -> falas limpas e agrupadas -> IA (ou Argos)
        -> {"cues": [{s,e,t}], "vtt": "...", "engine": "..."} pronto para o overlay."""
        import pysubs2

        fmt = fmt or _detect_format(content, "")
        subs = pysubs2.SSAFile.from_string(content, format_=_pysubs_fmt(fmt))
        raw: list[list] = []
        for ev in subs:
            if ev.is_comment or _is_drawing(ev.text):
                continue
            if skip_signs and fmt in ("ass", "ssa") and (
                re.search(r"\\(pos|move)\s*\(", ev.text) or re.search(r"sign|kara|lyric|song|kfx|title", ev.style or "", re.I)
            ):
                continue
            text = re.sub(r"[ \t]*\n[ \t]*", "\n", ev.plaintext.replace("\\n", "\n")).strip()
            if text and ev.end > ev.start:
                raw.append([ev.start / 1000, ev.end / 1000, text])
        cues = _group_cues(raw)
        uniq = list(dict.fromkeys(" ".join(c[2].split()) for c in cues))
        engine_used = self.llm_status()
        plan = study_plan(src, tgt, study)
        key = lambda t: " ".join(t.split())  # noqa: E731
        if plan == "A":
            translated = self.translate_lines(uniq, src, tgt, glossary_slug, style=style) if src != tgt else uniq
            table = dict(zip(uniq, translated))
            out = [{"s": round(s, 3), "e": round(e, 3), "t": wrap_two_lines(table.get(key(t)) or t), "o": t}  # "o" = original (legenda dupla)
                   for s, e, t in cues]
        elif plan == "B":  # apoio = idioma do vídeo: só original → estudo; "y" = linha de estudo, "t" = original (apoio)
            ytab = dict(zip(uniq, self.translate_lines(uniq, src, norm(study), glossary_slug, style=style)))
            out = [{"s": round(s, 3), "e": round(e, 3), "t": wrap_two_lines(t), "o": t, "y": wrap_two_lines(ytab.get(key(t)) or t)}
                   for s, e, t in cues]
        elif plan == "S":  # estudo == apoio: 1 tradução; a linha de apoio passa a ser o original ("sp")
            ttab = dict(zip(uniq, self.translate_lines(uniq, src, tgt, glossary_slug, style=style)))
            out = [{"s": round(s, 3), "e": round(e, 3), "t": wrap_two_lines(ttab.get(key(t)) or t), "o": t,
                    "y": wrap_two_lines(ttab.get(key(t)) or t), "sp": wrap_two_lines(t)} for s, e, t in cues]
        else:  # "C": ponte de 3 idiomas em lote único
            sup, stu = self.translate_lines_dual(uniq, src, tgt, norm(study), glossary_slug)
            ttab, ytab = dict(zip(uniq, sup)), dict(zip(uniq, stu))
            out = [{"s": round(s, 3), "e": round(e, 3), "t": wrap_two_lines(ttab.get(key(t)) or t), "o": t,
                    "y": wrap_two_lines(ytab.get(key(t)) or t)} for s, e, t in cues]
        return {"cues": out, "vtt": cues_to_vtt(out), "engine": engine_used, "count": len(out), "plan": plan}


def _group_cues(raw: list[list]) -> list[list]:
    """Agrupa falas simultâneas (mesmo início/fim) e emenda falas idênticas consecutivas."""
    raw.sort(key=lambda c: (c[0], c[1]))
    out: list[list] = []
    for s, e, t in raw:
        if out:
            ps, pe, pt = out[-1]
            if abs(ps - s) < 0.02 and abs(pe - e) < 0.02:
                if t not in pt.split("\n"):
                    out[-1][2] = pt + "\n" + t
                continue
            if pt == t and s - pe <= 0.1:
                out[-1][1] = max(pe, e)
                continue
        out.append([s, e, t])
    return out


def cues_to_vtt(cues: list[dict]) -> str:
    def ts(sec: float) -> str:
        ms = max(0, int(round(sec * 1000)))
        h, ms = divmod(ms, 3_600_000)
        m, ms = divmod(ms, 60_000)
        s, ms = divmod(ms, 1000)
        return f"{h:02d}:{m:02d}:{s:02d}.{ms:03d}"

    blocks = [f"{i}\n{ts(c['s'])} --> {ts(c['e'])}\n{c['t']}\n" for i, c in enumerate(cues, 1)]
    return "WEBVTT\n\n" + "\n".join(blocks)


class _Pivot:
    """Tradução em duas etapas (ex.: ja->en->pt)."""

    def __init__(self, first, second):
        self.first, self.second = first, second

    def translate(self, text: str) -> str:
        return self.second.translate(self.first.translate(text))


# ---------------------------------------------------------------------------- helpers de formato
def _read_text(path: Path) -> str:
    raw = path.read_bytes()
    for enc in ("utf-8-sig", "utf-16", "cp1252", "latin-1"):
        try:
            text = raw.decode(enc)
            if enc == "utf-16" and not raw[:2] in (b"\xff\xfe", b"\xfe\xff"):
                continue
            return _norm_newlines(text)
        except UnicodeDecodeError:
            continue
    return _norm_newlines(raw.decode("utf-8", errors="replace"))


def _norm_newlines(text: str) -> str:
    """Legendas salvas no Windows (CRLF) deixavam `\\r` nas falas e quebravam o separador de blocos do .srt."""
    return text.replace("\r\n", "\n").replace("\r", "\n")


def _detect_format(content: str, suffix: str) -> str:
    head = content.lstrip("﻿").lstrip()[:400]
    if head.startswith("WEBVTT"):
        return "vtt"
    if head.startswith("[Script Info]") or "[Events]" in content[:5000]:
        return "ass"
    suffix = suffix.lower().lstrip(".")
    return suffix if suffix in ("srt", "vtt", "ass", "ssa") else "srt"


def _pysubs_fmt(fmt: str) -> str:
    return {"vtt": "vtt", "ass": "ass", "ssa": "ssa"}.get(fmt, "srt")


def _is_drawing(text: str) -> bool:
    return bool(re.search(r"\\p[1-9]", text))
