/* Page « hors ligne » : liste les cartons gardés sur ce téléphone par le
   service worker du site (cache « mesmogos-cartes »). */
(function () {
  "use strict";
  var retry = document.querySelector("[data-reload]");
  if (retry) retry.addEventListener("click", function (e) { e.preventDefault(); location.reload(); });

  if (!window.caches) return;
  caches.open("mesmogos-cartes").then(function (cache) {
    return cache.keys().then(function (requests) {
      var pages = requests.filter(function (r) { return /\/mon-carton\/$/.test(new URL(r.url).pathname); });
      return Promise.all(pages.map(function (r) {
        return cache.match(r).then(function (resp) { return resp.text(); }).then(function (html) {
          var title = new DOMParser().parseFromString(html, "text/html").title || new URL(r.url).pathname;
          return { url: r.url, title: title.replace(/\s+—\s+mon carton.*$/i, "") };
        });
      }));
    });
  }).then(function (cards) {
    if (!cards || !cards.length) return;
    var list = document.getElementById("offline-card-list");
    cards.forEach(function (c) {
      var li = document.createElement("li");
      var a = document.createElement("a");
      a.href = c.url;
      a.textContent = c.title;
      li.appendChild(a);
      list.appendChild(li);
    });
    document.getElementById("offline-cards").hidden = false;
  }).catch(function () {});
})();
