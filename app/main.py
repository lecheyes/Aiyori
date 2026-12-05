"""Aiyori — tradutor de legendas para filmes, séries, YouTube, cursos, podcasts e animes.

Telas (barra lateral):
  1. Streaming          — ponte com a extensão do navegador (FastAPI local)
  2. Traduzir Arquivo   — legendas (.srt/.ass/.vtt) ou vídeos (.mp4/.mkv/link) → legenda no idioma escolhido
  3. Legenda ao Vivo    — áudio do PC → transcrição → tradução em janela flutuante
  4. Caderno de Estudos — palavras/expressões salvas no Modo Estudante + exportação para o Anki
  5. Configurações      — idioma do app, motor de tradução (IA ou 100% offline), chaves e glossários
Todos os textos da interface vêm de app/locales/<idioma>.json (10 idiomas).
"""
from __future__ import annotations

import os
import sys

# Sem console (Aiyori.exe --noconsole) stdout/stderr são None: redireciona ANTES de qualquer import
if sys.stdout is None:
    sys.stdout = open(os.devnull, "w", encoding="utf-8")
if sys.stderr is None:
    sys.stderr = open(os.devnull, "w", encoding="utf-8")

import queue  # noqa: E402
import re  # noqa: E402
import threading  # noqa: E402
import time  # noqa: E402
import traceback  # noqa: E402
import webbrowser  # noqa: E402
from pathlib import Path  # noqa: E402

sys.path.insert(0, str(Path(__file__).resolve().parent))

import app_paths  # noqa: E402

app_paths.setup_env()

import customtkinter as ctk  # noqa: E402
from tkinter import filedialog, messagebox  # noqa: E402

import config_manager as cm  # noqa: E402
import i18n  # noqa: E402
import support  # noqa: E402
import vocab_manager  # noqa: E402
from bridge_server import BridgeServer  # noqa: E402
from glossary_manager import GlossaryManager  # noqa: E402
from translator_engine import TranslatorEngine, write_srt  # noqa: E402
import video_subtitle_extractor as vse  # noqa: E402
import theme  # noqa: E402
from theme import (  # noqa: E402
    ACCENT, ACCENT_HOVER, BG, BORDER, CARD, DANGER, ELEVATED, ERR, MUTED, OK, ON_ACCENT, TEXT, TEXT2, WARN,
)

try:
    from tkinterdnd2 import DND_FILES, TkinterDnD

    class _BaseWindow(ctk.CTk, TkinterDnD.DnDWrapper):
        def __init__(self, *a, **kw):
            super().__init__(*a, **kw)
            try:
                self.TkdndVersion = TkinterDnD._require(self)
                self.dnd_ok = True
            except Exception:
                self.dnd_ok = False

except Exception:  # sem arrastar-e-soltar, o resto funciona
    DND_FILES = None

    class _BaseWindow(ctk.CTk):
        dnd_ok = False


# ============================================================================ identidade visual (paleta em theme.py)
FONT = theme.FALLBACK_FONT  # vira a Google Sans em App.__init__ (theme.apply)

SUB_EXTS = {".srt", ".ass", ".ssa", ".vtt"}
MEDIA_EXTS = {".mp4", ".mkv", ".avi", ".webm", ".mov", ".ts", ".m4a", ".mp3", ".wav", ".flac", ".opus"}
QUALITY_FILE = ("base", "small", "medium")   # Rápida / Equilibrada / Máxima
QUALITY_LIVE = ("tiny", "base", "small")
PROVIDER_NAMES = {"gemini": "Gemini", "groq": "Groq", "openrouter": "OpenRouter", "xai": "xAI Grok"}
KEY_LINKS = {"gemini": "aistudio.google.com/apikey", "groq": "console.groq.com/keys",
             "openrouter": "openrouter.ai/keys", "xai": "console.x.ai"}


def _use_theme(name: str) -> None:
    """Troca a paleta usada por este módulo (os widgets leem as cores ao serem criados)."""
    globals().update(theme.use(name))


def F(size: int = 13, weight: str = "normal") -> ctk.CTkFont:
    return ctk.CTkFont(family=FONT, size=size, weight=weight)


def safe_name(name: str) -> str:
    return re.sub(r'[\\/:*?"<>|]+', "_", name).strip()[:120] or "video"


def card(parent, **kw) -> ctk.CTkFrame:
    return ctk.CTkFrame(parent, fg_color=CARD, border_color=BORDER, border_width=1, corner_radius=theme.RADIUS_CARD, **kw)


def primary_button(parent, text, command, **kw) -> ctk.CTkButton:
    kw.setdefault("height", 44)
    return ctk.CTkButton(parent, text=text, command=command, fg_color=ACCENT, hover_color=ACCENT_HOVER,
                         text_color=ON_ACCENT, text_color_disabled=BORDER, corner_radius=10, font=F(15, "bold"), **kw)


def secondary_button(parent, text, command, **kw) -> ctk.CTkButton:
    kw.setdefault("height", 36)
    return ctk.CTkButton(parent, text=text, command=command, fg_color=ELEVATED, hover_color=BORDER,
                         text_color=TEXT, corner_radius=10, border_width=1, border_color=BORDER, font=F(13), **kw)


def option_menu(parent, values, **kw) -> ctk.CTkOptionMenu:
    return ctk.CTkOptionMenu(parent, values=values, fg_color=ELEVATED, button_color=ELEVATED, button_hover_color=BORDER,
                             dropdown_fg_color=CARD, dropdown_hover_color=ELEVATED, dropdown_text_color=TEXT,
                             text_color=TEXT, corner_radius=10, font=F(13), dropdown_font=F(13), **kw)


def segmented(parent, values, **kw) -> ctk.CTkSegmentedButton:
    kw.setdefault("corner_radius", 10)
    kw.setdefault("font", F(13))
    return theme.SegmentedButton(parent, values=values, **kw)


def entry(parent, **kw) -> ctk.CTkEntry:
    kw.setdefault("height", 40)
    kw.setdefault("fg_color", ELEVATED)
    return ctk.CTkEntry(parent, border_color=BORDER, text_color=TEXT, corner_radius=10, font=F(13), **kw)


def scroll(parent) -> ctk.CTkScrollableFrame:
    return ctk.CTkScrollableFrame(parent, fg_color=BG, corner_radius=0, scrollbar_button_color=ELEVATED,
                                  scrollbar_button_hover_color=BORDER)


def title(parent, text, sub=None):
    ctk.CTkLabel(parent, text=text, font=F(24, "bold"), text_color=TEXT, anchor="w").pack(fill="x", pady=(0, 2))
    if sub:
        ctk.CTkLabel(parent, text=sub, font=F(13), text_color=MUTED, anchor="w", justify="left",
                     wraplength=760).pack(fill="x", pady=(0, 16))


