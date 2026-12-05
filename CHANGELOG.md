# Changelog

## v1.0.0
First public release.

- Translated subtitles on YouTube, Netflix, Prime Video, Crunchyroll and HTML5 players in 10 languages; optional free AI (Gemini, Groq, OpenRouter, xAI) with a 100% offline fallback.
- 1:1 subtitle sync: every cue is a single object (`id`, start, end, original, study, support); the overlay and Student Mode always render the study and support lines from the same cue, also after seeking and with overlapping `.ass` lines.
- AI alignment guard: lines are sent with explicit IDs in batches of at most 50 and parsed by ID; merged, duplicated or extra IDs make the batch split and retry instead of shifting neighbouring lines; only missing IDs are re-sent.
- Generic HTML5 players (TED, Video.js, JW Player, Plyr, Shaka): HLS subtitle playlists are assembled with `#EXT-X-DISCONTINUITY` offsets (e.g. intro clips), per-language segmented WebVTT tracks are never mixed, chapters/metadata/thumbnail tracks are ignored, captures made before playback starts are kept, and "Hide native subtitles" also hides custom `<div>` caption boxes.
- Episode/video switch without reload (Crunchyroll, YouTube, Netflix, Prime Video): full session reset on route, source or player change; the previous episode's subtitles never come back from the replay/capture caches, late translations of the previous video are discarded, and cached translations only return once the new media is loaded.
- Settings changed with a video open (study/support language, source, style, glossary) cancel the running translation and never reuse the cache of another combination; the translation cache is LRU (200 videos).
- Crunchyroll subtitle folders such as `ptbr`/`enus` are recognised as languages, so the target-language file is never picked as the original.
- First run without any translator shows a clear hint (paste a free key or open the app); the overlay font no longer triggers CSP errors on regular sites.
- Track choice follows the caption language selected in the player, then the page language, then English.
- "Translation active" only when the cues have valid timestamps that fit the current video.
- Standalone mode: with an AI key the translation never touches `127.0.0.1`; background calls to a closed desktop app back off for 2 minutes.
- Student Mode (dual subtitles, swapped emphasis, clickable words, Study Notebook + Anki), paired `\an8` subtitles, native subtitle hiding.
- Per-title glossary (100% opt-in) and custom glossaries.
- Onboarding: welcome page (language, free key, "Test connection") and "Enable on this site" for generic players.
- Lean permissions: content scripts only on the main players; `<all_urls>` is optional.
- Mobile: ↺ and ★ buttons in the mini panel, one line per position on short videos; Firefox for Android (≥128, `data_collection_permissions`) and a Chromium package (Quetta/Mises).
- Unobtrusive support link: nothing shows without configured links; "Don't show again"; `https://` links only.
- Leak-proof build/release: `3_Gerar_Portatil.bat` writes a key-free `config.json` and an empty `vocabulario.json`; `5_Gerar_Release_v1.bat` scans `dist/` and the zips.
