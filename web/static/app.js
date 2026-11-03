/**
 * app.js - The assistant's web page: conversation, microphone, spoken answers,
 * ratings, event cards with Undo, and sign-in.
 *
 * Everything the assistant says is put on the page as TEXT (textContent), never as
 * HTML, so an answer can never inject markup or scripts into the page.
 */
(function () {
  "use strict";

  const MAX_RECORD_SECONDS = 120; // A recording is stopped by itself after this long.
  const MAX_LOG = 60; // Messages kept on this device so a reload does not empty the screen.
  const STORAGE_LOG = "assistant.log";
  const STORAGE_SPEAK = "assistant.speak";

  // ---------- Texts of the page (Spanish and English) ----------
  const STRINGS = {
    en: {
      placeholder: "Message", send: "Send", talk: "Talk", stopRecording: "Stop", photo: "Add a photo", removePhoto: "Remove photo",
      logout: "Sign out", undo: "Undo", good: "Good answer", bad: "Bad answer", stopSpeaking: "Stop",
      speak_auto: "Speaking: answers to voice messages", speak_on: "Speaking: all answers", speak_off: "Speaking: off",
      loginTitle: "Sign in", loginReady: "Press the button to sign in on this device.",
      loginNeedLink: "Ask your bot for a sign-in link: send /weblink in Telegram.", loginButton: "Sign in",
      thinking: "Thinking…", listening: "Listening…", transcribing: "Transcribing…", speaking: "Speaking…",
      micDenied: "The microphone is blocked. Allow it in the browser settings.",
      micUnavailable: "The microphone needs a secure connection (https) or localhost.",
      micNone: "No microphone found.", nothingHeard: "I could not hear anything.",
      correctionHint: "What should I have done differently?", error: "Something went wrong. Try again.",
      offline: "Cannot reach the server.", thanks: "Thanks!", noted: "Noted: tell me what was wrong", deleted: "Deleted", welcome: "Hi. Type, or tap the microphone and talk.",
    },
    es: {
      placeholder: "Mensaje", send: "Enviar", talk: "Hablar", stopRecording: "Parar", photo: "Añadir una foto", removePhoto: "Quitar la foto",
      logout: "Cerrar sesión", undo: "Deshacer", good: "Buena respuesta", bad: "Mala respuesta", stopSpeaking: "Parar",
      speak_auto: "Voz: respuestas a mensajes de voz", speak_on: "Voz: todas las respuestas", speak_off: "Voz: apagada",
      loginTitle: "Iniciar sesión", loginReady: "Pulsa el botón para entrar en este dispositivo.",
      loginNeedLink: "Pídele a tu bot un enlace de acceso: envía /weblink en Telegram.", loginButton: "Entrar",
      thinking: "Pensando…", listening: "Escuchando…", transcribing: "Transcribiendo…", speaking: "Hablando…",
      micDenied: "El micrófono está bloqueado. Permítelo en los ajustes del navegador.",
      micUnavailable: "El micrófono necesita una conexión segura (https) o localhost.",
      micNone: "No encuentro ningún micrófono.", nothingHeard: "No he oído nada.",
      correctionHint: "¿Qué debí hacer distinto?", error: "Algo ha fallado. Inténtalo de nuevo.",
      offline: "No hay conexión con el servidor.", thanks: "¡Gracias!", noted: "Anotado: dime qué estuvo mal", deleted: "Borrado", welcome: "Hola. Escribe, o pulsa el micrófono y habla.",
    },
  };
  const uiLanguage = String(navigator.language || "en").toLowerCase().indexOf("es") === 0 ? "es" : "en";
  const t = (key) => (STRINGS[uiLanguage][key] !== undefined ? STRINGS[uiLanguage][key] : STRINGS.en[key] || key);

  // ---------- Elements ----------
  const $ = (id) => document.getElementById(id);
  const ui = {
    actions: $("actions"), speakToggle: $("speakToggle"), logout: $("logout"),
    login: $("login"), loginTitle: $("loginTitle"), loginText: $("loginText"), loginButton: $("loginButton"), loginError: $("loginError"),
    chat: $("chat"), messages: $("messages"), status: $("status"), statusText: $("statusText"), statusStop: $("statusStop"),
    composer: $("composer"), preview: $("preview"), previewImage: $("previewImage"), removePhoto: $("removePhoto"),
    attach: $("attach"), photo: $("photo"), text: $("text"), send: $("send"), mic: $("mic"),
  };

  // ---------- State ----------
  let messages = [];
  let nextId = 1;
  let busy = false; // True while a message is being transcribed, answered or spoken-to.
  let awaitingCorrection = false; // After a thumbs-down, the next message is the correction.
  let photoFile = null;
  let speakMode = readSetting(STORAGE_SPEAK, "auto"); // "auto" | "on" | "off"
  let recorder = null;
  let recordedChunks = [];
  let microphone = null;
  let recordTimer = null;
  let recordStartedAt = 0;
  let speaking = false;
  let voices = [];
  let speechUnlocked = false;

  // ---------- Small utilities ----------
  function readSetting(key, fallback) {
    try { return window.localStorage.getItem(key) || fallback; } catch (error) { return fallback; }
  }
  function writeSetting(key, value) {
    try { window.localStorage.setItem(key, value); } catch (error) { /* Private mode: not saved. */ }
  }
  function loadLog() {
    try {
      const saved = JSON.parse(window.localStorage.getItem(STORAGE_LOG) || "[]");
      return Array.isArray(saved) ? saved.filter((m) => m && !m.pending && !m.transient) : [];
    } catch (error) { return []; }
  }
  function saveLog() {
    const keep = messages.filter((m) => !m.pending && !m.transient).slice(-MAX_LOG);
    writeSetting(STORAGE_LOG, JSON.stringify(keep));
  }
  function clearLog() {
    try { window.localStorage.removeItem(STORAGE_LOG); } catch (error) { /* ignore */ }
  }

  async function request(path, options) {
    const response = await fetch(path, Object.assign({ credentials: "same-origin" }, options));
    let data = {};
    try { data = await response.json(); } catch (error) { /* An empty or non-JSON body. */ }
    return { status: response.status, ok: response.ok, data: data };
  }
  const postJson = (path, body) => request(path, {
    method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body),
  });

  // ---------- Rendering ----------
  function element(tag, className, text) {
    const node = document.createElement(tag);
    if (className) node.className = className;
    if (text !== undefined) node.textContent = text;
    return node;
  }

  /** Writes text into a node, turning http(s) addresses into links (never through innerHTML). */
  function appendWithLinks(node, text) {
    Helpers.splitLinks(text).forEach(function (piece) {
      if (!piece.href) { node.appendChild(document.createTextNode(piece.text)); return; }
      const link = element("a", "", piece.text);
      link.href = piece.href;
      link.target = "_blank";
      link.rel = "noopener noreferrer";
      node.appendChild(link);
    });
  }

  function ratingBox(message) {
    const box = element("div", "rating");
    [[1, "👍", t("good")], [-1, "👎", t("bad")]].forEach(function (entry) {
      const button = element("button", "", entry[1]);
      button.type = "button";
      button.setAttribute("aria-label", entry[2]);
      button.setAttribute("aria-pressed", String(message.rated === entry[0]));
      button.disabled = message.rated !== undefined;
      button.addEventListener("click", function () { rate(message, entry[0]); });
      box.appendChild(button);
    });
    if (message.rated !== undefined) box.appendChild(element("span", "rating-note", t(message.rated === 1 ? "thanks" : "noted")));
    return box;
  }

  function cardBox(message, card) {
    const box = element("div", "card");
    if (card.deleted) {
      box.appendChild(element("p", "card-note", "↩ " + t("deleted") + ": " + card.title));
      return box;
    }
    const body = element("div", "card-body");
    body.appendChild(element("pre", "card-text", card.text));
    if (card.error) body.appendChild(element("p", "card-error", card.error));
    box.appendChild(body);
    const undo = element("button", "undo", "↩");
    undo.type = "button";
    undo.setAttribute("aria-label", t("undo") + ": " + card.title);
    undo.addEventListener("click", function () { undoCard(message, card); });
    box.appendChild(undo);
    return box;
  }

  function messageNode(message) {
    const item = element("li", "msg " + message.role);
    item.dataset.id = String(message.id);
    const bubble = element("div", "bubble");
    if (message.pending) {
      bubble.classList.add("pending");
      bubble.setAttribute("aria-label", t("thinking"));
      for (let i = 0; i < 3; i++) bubble.appendChild(element("span", "dot"));
    } else {
      if (message.voice) bubble.appendChild(document.createTextNode("🎤 "));
      appendWithLinks(bubble, message.text);
    }
    item.appendChild(bubble);
    if (message.role === "assistant" && message.answerId && !message.pending) item.appendChild(ratingBox(message));
    (message.cards || []).forEach(function (card) { item.appendChild(cardBox(message, card)); });
    return item;
  }

  function scrollToEnd() {
    ui.messages.scrollTop = ui.messages.scrollHeight;
  }

  function renderOne(message) {
    const existing = ui.messages.querySelector('[data-id="' + message.id + '"]');
    const node = messageNode(message);
    if (existing) existing.replaceWith(node); else ui.messages.appendChild(node);
    scrollToEnd();
  }

  function renderAll() {
    ui.messages.textContent = "";
    messages.forEach(function (message) { ui.messages.appendChild(messageNode(message)); });
    scrollToEnd();
  }

  function addMessage(fields) {
    const message = Object.assign({ id: nextId++, cards: [] }, fields);
    messages.push(message);
    renderOne(message);
    saveLog();
    return message;
  }

  function notice(text) { // A message from the page itself (an error, a hint): not saved.
    return addMessage({ role: "error", text: text, transient: true });
  }

  function setStatus(text, stoppable, onStop) {
    if (!text) { ui.status.hidden = true; return; }
    ui.statusText.textContent = text;
    ui.statusStop.hidden = !stoppable;
    ui.statusStop.textContent = stoppable ? t("stopSpeaking") : "";
    ui.statusStop.onclick = onStop || null;
    ui.status.hidden = false;
  }

  function setBusy(value) {
    busy = value;
    ui.send.disabled = value;
    ui.attach.disabled = value;
    ui.mic.disabled = value && !recorder;
    ui.composer.setAttribute("aria-busy", String(value));
  }

  // ---------- Talking to the assistant ----------
  async function deliver(text, withVoice) {
    // `withVoice`: the user spoke, so the answer is worded for speaking (and read aloud in "auto").
    const image = photoFile;
    clearPhoto();
    addMessage({ role: "user", text: text || "📷", voice: withVoice });
    const pending = addMessage({ role: "assistant", pending: true, text: "" });
    setStatus(t("thinking"));
    resetPlaceholder();
    const form = new FormData();
    form.append("text", text);
    form.append("voice", withVoice || speakMode === "on" ? "1" : "0");
    if (image) form.append("image", image, image.name || "photo.jpg");

    let result;
    try {
      result = await request("/api/chat", { method: "POST", body: form });
    } catch (error) {
      removeMessage(pending);
      notice(t("offline"));
      return;
    } finally {
      setStatus("");
    }
    removeMessage(pending);
    if (result.status === 401) { showLogin(null); return; }

    if (!result.ok) {
      const cards = (result.data.cards || []).map(cardFromServer);
      notice(result.data.message || t("error"));
      if (cards.length) addMessage({ role: "assistant", text: "", cards: cards });
      return;
    }
    addMessage({
      role: "assistant", text: result.data.text, answerId: result.data.answer_id,
      cards: (result.data.cards || []).map(cardFromServer),
    });
    if (speakMode === "on" || (speakMode === "auto" && withVoice)) speak(result.data.text);
  }

  function cardFromServer(card) {
    return { text: card.text, token: card.undo_token, title: card.title };
  }

  function removeMessage(message) {
    messages = messages.filter(function (m) { return m !== message; });
    const node = ui.messages.querySelector('[data-id="' + message.id + '"]');
    if (node) node.remove();
  }

  async function submit(text, withVoice) {
    text = (text || "").trim();
    if (busy || (!text && !photoFile)) return;
    stopSpeaking();
    setBusy(true);
    try { await deliver(text, withVoice); } finally { setBusy(false); }
  }

  async function rate(message, rating) {
    message.rated = rating;
    renderOne(message);
    saveLog();
    try { await postJson("/api/rate", { answer_id: message.answerId, rating: rating }); } catch (error) { /* A lost rating is not worth an error. */ }
    if (rating === -1) {
      awaitingCorrection = true;
      ui.text.placeholder = t("correctionHint");
      ui.text.focus();
    }
  }

  function resetPlaceholder() {
    awaitingCorrection = false;
    ui.text.placeholder = t("placeholder");
  }

  async function undoCard(message, card) {
    let result;
    try { result = await postJson("/api/undo", { token: card.token }); } catch (error) { card.error = t("offline"); renderOne(message); return; }
    if (result.ok) { card.deleted = true; delete card.error; } else { card.error = result.data.message || t("error"); }
    renderOne(message);
    saveLog();
  }

  // ---------- Microphone ----------
  async function startRecording() {
    stopSpeaking();
    if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia || typeof window.MediaRecorder === "undefined") {
      notice(t("micUnavailable"));
      return;
    }
    try {
      microphone = await navigator.mediaDevices.getUserMedia({ audio: { echoCancellation: true, noiseSuppression: true } });
    } catch (error) {
      notice(error && error.name === "NotAllowedError" ? t("micDenied") : error && error.name === "NotFoundError" ? t("micNone") : t("micUnavailable"));
      return;
    }
    const type = Helpers.pickRecordingType(function (candidate) { return window.MediaRecorder.isTypeSupported(candidate); });
    recorder = type ? new window.MediaRecorder(microphone, { mimeType: type }) : new window.MediaRecorder(microphone);
    recordedChunks = [];
    recorder.ondataavailable = function (event) { if (event.data && event.data.size) recordedChunks.push(event.data); };
    recorder.onstop = onRecordingStopped;
    recorder.start();
    recordStartedAt = Date.now();
    ui.mic.classList.add("recording");
    ui.mic.textContent = "⏹";
    ui.mic.setAttribute("aria-label", t("stopRecording"));
    ui.send.disabled = true;
    ui.attach.disabled = true;
    tickRecording();
    recordTimer = window.setInterval(tickRecording, 250);
  }

  function tickRecording() {
    const seconds = (Date.now() - recordStartedAt) / 1000;
    setStatus(t("listening") + " " + Helpers.formatSeconds(seconds));
    if (seconds >= MAX_RECORD_SECONDS) stopRecording();
  }

  function stopRecording() {
    if (recorder && recorder.state !== "inactive") recorder.stop();
  }

  async function onRecordingStopped() {
    window.clearInterval(recordTimer);
    if (microphone) microphone.getTracks().forEach(function (track) { track.stop(); });
    const type = (recorder && recorder.mimeType) || "audio/webm";
    const blob = new Blob(recordedChunks, { type: type });
    recorder = null;
    microphone = null;
    ui.mic.classList.remove("recording");
    ui.mic.textContent = "🎤";
    ui.mic.setAttribute("aria-label", t("talk"));
    if (blob.size < 1000) { setStatus(""); setBusy(false); notice(t("nothingHeard")); return; }

    setBusy(true);
    setStatus(t("transcribing"));
    const form = new FormData();
    form.append("audio", blob, "voice." + Helpers.extensionForType(type));
    let heard = "";
    try {
      const result = await request("/api/transcribe", { method: "POST", body: form });
      if (result.status === 401) { setStatus(""); setBusy(false); showLogin(null); return; }
      if (!result.ok) { setStatus(""); setBusy(false); notice(result.data.message || t("error")); return; }
      heard = (result.data.text || "").trim();
    } catch (error) {
      setStatus(""); setBusy(false); notice(t("offline")); return;
    }
    setStatus("");
    if (!heard) { setBusy(false); notice(t("nothingHeard")); return; }
    try { await deliver(heard, true); } finally { setBusy(false); }
  }

  function toggleRecording() {
    if (recorder) stopRecording(); else if (!busy) startRecording();
  }

  // ---------- Speaking ----------
  const synth = window.speechSynthesis || null;

  function loadVoices() { voices = synth ? synth.getVoices() : []; }

  function stopSpeaking() {
    if (synth) synth.cancel();
    if (speaking) { speaking = false; setStatus(""); }
  }

  function speak(text) {
    if (!synth) return;
    const clean = Helpers.textForSpeech(text);
    if (!clean) return;
    synth.cancel();
    const language = Helpers.guessLanguage(clean, uiLanguage);
    const voice = Helpers.pickVoice(voices, language);
    const chunks = Helpers.splitSentences(clean, 180);
    speaking = true;
    setStatus(t("speaking"), true, stopSpeaking);
    chunks.forEach(function (chunk, index) {
      const utterance = new window.SpeechSynthesisUtterance(chunk);
      utterance.lang = voice ? voice.lang : language === "es" ? "es-MX" : "en-US";
      if (voice) utterance.voice = voice;
      if (index === chunks.length - 1) {
        const finish = function () { speaking = false; setStatus(""); };
        utterance.onend = finish;
        utterance.onerror = finish;
      }
      synth.speak(utterance);
    });
  }

  function unlockSpeech() {
    // iPhones only allow speech that starts from a tap: say nothing once, on the first tap.
    if (synth && !speechUnlocked) {
      speechUnlocked = true;
      synth.speak(new window.SpeechSynthesisUtterance(""));
    }
  }

  function showSpeakMode() {
    const icon = { auto: "🔉", on: "🔊", off: "🔇" }[speakMode];
    ui.speakToggle.textContent = icon;
    ui.speakToggle.setAttribute("aria-label", t("speak_" + speakMode));
    ui.speakToggle.title = t("speak_" + speakMode);
  }

  function cycleSpeakMode() {
    speakMode = { auto: "on", on: "off", off: "auto" }[speakMode];
    writeSetting(STORAGE_SPEAK, speakMode);
    if (speakMode === "off") stopSpeaking();
    showSpeakMode();
  }

  // ---------- Photo ----------
  function clearPhoto() {
    photoFile = null;
    ui.photo.value = "";
    if (ui.previewImage.src) URL.revokeObjectURL(ui.previewImage.src);
    ui.previewImage.removeAttribute("src");
    ui.preview.hidden = true;
  }

  function choosePhoto() {
    const file = ui.photo.files && ui.photo.files[0];
    if (!file) return;
    photoFile = file;
    ui.previewImage.src = URL.createObjectURL(file);
    ui.preview.hidden = false;
  }

  // ---------- Sign in and out ----------
  function showLogin(code) {
    ui.chat.hidden = true;
    ui.composer.hidden = true;
    ui.actions.hidden = true;
    setStatus("");
    ui.login.hidden = false;
    ui.loginTitle.textContent = t("loginTitle");
    ui.loginError.textContent = "";
    ui.loginText.textContent = code ? t("loginReady") : t("loginNeedLink");
    ui.loginButton.hidden = !code;
    ui.loginButton.textContent = t("loginButton");
    ui.loginButton.onclick = code ? function () { signIn(code); } : null;
  }

  async function signIn(code) {
    ui.loginButton.disabled = true;
    ui.loginError.textContent = "";
    try {
      const result = await postJson("/api/login", { code: code });
      if (result.ok) {
        window.history.replaceState(null, "", "/"); // The one-time code must not stay in the address bar.
        showChat();
        return;
      }
      ui.loginError.textContent = result.data.message || t("error");
    } catch (error) {
      ui.loginError.textContent = t("offline");
    } finally {
      ui.loginButton.disabled = false;
    }
  }

  async function signOut() {
    stopSpeaking();
    try { await request("/api/logout", { method: "POST" }); } catch (error) { /* Signing out locally is enough. */ }
    clearLog();
    messages = [];
    showLogin(null);
  }

  function showChat() {
    ui.login.hidden = true;
    ui.chat.hidden = false;
    ui.composer.hidden = false;
    ui.actions.hidden = false;
    messages = loadLog();
    nextId = messages.reduce(function (highest, m) { return Math.max(highest, m.id || 0); }, 0) + 1;
    renderAll();
    if (!messages.length) addMessage({ role: "assistant", text: t("welcome"), transient: true });
    // With a mouse and keyboard, start typing at once; on a phone the keyboard would cover the screen.
    if (window.matchMedia && window.matchMedia("(pointer: fine)").matches) ui.text.focus();
  }

  // ---------- Start ----------
  function applyTexts() {
    document.documentElement.lang = uiLanguage;
    ui.text.placeholder = t("placeholder");
    ui.send.setAttribute("aria-label", t("send"));
    ui.mic.setAttribute("aria-label", t("talk"));
    ui.attach.setAttribute("aria-label", t("photo"));
    ui.removePhoto.setAttribute("aria-label", t("removePhoto"));
    ui.logout.setAttribute("aria-label", t("logout"));
    ui.logout.title = t("logout");
    showSpeakMode();
  }

  function growTextarea() {
    ui.text.style.height = "auto";
    ui.text.style.height = Math.min(ui.text.scrollHeight, 140) + "px";
  }

  function bindEvents() {
    ui.composer.addEventListener("submit", function (event) {
      event.preventDefault();
      const text = ui.text.value;
      ui.text.value = "";
      growTextarea();
      submit(text, false);
    });
    ui.text.addEventListener("input", growTextarea);
    ui.text.addEventListener("keydown", function (event) {
      if (event.key === "Enter" && !event.shiftKey && !event.isComposing) {
        event.preventDefault();
        ui.composer.requestSubmit();
      }
    });
    ui.mic.addEventListener("click", toggleRecording);
    ui.attach.addEventListener("click", function () { ui.photo.click(); });
    ui.photo.addEventListener("change", choosePhoto);
    ui.removePhoto.addEventListener("click", clearPhoto);
    ui.speakToggle.addEventListener("click", cycleSpeakMode);
    ui.logout.addEventListener("click", signOut);
    document.addEventListener("pointerdown", unlockSpeech, { once: true });
    document.addEventListener("visibilitychange", function () {
      if (document.hidden) { stopRecording(); stopSpeaking(); }
    });
    if (synth) { loadVoices(); synth.addEventListener("voiceschanged", loadVoices); }
  }

  async function start() {
    applyTexts();
    bindEvents();
    if ("serviceWorker" in navigator) navigator.serviceWorker.register("/sw.js").catch(function () { /* Not installable here: fine. */ });

    const code = new URLSearchParams(window.location.search).get("code");
    let loggedIn = false;
    try { loggedIn = (await request("/api/me")).data.logged_in === true; } catch (error) { /* Offline: shown below. */ }
    if (code) showLogin(code);
    else if (loggedIn) showChat();
    else showLogin(null);
  }

  start();
})();
