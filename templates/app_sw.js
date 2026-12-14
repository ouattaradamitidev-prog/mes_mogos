/* Service worker du site (portée « / »), voir events/views_app.py.
 * - Fichiers du site : gardés sur le téléphone, servis sans réseau.
 * - Page de l'invité (/i/<jeton>/) et image de son carton : demandées au
 *   serveur d'abord, la dernière copie est gardée et montrée sans réseau.
 * - Autres pages : toujours le réseau ; sans réseau, page « hors ligne ».
 * - Rien d'autre n'est gardé (tableau de bord, galerie, paiements…).
 */
{% autoescape off %}const CACHE = {{ cache_name }};
const OFFLINE = {{ offline_url }};
const ASSETS = {{ assets }};{% endautoescape %}
const CARDS = "mesmogos-cartes";
const CARD_PAGE = /^\/i\/[^/]+\/$/;
const CARD_IMAGE = /^\/i\/[^/]+\/carton\.png$/;

self.addEventListener("install", (event) => {
  event.waitUntil(
    caches.open(CACHE).then((cache) => cache.addAll([OFFLINE, ...ASSETS])).then(() => self.skipWaiting())
  );
});

self.addEventListener("activate", (event) => {
  event.waitUntil(
    caches.keys()
      .then((keys) => Promise.all(keys.filter((k) => k.startsWith("mesmogos-app-") && k !== CACHE).map((k) => caches.delete(k))))
      .then(() => self.clients.claim())
  );
});

function offlinePage() {
  return caches.match(OFFLINE).then((hit) => hit || Response.error());
}

function card(request) {
  return fetch(request)
    .then((response) => {
      // Une navigation suit les redirections elle-même : le serveur qui
      // renvoie ailleurs donne une réponse de type « opaqueredirect ».
      const redirected = response.redirected || response.type === "opaqueredirect";
      return caches.open(CARDS).then((cache) => {
        if (response.ok && !redirected) {
          cache.put(request, response.clone());
        } else if (redirected || response.status === 403 || response.status === 404) {
          // Plus d'accès à ce carton (invité retiré, lien remplacé ou lié à
          // un autre téléphone) : la copie gardée est effacée, page et image
          // (avec son QR code).
          const path = new URL(request.url).pathname;
          cache.delete(request);
          if (CARD_PAGE.test(path)) cache.delete(new URL(path + "carton.png", self.location.origin).href);
        }
        return response;
      });
    })
    .catch(() =>
      caches.open(CARDS)
        .then((cache) => cache.match(request))
        .then((hit) => hit || (request.mode === "navigate" ? offlinePage() : Response.error()))
    );
}

self.addEventListener("fetch", (event) => {
  const request = event.request;
  if (request.method !== "GET") return;
  const url = new URL(request.url);
  if (url.origin !== self.location.origin) return;

  if (CARD_PAGE.test(url.pathname) || CARD_IMAGE.test(url.pathname)) {
    event.respondWith(card(request));
  } else if (ASSETS.includes(url.pathname)) {
    event.respondWith(caches.match(request, { ignoreSearch: true }).then((hit) => hit || fetch(request)));
  } else if (request.mode === "navigate") {
    event.respondWith(fetch(request).catch(offlinePage));
  }
});
