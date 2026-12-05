"""Identidade visual do Aiyori no App Desktop — temas Dark (Escuro Profundo, padrão) e Nord (Polar Night).
Mesmos tokens de extension/theme.css. Só aparência: nenhuma lógica do app mora aqui."""
from __future__ import annotations

import struct
from pathlib import Path

import customtkinter as ctk

import app_paths

# Google Sans embutida (a mesma da extensão, licença OFL); sem ela, Segoe UI
FONT_FILE = "GoogleSans.ttf"
FONT_FAMILY = "Google Sans"
FALLBACK_FONT = "Segoe UI"
# o GDI (Tk) usa as métricas "win" da fonte, que reservam espaço para dezenas de alfabetos (linhas com 2,6x a altura)
WIN_ASCENT, WIN_DESCENT = 1060, 290  # em unidades de 1000: cobre latim acentuado e cirílico

_SHARED = {
    "ACCENT": "#88C0D0", "ACCENT_HOVER": "#8FBCBB",  # Frost
    "OK": "#A3BE8C", "WARN": "#EBCB8B", "DANGER": "#BF616A", "PURPLE": "#B48EAD",  # Aurora
    "ERR": "#E5A3A9",  # texto de erro legível (AA)
}
PALETTES = {
    "dark": {  # Escuro Profundo; BORDER = borda translúcida já composta sobre a superfície (o Tk não tem alfa)
        "BG": "#0E1116", "CARD": "#161B22", "ELEVATED": "#1F2630", "BORDER": "#30363D",
        "TEXT": "#F0F6FC", "TEXT2": "#C9D1D9", "MUTED": "#8B949E", "ON_ACCENT": "#0E1116", **_SHARED,
    },
    "nord": {  # Polar Night + Snow Storm
        "BG": "#2E3440", "CARD": "#3B4252", "ELEVATED": "#434C5E", "BORDER": "#4C566A",
        "TEXT": "#ECEFF4", "TEXT2": "#D8DEE9", "MUTED": "#A5B1C2", "ON_ACCENT": "#2E3440", **_SHARED,
    },
}
DEFAULT_THEME = "dark"
THEME_NAMES = {"dark": "Dark", "nord": "Nord"}
current = DEFAULT_THEME
# valores do tema padrão (use() os troca)
BG = CARD = ELEVATED = BORDER = TEXT = TEXT2 = MUTED = ON_ACCENT = ""
ACCENT = ACCENT_HOVER = OK = WARN = DANGER = PURPLE = ERR = ""
globals().update(PALETTES[DEFAULT_THEME])


def use(name: str) -> dict:
    """Ativa um tema e devolve os tokens (quem importou as cores por nome atualiza com eles)."""
    global current
    current = name if name in PALETTES else DEFAULT_THEME
    globals().update(PALETTES[current])
    return dict(PALETTES[current])


RADIUS_CARD = 14
RADIUS_CONTROL = 10


class SegmentedButton(ctk.CTkSegmentedButton):
    """O CTk usa uma cor de texto só; sobre o azul-gelo selecionado o texto precisa ser escuro."""

    def _select_button_by_value(self, value: str):
        super()._select_button_by_value(value)
        self._buttons_dict[value].configure(text_color=ON_ACCENT)

    def _unselect_button_by_value(self, value: str):
        super()._unselect_button_by_value(value)
        if value in self._buttons_dict:
            self._buttons_dict[value].configure(text_color=TEXT)


def font_path() -> Path:
    """No .exe: <_MEIPASS>/fonts/ · rodando pelo Python: extension/fonts/."""
    bundled = app_paths.resource_path(f"fonts/{FONT_FILE}")
    return bundled if bundled.exists() else app_paths.BASE_DIR / "extension" / "fonts" / FONT_FILE


def compact_copy(source: Path) -> Path:
    """Cópia em cache/tmp com entrelinha normal para o App (só os dois campos de altura da tabela OS/2 mudam)."""
    data = bytearray(source.read_bytes())
    for i in range(struct.unpack_from(">H", data, 4)[0]):
        record = 12 + 16 * i
        if data[record:record + 4] == b"OS/2":
            offset = struct.unpack_from(">I", data, record + 8)[0]
            struct.pack_into(">HH", data, offset + 74, WIN_ASCENT, WIN_DESCENT)
            out = app_paths.TMP_DIR / "GoogleSans-app.ttf"
            if not out.exists() or out.read_bytes() != data:
                out.parent.mkdir(parents=True, exist_ok=True)
                out.write_bytes(data)
            return out
    return source


