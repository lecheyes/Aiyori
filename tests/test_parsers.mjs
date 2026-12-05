// Testes dos parsers de legenda da extensão Aiyori (código real de extension/content.js).
// Uso:  cd tests && npm install jsdom@24 --no-save && node test_parsers.mjs
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { JSDOM } from 'jsdom';

const here = path.dirname(fileURLToPath(import.meta.url));
const src = fs.readFileSync(path.join(here, '..', 'extension', 'content.js'), 'utf8');

// Extrai utilidades + parsers (entre os marcadores de seção) e avalia com um DOMParser real (jsdom)
const a = src.indexOf('  // ------------------------------------------------------------------ utilidades');
const b = src.indexOf('  // ------------------------------------------------------------------ captura');
const { window } = new JSDOM('');
const factory = new Function('DOMParser', 'settings', 'location', 'window', 'document', src.slice(a, b) +
  '\nreturn { detectFormat, parseSubtitle, parseJSON3, parseSRV, parseTTML, parseASS, parseCueBlocks, youtubeId, flowText, groupCues, assPosition };');
const P = factory(window.DOMParser, { skipSigns: true }, { hostname: 'test.local', href: 'https://test.local/' },
  { top: { location: { href: 'https://test.local/' } } }, window.document);

let pass = 0, fail = 0;
const results = [];
function check(group, name, cond, detail = '') {
  if (cond) pass++; else fail++;
  results.push({ group, name, ok: !!cond, detail });
}
const near = (x, y, eps = 0.011) => Math.abs(x - y) <= eps;

// ------------------------------------------------------------------ YouTube json3
{
  const manual = JSON.stringify({
    wireMagic: 'pb3',
    events: [
      { tStartMs: 0, dDurationMs: 1500, id: 1 }, // evento sem segs (estilo) — ignorar
      { tStartMs: 1200, dDurationMs: 2300, segs: [{ utf8: 'Hey guys, ' }, { utf8: 'welcome back!' }] },
      { tStartMs: 3600, dDurationMs: 2000, segs: [{ utf8: "Today we're gonna\nbuild a PC." }] },
      { tStartMs: 5700, dDurationMs: 10, aAppend: 1, segs: [{ utf8: '\n' }] }, // só quebra — ignorar
    ],
  });
  const fmt = P.detectFormat(manual, 'https://www.youtube.com/api/timedtext?v=x&lang=en&fmt=json3');
  const cues = P.parseSubtitle(fmt, manual);
  check('YouTube', 'json3 detectado', fmt === 'json3', fmt);
  check('YouTube', 'json3: 2 falas (ignora eventos sem texto)', cues.length === 2, JSON.stringify(cues));
  check('YouTube', 'json3: tStartMs/dDurationMs → segundos', near(cues[0].start, 1.2) && near(cues[0].end, 3.5));
  check('YouTube', 'json3: segs concatenados', cues[0].text === 'Hey guys, welcome back!', cues[0].text);
  check('YouTube', 'json3: quebra de linha preservada', cues[1].text === "Today we're gonna\nbuild a PC.");

  // legenda automática (ASR): eventos se sobrepõem → cada fala termina quando a próxima começa
  const asr = JSON.stringify({ events: [
    { tStartMs: 0, dDurationMs: 4000, wWinId: 1, segs: [{ utf8: 'so' }, { utf8: ' today', tOffsetMs: 300 }] },
    { tStartMs: 2000, dDurationMs: 4000, wWinId: 1, segs: [{ utf8: 'we are' }, { utf8: ' testing', tOffsetMs: 400 }] },
  ] });
  const asrCues = P.parseSubtitle(P.detectFormat(asr, ''), asr);
  check('YouTube', 'json3 ASR: sobreposição cortada', asrCues.length === 2 && near(asrCues[0].end, 2.0), JSON.stringify(asrCues));

  const srv3 = '<?xml version="1.0" encoding="utf-8" ?><timedtext format="3"><body>' +
    '<p t="1000" d="2000">Hello <s>there</s></p><p t="3500" d="1500">Line &amp; more</p></body></timedtext>';
  const srvCues = P.parseSubtitle(P.detectFormat(srv3, ''), srv3);
  check('YouTube', 'srv3 detectado e lido', srvCues.length === 2 && srvCues[0].text === 'Hello there' && near(srvCues[0].start, 1) && near(srvCues[0].end, 3), JSON.stringify(srvCues));
  check('YouTube', 'srv3: entidades decodificadas', srvCues[1] && srvCues[1].text === 'Line & more');
  check('YouTube', 'videoId de /watch?v=', P.youtubeId('https://www.youtube.com/watch?v=dQw4w9WgXcQ&t=10') === 'dQw4w9WgXcQ');
  check('YouTube', 'videoId de /shorts/', P.youtubeId('https://www.youtube.com/shorts/abcDEF12345') === 'abcDEF12345');
}

