"""Janela de legenda transparente, sempre no topo e click-through (Windows)."""
from __future__ import annotations

import ctypes
import sys
import tkinter as tk
import tkinter.font as tkfont

KEY_COLOR = "#010203"  # cor que vira transparente

GWL_EXSTYLE = -20
WS_EX_LAYERED = 0x00080000
WS_EX_TRANSPARENT = 0x00000020
WS_EX_TOOLWINDOW = 0x00000080
WS_EX_NOACTIVATE = 0x08000000
WS_EX_TOPMOST = 0x00000008


class OverlayWindow:
    def __init__(
        self,
        master: tk.Misc,
        font_family: str = "Segoe UI",
        font_size: int = 30,
        text_color: str = "#FFFFFF",
        outline_color: str = "#000000",
        outline: int = 3,
        bottom_margin: int = 90,
        clear_after_ms: int = 6000,
    ):
        self.master = master
        self.font_family = font_family
        self.font_size = font_size
        self.text_color = text_color
        self.outline_color = outline_color
        self.outline = outline
        self.bottom_margin = bottom_margin
        self.clear_after_ms = clear_after_ms
        self._clear_job = None

        self.win = tk.Toplevel(master)
        self.win.overrideredirect(True)
        self.win.attributes("-topmost", True)
        self.win.configure(bg=KEY_COLOR)
        if sys.platform == "win32":
            self.win.attributes("-transparentcolor", KEY_COLOR)
        self.canvas = tk.Canvas(self.win, bg=KEY_COLOR, highlightthickness=0, bd=0)
        self.canvas.pack(fill="both", expand=True)
        self._place()
        self.win.after(150, self._make_click_through)

    # ------------------------------------------------------------------ janela
    def _place(self):
        sw, sh = self.win.winfo_screenwidth(), self.win.winfo_screenheight()
        h = int(self.font_size * 4.2)
        self.width = sw
        self.height = h
        self.win.geometry(f"{sw}x{h}+0+{max(0, sh - h - self.bottom_margin)}")

    def _make_click_through(self):
        if sys.platform != "win32":
            return
        try:
            user32 = ctypes.windll.user32
            hwnd = user32.GetParent(self.win.winfo_id()) or self.win.winfo_id()
            style = user32.GetWindowLongW(hwnd, GWL_EXSTYLE)
            style |= WS_EX_LAYERED | WS_EX_TRANSPARENT | WS_EX_TOOLWINDOW | WS_EX_NOACTIVATE | WS_EX_TOPMOST
            user32.SetWindowLongW(hwnd, GWL_EXSTYLE, style)
        except Exception:
            pass

    # ------------------------------------------------------------------ texto (chamar na thread da UI)
    def set_style(self, font_size: int | None = None, bottom_margin: int | None = None):
        if font_size:
            self.font_size = int(font_size)
        if bottom_margin is not None:
            self.bottom_margin = int(bottom_margin)
        self._place()

    def set_text(self, text: str):
        self.canvas.delete("all")
        if self._clear_job:
            self.win.after_cancel(self._clear_job)
            self._clear_job = None
        text = (text or "").strip()
        if not text:
            return
        font = tkfont.Font(family=self.font_family, size=self.font_size, weight="bold")
        x, y = self.width // 2, self.height // 2
        wrap = int(self.width * 0.8)
        o = self.outline
        offsets = [(dx, dy) for dx in range(-o, o + 1) for dy in range(-o, o + 1) if (dx or dy) and dx * dx + dy * dy <= o * o + 1]
        for dx, dy in offsets:
            self.canvas.create_text(x + dx, y + dy, text=text, font=font, fill=self.outline_color, width=wrap, justify="center")
        self.canvas.create_text(x, y, text=text, font=font, fill=self.text_color, width=wrap, justify="center")
        if self.clear_after_ms:
            self._clear_job = self.win.after(self.clear_after_ms, lambda: self.canvas.delete("all"))

    def destroy(self):
        try:
            self.win.destroy()
        except Exception:
            pass