def load_font() -> str:
    """Registra a fonte só para este processo (nada é instalado no Windows) e devolve o nome da família a usar."""
    path = font_path()
    try:
        if path.exists() and ctk.FontManager.load_font(str(compact_copy(path))):
            return FONT_FAMILY
    except Exception:  # noqa: BLE001 - sem a fonte o app continua com a do sistema
        pass
    return FALLBACK_FONT


_family = ""


def apply() -> str:
    """Padrões Nord para todo widget do CustomTkinter (inclusive diálogos que não recebem cor explícita)."""
    ctk.set_appearance_mode("dark")
    pair = lambda c: [c, c]  # noqa: E731  (modo claro, modo escuro)
    widgets = {
        "CTk": {"fg_color": BG},
        "CTkToplevel": {"fg_color": BG},
        "CTkFrame": {"fg_color": CARD, "top_fg_color": ELEVATED, "border_color": BORDER},
        "CTkButton": {"fg_color": ACCENT, "hover_color": ACCENT_HOVER, "border_color": BORDER, "text_color": ON_ACCENT,
                      "text_color_disabled": BORDER},
        "CTkLabel": {"text_color": TEXT},
        "CTkEntry": {"fg_color": ELEVATED, "border_color": BORDER, "text_color": TEXT, "placeholder_text_color": MUTED},
        "CTkCheckBox": {"fg_color": ACCENT, "hover_color": ACCENT_HOVER, "border_color": BORDER, "checkmark_color": ON_ACCENT,
                        "text_color": TEXT},
        "CTkSwitch": {"fg_color": BORDER, "progress_color": ACCENT, "button_color": TEXT, "button_hover_color": TEXT2,
                      "text_color": TEXT},
        "CTkRadioButton": {"fg_color": ACCENT, "hover_color": ACCENT_HOVER, "border_color": BORDER, "text_color": TEXT},
        "CTkProgressBar": {"fg_color": BORDER, "progress_color": ACCENT, "border_color": BORDER},
        "CTkSlider": {"fg_color": BORDER, "progress_color": ACCENT, "button_color": ACCENT, "button_hover_color": ACCENT_HOVER},
        "CTkOptionMenu": {"fg_color": ELEVATED, "button_color": ELEVATED, "button_hover_color": BORDER, "text_color": TEXT},
        "CTkComboBox": {"fg_color": ELEVATED, "border_color": BORDER, "button_color": BORDER, "button_hover_color": ACCENT,
                        "text_color": TEXT},
        "CTkScrollbar": {"button_color": ELEVATED, "button_hover_color": BORDER},
        "CTkSegmentedButton": {"fg_color": ELEVATED, "selected_color": ACCENT, "selected_hover_color": ACCENT_HOVER,
                               "unselected_color": ELEVATED, "unselected_hover_color": BORDER, "text_color": TEXT},
        "CTkTextbox": {"fg_color": CARD, "border_color": BORDER, "text_color": TEXT2, "scrollbar_button_color": ELEVATED,
                       "scrollbar_button_hover_color": BORDER},
        "CTkScrollableFrame": {"label_fg_color": ELEVATED},
        "DropdownMenu": {"fg_color": CARD, "hover_color": ELEVATED, "text_color": TEXT},
    }
    for widget, colors in widgets.items():
        target = ctk.ThemeManager.theme.get(widget)
        if target is not None:
            target.update({key: pair(value) for key, value in colors.items()})
    for widget in ("CTkButton", "CTkEntry", "CTkOptionMenu", "CTkComboBox", "CTkTextbox", "CTkSegmentedButton"):
        ctk.ThemeManager.theme[widget]["corner_radius"] = RADIUS_CONTROL
    ctk.ThemeManager.theme["CTkEntry"]["border_width"] = 1
    global _family
    _family = _family or load_font()  # a fonte é registrada uma única vez
    ctk.ThemeManager.theme["CTkFont"]["family"] = _family
    return _family
