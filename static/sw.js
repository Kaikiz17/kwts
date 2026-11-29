// KWTS service worker: app shell offline, API always live (data lives on the server).
const CACHE = "kwts-v4";
const SHELL = ["/", "/icons/icon-192.png", "/icons/icon-512.png", "/icons/apple-touch-icon.png"];
self.addEventListener("install", e => { e.waitUntil(caches.open(CACHE).then(c => c.addAll(SHELL))); self.skipWaiting(); });
self.addEventListener("activate", e => {
  e.waitUntil(caches.keys().then(ks => Promise.all(ks.filter(k => k !== CACHE).map(k => caches.delete(k)))));
  self.clients.claim();
});
self.addEventListener("fetch", e => {
  const u = new URL(e.request.url);
  if (e.request.method !== "GET" || u.pathname.startsWith("/api/") || u.origin !== location.origin) return;
  // network first, fall back to cache when offline
  e.respondWith(fetch(e.request).then(r => {
    const copy = r.clone(); if (r.ok) caches.open(CACHE).then(c => c.put(e.request.url.split("?")[0] === location.origin + "/" ? "/" : e.request, copy));
    return r;
  }).catch(() => caches.match(u.pathname === "/" ? "/" : e.request)));
});
