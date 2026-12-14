/* Chargé sur les pages vues sans être connecté (après une déconnexion, une
 * session fermée à distance ou expirée) : efface du téléphone la liste des
 * invités gardée pour le scan hors ligne et la copie de la page de scan.
 * Les cartons des invités (cache « mesmogos-cartes ») restent : les invités
 * n'ont pas de compte, ils ne sont jamais connectés. */
(function () {
  "use strict";
  try {
    for (var i = localStorage.length - 1; i >= 0; i--) {
      var key = localStorage.key(i);
      if (key && key.indexOf("mesmogos.scan.") === 0) localStorage.removeItem(key);
    }
  } catch (e) {}
  if (window.caches) {
    caches.keys().then(function (keys) {
      keys.forEach(function (k) { if (k.indexOf("mesmogos-scan-") === 0) caches.delete(k); });
    }).catch(function () {});
  }
  if (navigator.serviceWorker && navigator.serviceWorker.getRegistrations) {
    navigator.serviceWorker.getRegistrations().then(function (regs) {
      regs.forEach(function (r) { if (/\/scan\/$/.test(new URL(r.scope).pathname)) r.unregister(); });
    }).catch(function () {});
  }
})();