// ------------------------------------------------------------------ Netflix TTML (ticks e HH:MM:SS.mmm)
{
  const ticks = `<?xml version="1.0" encoding="utf-8"?>
<tt xmlns="http://www.w3.org/ns/ttml" xmlns:ttp="http://www.w3.org/ns/ttml#parameter" ttp:tickRate="10000000" xml:lang="en">
<body><div>
<p begin="10000000t" end="38000000t">You're late again,<br/>Tanaka-kun!</p>
<p begin="42000000t" end="69000000t"><span>Whatever.</span> Let's go.</p>
</div></body></tt>`;
  const fmt = P.detectFormat(ticks, 'https://ipv4-c001.nflxvideo.net/?o=1');
  const cues = P.parseSubtitle(fmt, ticks);
  check('Netflix', 'TTML detectado', fmt === 'ttml', fmt);
  check('Netflix', 'ticks (tickRate 10.000.000) → segundos', cues.length === 2 && near(cues[0].start, 1) && near(cues[0].end, 3.8), JSON.stringify(cues));
  check('Netflix', '<br/> vira quebra de linha', cues[0] && cues[0].text === "You're late again,\nTanaka-kun!", cues[0] && cues[0].text);
  check('Netflix', '<span> aninhado preservado', cues[1] && cues[1].text === "Whatever. Let's go.");

  const clock = `<tt xmlns="http://www.w3.org/ns/ttml"><body><div>
<p begin="00:00:01.250" end="00:00:03.500">Clock time works.</p>
<p begin="00:01:02.000" dur="2s">Duration attribute.</p></div></body></tt>`;
  const c2 = P.parseSubtitle(P.detectFormat(clock, ''), clock);
  check('Netflix', 'HH:MM:SS.mmm', near(c2[0].start, 1.25) && near(c2[0].end, 3.5), JSON.stringify(c2));
  check('Netflix', 'atributo dur', c2[1] && near(c2[1].start, 62) && near(c2[1].end, 64));
}

// ------------------------------------------------------------------ Prime Video (TTML2 com quadros e VTT)
{
  const ttml2 = `<?xml version="1.0" encoding="UTF-8"?>
<tt xmlns="http://www.w3.org/ns/ttml" xmlns:ttp="http://www.w3.org/ns/ttml#parameter" ttp:frameRate="24" xml:lang="en-US">
<body><div>
<p begin="00:00:01.000" end="00:00:03.800">Hey, old man!<br/>Quit your whining.</p>
<p begin="00:00:04:12" end="00:00:06:23">You got a death wish?</p>
</div></body></tt>`;
  const cues = P.parseSubtitle(P.detectFormat(ttml2, 'https://x.cloudfront.net/sub.ttml2'), ttml2);
  check('Prime Video', 'TTML2 lido', cues.length === 2, JSON.stringify(cues));
  check('Prime Video', 'HH:MM:SS:ff (24 fps)', cues[1] && near(cues[1].start, 4.5) && near(cues[1].end, 6 + 23 / 24));

  const vtt = 'WEBVTT\n\nNOTE Prime\n\n1\n00:00:01.000 --> 00:00:02.500 line:90%\n<c.white>Where are you going?</c>\n\n2\n00:00:03.000 --> 00:00:04.000\nHome.\n';
  const v = P.parseSubtitle(P.detectFormat(vtt, 'https://x/sub.vtt'), vtt);
  check('Prime Video', 'VTT com tags e ajustes de posição', v.length === 2 && v[0].text === 'Where are you going?' && near(v[0].end, 2.5), JSON.stringify(v));
}

