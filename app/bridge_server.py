"""Servidor local FastAPI (127.0.0.1:18765 por padrão) — ponte entre a extensão Chrome e o argostranslate."""
from __future__ import annotations

import threading
from typing import Callable

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field

from glossary_manager import GlossaryManager
from i18n import err
from translator_engine import TranslatorEngine

HOST = "127.0.0.1"
# 8765 é muito usada por outros apps locais ; 18765 evita conflito.
DEFAULT_PORT = 18765


def configured_port() -> int:
    try:
        import config_manager

        return int(config_manager.load().get("bridge", {}).get("port", DEFAULT_PORT))
    except Exception:
        return DEFAULT_PORT


def port_owner(port: int) -> str:
    """Nome do programa que está usando a porta (Windows), para uma mensagem de erro útil."""
    try:
        import subprocess

        out = subprocess.run(
            ["powershell", "-NoProfile", "-Command",
             f"$c=Get-NetTCPConnection -LocalPort {port} -State Listen -ErrorAction SilentlyContinue|Select -First 1;"
             "if($c){$p=Get-CimInstance Win32_Process -Filter \"ProcessId=$($c.OwningProcess)\";"
             "\"$($p.Name) (PID $($p.ProcessId)) $($p.ExecutablePath)\"}"],
            capture_output=True, text=True, timeout=8, creationflags=0x08000000,
        ).stdout.strip()
        return out
    except Exception:
        return ""


def port_is_free(port: int) -> bool:
    import socket

    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        try:
            s.bind((HOST, port))
            return True
        except OSError:
            return False


class TranslateRequest(BaseModel):
    texts: list[str] = Field(default_factory=list)
    source: str = "en"
    target: str = "pt"
    glossary: str | None = None
    # true = o app pode usar a IA configurada no config.json; a extensão manda false
    # quando ela mesma já tentou a IA (ex.: deu 429) para não gastar outra requisição.
    allow_llm: bool = False
    style: str | None = None  # "learning" (Literal + Funcional) ou "free" (Adaptação Livre); None = config do app


class EpisodeRequest(BaseModel):
    content: str
    format: str | None = None  # ass | vtt | srt
    source: str = "en"
    target: str = "pt"
    glossary: str | None = None
    skip_signs: bool = True
    style: str | None = None
    study: str = "original"  # idioma de estudo (Modo Estudante): "original" ou um dos 10 códigos


class ExplainRequest(BaseModel):
    word: str
    sentence: str = ""
    translation: str = ""
    source: str = "en"
    target: str = "pt-BR"
    # explícitos: idioma da palavra clicada (estudo) e idioma das explicações (apoio); sobrepõem source/target
    study_lang: str = ""
    support_lang: str = ""


class VocabItem(BaseModel):
    termo: str = ""
    frase: str = ""
    traducao: str = ""
    traducao_frase: str = ""
    nota: str = ""
    literal: str = ""
    exemplo: str = ""
    exemplo_traducao: str = ""
    idioma_origem: str = ""
    idioma_destino: str = ""
    pronunciacao: str = ""
    fonte: str = ""
    titulo: str = ""
    tempo: str = ""


class GenerateGlossaryRequest(BaseModel):
    title: str
    category: str = "auto"  # auto | anime | series | general
    target: str = "pt-BR"
    subtitle: str = ""  # conteúdo .srt/.vtt/.ass opcional para a varredura local
    local_terms: list[str] = Field(default_factory=list)  # termos já extraídos pela extensão (máx. 35)


class PrefsRequest(BaseModel):
    hide_native_subtitles: bool | None = None
    hide_native_ts: int = 0
    student_invert_subtitles: bool | None = None
    student_invert_ts: int = 0
    study_lang: str | None = None
    study_ts: int = 0


class SubtitleRequest(BaseModel):
    content: str
    format: str | None = None  # srt | vtt | ass
    source: str = "en"
    target: str = "pt"
    glossary: str | None = None


