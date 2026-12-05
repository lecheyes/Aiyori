"""Glossário personalizado (séries, filmes, canais, cursos, jogos ou animes): protege nomes, termos e honoríficos.

Formato de C:\\TradutorAnime\\glossarios\\<slug>.json:
{
  "nome": "Nome do glossário",   (arquivos antigos com "anime" continuam funcionando)
  "honorificos": true,
  "termos": {"Domain Expansion": "Expansão de Domínio", "Gojo Satoru": "Gojo Satoru"}
}
"""
from __future__ import annotations

import json
import os
import re
import tempfile
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path

HONORIFICS = ("san", "kun", "chan", "sama", "senpai", "sensei", "dono", "tan", "chin", "nee", "nii")
STANDALONE = ("senpai", "sensei", "onii-chan", "onee-chan", "onii-san", "onee-san", "nii-san", "nee-san")

_HONORIFIC_RE = re.compile(
    r"\b([A-Z][\w'’]*(?:\s[A-Z][\w'’]*)?)-(" + "|".join(HONORIFICS) + r")\b"
)
_STANDALONE_RE = re.compile(r"\b(" + "|".join(re.escape(s) for s in STANDALONE) + r")\b", re.IGNORECASE)
# Tolerante: o Argos às vezes come um "_" ou insere espaços (ex.: "__T01_", "_ _T01 __")
_PLACEHOLDER_RE = re.compile(r"_(?:\s*_)?\s*T\s*0*(\d{1,3})(?:\s*_){0,2}", re.IGNORECASE)


_SLUG_RE = re.compile(r"[\w-]+")  # slug seguro: sem separadores de caminho nem pontos


def slugify(name: str) -> str:
    s = re.sub(r"[^\w\s-]", "", name, flags=re.UNICODE).strip().lower()
    return re.sub(r"[\s_-]+", "-", s) or "glossario"


@dataclass
class Glossary:
    slug: str
    name: str
    terms: dict[str, str] = field(default_factory=dict)
    honorifics: bool = True
    _compiled: list[tuple[re.Pattern, str]] = field(default_factory=list, repr=False)

    def compile(self) -> "Glossary":
        items = sorted(self.terms.items(), key=lambda kv: len(kv[0]), reverse=True)
        self._compiled = [
            (re.compile(r"(?<!\w)" + re.escape(orig) + r"(?!\w)", re.IGNORECASE), repl)
            for orig, repl in items
            if orig.strip() and not orig.startswith("@")  # "@Nome": "ela" = dica de gênero só para a IA, nunca vira placeholder
        ]
        return self


DEFAULT_GLOSSARY = Glossary(slug="", name="(nenhum)", terms={}, honorifics=True).compile()


