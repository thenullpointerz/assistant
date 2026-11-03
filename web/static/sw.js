/**
 * sw.js - Service worker: it makes the page installable and lets the app shell open
 * even without a connection. It never touches the API and never stores a sign-in link.
 */
const CACHE = "assistant-shell-v1";
const SHELL = [
  "/",
  "/manifest.webmanifest",
  "/static/style.css",
  "/static/helpers.js",
  "/static/app.js",
  "/static/icons/icon-192.png",
];

self.addEventListener("install", (event) => {
  event.waitUntil(caches.open(CACHE).then((cache) => cache.addAll(SHELL)).then(() => self.skipWaiting()));
});

self.addEventListener("activate", (event) => {
  event.waitUntil(
    caches.keys()
      .then((names) => Promise.all(names.filter((name) => name !== CACHE).map((name) => caches.delete(name))))
      .then(() => self.clients.claim())
  );
});

self.addEventListener("fetch", (event) => {
  const request = event.request;
  const url = new URL(request.url);
  // Only plain GETs of our own files. The API (private answers) and links with a query
  // string (a sign-in code!) always go straight to the network and are never cached.
  if (request.method !== "GET" || url.origin !== self.location.origin
      || url.pathname.startsWith("/api/") || url.search !== "") {
    return;
  }
  // Network first, so an update is picked up at once; the cache is only the offline fallback.
  event.respondWith(
    fetch(request)
      .then((response) => {
        if (response.ok && url.pathname !== "/login") {
          const copy = response.clone();
          caches.open(CACHE).then((cache) => cache.put(request, copy));
        }
        return response;
      })
      .catch(() => caches.match(request).then((cached) => cached || caches.match("/")))
  );
});
