/* Service worker de la page de scan.
 * - La page est demandée au serveur d'abord ; sans réseau, la dernière copie
 *   gardée est affichée.
 * - Les fichiers (CSS, scripts, polices) sont servis depuis le téléphone.
 * - Les vérifications et la synchronisation (POST) passent toujours par le
 *   réseau : scan.js gère lui-même la file d'attente hors ligne.
 */
{% autoescape off %}const CACHE = {{ cache_name }};
const PREFIX = {{ cache_prefix }};
const PAGE = {{ page_url }};
const ASSETS = {{ assets }};{% endautoescape %}

self.addEventListener("install", (event) => {
  event.waitUntil(
    caches.open(CACHE).then((cache) => cache.addAll([PAGE, ...ASSETS])).then(() => self.skipWaiting())
  );
});

self.addEventListener("activate", (event) => {
  event.waitUntil(
    caches.keys()
      .then((keys) => Promise.all(keys.filter((k) => k.startsWith(PREFIX) && k !== CACHE).map((k) => caches.delete(k))))
      .then(() => self.clients.claim())
  );
});

self.addEventListener("fetch", (event) => {
  const request = event.request;
  if (request.method !== "GET") return;
  const url = new URL(request.url);
  if (url.origin !== self.location.origin) return;

  if (request.mode === "navigate" && url.pathname === PAGE) {
    event.respondWith(
      fetch(request)
        .then((response) => {
          // Ne garder que la vraie page (pas une redirection vers la connexion).
          if (response.ok && !response.redirected) {
            const copy = response.clone();
            caches.open(CACHE).then((cache) => cache.put(PAGE, copy));
          }
          return response;
        })
        .catch(() => caches.match(PAGE))
    );
    return;
  }

  if (ASSETS.includes(url.pathname)) {
    event.respondWith(caches.match(request, { ignoreSearch: true }).then((hit) => hit || fetch(request)));
  }
});
