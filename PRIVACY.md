# Política de Privacidade / Privacy Policy — Aiyori

*Última atualização / Last updated: 2026-11-25*

## 🇧🇷 Português

O Aiyori **não tem servidor próprio, não tem conta, não tem telemetria, analytics nem anúncios**. Tudo roda no seu navegador e/ou no seu computador.

### O que é enviado e para onde
- **Textos de legenda → apenas para o provedor de IA que _você_ escolheu** (Google Gemini, Groq, OpenRouter ou xAI), usando a **sua própria chave de API**, e somente quando você pede a tradução. Enviamos as falas do vídeo (em lotes), o glossário/termos protegidos e o idioma de destino. No Modo Estudante, também a palavra/frase clicada. Não enviamos seu nome, e-mail, histórico de navegação nem a URL do vídeo. O tratamento desses textos pelo provedor segue a política dele (planos gratuitos podem usar dados para melhorar modelos — confira).
- **Voz Natural (Gemini TTS), opcional**: só se você escolher esse motor de voz, o texto a ser pronunciado (palavra, fala ou cartão) vai ao Google Gemini com a sua chave. O áudio fica em cache apenas no seu navegador (botão "Limpar cache de áudio"). Com o motor "Navegador" (padrão), o Aiyori não envia nada (algumas vozes online do próprio navegador processam o texto nos servidores dele).
- **Modo offline** (Chrome Translator na extensão / Argos Translate no app): nada sai do seu dispositivo. Sem chave de API, o Aiyori usa só o modo offline.
- **Ponte local**: a extensão conversa com o app desktop em `127.0.0.1` (porta configurável). Esse tráfego nunca sai do seu computador. A ponte só aceita origens de extensões e `http://127.0.0.1`, e pode exigir um token opcional (`bridge.token` no `config.json`).
- **Legendas dos sites**: a extensão lê as legendas que o próprio player já baixa (YouTube, Netflix, Prime Video, Crunchyroll, HTML5) para traduzi-las. Buscas adicionais ficam restritas à mesma origem do player ou a endereços de legenda reconhecidos, sem enviar cookies a terceiros.

### Glossário por obra (opcional, só quando você aciona)
O botão "✨ Glossário desta obra" / "✨ Criar por obra" **nunca roda sozinho**. Quando você clica, o Aiyori envia **apenas o título da obra** (editável por você) a **AniList, TVMaze e Wikipedia** para buscar nomes e termos; nenhuma legenda, URL ou dado pessoal vai a esses serviços. Depois, uma única chamada ao seu provedor de IA monta o glossário, que fica salvo só localmente.

### O que é guardado, e onde (somente local)
- Extensão: `chrome.storage.local` do navegador — configurações, **sua chave de API**, cache de traduções (no máximo 200 vídeos, os usados há mais tempo saem primeiro; 60 dias sem uso) e Caderno de Estudos reserva.
- App desktop (ao lado do `.exe`): `config.json` (chaves e preferências), `vocabulario.json` (Caderno de Estudos), `glossarios/`, `cache/`, `models/`.
- **Nada disso é enviado a nós.** Para apagar tudo: limpe os dados da extensão e apague a pasta do app. O pacote portátil (`3_Gerar_Portatil.bat`) é gerado com `config.json` limpo, sem suas chaves.

### Apoio
O botão "♥ Apoiar" (oculto se nenhum link estiver configurado) apenas abre links https:// (Pix, Ko-fi, LivePix, GitHub) quando você clica.

### Contato
Abra uma *issue* no repositório do projeto.

---

## 🇺🇸 English

Aiyori has **no server of its own, no accounts, no telemetry, no analytics and no ads**. Everything runs in your browser and/or on your computer.

### What is sent, and where
- **Subtitle text → only to the AI provider _you_ picked** (Google Gemini, Groq, OpenRouter or xAI), using **your own API key**, and only when you ask for a translation. We send the video's lines (in batches), your glossary/protected terms and the target language. In Student Mode, also the word/sentence you click. We do not send your name, email, browsing history or the video URL. How the provider handles that text is governed by its own policy (free tiers may use data to improve models — check it).
- **Natural voice (Gemini TTS), optional**: only if you pick this voice engine, the text to be spoken (word, line or card) is sent to Google Gemini with your key. Audio is cached in your browser only ("Clear audio cache" button). With the "Browser" engine (default), Aiyori sends nothing (some of the browser's own online voices process text on its servers).
- **Offline mode** (Chrome Translator in the extension / Argos Translate in the app): nothing leaves your device. With no API key, Aiyori uses offline mode only.
- **Local bridge**: the extension talks to the desktop app at `127.0.0.1` (configurable port). That traffic never leaves your computer. The bridge only accepts extension origins and `http://127.0.0.1`, and can require an optional token (`bridge.token` in `config.json`).
- **Site subtitles**: the extension reads the subtitles the player already downloads (YouTube, Netflix, Prime Video, Crunchyroll, HTML5) in order to translate them. Extra fetches are limited to the player's own origin or recognised subtitle URLs, with no cookies sent to third parties.

### Per-title glossary (optional, only when you trigger it)
The "✨ Glossary for this title" / "✨ Create per title" button **never runs on its own**. When you click it, Aiyori sends **only the title** (editable by you) to **AniList, TVMaze and Wikipedia** to look up names and terms; no subtitles, URLs or personal data go to those services. A single call to your chosen AI provider then builds the glossary, which is stored locally only.

### What is stored, and where (local only)
- Extension: the browser's `chrome.storage.local` — settings, **your API key**, translation cache (at most 200 videos, least recently used removed first; 60 days without use) and a backup Study Notebook.
- Desktop app (next to the `.exe`): `config.json` (keys and preferences), `vocabulario.json` (Study Notebook), `glossarios/`, `cache/`, `models/`.
- **None of this is sent to us.** To erase everything: clear the extension's data and delete the app folder. The portable package (`3_Gerar_Portatil.bat`) is built with a clean `config.json`, without your keys.

### Support
The "♥ Support" button (hidden when no link is configured) only opens https:// links (Pix, Ko-fi, LivePix, GitHub) when you click it.

### Contact
Open an issue in the project repository.