// ------------------------------------------------------------------ Crunchyroll (.ass)
{
  const ass = `[Script Info]
ScriptType: v4.00+

[V4+ Styles]
Format: Name, Fontname, Fontsize
Style: Default,Arial,20

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
Dialogue: 0,0:00:01.50,0:00:03.25,Default,,0,0,0,,{\\i1}If I lose this job,{\\i0}\\Nmy family is done for!
Dialogue: 0,0:00:01.50,0:00:03.25,Default,,0,0,0,,If I lose this job,
Dialogue: 0,0:00:04.00,0:00:05.00,Default,,0,0,0,,Same line
Dialogue: 0,0:00:05.00,0:00:06.10,Default,,0,0,0,,Same line
Dialogue: 0,0:00:07.00,0:00:08.00,Default,,0,0,0,,{\\p1}m 0 0 l 100 0 100 100{\\p0}
Dialogue: 0,0:00:09.00,0:00:10.00,Sign,,0,0,0,,{\\pos(10,10)}TEAHOUSE
Dialogue: 0,1:02:03.07,1:02:04.00,Default,,0,0,0,,Soft\\nbreak\\hspace`;
  const cues = P.parseSubtitle(P.detectFormat(ass, 'x.ass'), ass);
  check('Crunchyroll', '.ass detectado', P.detectFormat(ass, 'x.ass') === 'ass');
  check('Crunchyroll', 'tags {\\...} removidas e \\N vira quebra', cues[0] && cues[0].text.startsWith('If I lose this job,\nmy family is done for!'), cues[0] && cues[0].text);
  check('Crunchyroll', 'falas simultâneas agrupadas sem duplicar', cues[0] && cues[0].text.split('\n').length === 2);
  check('Crunchyroll', 'falas idênticas consecutivas emendadas', cues[1] && cues[1].text === 'Same line' && near(cues[1].end, 6.1));
  check('Crunchyroll', 'desenho vetorial {\\p1} e letreiros ignorados', cues.length === 3, JSON.stringify(cues.map((c) => c.text)));
  check('Crunchyroll', 'H:MM:SS.cc com precisão de centésimos', cues[2] && near(cues[2].start, 3723.07, 0.001));
  check('Crunchyroll', '\\n suave e \\h', cues[2] && cues[2].text === 'Soft\nbreak space');
}

// ------------------------------------------------------------------ HTML5 genérico (.srt / .vtt)
{
  const srt = '1\r\n00:00:01,000 --> 00:00:02,000\r\nHello <i>world</i>\r\n\r\n2\r\n00:00:02,500 --> 00:00:04,000\r\nTwo &amp; three\r\nlines\r\n';
  const s = P.parseSubtitle(P.detectFormat(srt, 'aula.srt'), srt);
  check('HTML5 genérico', '.srt detectado', P.detectFormat(srt, 'aula.srt') === 'srt');
  check('HTML5 genérico', '.srt: vírgula nos milissegundos e CRLF', s.length === 2 && near(s[0].start, 1) && near(s[1].start, 2.5), JSON.stringify(s));
  check('HTML5 genérico', '.srt: tags e entidades', s[0].text === 'Hello world' && s[1].text === 'Two & three\nlines');
  const vtt = 'WEBVTT\n\n00:05.000 --> 00:07.250\nShort timestamp form\n';
  const v = P.parseSubtitle(P.detectFormat(vtt, 'curso.vtt'), vtt);
  check('HTML5 genérico', '.vtt com MM:SS.mmm', v.length === 1 && near(v[0].start, 5) && near(v[0].end, 7.25), JSON.stringify(v));
}

