# Aiyori

Translated subtitles for **any video** — movies, series, YouTube, courses, podcasts, documentaries, games and anime — in **10 languages** (`pt-BR`, `en`, `es`, `ja`, `fr`, `de`, `it`, `ko`, `zh-CN`, `ru`), with a **Language Student Mode**.

- 🤖 **Free contextual AI**: Gemini, Groq, OpenRouter (`:free`) or xAI using *your* key. Lines are sent with explicit numeric IDs in batches of up to 50 and matched back by ID, so a skipped or merged line never shifts its neighbours.
- 📴 **100% offline fallback**: no key, no internet or a `429` → Chrome Translator (extension) / Argos Translate (app). It never blocks the video.
- 🎓 **Student Mode**: dual subtitles (study line + support line from the same cue), clickable words explained in context, line repeat, Study Notebook with Anki export.
- 🌐 **Any HTML5 player**: YouTube, Netflix, Prime Video, Crunchyroll and generic players (TED, Video.js, JW Player, Plyr, Shaka, HLS/WebVTT playlists), including hiding the site's own captions.
- 🔒 **Privacy**: no server, no telemetry — see [PRIVACY.md](PRIVACY.md).

## Quick start

| Part | How |
|---|---|
| **Extension** (Chrome/Brave/Edge) | `chrome://extensions` → Developer mode → *Load unpacked* → `extension/` |
| **Desktop app** (Windows) | `1_Instalar_Dependencias.bat` → `2_Iniciar_App.bat` |
| **Portable build** | `3_Gerar_Portatil.bat` → `dist\Aiyori\` (shipped without your keys) |
| **Mobile** | `4_Empacotar_Mobile.bat` → `dist\mobile\*.zip` (Firefox for Android (recommended) and Quetta/Mises (Chromium)) |

Paste your free key in *Settings* (app) or in the extension popup. Without a key, offline mode is used. On sites other than the main players, open the popup and click *Enable on this site*.

## Player shortcuts
`Alt+D` dual subtitles · `Alt+R` repeat line · `Alt+S` save sentence · `Alt+N` native subtitles · `Alt+I` swap emphasis · `Esc` closes the explanation.

## Development
Run from the project folder in PowerShell (Windows). Every command below is **offline** — no AI quota is used.

```powershell
venv\Scripts\python.exe tests\test_api.py --offline              # FastAPI bridge endpoints
venv\Scripts\python.exe tests\test_video_subtitle_extractor.py   # embedded tracks, Student Mode .ass/.srt, video dialog, locales
venv\Scripts\python.exe tests\test_local_player.py               # local Study Player (sessions, remux, HTTP Range, cleanup)
venv\Scripts\python.exe tests\test_glossary_generator.py         # per-title glossary (mocked)
venv\Scripts\python.exe tests\test_study.py
node --check app\player_ui\player.js
node tests\test_parsers.mjs                                        # extension subtitle parsers
venv\Scripts\python.exe -m pytest -q                               # everything above (needs: pip install pytest)
```

`tests\test_uncensored.py` and `tests\test_uncensored_ext.mjs` are **live** tests: they use the API keys in `config.json` and consume quota.

## Legal Notice & Terms of Use
- **Independence and trademarks:** Aiyori is an independent project with no affiliation, sponsorship or endorsement by YouTube, Netflix, Prime Video, Crunchyroll, TED, AniList, TVMaze, Google, Groq or any other rights holder mentioned. All trademarks belong to their respective owners.
- **No DRM, no media download:** the software does not download videos, does not circumvent DRM protection and does not provide protected content; it only works on text subtitle tracks already accessible to the user in the browser.
- **Responsibility and API keys:** each user is responsible for their own keys, quota limits, any costs charged by the AI providers they choose, and for complying with the terms of use of the platforms they access. The faithful/uncensored translation mode only mirrors the original text shown to the user.

License: [MIT](LICENSE).