def create_app(engine: TranslatorEngine, glossaries: GlossaryManager, log: Callable[[str], None],
               on_prefs: Callable[[dict], None] | None = None) -> FastAPI:
    from app_paths import APP_VERSION

    app = FastAPI(title="Aiyori Bridge", version=APP_VERSION)

    # Token opcional (config.json -> bridge.token). Vazio = zero-configuração; definido = exige X-Aiyori-Token
    # (menos em /health, usado só para detectar o app). Registrado ANTES do CORS para que a resposta 401 também leve
    # os cabeçalhos CORS (o CORS fica por fora) e o preflight OPTIONS nunca peça o token.
    @app.middleware("http")
    async def require_token(request: Request, call_next):
        import hmac

        import config_manager

        token = str((config_manager.load().get("bridge") or {}).get("token") or "").strip()
        # /player/*: <video src> não manda cabeçalho; o acesso é pelo sid aleatório (ver local_player.py)
        path = request.url.path
        if token and request.method != "OPTIONS" and path != "/health" and not path.startswith("/player/"):
            sent = request.headers.get("x-aiyori-token", "")
            if not hmac.compare_digest(sent.encode("utf-8"), token.encode("utf-8")):
                return JSONResponse({"detail": err("unauthorized")}, status_code=401)
        return await call_next(request)

    # Só extensões (Chrome/Edge/Brave: chrome-extension://, Firefox: moz-extension://) e o próprio 127.0.0.1
    app.add_middleware(
        CORSMiddleware,
        allow_origin_regex=r"^(chrome-extension://[a-p]{32}|moz-extension://[0-9a-fA-F-]{8,40}|http://127\.0\.0\.1(:\d+)?)$",
        allow_methods=["GET", "POST", "DELETE", "OPTIONS"],
        allow_headers=["Content-Type", "X-Aiyori-Token"],
    )

    @app.get("/health")
    def health():
        return {"status": "ok", "app": "Aiyori", "pairs": engine.installed_pairs(), "llm": engine.llm_status()}

    # Preferências sincronizadas com a extensão (vence a alteração mais recente)
    @app.get("/prefs")
    def get_prefs():
        import config_manager
        return config_manager.prefs()

    @app.post("/prefs")
    def set_prefs(req: PrefsRequest):
        import config_manager
        cur = config_manager.prefs()
        changed = False
        for key, ts_key in config_manager.SYNCED_PREFS.items():
            val, ts = getattr(req, key), getattr(req, ts_key)
            if val is None or ts < cur[ts_key]:
                continue
            cur = config_manager.set_pref(key, val, ts or None)
            changed = True
            log(f"[Ponte] {key} = {val} (extensão)")
        for key, ts_key in config_manager.STRING_PREFS.items():
            val, ts = getattr(req, key), getattr(req, ts_key)
            if val is None or ts < cur[ts_key]:
                continue
            cur = config_manager.set_pref(key, val, ts or None)
            changed = True
            log(f"[Ponte] {key} = {val} (extensão)")
        if changed and on_prefs:
            try:
                on_prefs(cur)
            except Exception:
                pass
        return cur

    @app.get("/glossaries")
    def list_glossaries():
        return {"glossaries": glossaries.list()}

    @app.get("/glossary/{slug}")
    def get_glossary(slug: str):
        g = glossaries.load(slug)
        return {"slug": g.slug, "name": g.name, "terms": g.terms, "honorifics": g.honorifics}

    # Glossário por obra: SÓ por ação explícita do usuário (botão "Gerar glossário desta obra")
    @app.post("/glossary/generate")
    def generate_glossary(req: GenerateGlossaryRequest):
        import config_manager
        import glossary_generator as gg
        from llm_client import LLMClient

        if len(req.subtitle) > 8 * 1024 * 1024:
            raise HTTPException(413, err("subtitle_too_big"))
        clients = [LLMClient(c["base_url"], c["api_key"], c["model"], c["temperature"], provider=c["provider"],
                             fallback_models=c["fallback_models"], log=log) for c in config_manager.llm_chain()]
        try:
            res = gg.generate(glossaries, req.title, req.category, req.target, clients, req.subtitle, req.local_terms)
        except gg.GeneratorError as e:
            raise HTTPException(400, {"code": e.code, "message": str(e)}) from e
        log(f"[Glossário] obra gerada: {res['slug']} ({res['count']} entradas; fontes: {', '.join(res['sources']) or '—'})")
        return res

    @app.delete("/glossary/{slug}")
    def delete_glossary(slug: str):
        if not glossaries.delete_obra(slug):  # só glossários gerados por obra (obra-*) podem ser excluídos por aqui
            raise HTTPException(404, err("item_not_found"))
        return {"ok": True}

    # Endpoints síncronos (def) rodam no threadpool do FastAPI, sem travar o loop.
    @app.post("/translate")
    def translate(req: TranslateRequest):
        if len(req.texts) > 2000:
            raise HTTPException(413, err("too_many_lines"))
        try:
            out = engine.translate_lines(req.texts, req.source, req.target, req.glossary, use_llm=req.allow_llm, style=req.style)
        except RuntimeError as e:
            raise HTTPException(400, str(e)) from e
        log(f"[Ponte] {len(req.texts)} falas traduzidas {req.source}->{req.target}"
            + (f" (glossário: {req.glossary})" if req.glossary else ""))
        return {"translations": out}

    @app.post("/translate-episode")
    def translate_episode(req: EpisodeRequest):
        """Recebe o .ass/.vtt capturado na Crunchyroll e devolve as falas traduzidas (IA + glossário)."""
        if len(req.content) > 8 * 1024 * 1024:
            raise HTTPException(413, err("subtitle_too_big"))
        try:
            result = engine.translate_episode(
                req.content, req.format, req.source, req.target, req.glossary, req.skip_signs, req.style, req.study
            )
        except RuntimeError as e:
            raise HTTPException(400, str(e)) from e
        except Exception as e:
            raise HTTPException(422, err("subtitle_unreadable", str(e))) from e
        log(f"[Ponte] vídeo traduzido: {result['count']} falas {req.source}->{req.target} via {result['engine']}"
            + (f" (glossário: {req.glossary})" if req.glossary else ""))
        return result

    # ---------------- Modo Estudante
    @app.post("/explain")
    def explain(req: ExplainRequest):
        """Explica uma palavra/expressão no contexto da fala, no idioma de destino do usuário."""
        if not req.word.strip():
            raise HTTPException(400, err("empty_word"))
        src = req.study_lang or req.source
        tgt = req.support_lang or req.target
        return engine.explain(req.word.strip(), req.sentence, req.translation, src, tgt)

    @app.post("/vocab/save")
    def vocab_save(item: VocabItem):
        import vocab_manager

        try:
            saved = vocab_manager.save(item.model_dump())
        except ValueError as e:
            raise HTTPException(400, str(e)) from e
        log(f"[Caderno] salvo: {saved.get('termo') or saved.get('frase')[:40]}")
        return {"ok": True, "item": saved}

    @app.get("/vocab/list")
    def vocab_list(q: str = "", lang: str = ""):
        import vocab_manager

        return {"items": vocab_manager.list_items(q, lang)}

    @app.delete("/vocab/{item_id}")
    def vocab_delete(item_id: str):
        import vocab_manager

        if not vocab_manager.delete(item_id):
            raise HTTPException(404, err("item_not_found"))
        return {"ok": True}

    # ---------------- Apoio (exibido de forma discreta no popup da extensão)
    @app.get("/support")
    def support_info():
        import support

        return support.load()

    @app.post("/translate-subtitle")
    def translate_subtitle(req: SubtitleRequest):
        try:
            content = engine.translate_subtitle_content(req.content, req.format, req.source, req.target, req.glossary)
        except RuntimeError as e:
            raise HTTPException(400, str(e)) from e
        log(f"[Ponte] arquivo de legenda traduzido {req.source}->{req.target}")
        return {"content": content}

    # ---------------- Player Web Local de Estudo (/player/{sid}, /player/api/{sid}/meta|cues|video)
    import local_player

    local_player.register_routes(app)

    return app


