/* Chargé sur les pages vues sans être connecté (après une déconnexion, une
 * session fermée à distance ou expirée) : efface du téléphone la liste des
 * invités gardée pour le scan hors ligne, la copie de la page de scan et
 * les cartons gardés par le service worker du site. */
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
      keys.forEach(function (k) { if (k.indexOf("mesmogos-scan-") === 0 || k === "mesmogos-cartes") caches.delete(k); });
    }).catch(function () {});
  }
  if (navigator.serviceWorker && navigator.serviceWorker.getRegistrations) {
    navigator.serviceWorker.getRegistrations().then(function (regs) {
      regs.forEach(function (r) { if (/\/scan\/$/.test(new URL(r.scope).pathname)) r.unregister(); });
    }).catch(function () {});
  }
})();