class GlossaryManager:
    def __init__(self, folder: Path):
        self.folder = Path(folder)
        self.folder.mkdir(parents=True, exist_ok=True)
        self._cache: dict[str, tuple[float, Glossary]] = {}
        self._write_lock = threading.Lock()

    # ----------------------------------------------------------------- arquivos
    def list(self) -> list[dict]:
        out = []
        for p in sorted(self.folder.glob("*.json")):
            try:
                data = json.loads(p.read_text(encoding="utf-8"))
                out.append({"slug": p.stem, "name": data.get("nome") or data.get("anime") or p.stem})
            except Exception:
                out.append({"slug": p.stem, "name": f"{p.stem} (JSON inválido)"})
        return out

    def _safe_path(self, slug: str | None) -> Path | None:
        """Só aceita slugs simples (letras, números, _ e -) e garante que o arquivo fica dentro de glossarios/."""
        if not slug or not _SLUG_RE.fullmatch(str(slug)):
            return None
        path = (self.folder / f"{slug}.json").resolve()
        try:
            path.relative_to(self.folder.resolve())
        except ValueError:
            return None
        return path

    def load(self, slug: str | None) -> Glossary:
        path = self._safe_path(slug)
        if path is None or not path.exists():
            return DEFAULT_GLOSSARY
        mtime = path.stat().st_mtime
        cached = self._cache.get(slug)
        if cached and cached[0] == mtime:
            return cached[1]
        data = json.loads(path.read_text(encoding="utf-8"))
        terms = data.get("termos") or data.get("terms") or {}
        if isinstance(terms, list):  # também aceita lista simples de termos a preservar
            terms = {t: t for t in terms}
        g = Glossary(
            slug=slug,
            name=data.get("nome") or data.get("anime") or slug,
            terms={str(k): str(v) for k, v in terms.items()},
            honorifics=bool(data.get("honorificos", data.get("honorifics", True))),
        ).compile()
        self._cache[slug] = (mtime, g)
        return g

    # ------------------------------------------------------------- glossário por obra (gerado sob demanda)
    @staticmethod
    def obra_slug(title: str) -> str:
        """obra-<slug>: só [A-Za-z0-9_-] (e outras letras), trecho da obra com até 60 caracteres."""
        base = slugify(title)[:60].strip("-") or "obra"
        slug = "obra-" + base
        return slug if _SLUG_RE.fullmatch(slug) else "obra-obra"

    def save_obra(self, slug: str, name: str, terms: dict[str, str], honorifics: bool = True) -> Path:
        """Grava glossarios/<slug>.json (só slugs `obra-*`; escrita atômica tmp + os.replace sob Lock)."""
        path = self._safe_path(slug)
        if path is None or not slug.startswith("obra-"):
            raise ValueError("slug inválido")
        text = json.dumps({"nome": name, "honorificos": honorifics, "termos": terms}, ensure_ascii=False, indent=2) + "\n"
        with self._write_lock:
            fd, tmp = tempfile.mkstemp(prefix=path.name + ".", suffix=".tmp", dir=str(self.folder))
            try:
                with os.fdopen(fd, "w", encoding="utf-8") as fh:
                    fh.write(text)
                    fh.flush()
                    os.fsync(fh.fileno())
                for attempt in range(8):  # Windows: leitor com o arquivo aberto nega o replace por instantes
                    try:
                        os.replace(tmp, path)
                        break
                    except PermissionError:
                        if attempt == 7:
                            raise
                        time.sleep(0.03)
            except BaseException:
                try:
                    os.unlink(tmp)
                except OSError:
                    pass
                raise
            self._cache.pop(slug, None)
        return path

    def delete_obra(self, slug: str) -> bool:
        path = self._safe_path(slug)
        if path is None or not slug.startswith("obra-") or not path.exists():
            return False
        with self._write_lock:
            path.unlink()
            self._cache.pop(slug, None)
        return True

    def create(self, name: str) -> Path:
        slug = slugify(name)
        path = self.folder / f"{slug}.json"
        if not path.exists():
            path.write_text(
                json.dumps({"nome": name, "honorificos": True, "termos": {}}, ensure_ascii=False, indent=2),
                encoding="utf-8",
            )
        return path

    # ----------------------------------------------------------------- proteção
    @staticmethod
    def protect(text: str, glossary: Glossary) -> tuple[str, list[str]]:
        """Troca termos protegidos por placeholders __T01__, __T02__ ... e devolve o mapeamento."""
        mapping: list[str] = []

        def put(value: str) -> str:
            mapping.append(value)
            return f"__T{len(mapping):02d}__"

        out = text
        if glossary.honorifics:
            out = _HONORIFIC_RE.sub(lambda m: put(m.group(0)), out)
            out = _STANDALONE_RE.sub(lambda m: put(m.group(0)), out)
        for pattern, repl in glossary._compiled:
            out = pattern.sub(lambda _m, r=repl: put(r), out)
        return out, mapping

    @staticmethod
    def restore(text: str, mapping: list[str]) -> str:
        if not mapping:
            return text

        def back(m: re.Match) -> str:
            idx = int(m.group(1)) - 1
            return mapping[idx] if 0 <= idx < len(mapping) else m.group(0)

        out = _PLACEHOLDER_RE.sub(back, text)
        # placeholders que o modelo eventualmente "perdeu" voltam no fim da frase
        used = {int(n) - 1 for n in _PLACEHOLDER_RE.findall(text)}
        missing = [v for i, v in enumerate(mapping) if i not in used and v not in out]
        if missing:
            out = out.rstrip() + " " + " ".join(missing)
        return out
