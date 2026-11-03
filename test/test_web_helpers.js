/**
 * test_web_helpers.js - Tests the pure functions of the web page (offline, needs Node).
 *
 * Usage: node test/test_web_helpers.js
 */

const path = require('path');
const helpers = require(path.join(__dirname, '..', 'web', 'static', 'helpers.js'));

let failures = 0;
function expect(name, condition) {
  console.log((condition ? 'OK    ' : 'FAIL  ') + name);
  if (!condition) failures++;
}
const same = (a, b) => JSON.stringify(a) === JSON.stringify(b);

// ---------- guessLanguage ----------
expect('Spanish is recognized', helpers.guessLanguage('Agrega al calendario una cita con el dentista para mañana') === 'es');
expect('English is recognized', helpers.guessLanguage('What do I have on my calendar for tomorrow?') === 'en');
expect('a Spanish sentence with ¿ and ñ', helpers.guessLanguage('¿Cuánto cuesta el año?') === 'es');
expect('a short English answer', helpers.guessLanguage('Done, it has been added to your calendar.') === 'en');
expect('a short Spanish answer', helpers.guessLanguage('Listo, ya quedó agregado a tu calendario.') === 'es');
expect('mixed text follows the majority', helpers.guessLanguage('Team dinner el sábado, I have to bring the wine') === 'en');
expect('text with no clues uses the fallback', helpers.guessLanguage('12345 ???', 'es') === 'es' && helpers.guessLanguage('', 'en') === 'en');
expect('a missing fallback defaults to English', helpers.guessLanguage('xyz') === 'en');

// ---------- textForSpeech ----------
expect('links are removed', helpers.textForSpeech('Mira https://www.petco.com.mx/p/1?a=b ahora') === 'Mira ahora');
expect('markdown links keep their label', helpers.textForSpeech('See [the store](https://x.com/y) today') === 'See the store today');
expect('markdown marks and bullets disappear', helpers.textForSpeech('**Total:**\n- one\n- two') === 'Total: one. two');
expect('text that is only punctuation or marks is not read', helpers.textForSpeech('...') === '' && helpers.textForSpeech('**  **') === '' && helpers.textForSpeech('📅 ✅') === '');
expect('emphasis characters are gone', !/[*_`#]/.test(helpers.textForSpeech('**bold** _italic_ `code` # title')));
expect('emoji are removed', helpers.textForSpeech('Listo 📅 ✅ hecho') === 'Listo hecho');
expect('line breaks become pauses', helpers.textForSpeech('Hola\nAdiós') === 'Hola. Adiós');
expect('no doubled punctuation', helpers.textForSpeech('Fin.\n\nOtra cosa.') === 'Fin. Otra cosa.');
expect('prices and numbers are kept', helpers.textForSpeech('Cuesta $3,345.00 MXN') === 'Cuesta $3,345.00 MXN');
expect('empty input gives empty output', helpers.textForSpeech('') === '' && helpers.textForSpeech('   \n ') === '');

// ---------- splitSentences ----------
expect('short text stays in one chunk', same(helpers.splitSentences('Hola. ¿Cómo estás?'), ['Hola. ¿Cómo estás?']));
const long = 'Primera frase corta. '.repeat(30).trim();
const chunks = helpers.splitSentences(long, 100);
expect('long text is cut into chunks within the limit', chunks.length > 1 && chunks.every((c) => c.length <= 100));
expect('no words are lost when cutting', chunks.join(' ').replace(/\s+/g, ' ') === long);
const giant = 'palabra '.repeat(100).trim();
const giantChunks = helpers.splitSentences(giant, 60);
expect('a sentence with no punctuation is cut at spaces', giantChunks.length > 1 && giantChunks.every((c) => c.length <= 60));
expect('empty text gives no chunks', same(helpers.splitSentences(''), []));

// ---------- pickVoice ----------
const voices = [
  { name: 'A', lang: 'en-GB' }, { name: 'B', lang: 'es-ES' }, { name: 'C', lang: 'es_MX' }, { name: 'D', lang: 'en-US' },
];
expect('Spanish prefers Mexican Spanish', helpers.pickVoice(voices, 'es').name === 'C');
expect('English prefers US English', helpers.pickVoice(voices, 'en').name === 'D');
expect('any region is accepted when the preferred one is missing', helpers.pickVoice([{ name: 'X', lang: 'es-AR' }], 'es').name === 'X');
expect('no voice for the language gives null', helpers.pickVoice([{ name: 'A', lang: 'en-US' }], 'es') === null);
expect('no voices at all gives null', helpers.pickVoice([], 'en') === null && helpers.pickVoice(undefined, 'en') === null);

// ---------- recording format ----------
expect('the first supported format wins', helpers.pickRecordingType((t) => t === 'audio/webm') === 'audio/webm');
expect('webm with opus is preferred', helpers.pickRecordingType(() => true) === 'audio/webm;codecs=opus');
expect('Safari-style mp4 is found', helpers.pickRecordingType((t) => t === 'audio/mp4') === 'audio/mp4');
expect('nothing supported gives an empty string', helpers.pickRecordingType(() => false) === '');
expect('extensions follow the format',
  helpers.extensionForType('audio/webm;codecs=opus') === 'webm' && helpers.extensionForType('audio/mp4') === 'm4a'
  && helpers.extensionForType('audio/ogg;codecs=opus') === 'ogg' && helpers.extensionForType('') === 'webm');

// ---------- timer ----------
expect('seconds are shown as m:ss', helpers.formatSeconds(0) === '0:00' && helpers.formatSeconds(75) === '1:15' && helpers.formatSeconds(9.9) === '0:09');
expect('a negative time is shown as zero', helpers.formatSeconds(-5) === '0:00');

const links = (text) => helpers.splitLinks(text).filter((p) => p.href).map((p) => p.href);
const rebuilt = (text) => helpers.splitLinks(text).map((p) => p.text).join('');
expect('plain text has no links', same(helpers.splitLinks('hola'), [{ text: 'hola' }]));
expect('a link is found', same(links('mira https://a.com/x?y=1 ya'), ['https://a.com/x?y=1']));
expect('the final period stays out of the link', same(links('ve a https://a.com/x.'), ['https://a.com/x']));
expect('so do commas and a closing bracket', same(links('(https://a.com/x), y https://b.com,'), ['https://a.com/x', 'https://b.com']));
expect('a bracket that belongs to the link stays', same(links('https://a.com/f_(x)'), ['https://a.com/f_(x)']));
expect('several links', same(links('https://a.com y http://b.mx/p'),['https://a.com', 'http://b.mx/p']));
expect('other schemes are never links', same(links('javascript:alert(1) ftp://x.com data:text/html,hi'), []));
expect('a bare scheme is not a link', same(links('https:// y'), []));
expect('the pieces always rebuild the original text', ['a https://x.com/a. b', 'https://x.com', '(https://a.com/f_(x)) fin', ''].every((t) => rebuilt(t) === t));
expect('an empty or missing text gives no pieces', helpers.splitLinks('').length === 0 && helpers.splitLinks(null).length === 0);

console.log('');
if (failures) {
  console.log(failures + ' check(s) FAILED');
  process.exit(1);
}
console.log('All web helper checks passed.');