// ------------------------------------------------------------------ posição (.ass) e quebras de linha
{
  const ass = `[Script Info]
[V4+ Styles]
Format: Name, Fontname
Style: Default,Arial
Style: TopCenter,Arial
Style: Upper Note,Arial
[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
Dialogue: 0,0:00:01.00,0:00:03.00,Default,,0,0,0,,Fala normal
Dialogue: 0,0:00:01.00,0:00:03.00,Default,,0,0,0,,{\\an8}Placa no topo
Dialogue: 0,0:00:04.00,0:00:06.00,TopCenter,,0,0,0,,Estilo Top
Dialogue: 0,0:00:07.00,0:00:09.00,Upper Note,,0,0,0,,Estilo Upper
Dialogue: 0,0:00:10.00,0:00:12.00,Default,,0,0,0,,{\\an7}Canto superior
Dialogue: 0,0:00:13.00,0:00:15.00,Default,,0,0,0,,{\\an2}Embaixo explícito
Dialogue: 0,0:00:16.00,0:00:18.00,Default,,0,0,0,,Uma frase\\Nquebrada em duas
Dialogue: 0,0:00:19.00,0:00:21.00,Default,,0,0,0,,- Oi!\\N- Tchau!`;
  const S = { skipSigns: false };
  const cues = (() => { const cs = P.parseASS(ass, false); return P.groupCues(cs); })();
  const by = (txt) => cues.find((c) => c.text.includes(txt));
  check('Posição .ass', '\\an8 → top (tags limpas do texto)', by('Placa no topo') && by('Placa no topo').pos === 'top' && by('Placa no topo').text === 'Placa no topo');
  check('Posição .ass', 'estilo Top e Upper → top', by('Estilo Top').pos === 'top' && by('Estilo Upper').pos === 'top');
  check('Posição .ass', '\\an7 → top; \\an2 e Default → bottom', by('Canto superior').pos === 'top' && !by('Embaixo explícito').pos && !by('Fala normal').pos);
  check('Posição .ass', 'falas simultâneas em posições diferentes NÃO se fundem', cues.filter((c) => near(c.start, 1)).length === 2);
  check('Posição .ass', 'assPosition direto', P.assPosition('{\\an9}x', 'Default') === 'top' && P.assPosition('x', 'Signs') === 'top' && P.assPosition('x', 'Default') === 'bottom');
  check('Quebras', 'flowText: \\N simples vira espaço', P.flowText('Uma frase\nquebrada em duas') === 'Uma frase quebrada em duas');
  check('Quebras', 'flowText: mantém quebra antes de "- " e "— "', P.flowText('- Oi!\n- Tchau!') === '- Oi!\n- Tchau!' && P.flowText('Ele disse\n— Vamos') === 'Ele disse\n— Vamos');
  check('Quebras', 'flowText: 4 linhas estreitas → 1 linha; vazio seguro', P.flowText('a\nb\nc\nd') === 'a b c d' && P.flowText('') === '' && P.flowText(null) === '');
  check('Quebras', 'duas falas simultâneas viram diálogo "- "', by('Oi!') && by('Oi!').text.startsWith('- Oi!'), JSON.stringify(by('Oi!')));
  const same = P.groupCues([{ start: 1, end: 2, text: 'A' }, { start: 1, end: 2, text: 'B' }]);
  check('Quebras', 'groupCues de 2 falas simultâneas: "- A\\n- B" e flowText preserva', same.length === 1 && same[0].text === '- A\n- B' && P.flowText(same[0].text) === '- A\n- B', JSON.stringify(same));
}

// ------------------------------------------------------------------ relatório
const groups = [...new Set(results.map((r) => r.group))];
for (const g of groups) {
  const rs = results.filter((r) => r.group === g);
  const ok = rs.every((r) => r.ok);
  console.log(`${ok ? '✔' : '✖'} ${g}: ${rs.filter((r) => r.ok).length}/${rs.length}`);
  for (const r of rs) if (!r.ok) console.log(`    ✖ ${r.name}  ${r.detail}`);
}
console.log(`\nTotal: ${pass} ok, ${fail} falha(s)`);
process.exit(fail ? 1 : 0);