class BridgeServer:
    def __init__(self, engine: TranslatorEngine, glossaries: GlossaryManager, log: Callable[[str], None],
                 on_prefs: Callable[[dict], None] | None = None):
        self.engine = engine
        self.on_prefs = on_prefs
        self.glossaries = glossaries
        self.log = log
        self._server = None
        self._thread: threading.Thread | None = None
        self.port = configured_port()

    @property
    def running(self) -> bool:
        return bool(self._thread and self._thread.is_alive())

    def start(self) -> bool:
        if self.running:
            return True
        import uvicorn

        self.port = configured_port()
        if not port_is_free(self.port):
            owner = port_owner(self.port)
            self.log(f"[ERRO] A porta {self.port} já está em uso" + (f" por: {owner}" if owner else "") + ".")
            self.log("       Feche esse programa ou troque a porta na aba 4 · Motor IA (e no popup da extensão).")
            return False

        config = uvicorn.Config(
            create_app(self.engine, self.glossaries, self.log, self.on_prefs),
            host=HOST,
            port=self.port,
            log_level="warning",
            log_config=None,
            access_log=False,
        )
        self._server = uvicorn.Server(config)
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()
        self.log(f"Conexão com o navegador ativa (http://{HOST}:{self.port})")
        return True

    def _run(self):
        try:
            self._server.run()
        except SystemExit:
            self.log(f"[ERRO] Não foi possível abrir a porta {self.port} (já está em uso?).")
        except Exception as e:
            self.log(f"[ERRO] Servidor: {e}")

    def stop(self):
        if self._server:
            self._server.should_exit = True
        if self._thread:
            self._thread.join(timeout=5)
        self._thread = None
        self.log("Conexão com o navegador desligada.")