# ============================================================================ janela
class App(_BaseWindow):
    def __init__(self):
        global FONT
        cfg = cm.load()
        _use_theme(cfg.get("ui", {}).get("theme", theme.DEFAULT_THEME))  # antes de criar a janela: padrões e fundo no tema salvo
        FONT = theme.apply()
        super().__init__(fg_color=BG)
        self.i18n = i18n.I18n(cfg.get("ui", {}).get("language", i18n.DEFAULT_UI))
        self.t = self.i18n.t
        self.title(f"{app_paths.APP_NAME} v{app_paths.APP_VERSION}")
        self.geometry("1140x760")
        self.minsize(980, 680)
        self._set_icon()

        self._uiq: queue.Queue = queue.Queue()
        self.busy_jobs = 0
        self.glossaries = GlossaryManager(app_paths.GLOSSARY_DIR)
        self.engine = TranslatorEngine(self.glossaries, log=self.log)
        self.server = BridgeServer(self.engine, self.glossaries, self.log, on_prefs=lambda p: self.ui(self._on_ext_prefs, p))
        self._whisper_cache: dict[str, object] = {}
        self._file_stop = threading.Event()
        self._file_thread: threading.Thread | None = None
        self.rt_thread = None
        self.overlay = None
        self._log_lines: list[str] = []
        self.current = "streaming"
        self.selected_file: str | None = None

        self.grid_columnconfigure(1, weight=1)
        self.grid_rowconfigure(0, weight=1)
        self._build_ui()

        self.welcome = None
        if not cfg.get("welcome_shown"):
            self._show_welcome()

        self.protocol("WM_DELETE_WINDOW", self._on_close)
        self.after(80, self._poll_ui)
        self.after(300, self._startup)
        self.after(1500, self._refresh_status)

    # ------------------------------------------------------------------ montagem / troca de idioma
    def _build_ui(self):
        self.glossary_var = ctk.StringVar(value=self.t("glossary_none"))
        self._build_sidebar()
        self.content = ctk.CTkFrame(self, fg_color=BG, corner_radius=0)
        self.content.grid(row=0, column=1, sticky="nsew", padx=28, pady=(24, 0))
        self.content.grid_columnconfigure(0, weight=1)
        self.content.grid_rowconfigure(0, weight=1)
        self.screens = {
            "streaming": self._screen_streaming(),
            "arquivo": self._screen_file(),
            "aovivo": self._screen_live(),
            "caderno": self._screen_notebook(),
            "config": self._screen_settings(),
        }
        self._build_activity()
        self.show(self.current)

    def _rebuild_ui(self):
        """Recria toda a interface no novo idioma (servidor, motor e legenda ao vivo continuam rodando)."""
        _use_theme(cm.load().get("ui", {}).get("theme", theme.DEFAULT_THEME))  # também vale ao importar configurações
        theme.apply()
        self.configure(fg_color=BG)
        for w in list(self.winfo_children()):
            if isinstance(w, ctk.CTkToplevel) or w.winfo_class() == "Toplevel":
                continue
            w.destroy()
        self._build_ui()
        if self.rt_thread and self.rt_thread.is_alive():
            self.live_btn.configure(text=self.t("live_stop"))
            self.live_state.configure(text=self.t("live_listening"), text_color=OK)

    def _set_icon(self):
        ico = app_paths.resource_path("icone.ico")
        if ico.exists():
            try:
                self.iconbitmap(str(ico))
                # o CustomTkinter troca o ícone ~200 ms depois de criar a janela: reaplica
                self.after(300, lambda: self.iconbitmap(str(ico)))
            except Exception:
                pass

    # ------------------------------------------------------------------ infraestrutura
    def ui(self, fn, *args):
        """Agenda uma função na thread da interface (seguro a partir de qualquer thread)."""
        self._uiq.put((fn, args))

    def _poll_ui(self):
        try:
            while True:
                fn, args = self._uiq.get_nowait()
                try:
                    fn(*args)
                except Exception:
                    traceback.print_exc()
        except queue.Empty:
            pass
        self.after(60, self._poll_ui)

    def log(self, msg: str):
        line = f"{time.strftime('%H:%M:%S')}  {msg}"
        self._log_lines = (self._log_lines + [line])[-400:]

        def _append():
            try:
                self.logbox.configure(state="normal")
                self.logbox.insert("end", line + "\n")
                self.logbox.see("end")
                self.logbox.configure(state="disabled")
                low = msg.lower()
                if "[erro]" in low or "falhou" in low:
                    self.activity_dot.configure(text_color=ERR)
            except Exception:
                pass

        self.ui(_append)

    def run_bg(self, target, *args, on_error=None):
        def wrapper():
            self.busy_jobs += 1
            try:
                target(*args)
            except InterruptedError as e:
                self.log(f"⏹ {e}")
            except Exception as e:
                self.log(f"[ERRO] {e}")
                traceback.print_exc()
                if on_error:
                    self.ui(on_error, str(e))
            finally:
                self.busy_jobs -= 1

        t = threading.Thread(target=wrapper, daemon=True)
        t.start()
        return t

    def lang_names(self, with_auto: bool = False) -> list[str]:
        names = [name for _c, name in i18n.LANGUAGES]
        return ([self.t("lang_auto")] if with_auto else []) + names

    def lang_code(self, name: str) -> str:
        if name == self.t("lang_auto"):
            return "auto"
        return next((c for c, n in i18n.LANGUAGES if n == name), "en")

    def lang_name(self, code: str) -> str:
        code = i18n.norm(code)
        return self.t("lang_auto") if code == "auto" else i18n.NATIVE.get(code, code)

    def glossary_slug(self) -> str | None:
        v = self.glossary_var.get()
        return None if v == self.t("glossary_none") else v.split(" — ")[0]

    def glossary_values(self) -> list[str]:
        return [self.t("glossary_none")] + [f"{g['slug']} — {g['name']}" for g in self.glossaries.list()]

    def get_whisper(self, size: str):
        from whisper_engine import WhisperEngine

        if size not in self._whisper_cache:
            eng = WhisperEngine(size)
            eng.load(self.log)
            self._whisper_cache[size] = eng
        return self._whisper_cache[size]

    def _save_ui_pref(self, **kw):
        cm.save({"ui": kw})

    def _on_hide_native(self):
        val = bool(self.hide_native_var.get())
        cm.set_hide_native(val)  # a extensão puxa via GET /prefs (ao abrir o popup e a cada 30 s com vídeo aberto)
        self.log(self.t("hide_native") + (": ✔" if val else ": ✖"))

    def _on_student_invert(self):
        val = bool(self.student_invert_var.get())
        cm.set_pref("student_invert_subtitles", val)
        self.log(self.t("student_invert") + (": ✔" if val else ": ✖"))

    def _on_study_lang(self, name: str):
        code = "original" if name == getattr(self, "_study_original", "") else self.lang_code(name)
        cm.set_pref("study_lang", code)  # a extensão puxa via GET /prefs
        self.log(self.t("study_lang") + f": {code}")

    def _on_ext_prefs(self, prefs: dict):
        menu = getattr(self, "study_menu", None)
        if menu is not None:
            try:
                code = prefs.get("study_lang", "original")
                menu.set(self._study_original if code == "original" else self.lang_name(code))
            except Exception:
                pass
        for attr, key in (("hide_native_var", "hide_native_subtitles"), ("student_invert_var", "student_invert_subtitles")):
            var = getattr(self, attr, None)
            if var is not None:
                try:
                    var.set(bool(prefs.get(key, True)))
                except Exception:
                    pass

    # ------------------------------------------------------------------ sidebar
    def _build_sidebar(self):
        side = ctk.CTkFrame(self, fg_color=CARD, corner_radius=0, width=240, border_width=0)
        self.grid_columnconfigure(0, minsize=240)  # mantém a largura ao recriar a UI (troca de idioma)
        side.grid(row=0, column=0, rowspan=2, sticky="nsew")
        side.grid_propagate(False)
        ctk.CTkFrame(side, fg_color=BORDER, width=1, corner_radius=0).place(relx=1.0, rely=0, relheight=1, anchor="ne")

        brand = ctk.CTkFrame(side, fg_color="transparent")
        brand.pack(fill="x", padx=18, pady=(22, 6))
        logo = self._load_logo(44)
        if logo:
            ctk.CTkLabel(brand, image=logo, text="").pack(side="left")
        ctk.CTkLabel(brand, text=app_paths.APP_NAME, font=F(24, "bold"), text_color=TEXT).pack(side="left", padx=(10, 0))

        self.status_pill = ctk.CTkLabel(side, text="●  " + self.t("status_starting"), font=F(12, "bold"), text_color=WARN,
                                        fg_color=ELEVATED, corner_radius=12, height=28, anchor="w", padx=12)
        self.status_pill.pack(fill="x", padx=18, pady=(8, 22))

        self.nav = {}
        for key, icon in (("streaming", "📺"), ("arquivo", "📁"), ("aovivo", "🎙"), ("caderno", "📒"), ("config", "⚙")):
            b = ctk.CTkButton(side, text=f"{icon}   {self.t('nav_' + key)}", anchor="w", height=42, corner_radius=10,
                              font=F(14), fg_color="transparent", hover_color=ELEVATED, text_color=TEXT2,
                              command=lambda k=key: self.show(k))
            b.pack(fill="x", padx=12, pady=3)
            self.nav[key] = b

        foot = ctk.CTkFrame(side, fg_color="transparent")
        foot.pack(side="bottom", fill="x", padx=14, pady=14)
        self.engine_label = ctk.CTkLabel(foot, text="", font=F(11), text_color=MUTED, anchor="w", justify="left",
                                         wraplength=205)
        self.engine_label.pack(fill="x", padx=4)

    def _load_logo(self, size: int):
        try:
            from PIL import Image

            img = Image.open(app_paths.resource_path("logo.png"))
            return ctk.CTkImage(light_image=img, dark_image=img, size=(size, size))
        except Exception:
            return None

    def show(self, key: str):
        self.current = key
        for k, frame in self.screens.items():
            frame.grid_forget()
            self.nav[k].configure(fg_color="transparent", text_color=TEXT2, font=F(14), hover_color=ELEVATED)
        self.screens[key].grid(row=0, column=0, sticky="nsew")
        self.nav[key].configure(fg_color=ACCENT, hover_color=ACCENT_HOVER, text_color=ON_ACCENT, font=F(14, "bold"))
        if key == "caderno":
            self._render_notebook()

    def _set_pill(self, text: str, color: str):
        self.status_pill.configure(text=f"●  {text}", text_color=color)

    def _refresh_status(self):
        try:
            if self.busy_jobs > 0 or (self.rt_thread and self.rt_thread.is_alive()):
                self._set_pill(self.t("status_processing"), WARN)
            elif self.server.running:
                self._set_pill(self.t("status_ready"), OK)
            else:
                self._set_pill(self.t("status_disconnected"), ERR)
            self._update_bridge_card()
            self.engine_label.configure(text=self.t("engine_label", engine=self.engine.llm_status()))
        except Exception:
            pass
        self.after(1500, self._refresh_status)

    # ------------------------------------------------------------------ painel de atividade (rodapé)
    def _build_activity(self):
        bar = ctk.CTkFrame(self, fg_color=BG, corner_radius=0)
        bar.grid(row=1, column=1, sticky="ew", padx=28, pady=(8, 14))
        head = ctk.CTkFrame(bar, fg_color="transparent")
        head.pack(fill="x")
        self.activity_dot = ctk.CTkLabel(head, text="●", font=F(12), text_color=MUTED)
        self.activity_dot.pack(side="left")
        self.activity_btn = ctk.CTkButton(head, text=self.t("activity") + "  ▾", font=F(12), fg_color="transparent",
                                          hover_color=ELEVATED, text_color=MUTED, width=90, height=24,
                                          command=self._toggle_activity)
        self.activity_btn.pack(side="left", padx=4)
        self.support_pill = None
        if support.has_content(support.load()):  # discreto, no canto direito; só com links configurados
            self.support_pill = ctk.CTkButton(head, text="♥  " + self.t("support_pill"), width=90, height=26, corner_radius=13,
                                              font=F(12), fg_color="transparent", hover_color=ELEVATED, text_color=MUTED,
                                              border_width=1, border_color=BORDER, command=self.open_support)
            self.support_pill.pack(side="right")
        self.logbox = ctk.CTkTextbox(bar, height=110, font=ctk.CTkFont(family="Consolas", size=11), fg_color=CARD,
                                     border_color=BORDER, border_width=1, corner_radius=10, text_color=MUTED)
        if self._log_lines:
            self.logbox.insert("end", "\n".join(self._log_lines) + "\n")
        self.logbox.configure(state="disabled")
        self._activity_open = False

    def _toggle_activity(self):
        self._activity_open = not self._activity_open
        if self._activity_open:
            self.logbox.pack(fill="x", pady=(6, 0))
            self.logbox.see("end")
            self.activity_btn.configure(text=self.t("activity") + "  ▴")
            self.activity_dot.configure(text_color=MUTED)
        else:
            self.logbox.pack_forget()
            self.activity_btn.configure(text=self.t("activity") + "  ▾")

    # ------------------------------------------------------------------ contagem de traduções
    def _count_translation(self, _where):
        """Soma 1 vídeo/arquivo traduzido (sem banners: o apoio fica no rodapé e em Configurações)."""
        n = int(cm.load().get("stats", {}).get("translated", 0)) + 1
        cm.save({"stats": {"translated": n}})

    # ================================================================== Boas-vindas (primeira abertura)
    def _show_welcome(self, seconds: float = 3.5):
        """Tela limpa sobre a janela: avança sozinha em `seconds` (pausa com o mouse no cartão de apoio)."""
        cover = ctk.CTkFrame(self, fg_color=BG, corner_radius=0)
        cover.place(relx=0, rely=0, relwidth=1, relheight=1)
        self.welcome = cover
        box = ctk.CTkFrame(cover, fg_color="transparent")
        box.place(relx=0.5, rely=0.5, anchor="center")

        logo = self._load_logo(112)
        if logo:
            ctk.CTkLabel(box, image=logo, text="").pack()
        ctk.CTkLabel(box, text=app_paths.APP_NAME, font=F(34, "bold"), text_color=TEXT).pack(pady=(12, 0))
        ctk.CTkLabel(box, text=f"v{app_paths.APP_VERSION}", font=F(12), text_color=MUTED).pack()
        ctk.CTkLabel(box, text=self.t("welcome_msg"), font=F(14), text_color=MUTED, wraplength=520,
                     justify="center").pack(pady=(4, 22))

        self.welcome_support = None
        cfg = support.load()
        if support.has_content(cfg):
            sc = card(box)
            sc.pack(fill="x", pady=(0, 22))
            ctk.CTkLabel(sc, text="♥  " + self.t("welcome_support"), font=F(14, "bold"), text_color=TEXT).pack(padx=22, pady=(14, 2))
            ctk.CTkLabel(sc, text=self.t("support_text"), font=F(12), text_color=MUTED, wraplength=440,
                         justify="center").pack(padx=22)
            secondary_button(sc, self.t("support_pill"), lambda: self._open_support_link(cfg), width=160,
                             height=32).pack(pady=(10, 16))
            self.welcome_support = sc

        self.welcome_progress = ctk.CTkProgressBar(box, width=360, height=6, progress_color=ACCENT, fg_color=BORDER)
        self.welcome_progress.set(0)
        self.welcome_progress.pack()
        primary_button(box, self.t("welcome_continue"), self._finish_welcome, width=220, height=42).pack(pady=(18, 0))

        self._welcome_left = self._welcome_total = float(seconds)
        self._welcome_last = time.monotonic()
        self._welcome_job = self.after(40, self._tick_welcome)

    def _pointer_over(self, widget) -> bool:
        if widget is None:
            return False
        try:
            found = self.winfo_containing(*self.winfo_pointerxy())
        except Exception:  # noqa: BLE001 - ponteiro sobre menu nativo
            return False
        while found is not None:
            if found is widget:
                return True
            found = found.master
        return False

    def _tick_welcome(self):
        if self.welcome is None or not self.welcome.winfo_exists():
            return
        now = time.monotonic()
        if not self._pointer_over(self.welcome_support):
            self._welcome_left -= now - self._welcome_last
        self._welcome_last = now
        self.welcome_progress.set(min(1.0, 1 - self._welcome_left / self._welcome_total))
        if self._welcome_left <= 0:
            self._finish_welcome()
        else:
            self._welcome_job = self.after(40, self._tick_welcome)

    def _finish_welcome(self):
        if self.welcome is None:
            return
        try:
            self.after_cancel(self._welcome_job)
        except Exception:  # noqa: BLE001
            pass
        cover, self.welcome = self.welcome, None
        cover.destroy()
        cm.save({"welcome_shown": True})

    def _open_support_link(self, cfg: dict):
        """Abre o link de apoio no navegador padrão; só com Pix configurado, mostra o modal com a chave."""
        pt = self.i18n.lang == "pt-BR"
        order = ("link_apoio_br", "link_apoio_global") if pt else ("link_apoio_global", "link_apoio_br")
        if pt and cfg.get("pix_chave") and not support.safe_https(cfg.get("link_apoio_br", "")):
            self.open_support()
            return
        url = next((u for u in (support.safe_https(cfg.get(k, "")) for k in (*order, "link_github")) if u), "")
        if url:
            support.open_https(url)
        else:
            self.open_support()

    # ================================================================== Tela 1 — Streaming
    def _screen_streaming(self):
        f = scroll(self.content)
        title(f, self.t("stream_title"), self.t("stream_sub"))

        c = card(f)
        c.pack(fill="x", pady=(0, 14))
        row = ctk.CTkFrame(c, fg_color="transparent")
        row.pack(fill="x", padx=20, pady=(18, 6))
        self.bridge_dot = ctk.CTkLabel(row, text="●", font=F(26), text_color=WARN)
        self.bridge_dot.pack(side="left")
        txt = ctk.CTkFrame(row, fg_color="transparent")
        txt.pack(side="left", padx=12)
        self.bridge_title = ctk.CTkLabel(txt, text=self.t("bridge_connecting"), font=F(17, "bold"), text_color=TEXT, anchor="w")
        self.bridge_title.pack(fill="x")
        self.bridge_sub = ctk.CTkLabel(txt, text="", font=F(12), text_color=MUTED, anchor="w")
        self.bridge_sub.pack(fill="x")
        secondary_button(row, self.t("reconnect"), self.restart_server, width=130).pack(side="right")

        badges = ctk.CTkFrame(c, fg_color="transparent")
        badges.pack(fill="x", padx=20, pady=(8, 18))
        ctk.CTkLabel(badges, text=self.t("works_on"), font=F(12), text_color=MUTED).pack(side="left", padx=(0, 8))
        for name in ("YouTube", "Netflix", "Prime Video", "Crunchyroll", self.t("html5_players")):
            ctk.CTkLabel(badges, text=name, font=F(12, "bold"), text_color=TEXT, fg_color=ELEVATED,
                         corner_radius=12, height=28, padx=12).pack(side="left", padx=3)

        ctk.CTkLabel(f, text=self.t("how_to_use"), font=F(15, "bold"), text_color=TEXT, anchor="w").pack(fill="x", pady=(10, 8))
        steps = ctk.CTkFrame(f, fg_color="transparent")
        steps.pack(fill="x")
        for i in range(3):
            steps.grid_columnconfigure(i, weight=1, uniform="s")
            s = card(steps)
            s.grid(row=0, column=i, sticky="nsew", padx=(0 if i == 0 else 6, 0 if i == 2 else 6))
            ctk.CTkLabel(s, text=str(i + 1), font=F(26, "bold"), text_color=ACCENT, anchor="w").pack(fill="x", padx=18, pady=(16, 0))
            ctk.CTkLabel(s, text=self.t(f"step{i + 1}_title"), font=F(14, "bold"), text_color=TEXT, anchor="w",
                         justify="left", wraplength=230).pack(fill="x", padx=18)
            ctk.CTkLabel(s, text=self.t(f"step{i + 1}_body"), font=F(12), text_color=MUTED, anchor="w", justify="left",
                         wraplength=230).pack(fill="x", padx=18, pady=(4, 16))

        st = card(f)
        st.pack(fill="x", pady=(14, 0))
        ctk.CTkLabel(st, text="🎓  " + self.t("student_title"), font=F(14, "bold"), text_color=TEXT, anchor="w").pack(fill="x", padx=18, pady=(14, 2))
        ctk.CTkLabel(st, text=self.t("student_body"), font=F(12), text_color=MUTED, anchor="w", justify="left",
                     wraplength=720).pack(fill="x", padx=18, pady=(0, 14))

        tip = card(f)
        tip.pack(fill="x", pady=(14, 0))
        ctk.CTkLabel(tip, text="💡  " + self.t("stream_tip"), font=F(12), text_color=MUTED, anchor="w", justify="left",
                     wraplength=720).pack(fill="x", padx=18, pady=14)
        return f

    def _update_bridge_card(self):
        if self.server.running:
            self.bridge_dot.configure(text_color=OK)
            self.bridge_title.configure(text=self.t("bridge_on"))
            self.bridge_sub.configure(text=self.t("bridge_on_sub", port=self.server.port))
        else:
            self.bridge_dot.configure(text_color=ERR)
            self.bridge_title.configure(text=self.t("bridge_off"))
            self.bridge_sub.configure(text=self.t("bridge_off_sub"))

    def restart_server(self):
        if self.server.running:
            self.server.stop()
        self.server.start()

    # ================================================================== Tela 2 — Traduzir Arquivo
    def _screen_file(self):
        f = scroll(self.content)
        ui = cm.load().get("ui", {})
        tgt_name = self.lang_name(ui.get("target_language", "pt-BR"))
        self.file_title_sub = title(f, self.t("file_title"), self.t("file_sub", lang=tgt_name))
        self.file_screen = f

        drop = ctk.CTkFrame(f, fg_color=CARD, border_color=ACCENT, border_width=2, corner_radius=14, height=190)
        drop.pack(fill="x", pady=(0, 14))
        drop.pack_propagate(False)
        inner = ctk.CTkFrame(drop, fg_color="transparent")
        inner.place(relx=0.5, rely=0.5, anchor="center")
        ctk.CTkLabel(inner, text="⬆", font=F(30), text_color=ACCENT).pack()
        dnd = getattr(self, "dnd_ok", False)
        self.file_label = ctk.CTkLabel(inner, text=self.t("drop_here") if dnd else self.t("choose_file_hint"),
                                       font=F(16, "bold"), text_color=TEXT)
        if self.selected_file:
            self.file_label.configure(text="📄  " + Path(self.selected_file).name)
        self.file_label.pack(pady=(2, 2))
        ctk.CTkLabel(inner, text=self.t("drop_formats"), font=F(12), text_color=MUTED).pack()
        secondary_button(inner, self.t("choose_file"), self.pick_file, width=170).pack(pady=(10, 0))
        if dnd and DND_FILES:
            for w in (drop, inner, self.file_label):
                try:
                    w.drop_target_register(DND_FILES)
                    w.dnd_bind("<<Drop>>", self._on_drop)
                except Exception:
                    pass
        for w in (drop, inner):
            w.bind("<Button-1>", lambda _e: self.pick_file())

        self.link_entry = entry(f, placeholder_text=self.t("paste_link"))
        self.link_entry.pack(fill="x", pady=(0, 14))

        opts = card(f)
        opts.pack(fill="x", pady=(0, 14))
        grid = ctk.CTkFrame(opts, fg_color="transparent")
        grid.pack(fill="x", padx=20, pady=16)
        for i in range(2):
            grid.grid_columnconfigure(i, weight=1, uniform="o")

        def field(r, c, label, factory):
            box = ctk.CTkFrame(grid, fg_color="transparent")
            box.grid(row=r, column=c, sticky="ew", padx=(0 if c == 0 else 10, 0 if c == 1 else 10), pady=6)
            ctk.CTkLabel(box, text=label, font=F(12), text_color=MUTED, anchor="w").pack(fill="x")
            w = factory(box)
            w.pack(fill="x", pady=(4, 0))
            return w

        self.file_src = field(0, 0, self.t("source_lang"), lambda p: option_menu(p, self.lang_names(with_auto=True)))
        self.file_src.set(self.lang_name(ui.get("source_language", "en")))
        self.file_tgt = field(0, 1, self.t("target_lang"),
                              lambda p: option_menu(p, self.lang_names(), command=self._on_target_change))
        self.file_tgt.set(tgt_name)
        self._quality_labels = [self.t("q_fast"), self.t("q_balanced"), self.t("q_max")]
        self.file_quality = field(1, 0, self.t("quality_file"), lambda p: segmented(p, self._quality_labels))
        self.file_quality.set(self._quality_labels[1])
        self.file_glossary = field(1, 1, self.t("glossary_label"),
                                   lambda p: option_menu(p, self.glossary_values(), variable=self.glossary_var))
        secondary_button(self.file_glossary.master, self.t("obra_btn"), self.open_obra_dialog, height=30).pack(fill="x", pady=(6, 0))

        self.file_go = primary_button(f, self.t("translate_now"), self.start_file_job, height=52)
        self.file_go.pack(fill="x", pady=(2, 12))
        self.file_btn_cancel = secondary_button(f, self.t("cancel"), self._file_stop.set)

        prog = card(f)
        prog.pack(fill="x")
        self.file_prog_card = prog
        self.file_progress = ctk.CTkProgressBar(prog, progress_color=ACCENT, fg_color=BORDER, height=10, corner_radius=6)
        self.file_progress.set(0)
        self.file_progress.pack(fill="x", padx=20, pady=(18, 8))
        row = ctk.CTkFrame(prog, fg_color="transparent")
        row.pack(fill="x", padx=20, pady=(0, 14))
        self.file_step = ctk.CTkLabel(row, text=self.t("ready_to_start"), font=F(13), text_color=TEXT, anchor="w")
        self.file_step.pack(side="left")
        self.file_eta = ctk.CTkLabel(row, text="", font=F(12), text_color=MUTED)
        self.file_eta.pack(side="left", padx=12)
        secondary_button(row, self.t("open_results"), lambda: os.startfile(app_paths.CACHE_DIR), width=200).pack(side="right")
        return f

    def _on_target_change(self, name: str):
        code = self.lang_code(name)
        self._save_ui_pref(target_language=code)

    def pick_file(self):
        f = filedialog.askopenfilename(
            title=self.t("choose_file"),
            filetypes=[(self.t("subs_and_videos"), "*.srt *.ass *.ssa *.vtt *.mp4 *.mkv *.avi *.webm *.mov *.m4a *.mp3 *.wav"),
                       (self.t("all_files"), "*.*")],
        )
        if f:
            self._select_file(f)

    def _on_drop(self, event):
        files = list(self.tk.splitlist(event.data))
        if files:
            self._select_file(files[0])

    def _select_file(self, path: str):
        self.selected_file = path
        self.link_entry.delete(0, "end")
        self.file_label.configure(text="📄  " + Path(path).name)
        self.file_step.configure(text=self.t("file_ready"), text_color=TEXT)

    def _file_status(self, p: float, step: str, started: float):
        p = max(0.0, min(1.0, p))
        eta = ""
        elapsed = time.time() - started
        if 0.05 < p < 0.99 and elapsed > 4:
            remaining = int(elapsed / p * (1 - p))
            eta = self.t("eta_min", m=remaining // 60, s=remaining % 60) if remaining >= 60 else self.t("eta_sec", s=remaining)
        self.ui(self.file_progress.set, p)
        self.ui(lambda: (self.file_step.configure(text=step, text_color=TEXT), self.file_eta.configure(text=eta)))

    def start_file_job(self):
        if self._file_thread and self._file_thread.is_alive():
            self.file_step.configure(text=self.t("already_running"), text_color=WARN)
            return
        link = self.link_entry.get().strip()
        src = link or self.selected_file
        if not src:
            self.file_step.configure(text=self.t("choose_first"), text_color=WARN)
            return
        self._file_stop.clear()
        q = self.file_quality.get()
        params = dict(src=src, lang=self.lang_code(self.file_src.get()), tgt=self.lang_code(self.file_tgt.get()),
                      model=QUALITY_FILE[self._quality_labels.index(q)] if q in self._quality_labels else "small",
                      slug=self.glossary_slug())
        self._save_ui_pref(source_language=params["lang"], target_language=params["tgt"])
        self.file_btn_cancel.pack(fill="x", pady=(0, 12), before=self.file_prog_card)
        self.file_progress.set(0)
        self._file_thread = self.run_bg(self._file_job, params, on_error=self._file_failed)

    def _file_failed(self, err: str):
        self.file_step.configure(text=self.t("failed", err=err[:120]), text_color=ERR)
        self.file_eta.configure(text="")
        self.file_btn_cancel.pack_forget()

    def _file_job(self, prm: dict):
        started = time.time()
        stop = self._file_stop.is_set
        src = prm["src"]
        lang = "en" if prm["lang"] == "auto" else prm["lang"]
        tgt = prm["tgt"]
        try:
            # ---------- legenda: tradução direta
            if not re.match(r"^https?://", src, re.I) and Path(src).suffix.lower() in SUB_EXTS:
                self._file_status(0.02, self.t("step_reading"), started)
                out = self.engine.translate_subtitle_file(
                    src, lang, tgt, prm["slug"],
                    progress=lambda p, _m: self._file_status(0.05 + p * 0.95, self.t("step_translating"), started),
                )
                self._file_done(out, started)
                return

            # ---------- vídeo com faixas de legenda embutidas: extrair → traduzir (opcional: Modo Estudante / .mkv)
            if not re.match(r"^https?://", src, re.I) and Path(src).suffix.lower() in vse.VIDEO_EXTS:
                if self._video_tracks_job(Path(src), prm, started, stop):
                    return

            # ---------- vídeo/áudio ou link: extrair áudio → transcrever → traduzir
            from whisper_engine import download_audio, extract_audio

            if re.match(r"^https?://", src, re.I):
                self._file_status(0.01, self.t("step_downloading"), started)
                media, name = download_audio(src, progress=lambda p, _m: self._file_status(p * 0.1, self.t("step_downloading"), started))
            else:
                media = Path(src)
                if not media.exists():
                    raise FileNotFoundError(self.t("not_found", path=media))
                name = media.stem
            if stop():
                raise InterruptedError(self.t("canceled"))
            self._file_status(0.1, self.t("step_audio"), started)
            wav = extract_audio(media)
            self._file_status(0.12, self.t("step_loading_model"), started)
            whisper = self.get_whisper(prm["model"])
            language = None if prm["lang"] == "auto" else i18n.argos_code(prm["lang"])
            # fala que não está em inglês → o Whisper traduz direto para inglês (mais qualidade), depois IA/Argos
            task = "translate" if language not in ("en", None) and i18n.norm(tgt) != i18n.norm(prm["lang"]) else "transcribe"
            segs, text_lang = whisper.transcribe_file(
                wav, language=language, task=task, should_stop=stop,
                progress=lambda p, _m: self._file_status(0.12 + p * 0.68, self.t("step_transcribing"), started),
            )
            if not segs:
                raise RuntimeError(self.t("no_speech"))
            base = safe_name(name)
            write_srt(segs, app_paths.CACHE_DIR / f"{base}.{text_lang}.original.srt")
            if i18n.norm(text_lang) != i18n.norm(tgt):
                texts = self.engine.translate_lines(
                    [s.text for s in segs], text_lang, tgt, prm["slug"], should_stop=stop,
                    progress=lambda p, _m: self._file_status(0.8 + p * 0.2, self.t("step_translating"), started),
                )
                for s, t in zip(segs, texts):
                    s.text = t
            out = write_srt(segs, app_paths.CACHE_DIR / f"{base}.{tgt}.srt")
            try:
                if wav.parent == app_paths.TMP_DIR:
                    wav.unlink(missing_ok=True)
            except Exception:
                pass
            self._file_done(out, started)
        finally:
            self.ui(self.file_btn_cancel.pack_forget)

    def _ui_wait(self, fn):
        """Roda `fn(done)` na thread da UI e espera `done(valor)` (None se o trabalho for cancelado)."""
        box, ev = {}, threading.Event()

        def done(value=None):
            box["v"] = value
            ev.set()

        self.ui(fn, done)
        while not ev.wait(0.2):
            if self._file_stop.is_set():
                return None
        return box.get("v")

    def _video_tracks_job(self, video: Path, prm: dict, started: float, stop) -> bool:
        """True = tratado aqui; False = seguir para a transcrição com o Whisper."""
        if not video.exists():
            raise FileNotFoundError(self.t("not_found", path=video))
        self._file_status(0.01, self.t("vt_step_probe"), started)
        try:
            media = vse.probe_media(video)
        except Exception as e:  # noqa: BLE001 - vídeo estranho: segue pelo Whisper
            self.log(self.t("vt_probe_failed", err=str(e)[:160]))
            return False
        text, bitmap = vse.split_tracks(media.subtitles)
        ctx = self._video_context(prm)
        opts = self._ui_wait(lambda done: self._ask_video_track(video.name, text, bitmap, done,
                                                                 audio=media.audio, context=ctx))
        if not opts:
            raise InterruptedError(self.t("canceled"))
        if opts.get("whisper"):
            return False
        steps = {"extract": self.t("vt_step_extract"), "remux": self.t("vt_step_remux")}
        kw = dict(student=opts["student"], student_format=opts["format"], original_on_top=opts["orig_top"],
                  out_dir=video.parent if opts["beside"] else app_paths.CACHE_DIR, remux=opts["remux"],
                  should_stop=stop,
                  progress=lambda p, m: self._file_status(p, steps.get(m, self.t("step_translating")), started))
        if opts.get("external"):
            res = self.engine.translate_external_subtitle(video, opts["external"], prm["lang"], prm["tgt"],
                                                          prm["slug"], **kw)
        else:
            res = self.engine.translate_video_track(video, opts["track"], prm["lang"], prm["tgt"], prm["slug"], **kw)
            if opts["export"]:
                self.log(self.t("saved_to", path=res["original"]))
        if res.get("mkv"):
            self.log(self.t("saved_to", path=res["mkv"]))
        self._file_done(res["subtitle"], started)
        if opts["player"]:
            self._open_study_player(video, res["cues"], res.get("source") or prm["lang"], prm["tgt"],
                                    audio_index=opts.get("audio"))
        return True

    def _video_context(self, prm: dict) -> str:
        """`Origem → Destino · Motor` (o diálogo é modal: o usuário não vê a tela de trás)."""
        src = self.t("lang_auto") if prm["lang"] == "auto" else self.lang_name(prm["lang"])
        prov = (cm.load().get("llm") or {}).get("provider", "offline")
        engine = (self.t("vt_engine_offline") if prov == "offline"
                  else self.t("vt_engine_ai", name=PROVIDER_NAMES.get(prov, prov)))
        return self.t("vt_context", src=src, tgt=self.lang_name(prm["tgt"]), engine=engine)

    def _open_study_player(self, video: Path, cues: list, source: str, target: str,
                           audio_index: int | None = None) -> None:
        """Garante a ponte local, cria a sessão do Player Web Local de Estudo e abre no navegador padrão."""
        import local_player

        if not self.server.running and not self.server.start():
            self.log(self.t("vt_player_failed"))
            return
        sess = local_player.REGISTRY.create(video, cues, source, target, title=video.stem,
                                            audio_stream_index=audio_index)
        url = f"http://127.0.0.1:{self.server.port}/player/{sess.sid}"
        self.log(self.t("vt_player_opened", url=url))
        webbrowser.open(url)

    def _ask_video_track(self, name: str, tracks: list, bitmap: list, done, audio: list | None = None,
                         context: str = ""):
        """Diálogo de vídeo: 1 · Origem (legenda embutida/externa, áudio) → 2 · O que fazer (Player / exportar)
        → CTA dinâmico. Revelação progressiva: subopções só aparecem com a opção-pai ligada."""
        import types

        audio = audio or []
        width = 560
        win = ctk.CTkToplevel(self, fg_color=BG)
        win.title(self.t("vt_dialog_title"))
        win.resizable(False, False)
        win.transient(self)
        win.after(200, win.grab_set)
        ico = app_paths.resource_path("icone.ico")
        if ico.exists():
            win.after(250, lambda: win.iconbitmap(str(ico)))
        ui_cfg = cm.load().get("ui") or {}
        words = {"default": self.t("vt_default"), "forced": self.t("vt_forced"), "unknown": self.t("vt_lang_unknown")}
        state = {"external": None, "last": None, "placed": False}

        def finish(value):
            try:
                win.grab_release()
                win.destroy()
            finally:
                done(value)

        win.protocol("WM_DELETE_WINDOW", lambda: finish(None))

        # ---- cabeçalho: arquivo + Origem → Destino · Motor (sem título repetido no corpo)
        head = ctk.CTkFrame(win, fg_color="transparent")
        head.pack(fill="x", padx=20, pady=(16, 10))
        ctk.CTkLabel(head, text=name, font=F(15, "bold"), text_color=TEXT, anchor="w", justify="left",
                     wraplength=width - 40).pack(fill="x")
        if context:
            ctk.CTkLabel(head, text=context, font=F(12), text_color=MUTED, anchor="w").pack(fill="x", pady=(2, 0))

        # ---- ações presas na base (nunca são cortadas quando a janela encolhe)
        actions = ctk.CTkFrame(win, fg_color="transparent")
        actions.pack(side="bottom", fill="x", padx=20, pady=(4, 14))
        cta = primary_button(actions, "", lambda: go())
        cta.pack(fill="x")
        warn = ctk.CTkLabel(actions, text="", font=F(11), text_color=WARN)
        ctk.CTkButton(actions, text=self.t("vt_whisper_link"), command=lambda: finish({"whisper": True}),
                      fg_color="transparent", hover_color=ELEVATED, text_color=MUTED, font=F(12),
                      height=28).pack(pady=(6, 0))

        def section(key: str) -> ctk.CTkFrame:
            c = card(win)
            c.pack(fill="x", padx=20, pady=(0, 10))
            ctk.CTkLabel(c, text=self.t(key), font=F(12, "bold"), text_color=TEXT2, anchor="w").pack(
                fill="x", padx=14, pady=(10, 4))
            inner = ctk.CTkFrame(c, fg_color="transparent")
            inner.pack(fill="x", padx=14, pady=(0, 12))
            return inner

        def small(parent, key: str, **kw):
            ctk.CTkLabel(parent, text=self.t(key, **kw), font=F(12), text_color=MUTED, anchor="w").pack(fill="x")

        def sw(parent, value: bool, text: str, strong: bool = False) -> ctk.BooleanVar:
            var = ctk.BooleanVar(value=bool(value))
            row = ctk.CTkFrame(parent, fg_color="transparent")
            row.pack(fill="x", pady=3)
            ctk.CTkLabel(row, text=text, font=F(13, "bold" if strong else "normal"), text_color=TEXT, anchor="w",
                         justify="left", wraplength=width - 150).pack(side="left")
            ctk.CTkSwitch(row, text="", variable=var, command=lambda: refresh(), progress_color=ACCENT,
                          button_color=TEXT, button_hover_color=TEXT2, fg_color=BORDER, switch_width=46,
                          switch_height=22, width=60).pack(side="right")
            return var

        # ---- 1 · Origem
        src_box = section("vt_sec_source")
        n = len(tracks)
        found = self.t("vt_found_none") if n == 0 else self.t("vt_found_one") if n == 1 else self.t("vt_found_many", n=n)
        ctk.CTkLabel(src_box, text=found, font=F(12), text_color=TEXT2, anchor="w").pack(fill="x")
        if bitmap:
            note = self.t("vt_bitmap_note_one") if len(bitmap) == 1 else self.t("vt_bitmap_note", n=len(bitmap))
            ctk.CTkLabel(src_box, text=note, font=F(11), text_color=WARN,
                         anchor="w", justify="left", wraplength=width - 70).pack(fill="x", pady=(2, 0))
        labels = [t.label(words=words) for t in tracks]
        ext_opt = "📄 " + self.t("vt_external_option")
        ctk.CTkLabel(src_box, text=self.t("vt_track"), font=F(12), text_color=MUTED, anchor="w").pack(
            fill="x", pady=(8, 0))
        sub_menu = option_menu(src_box, labels + [ext_opt], command=lambda c: on_sub(c), dynamic_resizing=False)
        default = next((t for t in tracks if t.default), tracks[0]) if tracks else None
        sub_menu.set(labels[tracks.index(default)] if default else self.t("vt_no_sub_selected"))
        sub_menu.pack(fill="x", pady=(2, 0))
        state["last"] = sub_menu.get()

        def set_external(path: str | None):
            if path:
                state["external"] = path
                shown = "📄 " + Path(path).name
                sub_menu.configure(values=labels + [shown, ext_opt])
                sub_menu.set(shown)
            else:
                sub_menu.set(state["last"])
            state["last"] = sub_menu.get()
            refresh()

        def on_sub(choice: str):
            if choice == ext_opt:
                path = filedialog.askopenfilename(parent=win, title=self.t("vt_external_option"),
                                                  filetypes=[(self.t("vt_external_types"), "*.srt *.ass *.ssa *.vtt"),
                                                             (self.t("all_files"), "*.*")])
                set_external(path or None)
                return
            state["last"] = choice
            refresh()

        audio_labels = [a.label(words=words) for a in audio]
        audio_menu = None
        if len(audio) >= 2:   # só faz sentido escolher com 2+ faixas
            ctk.CTkLabel(src_box, text=self.t("vt_audio"), font=F(12), text_color=MUTED, anchor="w").pack(
                fill="x", pady=(8, 0))
            audio_menu = option_menu(src_box, audio_labels, dynamic_resizing=False)
            adef = next((a for a in audio if a.default), audio[0])
            audio_menu.set(audio_labels[audio.index(adef)])
            audio_menu.pack(fill="x", pady=(2, 0))

        # ---- 2 · O que você quer fazer?
        act = section("vt_sec_action")
        player = sw(act, ui_cfg.get("video_open_player", True), self.t("vt_open_player"), strong=True)
        export = sw(act, ui_cfg.get("video_export", False), self.t("vt_export"), strong=True)
        export_box = ctk.CTkFrame(act, fg_color="transparent")
        beside = sw(export_box, True, self.t("vt_save_beside"))
        remux = sw(export_box, False, self.t("vt_remux"))
        student = sw(export_box, False, self.t("vt_student_export"))
        student_box = ctk.CTkFrame(export_box, fg_color="transparent")
        order_vals = [self.t("vt_tr_top"), self.t("vt_orig_top")]
        order = segmented(student_box, order_vals)
        order.set(order_vals[0])
        order.pack(fill="x", pady=(2, 4))
        fmt = segmented(student_box, [".ass", ".srt"])
        fmt.set(".ass")
        fmt.pack(fill="x")

        def has_source() -> bool:
            cur = sub_menu.get()
            return cur in labels or (bool(state["external"]) and cur == "📄 " + Path(state["external"]).name)

        def fit():
            win.update_idletasks()
            scale = ctk.ScalingTracker.get_window_scaling(win)
            h = min(win.winfo_reqheight(), int(win.winfo_screenheight() * 0.88)) / scale
            if state["placed"]:
                win.geometry(f"{width}x{int(h)}")
                return
            state["placed"] = True
            x = self.winfo_rootx() + max(0, (self.winfo_width() - int(width * scale)) // 2)
            y = self.winfo_rooty() + max(0, (self.winfo_height() - int(h * scale)) // 2)
            win.geometry(f"{width}x{int(h)}+{x}+{max(0, y)}")

        def refresh():
            if export.get():
                export_box.pack(fill="x", padx=(18, 0), pady=(0, 2))
            else:
                export_box.pack_forget()
            if student.get():
                student_box.pack(fill="x", padx=(18, 0), pady=(2, 4))
            else:
                student_box.pack_forget()
            p, e = player.get(), export.get()
            key = "vt_cta_both" if p and e else "vt_cta_player" if p else "vt_cta_save"
            ok_src, ok_dest = has_source(), p or e
            enabled = ok_src and ok_dest
            cta.configure(text=self.t(key), state="normal" if enabled else "disabled",
                          fg_color=ACCENT if enabled else ELEVATED)
            msg = "" if ok_src and ok_dest else self.t("vt_need_source") if not ok_src else self.t("vt_need_dest")
            if msg:
                warn.configure(text=msg)
                warn.pack(after=cta, pady=(4, 0))
            else:
                warn.pack_forget()
            fit()

        def go():
            if cta.cget("state") == "disabled":
                return
            cur = sub_menu.get()
            track = tracks[labels.index(cur)] if cur in labels else None
            audio_idx = audio[audio_labels.index(audio_menu.get())].index if audio_menu else None
            e = export.get()
            self._save_ui_pref(video_open_player=player.get(), video_export=e)
            finish(dict(track=track, external=None if track else state["external"], audio=audio_idx,
                        player=player.get(), export=e, beside=e and beside.get(), remux=e and remux.get(),
                        student=e and student.get(), orig_top=order.get() == order_vals[1],
                        format=fmt.get().lstrip(".")))

        win._vt = types.SimpleNamespace(refresh=refresh, go=go, set_external=set_external, player=player,
                                        export=export, student=student, beside=beside, remux=remux,
                                        export_box=export_box, student_box=student_box, audio_menu=audio_menu,
                                        sub_menu=sub_menu, cta=cta, warn=warn, labels=labels, order=order, fmt=fmt)
        refresh()
        return win

    def _file_done(self, out: Path, started: float):
        secs = int(time.time() - started)
        took = self.t("took_min", m=secs // 60, s=secs % 60) if secs >= 60 else self.t("took_sec", s=secs)
        self.ui(self.file_progress.set, 1.0)
        self.ui(lambda: (self.file_step.configure(text="✔  " + self.t("done", name=out.name), text_color=OK),
                         self.file_eta.configure(text=took)))
        self.log(self.t("saved_to", path=out))
        self._count_translation(self.file_screen)

    # ================================================================== Tela 3 — Legenda ao Vivo
    def _screen_live(self):
        f = ctk.CTkFrame(self.content, fg_color=BG, corner_radius=0)
        title(f, self.t("live_title"), self.t("live_sub"))

        center = card(f)
        center.pack(fill="x", pady=(4, 14))
        box = ctk.CTkFrame(center, fg_color="transparent")
        box.pack(pady=30)
        self.live_btn = primary_button(box, self.t("live_start"), self.toggle_live, width=360, height=64)
        self.live_btn.configure(font=F(17, "bold"), corner_radius=32)
        self.live_btn.pack()
        self.live_state = ctk.CTkLabel(box, text=self.t("live_stopped"), font=F(12), text_color=MUTED)
        self.live_state.pack(pady=(10, 0))

        opts = card(f)
        opts.pack(fill="x", pady=(0, 14))
        grid = ctk.CTkFrame(opts, fg_color="transparent")
        grid.pack(fill="x", padx=20, pady=16)
        for i in range(4):
            grid.grid_columnconfigure(i, weight=3 if i == 2 else 2, uniform="l" if i != 2 else "")  # 3 opções: coluna mais larga

        def col(i, label):
            b = ctk.CTkFrame(grid, fg_color="transparent")
            b.grid(row=0, column=i, sticky="ew", padx=6)
            ctk.CTkLabel(b, text=label, font=F(12), text_color=MUTED, anchor="w").pack(fill="x")
            return b

        ui = cm.load().get("ui", {})
        self.live_lang = option_menu(col(0, self.t("spoken_lang")), self.lang_names(with_auto=True))
        self.live_lang.set(self.lang_name("ja"))
        self.live_lang.pack(fill="x", pady=(4, 0))
        self.live_tgt = option_menu(col(1, self.t("target_lang")), self.lang_names())
        self.live_tgt.set(self.lang_name(ui.get("target_language", "pt-BR")))
        self.live_tgt.pack(fill="x", pady=(4, 0))
        self._live_quality_labels = [self.t("q_fast"), self.t("q_balanced"), self.t("q_max")]
        self.live_quality = segmented(col(2, self.t("speed_quality")), self._live_quality_labels, font=F(11), corner_radius=6)
        self.live_quality.set(self._live_quality_labels[1])
        self.live_quality.pack(fill="x", pady=(4, 0))
        fb = col(3, self.t("text_size"))
        self.live_font = ctk.CTkSlider(fb, from_=16, to=60, number_of_steps=44, command=self._live_style,
                                       button_color=ACCENT, button_hover_color=ACCENT_HOVER, progress_color=ACCENT, fg_color=BORDER)
        self.live_font.set(30)
        self.live_font.pack(fill="x", pady=(12, 0))

        hb = ctk.CTkFrame(opts, fg_color="transparent")
        hb.pack(fill="x", padx=26, pady=(0, 16))
        ctk.CTkLabel(hb, text=self.t("screen_height"), font=F(12), text_color=MUTED, anchor="w").pack(fill="x")
        self.live_bottom = ctk.CTkSlider(hb, from_=0, to=600, number_of_steps=60, command=self._live_style,
                                         button_color=ACCENT, button_hover_color=ACCENT_HOVER, progress_color=ACCENT, fg_color=BORDER)
        self.live_bottom.set(90)
        self.live_bottom.pack(fill="x", pady=(8, 0))
        secondary_button(hb, self.t("show_example"), lambda: self._show_overlay_text(self.t("example_caption")),
                         width=190).pack(anchor="w", pady=(12, 0))

        self.live_last = ctk.CTkLabel(f, text="", font=F(13), text_color=MUTED, wraplength=760, justify="left", anchor="w")
        self.live_last.pack(fill="x")
        return f

    def _ensure_overlay(self):
        from overlay_window import OverlayWindow

        if self.overlay is None:
            self.overlay = OverlayWindow(self, font_family=FONT, font_size=int(self.live_font.get()), bottom_margin=int(self.live_bottom.get()))
        return self.overlay

    def _live_style(self, _v=None):
        if self.overlay is not None:
            self.overlay.set_style(font_size=int(self.live_font.get()), bottom_margin=int(self.live_bottom.get()))

    def _show_overlay_text(self, text: str):
        self._ensure_overlay().set_text(text)

    def toggle_live(self):
        if self.rt_thread and self.rt_thread.is_alive():
            self.stop_live()
            return
        from whisper_engine import LoopbackTranscriber

        lang = self.lang_code(self.live_lang.get())
        whisper_lang = None if lang == "auto" else i18n.argos_code(lang)
        task = "translate" if whisper_lang != "en" else "transcribe"
        tgt = self.lang_code(self.live_tgt.get())
        slug = self.glossary_slug()
        q = self.live_quality.get()
        model = QUALITY_LIVE[self._live_quality_labels.index(q)] if q in self._live_quality_labels else "base"
        self._ensure_overlay()

        def on_text(text: str, text_lang: str):
            out = text
            if i18n.argos_code(text_lang) != i18n.argos_code(tgt):
                try:
                    out = self.engine.translate_batch([text], text_lang, tgt, slug)[0]  # offline: rápido e sem cota
                except Exception as e:
                    self.log(f"[ERRO] {e}")
            self.ui(self._show_overlay_text, out)
            self.ui(lambda: self.live_last.configure(text=self.t("last_line", text=out)))

        def starter():
            self.ui(lambda: self.live_state.configure(text=self.t("live_preparing"), text_color=WARN))
            whisper = self.get_whisper(model)
            self.rt_thread = LoopbackTranscriber(whisper, on_text, language=whisper_lang, task=task, log=self.log)
            self.rt_thread.start()
            self.ui(lambda: self.live_state.configure(text=self.t("live_listening"), text_color=OK))

        self.live_btn.configure(text=self.t("live_stop"))
        self.run_bg(starter, on_error=lambda e: self.stop_live())

    def stop_live(self):
        if self.rt_thread:
            self.rt_thread.stop()
            self.rt_thread = None
        try:
            self.live_btn.configure(text=self.t("live_start"))
            self.live_state.configure(text=self.t("live_stopped"), text_color=MUTED)
        except Exception:
            pass
        if self.overlay is not None:
            self.overlay.destroy()
            self.overlay = None

    # ================================================================== Tela 4 — Caderno de Estudos
    def _screen_notebook(self):
        f = ctk.CTkFrame(self.content, fg_color=BG, corner_radius=0)
        title(f, self.t("nb_title"), self.t("nb_sub"))

        bar = ctk.CTkFrame(f, fg_color="transparent")
        bar.pack(fill="x", pady=(0, 12))
        self.nb_search = entry(bar, placeholder_text=self.t("nb_search"))
        self.nb_search.pack(side="left", fill="x", expand=True)
        self.nb_search.bind("<KeyRelease>", lambda _e: self._render_notebook())
        self._nb_all = self.t("nb_all_langs")
        self.nb_lang = option_menu(bar, [self._nb_all], width=170, command=lambda _v: self._render_notebook())
        self.nb_lang.pack(side="left", padx=8)
        primary_button(bar, self.t("nb_export"), self.export_anki, width=230, height=40).pack(side="right")

        self.nb_count = ctk.CTkLabel(f, text="", font=F(12), text_color=MUTED, anchor="w")
        self.nb_count.pack(fill="x", pady=(0, 6))
        self.nb_list = scroll(f)
        self.nb_list.pack(fill="both", expand=True)
        return f

    def _render_notebook(self):
        try:
            langs = vocab_manager.languages()
            values = [self._nb_all] + [self.lang_name(c) for c in langs]
            self.nb_lang.configure(values=values)
            if self.nb_lang.get() not in values:
                self.nb_lang.set(self._nb_all)
            sel = self.nb_lang.get()
            lang = "" if sel == self._nb_all else next((c for c in langs if self.lang_name(c) == sel), "")
            items = vocab_manager.list_items(self.nb_search.get(), lang)
        except Exception as e:
            self.log(f"[ERRO] {e}")
            return
        for w in self.nb_list.winfo_children():
            w.destroy()
        self.nb_count.configure(text=self.t("nb_count", n=len(items)))
        if not items:
            empty = card(self.nb_list)
            empty.pack(fill="x", pady=4)
            ctk.CTkLabel(empty, text=self.t("nb_empty"), font=F(13), text_color=MUTED, justify="left",
                         wraplength=700, anchor="w").pack(fill="x", padx=18, pady=18)
            return
        for it in items[:300]:
            row = card(self.nb_list)
            row.pack(fill="x", pady=4)
            head = ctk.CTkFrame(row, fg_color="transparent")
            head.pack(fill="x", padx=16, pady=(12, 0))
            ctk.CTkLabel(head, text=it.get("termo") or "—", font=F(15, "bold"), text_color=TEXT, anchor="w").pack(side="left")
            if it.get("traducao"):
                ctk.CTkLabel(head, text="→  " + it["traducao"], font=F(14), text_color=ACCENT, anchor="w").pack(side="left", padx=10)
            ctk.CTkButton(head, text="🗑", width=34, height=30, fg_color=ELEVATED, hover_color=DANGER, text_color=TEXT,
                          corner_radius=10, command=lambda i=it.get("id"): self._delete_vocab(i)).pack(side="right")
            tag = self.lang_name(it.get("idioma_origem", "")) if it.get("idioma_origem") else ""
            if tag:
                ctk.CTkLabel(head, text=tag, font=F(11), text_color=TEXT2, fg_color=ELEVATED, corner_radius=10,
                             padx=10, height=22).pack(side="right", padx=8)
            body = "\n".join(x for x in (
                f"“{it['frase']}”" if it.get("frase") else "",
                f"📖 {it['literal']}" if it.get("literal") else "",
                f"💡 {it['nota']}" if it.get("nota") else "",
                f"✎ {it['exemplo']}" + (f" — {it['exemplo_traducao']}" if it.get("exemplo_traducao") else "") if it.get("exemplo") else "",
            ) if x)
            if body:
                ctk.CTkLabel(row, text=body, font=F(12), text_color=MUTED, justify="left", anchor="w",
                             wraplength=720).pack(fill="x", padx=16, pady=(4, 12))
            else:
                ctk.CTkFrame(row, fg_color="transparent", height=8).pack()

    def _delete_vocab(self, item_id: str):
        if item_id and vocab_manager.delete(item_id):
            self._render_notebook()

    def export_anki(self):
        f = filedialog.asksaveasfilename(title=self.t("nb_export"), defaultextension=".tsv",
                                         initialfile="aiyori-anki.tsv", filetypes=[("Anki TSV", "*.tsv")])
        if not f:
            return
        sel = self.nb_lang.get()
        langs = vocab_manager.languages()
        lang = "" if sel == self._nb_all else next((c for c in langs if self.lang_name(c) == sel), "")
        items = vocab_manager.list_items(self.nb_search.get(), lang)
        vocab_manager.export_anki(f, items)
        self.nb_count.configure(text="✔  " + self.t("nb_exported", n=len(items)))
        self.log(self.t("nb_exported", n=len(items)) + f" → {f}")

    # ================================================================== Tela 5 — Configurações
    def _screen_settings(self):
        f = scroll(self.content)
        title(f, self.t("cfg_title"), self.t("cfg_sub"))
        full = cm.load()
        cfg = full["llm"]
        self._keys = dict(cfg.get("keys", {}))

        # ---- idioma do app
        lc = card(f)
        lc.pack(fill="x", pady=(0, 14))
        lrow = ctk.CTkFrame(lc, fg_color="transparent")
        lrow.pack(fill="x", padx=20, pady=16)
        ctk.CTkLabel(lrow, text="🌐  " + self.t("app_language"), font=F(15, "bold"), text_color=TEXT).pack(side="left")
        self.ui_lang = option_menu(lrow, self.lang_names(), width=220, command=self._on_ui_lang)
        self.ui_lang.set(i18n.NATIVE.get(self.i18n.lang, "Português (Brasil)"))
        self.ui_lang.pack(side="right")

        # ---- tema da interface: Dark (Escuro Profundo) ou Nord (Polar Night), aplicado na hora
        tc = card(f)
        tc.pack(fill="x", pady=(0, 14))
        throw = ctk.CTkFrame(tc, fg_color="transparent")
        throw.pack(fill="x", padx=20, pady=16)
        ctk.CTkLabel(throw, text="🎨  " + self.t("ui_theme"), font=F(15, "bold"), text_color=TEXT).pack(side="left")
        self.theme_seg = segmented(throw, list(theme.THEME_NAMES.values()), command=self._on_theme, width=220)
        self.theme_seg.set(theme.THEME_NAMES[theme.current])
        self.theme_seg.pack(side="right")

        # ---- player: ocultar legenda nativa (sincronizado com a extensão via /prefs)
        pc = card(f)
        pc.pack(fill="x", pady=(0, 14))
        prow = ctk.CTkFrame(pc, fg_color="transparent")
        prow.pack(fill="x", padx=20, pady=16)
        ctk.CTkLabel(prow, text="🎬  " + self.t("hide_native"), font=F(15, "bold"), text_color=TEXT).pack(side="left")
        self.hide_native_var = ctk.BooleanVar(value=cm.hide_native(full)["hide_native_subtitles"])
        self.hide_native_sw = ctk.CTkSwitch(prow, text="", variable=self.hide_native_var, command=self._on_hide_native,
                                            progress_color=ACCENT, button_color=TEXT, button_hover_color=TEXT2,
                                            fg_color=BORDER, switch_width=46, switch_height=22, width=60)
        self.hide_native_sw.pack(side="right")
        ctk.CTkLabel(pc, text=self.t("hide_native_hint"), font=F(11), text_color=MUTED, anchor="w", justify="left",
                     wraplength=700).pack(fill="x", padx=20, pady=(0, 14))

        # ---- Modo Estudante: original como legenda principal (sincronizado com a extensão via /prefs)
        ic = card(f)
        ic.pack(fill="x", pady=(0, 14))
        irow = ctk.CTkFrame(ic, fg_color="transparent")
        irow.pack(fill="x", padx=20, pady=16)
        ctk.CTkLabel(irow, text="🎓  " + self.t("student_invert"), font=F(15, "bold"), text_color=TEXT).pack(side="left")
        self.student_invert_var = ctk.BooleanVar(value=cm.prefs(full)["student_invert_subtitles"])
        ctk.CTkSwitch(irow, text="", variable=self.student_invert_var, command=self._on_student_invert,
                      progress_color=ACCENT, button_color=TEXT, button_hover_color=TEXT2,
                      fg_color=BORDER, switch_width=46, switch_height=22, width=60).pack(side="right")
        ctk.CTkLabel(ic, text=self.t("student_invert_hint"), font=F(11), text_color=MUTED, anchor="w", justify="left",
                     wraplength=700).pack(fill="x", padx=20, pady=(0, 14))

        # ---- Modo Estudante: idioma de estudo (linha interativa) + idioma de apoio (traduções/explicações/cards)
        sc = card(f)
        sc.pack(fill="x", pady=(0, 14))
        ctk.CTkLabel(sc, text="🎓  " + self.t("study_title"), font=F(15, "bold"), text_color=TEXT, anchor="w").pack(fill="x", padx=20, pady=(16, 8))
        srow = ctk.CTkFrame(sc, fg_color="transparent")
        srow.pack(fill="x", padx=20, pady=(0, 6))
        ctk.CTkLabel(srow, text=self.t("study_lang"), font=F(13), text_color=TEXT, width=170, anchor="w").pack(side="left")
        self._study_original = self.t("study_original")
        cur_study = cm.prefs(full).get("study_lang", "original")
        self.study_menu = option_menu(srow, [self._study_original] + self.lang_names(), command=self._on_study_lang, width=240)
        self.study_menu.set(self._study_original if cur_study == "original" else self.lang_name(cur_study))
        self.study_menu.pack(side="left")
        trow = ctk.CTkFrame(sc, fg_color="transparent")
        trow.pack(fill="x", padx=20, pady=(0, 6))
        ctk.CTkLabel(trow, text=self.t("support_lang"), font=F(13), text_color=TEXT, width=170, anchor="w").pack(side="left")
        self.support_menu = option_menu(trow, self.lang_names(), command=self._on_target_change, width=240)
        self.support_menu.set(self.lang_name(full.get("ui", {}).get("target_language", "pt-BR")))
        self.support_menu.pack(side="left")
        ctk.CTkLabel(sc, text=self.t("study_hint"), font=F(11), text_color=MUTED, anchor="w", justify="left",
                     wraplength=700).pack(fill="x", padx=20, pady=(4, 14))

        # ---- motor
        c = card(f)
        c.pack(fill="x", pady=(0, 14))
        ctk.CTkLabel(c, text=self.t("engine_title"), font=F(15, "bold"), text_color=TEXT, anchor="w").pack(fill="x", padx=20, pady=(16, 8))
        self._mode_ai, self._mode_off = self.t("mode_ai"), self.t("mode_offline")
        self.mode_seg = segmented(c, [self._mode_ai, self._mode_off], command=lambda _v: self._render_mode())
        self.mode_seg.pack(fill="x", padx=20)
        self.mode_seg.set(self._mode_off if cfg.get("provider", "offline") == "offline" else self._mode_ai)

        self.ai_box = ctk.CTkFrame(c, fg_color="transparent")
        ctk.CTkLabel(self.ai_box, text=self.t("ai_service"), font=F(12), text_color=MUTED, anchor="w").pack(fill="x", pady=(14, 4))
        self.provider_seg = segmented(self.ai_box, list(PROVIDER_NAMES.values()), command=lambda _v: self._on_provider())
        self.provider_seg.pack(fill="x")
        prov = cfg.get("provider", "gemini")
        self._provider = prov if prov in PROVIDER_NAMES else "gemini"
        self.provider_seg.set(PROVIDER_NAMES[self._provider])

        # Estilo de tradução: Aprendizado (Literal + Funcional, padrão) ou Adaptação Livre (Dublagem/Localização)
        ctk.CTkLabel(self.ai_box, text=self.t("style_label"), font=F(12), text_color=MUTED, anchor="w").pack(fill="x", pady=(14, 4))
        self._style_labels = {"learning": self.t("style_learning"), "free": self.t("style_free")}
        self.style_seg = segmented(self.ai_box, list(self._style_labels.values()))
        self.style_seg.pack(fill="x")
        self.style_seg.set(self._style_labels.get(cfg.get("style", "learning"), self._style_labels["learning"]))
        ctk.CTkLabel(self.ai_box, text=self.t("style_hint"), font=F(11), text_color=MUTED, anchor="w", justify="left",
                     wraplength=700).pack(fill="x", pady=(4, 0))

        ctk.CTkLabel(self.ai_box, text=self.t("access_key"), font=F(12), text_color=MUTED, anchor="w").pack(fill="x", pady=(14, 4))
        krow = ctk.CTkFrame(self.ai_box, fg_color="transparent")
        krow.pack(fill="x")
        self.key_entry = entry(krow, show="•")
        self.key_entry.pack(side="left", fill="x", expand=True)
        self._key_visible = False
        self.key_eye = secondary_button(krow, "👁  " + self.t("show"), self._toggle_key, width=120, height=40)
        self.key_eye.pack(side="left", padx=(8, 0))
        self.key_help = ctk.CTkLabel(self.ai_box, text="", font=F(11), text_color=MUTED, anchor="w")
        self.key_help.pack(fill="x", pady=(4, 0))

        trow = ctk.CTkFrame(self.ai_box, fg_color="transparent")
        trow.pack(fill="x", pady=(12, 0))
        self.test_btn = primary_button(trow, self.t("test_connection"), self.test_connection, width=180, height=40)
        self.test_btn.configure(font=F(13, "bold"))
        self.test_btn.pack(side="left")
        self.test_result = ctk.CTkLabel(trow, text="", font=F(12), text_color=MUTED, anchor="w", justify="left", wraplength=460)
        self.test_result.pack(side="left", padx=12, fill="x", expand=True)

        self.offline_box = ctk.CTkFrame(c, fg_color="transparent")
        ctk.CTkLabel(self.offline_box, text=self.t("offline_desc"), font=F(12), text_color=MUTED, anchor="w",
                     justify="left", wraplength=700).pack(fill="x", pady=(14, 8))
        orow = ctk.CTkFrame(self.offline_box, fg_color="transparent")
        orow.pack(fill="x")
        secondary_button(orow, self.t("download_offline"), self.download_packages, width=230).pack(side="left")
        self.offline_status = ctk.CTkLabel(orow, text="", font=F(12), text_color=MUTED)
        self.offline_status.pack(side="left", padx=12)

        bottom = ctk.CTkFrame(c, fg_color="transparent")
        bottom.pack(fill="x", padx=20, pady=(16, 18))
        secondary_button(bottom, self.t("save"), self.save_settings, width=130, height=40).pack(side="left")
        self.save_feedback = ctk.CTkLabel(bottom, text="", font=F(12), text_color=OK)
        self.save_feedback.pack(side="left", padx=12)
        self._render_mode()
        self._fill_key()

        # ---- glossários
        g = card(f)
        g.pack(fill="x", pady=(0, 14))
        head = ctk.CTkFrame(g, fg_color="transparent")
        head.pack(fill="x", padx=20, pady=(16, 4))
        ctk.CTkLabel(head, text=self.t("glossaries"), font=F(15, "bold"), text_color=TEXT).pack(side="left")
        secondary_button(head, self.t("open_folder"), lambda: os.startfile(app_paths.GLOSSARY_DIR), width=120).pack(side="right")
        secondary_button(head, "+ " + self.t("new_glossary"), self.new_glossary, width=170).pack(side="right", padx=8)
        secondary_button(head, self.t("obra_btn"), self.open_obra_dialog, width=150).pack(side="right")
        ctk.CTkLabel(g, text=self.t("glossaries_desc"), font=F(12), text_color=MUTED, anchor="w", justify="left",
                     wraplength=720).pack(fill="x", padx=20)
        self.gloss_list = ctk.CTkFrame(g, fg_color="transparent")
        self.gloss_list.pack(fill="x", padx=20, pady=(8, 16))
        self._render_glossaries()

        # ---- avançado
        a = card(f)
        a.pack(fill="x", pady=(0, 14))
        ctk.CTkLabel(a, text=self.t("advanced"), font=F(15, "bold"), text_color=TEXT, anchor="w").pack(fill="x", padx=20, pady=(16, 8))
        arow = ctk.CTkFrame(a, fg_color="transparent")
        arow.pack(fill="x", padx=20)
        ctk.CTkLabel(arow, text=self.t("ai_model"), font=F(12), text_color=MUTED).pack(side="left")
        self.model_entry = entry(arow, width=260, height=32)
        self.model_entry.pack(side="left", padx=(8, 20))
        ctk.CTkLabel(arow, text=self.t("browser_port"), font=F(12), text_color=MUTED).pack(side="left")
        self.port_entry = entry(arow, width=80, height=32)
        self.port_entry.insert(0, str(full.get("bridge", {}).get("port", 18765)))
        self.port_entry.pack(side="left", padx=8)
        brow = ctk.CTkFrame(a, fg_color="transparent")
        brow.pack(fill="x", padx=20, pady=(12, 18))
        secondary_button(brow, self.t("export_cfg"), self.export_config, width=200).pack(side="left")
        secondary_button(brow, self.t("import_cfg"), self.import_config, width=200).pack(side="left", padx=8)
        self._fill_model(cfg)

        # ---- Sobre & Apoie (rodapé das configurações)
        about = card(f)
        about.pack(fill="x", pady=(0, 14))
        ctk.CTkLabel(about, text=self.t("about_title"), font=F(15, "bold"), text_color=TEXT, anchor="w").pack(fill="x", padx=20, pady=(16, 2))
        ctk.CTkLabel(about, text=f"{app_paths.APP_NAME} v{app_paths.APP_VERSION}", font=F(12), text_color=MUTED,
                     anchor="w").pack(fill="x", padx=20)
        links = support.load()
        if support.has_content(links):
            ctk.CTkLabel(about, text=self.t("support_text"), font=F(12), text_color=MUTED, anchor="w", justify="left",
                         wraplength=700).pack(fill="x", padx=20, pady=(6, 0))
            arow2 = ctk.CTkFrame(about, fg_color="transparent")
            arow2.pack(fill="x", padx=20, pady=(10, 0))
            secondary_button(arow2, "♥  " + self.t("support_pill"), self.open_support, width=160).pack(side="left")
            if support.safe_https(links.get("link_github", "")):
                secondary_button(arow2, "★ GitHub", lambda: support.open_https(links["link_github"]), width=140).pack(side="left", padx=8)
        ctk.CTkFrame(about, fg_color="transparent", height=14).pack()
        return f

    def _on_ui_lang(self, name: str):
        code = self.lang_code(name)
        if code == self.i18n.lang:
            return
        self._save_ui_pref(language=code)
        self.i18n.set(code)
        self.log(f"UI → {code}")
        self.after(50, self._rebuild_ui)

    def _on_theme(self, label: str):
        name = next((k for k, v in theme.THEME_NAMES.items() if v == label), theme.DEFAULT_THEME)
        if name == theme.current:
            return
        self.save_settings(quiet=True)  # a tela é recriada: o que já foi digitado não se perde
        self._save_ui_pref(theme=name)
        self.log(f"{self.t('ui_theme')}: {label}")
        self.after(50, self._rebuild_ui)

    def _render_mode(self):
        ai = self.mode_seg.get() == self._mode_ai
        self.ai_box.pack_forget()
        self.offline_box.pack_forget()
        (self.ai_box if ai else self.offline_box).pack(fill="x", padx=20, before=self.save_feedback.master)
        if not ai:
            pairs = self.engine.installed_pairs()
            self.offline_status.configure(text=self.t("offline_installed", pairs=", ".join(pairs) or "—"),
                                          text_color=OK if pairs else WARN)

    def _on_provider(self):
        self._keys[self._provider] = self.key_entry.get().strip()
        name = self.provider_seg.get()
        self._provider = next(k for k, v in PROVIDER_NAMES.items() if v == name)
        self._fill_key()
        self._fill_model(None)
        self.test_result.configure(text="")

    def _fill_key(self):
        self.key_entry.delete(0, "end")
        self.key_entry.insert(0, self._keys.get(self._provider, ""))
        self.key_help.configure(text=self.t("key_help", link=KEY_LINKS[self._provider]))

    def _fill_model(self, cfg: dict | None):
        if not hasattr(self, "model_entry"):
            return
        cfg = cfg or cm.load()["llm"]
        model = cfg.get("model") if cfg.get("provider") == self._provider and cfg.get("model") else cm.PROVIDERS[self._provider]["model"]
        self.model_entry.delete(0, "end")
        self.model_entry.insert(0, model)

    def _toggle_key(self):
        self._key_visible = not self._key_visible
        self.key_entry.configure(show="" if self._key_visible else "•")
        self.key_eye.configure(text=("🙈  " + self.t("hide")) if self._key_visible else ("👁  " + self.t("show")))

    def _form(self) -> dict:
        self._keys[self._provider] = self.key_entry.get().strip()
        ai = self.mode_seg.get() == self._mode_ai
        try:
            port = int(self.port_entry.get().strip())
            if not 1024 <= port <= 65535:
                raise ValueError
        except ValueError:
            port = 18765
            self.port_entry.delete(0, "end")
            self.port_entry.insert(0, "18765")
        model = self.model_entry.get().strip() or cm.PROVIDERS[self._provider]["model"]
        return {
            "llm": {
                "provider": self._provider if ai else "offline",
                "base_url": cm.PROVIDERS[self._provider]["base_url"] if ai else "",
                "model": model if ai else "",
                "keys": self._keys,
                "style": next((k for k, v in self._style_labels.items() if v == self.style_seg.get()), "learning"),
            },
            "bridge": {"port": port},
        }

    def save_settings(self, quiet: bool = False):
        form = self._form()
        cm.save(form)
        if form["bridge"]["port"] != self.server.port or not self.server.running:
            self.restart_server()
        if not quiet:
            self.save_feedback.configure(text="✔  " + self.t("saved"))
            self.after(2500, lambda: self.save_feedback.configure(text=""))
        self.log(self.t("saved"))

    def test_connection(self):
        self.save_settings(quiet=True)
        cfg = cm.active_llm()
        if not cfg:
            self.test_result.configure(text=self.t("paste_key_first"), text_color=WARN)
            return
        self.test_btn.configure(state="disabled", text=self.t("testing"))
        self.test_result.configure(text=self.t("connecting"), text_color=WARN)
        target = cm.load().get("ui", {}).get("target_language", "pt-BR")

        def job():
            from llm_client import LLMClient

            try:
                out = LLMClient(cfg["base_url"], cfg["api_key"], cfg["model"], cfg["temperature"], timeout=60,
                                fallback_models=cfg["fallback_models"], log=self.log).test(target)
                self.ui(lambda: self.test_result.configure(text="✔  " + self.t("test_ok", sample=out), text_color=OK))
            except Exception as e:
                msg = str(e)
                friendly = (self.t("err_bad_key") if " 400" in msg or " 401" in msg or " 403" in msg
                            else self.t("err_offline") if getattr(e, "network", False)
                            else msg[:140])
                self.ui(lambda: self.test_result.configure(text=f"✖  {friendly}", text_color=ERR))
            finally:
                self.ui(lambda: self.test_btn.configure(state="normal", text=self.t("test_connection")))

        threading.Thread(target=job, daemon=True).start()

    def download_packages(self):
        self.offline_status.configure(text=self.t("downloading_once"), text_color=WARN)
        ui = cm.load().get("ui", {})

        def job():
            self.engine.ensure_target(ui.get("target_language", "pt-BR"), ui.get("source_language", "en"), log=self.log)
            pairs = self.engine.installed_pairs()
            self.ui(lambda: self.offline_status.configure(text=self.t("offline_installed", pairs=", ".join(pairs) or "—"),
                                                          text_color=OK if pairs else WARN))

        self.run_bg(job)

    def _render_glossaries(self):
        for w in self.gloss_list.winfo_children():
            w.destroy()
        items = self.glossaries.list()
        if not items:
            ctk.CTkLabel(self.gloss_list, text=self.t("no_glossaries"), font=F(12), text_color=MUTED, anchor="w").pack(fill="x")
        for gl in items:
            row = ctk.CTkFrame(self.gloss_list, fg_color=ELEVATED, corner_radius=10)
            row.pack(fill="x", pady=3)
            ctk.CTkLabel(row, text=gl["name"], font=F(13), text_color=TEXT, anchor="w").pack(side="left", padx=14, pady=8)
            secondary_button(row, self.t("edit"), lambda s=gl["slug"]: os.startfile(app_paths.GLOSSARY_DIR / f"{s}.json"),
                             width=90, height=30).pack(side="right", padx=8)
        values = self.glossary_values()
        if hasattr(self, "file_glossary"):
            self.file_glossary.configure(values=values)
        if self.glossary_var.get() not in values:
            self.glossary_var.set(self.t("glossary_none"))

    def new_glossary(self):
        dlg = ctk.CTkInputDialog(text=self.t("glossary_name_prompt"), title=self.t("new_glossary"), fg_color=CARD,
                                 button_fg_color=ACCENT, button_hover_color=ACCENT_HOVER, entry_fg_color=ELEVATED,
                                 button_text_color=ON_ACCENT, entry_border_color=BORDER, entry_text_color=TEXT, text_color=TEXT)
        name = dlg.get_input()
        if not name:
            return
        path = self.glossaries.create(name)
        self._render_glossaries()
        self.log(f"{self.t('new_glossary')}: {path.name}")
        os.startfile(path)

    def export_config(self):
        self.save_settings(quiet=True)
        f = filedialog.asksaveasfilename(title=self.t("export_cfg"), defaultextension=".json",
                                         initialfile="aiyori-config.json", filetypes=[("JSON", "*.json")])
        if f:
            cm.export_to(f)
            self.log(self.t("exported_cfg", path=f))

    def import_config(self):
        f = filedialog.askopenfilename(title=self.t("import_cfg"), filetypes=[("JSON", "*.json")])
        if not f:
            return
        try:
            cm.import_from(f)
        except Exception as e:
            messagebox.showerror(app_paths.APP_NAME, self.t("import_failed", err=e))
            return
        self.log(self.t("imported_cfg"))
        self.restart_server()
        self.i18n.set(cm.load().get("ui", {}).get("language", self.i18n.lang))
        self.after(50, self._rebuild_ui)

    # ================================================================== Glossário por obra (modal, 100% manual)
    def open_obra_dialog(self):
        """Gera glossarios/obra-<slug>.json SÓ quando o usuário clica em "Gerar Glossário" (nunca automático)."""
        win = ctk.CTkToplevel(self, fg_color=BG)
        win.title(self.t("obra_dialog_title"))
        x = self.winfo_rootx() + max(0, (self.winfo_width() - 480) // 2)
        y = self.winfo_rooty() + max(0, (self.winfo_height() - 470) // 2)
        win.geometry(f"480x470+{x}+{y}")
        win.resizable(False, False)
        win.transient(self)
        win.after(200, win.grab_set)
        ico = app_paths.resource_path("icone.ico")
        if ico.exists():
            win.after(250, lambda: win.iconbitmap(str(ico)))

        box = card(win)
        box.pack(fill="both", expand=True, padx=16, pady=16)
        ctk.CTkLabel(box, text=self.t("obra_dialog_title"), font=F(17, "bold"), text_color=TEXT).pack(pady=(16, 2))
        ctk.CTkLabel(box, text=self.t("obra_hint"), font=F(11), text_color=MUTED, wraplength=410, justify="center").pack(padx=18, pady=(0, 10))

        ctk.CTkLabel(box, text=self.t("obra_name"), font=F(12), text_color=MUTED, anchor="w").pack(fill="x", padx=24)
        name_var = ctk.StringVar()
        ctk.CTkEntry(box, textvariable=name_var, fg_color=ELEVATED, border_color=BORDER, text_color=TEXT, height=34).pack(fill="x", padx=24, pady=(2, 8))

        cats = [(self.t("obra_cat_auto"), "auto"), (self.t("obra_cat_anime"), "anime"), (self.t("obra_cat_series"), "series")]
        ctk.CTkLabel(box, text=self.t("obra_category"), font=F(12), text_color=MUTED, anchor="w").pack(fill="x", padx=24)
        cat_menu = option_menu(box, [c[0] for c in cats])
        cat_menu.set(cats[0][0])
        cat_menu.pack(fill="x", padx=24, pady=(2, 8))

        ctk.CTkLabel(box, text=self.t("obra_file"), font=F(12), text_color=MUTED, anchor="w").pack(fill="x", padx=24)
        row = ctk.CTkFrame(box, fg_color="transparent")
        row.pack(fill="x", padx=24, pady=(2, 8))
        file_lbl = ctk.CTkLabel(row, text=self.t("obra_file_none"), font=F(12), text_color=MUTED, anchor="w")
        picked: dict[str, str] = {"path": ""}

        def pick():
            p = filedialog.askopenfilename(parent=win, title=self.t("obra_file"),
                                           filetypes=[("Subtitles", "*.srt *.vtt *.ass *.ssa"), ("*", "*.*")])
            if p:
                picked["path"] = p
                file_lbl.configure(text=Path(p).name)

        secondary_button(row, self.t("obra_choose"), pick, width=110, height=30).pack(side="right")
        file_lbl.pack(side="left", fill="x", expand=True)

        status = ctk.CTkLabel(box, text="", font=F(12), text_color=MUTED, wraplength=410, justify="center")
        status.pack(padx=20, pady=(4, 0))
        go = primary_button(box, self.t("obra_generate"), lambda: start(), height=44)
        go.pack(fill="x", padx=24, pady=(10, 16))

        def start():
            title = name_var.get().strip()
            if not title:
                status.configure(text=self.t("e_gen_no_title"), text_color=ERR)
                return
            category = dict(cats).get(cat_menu.get(), "auto")
            target = cm.load().get("ui", {}).get("target_language", "pt-BR")
            go.configure(state="disabled", text=self.t("obra_generating"))
            status.configure(text=self.t("obra_generating"), text_color=WARN)

            def job():
                import glossary_generator as gg
                from llm_client import LLMClient

                try:
                    clients = [LLMClient(c["base_url"], c["api_key"], c["model"], c["temperature"], provider=c["provider"],
                                         fallback_models=c["fallback_models"], log=self.log) for c in cm.llm_chain()]
                    sub = ""
                    if picked["path"]:
                        sub = Path(picked["path"]).read_text(encoding="utf-8-sig", errors="replace")[:8 * 1024 * 1024]
                    res = gg.generate(self.glossaries, title, category, target, clients, sub)
                except Exception as e:  # noqa: BLE001
                    self.ui(lambda m=str(e): (status.configure(text="✖ " + m[:200], text_color=ERR),
                                               go.configure(state="normal", text=self.t("obra_generate"))))
                    return
                self.log(f"[Glossário] {res['slug']}: {res['count']} ({', '.join(res['sources']) or '—'})")
                self.ui(done, res)

            threading.Thread(target=job, daemon=True).start()

        def done(res):
            self._render_glossaries()
            self.glossary_var.set(f"{res['slug']} — {res['name']}")
            status.configure(text="✔ " + self.t("obra_done", name=res["name"], n=res["count"]), text_color=OK)
            go.configure(state="normal", text=self.t("obra_generate"))

    # ================================================================== Apoiar (modal)
    def open_support(self):
        cfg = support.load()
        pt = self.i18n.lang == "pt-BR"
        win = ctk.CTkToplevel(self, fg_color=BG)
        win.title(self.t("support_title"))
        h = 600 if pt and cfg.get("pix_chave") else 380
        x = self.winfo_rootx() + max(0, (self.winfo_width() - 460) // 2)
        y = self.winfo_rooty() + max(0, (self.winfo_height() - h) // 2)
        win.geometry(f"460x{h}+{x}+{y}")
        win.resizable(False, False)
        win.transient(self)
        win.after(200, win.grab_set)
        ico = app_paths.resource_path("icone.ico")
        if ico.exists():
            win.after(250, lambda: win.iconbitmap(str(ico)))

        box = card(win)
        box.pack(fill="both", expand=True, padx=16, pady=16)
        ctk.CTkLabel(box, text="♥", font=F(30, "bold"), text_color=ACCENT).pack(pady=(18, 0))
        ctk.CTkLabel(box, text=self.t("support_title"), font=F(18, "bold"), text_color=TEXT).pack()
        ctk.CTkLabel(box, text=f"{app_paths.APP_NAME} v{app_paths.APP_VERSION}", font=F(11), text_color=MUTED).pack()
        ctk.CTkLabel(box, text=self.t("support_text"), font=F(12), text_color=MUTED, wraplength=380,
                     justify="center").pack(padx=20, pady=(6, 14))

        def link_button(text, url, primary=False):
            maker = primary_button if primary else secondary_button
            maker(box, text, lambda: support.open_https(url), height=40).pack(fill="x", padx=24, pady=4)

        shown = False
        if pt and cfg.get("pix_chave"):
            qr = support.qr_path()
            if qr:
                try:
                    from PIL import Image

                    img = Image.open(qr)
                    ctk.CTkLabel(box, image=ctk.CTkImage(light_image=img, dark_image=img, size=(180, 180)),
                                 text="").pack(pady=(0, 8))
                except Exception:
                    pass
            pix = ctk.CTkFrame(box, fg_color=ELEVATED, corner_radius=10)
            pix.pack(fill="x", padx=24, pady=4)
            ctk.CTkLabel(pix, text="Pix" + (f" · {cfg['pix_nome']}" if cfg.get("pix_nome") else ""), font=F(11),
                         text_color=TEXT2, anchor="w").pack(fill="x", padx=12, pady=(8, 0))
            prow = ctk.CTkFrame(pix, fg_color="transparent")
            prow.pack(fill="x", padx=12, pady=(0, 8))
            ctk.CTkLabel(prow, text=cfg["pix_chave"], font=F(13, "bold"), text_color=TEXT, anchor="w").pack(side="left")
            copy_btn = secondary_button(prow, self.t("copy"), None, width=80, height=28)

            def copy():
                self.clipboard_clear()
                self.clipboard_append(cfg["pix_chave"])
                copy_btn.configure(text="✔")

            copy_btn.configure(command=copy)
            copy_btn.pack(side="right")
            shown = True
        if pt and cfg.get("link_apoio_br"):
            link_button("LivePix", cfg["link_apoio_br"], primary=True)
            shown = True
        if not pt and cfg.get("link_apoio_global"):
            link_button("Ko-fi", cfg["link_apoio_global"], primary=True)
            shown = True
        if cfg.get("link_github"):
            link_button("★ GitHub", cfg["link_github"])
            shown = True
        if not shown:
            ctk.CTkLabel(box, text=self.t("support_unconfigured"), font=F(12), text_color=MUTED, wraplength=380,
                         justify="center").pack(padx=20, pady=10)
        secondary_button(box, self.t("close"), win.destroy, height=36).pack(fill="x", padx=24, pady=(10, 18), side="bottom")

    # ------------------------------------------------------------------ ciclo de vida
    def _startup(self):
        self.log(self.t("started_log", app=app_paths.APP_NAME, engine=self.engine.llm_status()))
        if not self.engine.installed_pairs():
            self.log("[AVISO] " + self.t("offline_missing"))
        self.server.start()

    def _on_close(self):
        try:
            self.stop_live()
            self._file_stop.set()
            if self.server.running:
                self.server.stop()
            if "local_player" in sys.modules:   # apaga os .mp4 temporários do Player de Estudo
                sys.modules["local_player"].REGISTRY.close_all()
        finally:
            self.destroy()
            os._exit(0)


def main():
    App().mainloop()


if __name__ == "__main__":
    main()
