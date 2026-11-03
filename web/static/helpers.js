/**
 * helpers.js - Small pure functions used by the page.
 *
 * They touch neither the page nor the network, so test/test_web_helpers.js can
 * test them with Node. Nothing here needs a modern-only syntax (no regex lookbehind),
 * because one unsupported feature would stop the whole script on older phones.
 */
(function (root) {
  "use strict";

  // Common words of each language: enough to tell Spanish from English in a sentence or two.
  // Words that exist in both languages ("a", "no", "me", "he", "son") are left out on purpose.
  const SPANISH_WORDS = new Set((
    "el la los las un una unos unas de del al que y en es por con para se te lo mi tu su como pero si sí " +
    "qué cómo cuál cuáles cuándo dónde hoy mañana ayer tengo tienes tiene hay está están fue muy también ya " +
    "o le les nos este esta eso esto cita agenda agrega agregar dime dame busca quiero puedes cuánto precio " +
    "gracias hola buenos días tarde noche más menos sobre desde hasta porque donde cuando listo"
  ).split(" "));
  const ENGLISH_WORDS = new Set((
    "the an of to and in is it that for with as on at by this be are was were you your my i we they what " +
    "how when where who which today tomorrow yesterday have has had do does did can could would should add " +
    "schedule tell give find want please thanks hello hi good morning evening night more less about from " +
    "until because price weather done sure"
  ).split(" "));

  /** "es" or "en" for a piece of text; `fallback` when it cannot tell. */
  function guessLanguage(text, fallback) {
    const words = String(text).toLowerCase().match(/[a-záéíóúüñ]+/g) || [];
    let spanish = 0;
    let english = 0;
    for (const word of words) {
      if (SPANISH_WORDS.has(word)) spanish++;
      if (ENGLISH_WORDS.has(word)) english++;
    }
    if (/[¿¡ñ]/i.test(text)) spanish += 2;
    if (/[áéíóú]/i.test(text)) spanish += 1;
    if (spanish > english) return "es";
    if (english > spanish) return "en";
    return fallback || "en";
  }

  /** Turns an answer into text that sounds right when read aloud: no links, marks or emoji. */
  function textForSpeech(text) {
    const spoken = String(text)
      .trim()
      .replace(/\[([^\]]+)\]\([^)]*\)/g, "$1") // [label](url) -> label
      .replace(/https?:\/\/\S+/gi, "") // bare links are not read
      .replace(/[`*_#>~|]/g, " ") // markdown marks
      .replace(/^\s*[-•·]\s+/gm, "") // list bullets
      .replace(/\p{Extended_Pictographic}/gu, "") // emoji
      .replace(/[‍️]/g, "")
      .replace(/([.!?…:;,])\s*\n+\s*/g, "$1 ") // a line that already ends in punctuation needs no extra pause
      .replace(/\s*\n+\s*/g, ". ") // other line breaks become pauses
      .replace(/([.!?…])(\s*\.)+/g, "$1") // no "..", ". ."
      .replace(/\s{2,}/g, " ")
      .trim();
    return /[\p{L}\p{N}]/u.test(spoken) ? spoken : ""; // Nothing but punctuation: nothing to say.
  }

  /** Cuts text into chunks of at most `maxLength` characters, at sentence ends when possible. */
  function splitSentences(text, maxLength) {
    const limit = maxLength || 180;
    const sentences = String(text).match(/[^.!?…]+[.!?…]*\s*/g) || [];
    const chunks = [];
    let current = "";
    for (const raw of sentences) {
      const sentence = raw.trim();
      if (!sentence) continue;
      const joined = current ? current + " " + sentence : sentence;
      if (joined.length <= limit) {
        current = joined;
      } else {
        if (current) chunks.push(current);
        current = sentence;
      }
      while (current.length > limit) { // A single sentence that is too long: cut it at a space.
        let cut = current.lastIndexOf(" ", limit);
        if (cut < limit / 2) cut = limit;
        chunks.push(current.slice(0, cut).trim());
        current = current.slice(cut).trim();
      }
    }
    if (current) chunks.push(current);
    return chunks;
  }

  const PREFERRED_REGIONS = { es: ["es-mx", "es-us", "es-es"], en: ["en-us", "en-gb"] };

  /** The best installed voice for "es" or "en", or null if there is none. */
  function pickVoice(voices, language) {
    const tag = (voice) => String(voice.lang || "").toLowerCase().replace("_", "-");
    const matching = (voices || []).filter((voice) => tag(voice).indexOf(language) === 0);
    if (!matching.length) return null;
    for (const region of PREFERRED_REGIONS[language] || []) {
      const exact = matching.find((voice) => tag(voice) === region);
      if (exact) return exact;
    }
    return matching[0];
  }

  /** The first recording format the browser supports (`isSupported` is MediaRecorder.isTypeSupported). */
  function pickRecordingType(isSupported) {
    const candidates = ["audio/webm;codecs=opus", "audio/webm", "audio/mp4", "audio/ogg;codecs=opus", "audio/ogg"];
    for (const type of candidates) {
      if (isSupported(type)) return type;
    }
    return "";
  }

  /** File extension for a recording type, e.g. "audio/webm;codecs=opus" -> "webm". */
  function extensionForType(type) {
    const base = String(type || "").split(";")[0].toLowerCase();
    if (base === "audio/mp4" || base === "audio/x-m4a") return "m4a";
    if (base === "audio/ogg") return "ogg";
    return "webm";
  }

  /** 75 -> "1:15" */
  function formatSeconds(seconds) {
    const whole = Math.max(0, Math.floor(seconds));
    return Math.floor(whole / 60) + ":" + String(whole % 60).padStart(2, "0");
  }

  /**
   * Splits text into plain and link pieces: [{text}, {text, href}, ...]. Only http(s) addresses
   * become links, and the punctuation that ends a sentence stays outside the link.
   */
  function splitLinks(text) {
    const source = String(text || "");
    const pieces = [];
    const pattern = /https?:\/\/[^\s<>"]+/g;
    let last = 0;
    let match;
    while ((match = pattern.exec(source)) !== null) {
      let url = match[0];
      // A closing bracket belongs to the link only when it has its opening one inside.
      for (;;) {
        const end = url.charAt(url.length - 1);
        const opener = end === ")" ? "(" : end === "]" ? "[" : "";
        if (".,;:!?'’”*".indexOf(end) !== -1 || (opener && url.split(opener).length < url.split(end).length)) {
          url = url.slice(0, -1);
        } else break;
      }
      if (!/^https?:\/\/[^\s\/?#]+/.test(url)) continue;
      if (match.index > last) pieces.push({ text: source.slice(last, match.index) });
      pieces.push({ text: url, href: url });
      last = match.index + url.length;
      pattern.lastIndex = last;
    }
    if (last < source.length) pieces.push({ text: source.slice(last) });
    return pieces;
  }

  const api = { splitLinks, guessLanguage, textForSpeech, splitSentences, pickVoice, pickRecordingType, extensionForType, formatSeconds };
  if (typeof module !== "undefined" && module.exports) {
    module.exports = api; // Node (tests)
  } else {
    root.Helpers = api; // The browser
  }
})(typeof window !== "undefined" ? window : globalThis);
