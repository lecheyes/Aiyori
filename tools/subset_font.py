"""Gera extension/fonts/GoogleSans.ttf enxuta a partir da fonte completa (assets/fonts/GoogleSans-full.ttf, fora do build).

- Fixa os eixos opsz=18 e GRAD=0 (a interface nunca os varia) e mantém wght 400–700 (normal/negrito).
- Mantém só os alfabetos que a Aiyori mostra com a fonte: latino (+ estendidos, vietnamita), IPA e diacríticos
  (guia de pronúncia do 💡), grego, cirílico (ru), pontuação, moedas, setas e símbolos. CJK/coreano usam a fonte do sistema.
Licença SIL OFL 1.1 (fonts/OFL.txt) sem Reserved Font Name: subconjunto permitido; nome interno continua "AySans".
Uso: python tools/subset_font.py   (requer: pip install fonttools)
"""
from __future__ import annotations

import io
from pathlib import Path

from fontTools import subset
from fontTools.ttLib import TTFont
from fontTools.varLib import instancer

ROOT = Path(__file__).resolve().parent.parent
FULL = ROOT / "assets" / "fonts" / "GoogleSans-full.ttf"
OUT = ROOT / "extension" / "fonts" / "GoogleSans.ttf"

RANGES = [
    (0x0020, 0x024F),  # Basic Latin, Latin-1, Latin Extended-A/B (pt, es, fr, de, it)
    (0x0250, 0x02FF),  # IPA + modificadores (pronúncia)
    (0x0300, 0x036F),  # diacríticos combinantes
    (0x0370, 0x03FF),  # grego
    (0x0400, 0x052F),  # cirílico (ru) + suplemento
    (0x1D00, 0x1DBF),  # extensões fonéticas
    (0x1E00, 0x1EFF),  # Latin Extended Additional
    (0x2000, 0x206F),  # pontuação geral (— … “ ” ‹ ›)
    (0x2070, 0x209F),  # sobrescritos/subscritos
    (0x20A0, 0x20CF),  # moedas
    (0x2100, 0x214F),  # letterlike (™ №)
    (0x2150, 0x218F),  # frações
    (0x2190, 0x21FF),  # setas (→ ⇅)
    (0x2200, 0x22FF),  # operadores matemáticos
    (0x2300, 0x23FF),  # técnicos (⌘ ⏎)
    (0x25A0, 0x25FF),  # formas
    (0x2600, 0x27BF),  # símbolos diversos / dingbats (★ ✓ ✔ ✖)
    (0xFB00, 0xFB06),  # ligaduras latinas
    (0xFFFD, 0xFFFD),
]


def build() -> tuple[int, int]:
    font = TTFont(FULL)
    font = instancer.instantiateVariableFont(font, {"opsz": 18, "GRAD": 0, "wght": (400, 700)})
    tmp = io.BytesIO()
    font.save(tmp)  # recarrega: o gvar preguiçoso do instancer quebra o subsetter (KeyError em glifos)
    tmp.seek(0)
    font = TTFont(tmp, lazy=False)
    opts = subset.Options()
    opts.layout_features += ["tnum"]  # padrão (kern, ligaduras, acentos) + números tabulares do popup; sem alternativas não usadas
    opts.name_IDs = ["*"]
    opts.name_languages = ["*"]
    opts.notdef_outline = True
    opts.glyph_names = False
    opts.hinting = True
    sub = subset.Subsetter(opts)
    sub.populate(unicodes=[cp for a, b in RANGES for cp in range(a, b + 1)])
    sub.subset(font)
    buf = io.BytesIO()
    font.save(buf)
    OUT.write_bytes(buf.getvalue())
    return FULL.stat().st_size, OUT.stat().st_size


if __name__ == "__main__":
    before, after = build()
    print(f"{FULL.name}: {before / 1024:.0f} KB -> {OUT.relative_to(ROOT)}: {after / 1024:.0f} KB")
