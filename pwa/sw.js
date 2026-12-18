/* An installable Vault never caches financial pages or authenticated responses. */
const CACHE = "mavi-vault-public-v1";
const OFFLINE = "/__mavi_pwa/offline.html";
const PUBLIC_ASSETS = [OFFLINE, "/__mavi_pwa/icon-192.png", "/__mavi_pwa/icon-512.png"];

self.addEventListener("install", event => {
  event.waitUntil(caches.open(CACHE).then(cache => cache.addAll(PUBLIC_ASSETS)).then(() => self.skipWaiting()));
});
self.addEventListener("activate", event => {
  event.waitUntil(caches.keys().then(keys => Promise.all(keys.filter(key => key.startsWith("mavi-vault-public-") && key !== CACHE).map(key => caches.delete(key)))).then(() => self.clients.claim()));
});
self.addEventListener("fetch", event => {
  const url = new URL(event.request.url);
  if (event.request.method !== "GET" || url.origin !== self.location.origin) return;
  if (PUBLIC_ASSETS.includes(url.pathname)) {
    event.respondWith(caches.match(event.request).then(cached => cached || fetch(event.request)));
  } else if (event.request.mode === "navigate") {
    event.respondWith(fetch(event.request, {cache: "no-store"}).catch(() => caches.match(OFFLINE)));
  }
});
