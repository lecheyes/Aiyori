// Aiyori — "Voz e Pronúncia" nas páginas da extensão (popup e cartões).
// Motores (settings.ttsEngine): 'native' = speechSynthesis do navegador · 'gemini' = Voz Natural, sintetizada pelo
// background (chave Gemini salva + cache local). Se o Gemini falhar, a voz do navegador assume em silêncio.
(function (root) {
  'use strict';
  const BCP47 = { 'pt-BR': 'pt-BR', en: 'en-US', es: 'es-ES', ja: 'ja-JP', fr: 'fr-FR', de: 'de-DE', it: 'it-IT', ko: 'ko-KR', 'zh-CN': 'zh-CN', ru: 'ru-RU' };
  const GEMINI_VOICES = ['Kore', 'Puck', 'Charon', 'Fenrir', 'Aoede', 'Leda', 'Orus', 'Zephyr', 'Callirrhoe', 'Autonoe', 'Enceladus', 'Iapetus',
    'Umbriel', 'Algieba', 'Despina', 'Erinome', 'Algenib', 'Rasalgethi', 'Laomedeia', 'Achernar', 'Alnilam', 'Schedar', 'Gacrux', 'Pulcherrima',
    'Achird', 'Zubenelgenubi', 'Vindemiatrix', 'Sadachbia', 'Sadaltager', 'Sulafat'];
  const baseOf = (code) => String(code || '').replace('_', '-').split('-')[0].toLowerCase();

  const nativeAvailable = () => 'speechSynthesis' in root && typeof root.SpeechSynthesisUtterance !== 'undefined';
  const available = (prefs = {}) => prefs.ttsEngine === 'gemini' || nativeAvailable();
  const voices = () => (nativeAvailable() ? root.speechSynthesis.getVoices() || [] : []);

  // "Automática": vozes neurais/online primeiro, SAPI5 comuns por último
  function voiceScore(v) {
    const name = String(v.name || '');
    let score = 0;
    [[/natural/i, 50], [/neural/i, 40], [/online/i, 30], [/google/i, 20], [/enhanced|premium/i, 10]].forEach(([re, pts]) => { if (re.test(name)) score += pts; });
    if (v.localService === false) score += 5;
    return score;
  }
  const rankVoices = (list) => [...list].sort((a, b) => voiceScore(b) - voiceScore(a));

  function pickVoice(list, lang, chosen) {
    const code = String(BCP47[lang] || lang || 'en-US').toLowerCase();
    const same = list.filter((v) => baseOf(v.lang) === baseOf(code));
    return same.find((v) => v.name === chosen) // empate de pontos: prefere a mesma região (pt-BR antes de pt-PT)
      || rankVoices(same.sort((a, b) => Number(String(b.lang).toLowerCase() === code) - Number(String(a.lang).toLowerCase() === code)))[0] || null;
  }

  let player = null;  // <audio> do Gemini em andamento
  let sequence = 0;   // um pedido novo cancela o anterior

  function stop() {
    sequence++;
    if (player) { player.pause(); URL.revokeObjectURL(player.src); player = null; }
    if (nativeAvailable()) root.speechSynthesis.cancel();
  }

  function speakNative(text, lang, prefs) {
    if (!nativeAvailable()) return false;
    try {
      const u = new root.SpeechSynthesisUtterance(String(text));
      u.lang = BCP47[lang] || lang || 'en-US';
      u.rate = Number(prefs.ttsRate) || 1;
      const voice = pickVoice(voices(), lang, prefs.ttsVoice);
      if (voice) u.voice = voice;
      root.speechSynthesis.cancel();
      root.speechSynthesis.speak(u);
      return true;
    } catch (_) { return false; }
  }

  function wavBlob(base64) {
    const bin = root.atob(base64);
    const bytes = new Uint8Array(bin.length);
    for (let i = 0; i < bin.length; i++) bytes[i] = bin.charCodeAt(i);
    return new Blob([bytes], { type: 'audio/wav' });
  }

  async function speakGemini(text, prefs, mine) {
    const r = await root.chrome.runtime.sendMessage({ type: 'ta:tts', text: String(text), voice: prefs.ttsGeminiVoice || '' });
    if (mine !== sequence) return { superseded: true };
    if (!r || !r.ok) return { code: (r && r.code) || 'tts_failed' };
    const audio = new root.Audio(URL.createObjectURL(wavBlob(r.audio)));
    audio.preservesPitch = true;
    audio.defaultPlaybackRate = audio.playbackRate = Number(prefs.ttsRate) || 1;
    audio.addEventListener('ended', () => URL.revokeObjectURL(audio.src));
    player = audio;
    await audio.play();
    return {};
  }

  // Devolve { engine: motor que falou, fallback?: motivo de o Gemini não ter sido usado }
  async function speak(text, lang, prefs = {}) {
    if (!text) return { engine: '' };
    stop();
    const mine = sequence;
    let fallback = '';
    if (prefs.ttsEngine === 'gemini') {
      try {
        const r = await speakGemini(text, prefs, mine);
        if (!r.code) return { engine: 'gemini' };
        fallback = r.code;
      } catch (_) { fallback = 'tts_failed'; }
      if (mine !== sequence) return { engine: '' };
    }
    return { engine: speakNative(text, lang, prefs) ? 'native' : '', ...(fallback ? { fallback } : {}) };
  }

  root.AiyoriTTS = { BCP47, GEMINI_VOICES, available, nativeAvailable, voices, voiceScore, rankVoices, pickVoice, speak, stop, baseOf };
})(globalThis);
