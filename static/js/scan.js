/* Contrôle à l'entrée, utilisable hors ligne.
 * - La liste des invités est gardée dans localStorage.
 * - Un scan est d'abord vérifié localement (réponse immédiate, même sans réseau),
 *   puis confirmé par le serveur quand il est joignable.
 * - Les scans faits hors ligne sont mis en file d'attente et synchronisés.
 * - Un invité peut aussi être retrouvé par son nom (téléphone déchargé, carton
 *   oublié, QR code illisible ou périmé) et marqué arrivé, même hors ligne.
 */
(function () {
  "use strict";
  var app = document.getElementById("scan-app");
  var slug = app.dataset.slug;
  var KEY = "mesmogos.scan." + slug;
  var QKEY = KEY + ".queue";
  var csrf = (document.cookie.match(/csrftoken=([^;]+)/) || [])[1] || "";
  var els = {
    video: document.getElementById("video"),
    canvas: document.getElementById("canvas"),
    result: document.getElementById("result"),
    ceremony: document.getElementById("ceremony"),
    status: document.getElementById("status"),
    net: document.getElementById("net"),
    search: document.getElementById("search"),
    matches: document.getElementById("matches"),
  };
  var data = JSON.parse(localStorage.getItem(KEY) || "null");
  var queue = JSON.parse(localStorage.getItem(QKEY) || "[]");
  var last = { payload: null, at: 0 };

  function save() {
    localStorage.setItem(KEY, JSON.stringify(data));
    localStorage.setItem(QKEY, JSON.stringify(queue));
    els.status.textContent =
      (data ? Object.keys(data.guests).length + " invités en mémoire" : "Liste non chargée") +
      (queue.length ? " · " + queue.length + " scan(s) à synchroniser" : "");
  }

  function setNet() {
    els.net.textContent = navigator.onLine ? "En ligne" : "Hors ligne";
    els.net.className = "chip " + (navigator.onLine ? "chip-ok" : "chip-attente");
  }

  function post(url, body) {
    return fetch(url, {
      method: "POST",
      headers: { "Content-Type": "application/json", "X-CSRFToken": csrf },
      credentials: "same-origin",
      body: JSON.stringify(body),
    }).then(function (r) { if (!r.ok) throw new Error(r.status); return r.json(); });
  }

  // Accès retiré ou session fermée : la liste des invités ne reste pas sur
  // le téléphone.
  function forget(message) {
    localStorage.removeItem(KEY);
    localStorage.removeItem(QKEY);
    data = null; queue = [];
    els.matches.innerHTML = "";
    els.status.textContent = message;
    els.result.className = "result red";
    els.result.textContent = message;
  }

  function loadList() {
    return fetch(app.dataset.dataUrl, { credentials: "same-origin" })
      .then(function (r) {
        if (r.status === 403 || r.status === 404 || r.redirected) {
          forget("Accès au scan retiré ou session fermée : liste effacée de ce téléphone.");
          throw new Error("acces");
        }
        if (!r.ok) throw new Error(r.status);
        return r.json();
      })
      .then(function (fresh) {
        // Conserver les arrivées locales pas encore synchronisées.
        queue.forEach(function (s) {
          var g = fresh.guests[s.token || tokenOf(s.payload)];
          if (g && g.ceremonies[s.ceremony] === null) g.ceremonies[s.ceremony] = s.scanned_at;
        });
        data = fresh; save();
      })
      .catch(function (e) { if (e.message !== "acces") save(); });
  }

  function sync() {
    if (!queue.length || !navigator.onLine) return Promise.resolve();
    var batch = queue.slice();
    return post(app.dataset.syncUrl, { scans: batch }).then(function (res) {
      queue = queue.slice(batch.length); save();
      if (res.conflicts && res.conflicts.length) showConflicts(res.conflicts);
    }).catch(function () {});
  }

  function tokenOf(payload) {
    var i = payload.lastIndexOf(":");
    return i > 0 ? payload.slice(0, i) : payload;
  }

  function time(iso) {
    var d = new Date(iso);
    return d.toLocaleTimeString("fr-FR", { hour: "2-digit", minute: "2-digit" });
  }

  function show(r) {
    var html = "<div class='r-title'>" + r.title + "</div>";
    if (r.name) html += "<div class='r-name'>" + escapeHtml(r.name) + "</div>";
    if (r.result === "ok") html += "<div>" + r.seats + " place(s)" + (r.table ? " · Table " + escapeHtml(r.table) : "") + "</div>";
    if (r.result === "already") html += "<div>Premier passage à " + time(r.first_scan) + "</div>";
    if (r.result === "wrong_ceremony") html += "<div>Invité à : " + escapeHtml((r.ceremonies || []).join(", ")) + "</div>";
    els.result.className = "result " + r.color;
    els.result.innerHTML = html;
    if (navigator.vibrate) navigator.vibrate(r.color === "green" ? 80 : [80, 60, 80]);
  }

  // Laissés entrer hors ligne alors qu'ils étaient déjà entrés par une
  // autre entrée : le même carton a servi deux fois.
  function showConflicts(list) {
    var html = "<div class='r-title'>Carton utilisé deux fois</div>";
    list.slice(0, 5).forEach(function (c) {
      html += "<div>" + escapeHtml(c.name) + " (" + escapeHtml(c.ceremony) + ") : déjà entré à " +
        time(c.first_scan) + " par une autre entrée, à nouveau ici à " + time(c.scanned_at) + "</div>";
    });
    if (list.length > 5) html += "<div>… et " + (list.length - 5) + " autre(s)</div>";
    els.result.className = "result orange";
    els.result.innerHTML = html;
    if (navigator.vibrate) navigator.vibrate([200, 100, 200]);
  }

  function escapeHtml(s) {
    return String(s).replace(/[&<>"']/g, function (c) {
      return { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c];
    });
  }

  function localCheck(token, ceremony) {
    var g = data && data.guests[token];
    if (!g) return { result: "unknown", color: "red", title: "QR code inconnu" };
    var base = { name: g.name, seats: g.seats, table: g.table };
    if (!(ceremony in g.ceremonies)) {
      var names = Object.keys(g.ceremonies).map(function (id) { return data.ceremonies[id]; });
      return Object.assign(base, { result: "wrong_ceremony", color: "orange", title: "Pas invité à cette cérémonie", ceremonies: names });
    }
    if (g.ceremonies[ceremony]) {
      return Object.assign(base, { result: "already", color: "orange", title: "QR code déjà scanné", first_scan: g.ceremonies[ceremony] });
    }
    return Object.assign(base, { result: "ok", color: "green", title: "Bienvenue" });
  }

  function handle(payload) {
    payload = (payload || "").trim();
    if (!payload) return;
    var now = Date.now();
    if (payload === last.payload && now - last.at < 4000) return;
    last = { payload: payload, at: now };
    check(tokenOf(payload), { payload: payload });
  }

  // Vérifie et enregistre une arrivée. `item` dit au serveur comment
  // l'invité a été reconnu : { payload } (QR code) ou { token } (par nom).
  function check(token, item) {
    var ceremony = els.ceremony.value;
    var local = localCheck(token, ceremony);
    show(local);
    var body = Object.assign({ ceremony: ceremony }, item);
    if (local.result === "ok") {
      var at = new Date().toISOString();
      data.guests[token].ceremonies[ceremony] = at;
      save();
      var queued = Object.assign({ scanned_at: at }, body);
      if (navigator.onLine) {
        post(app.dataset.checkUrl, body)
          .then(function (server) { if (server.result !== "ok") show(server); })
          .catch(function () { queue.push(queued); save(); });
      } else {
        queue.push(queued); save();
      }
    } else if (local.result === "unknown" && navigator.onLine) {
      // Invité inscrit après le chargement de la liste ? Le serveur tranche.
      post(app.dataset.checkUrl, body).then(show).catch(function () {});
    }
    if (els.search.value) renderMatches();
  }

  // --- Recherche par nom ---
  function plain(s) {
    return String(s || "").toLowerCase().normalize("NFD").replace(/[\u0300-\u036f]/g, "");
  }

  function renderMatches() {
    var q = plain(els.search.value).trim();
    els.matches.innerHTML = "";
    if (q.length < 2 || !data) return;
    var ceremony = els.ceremony.value;
    var found = Object.keys(data.guests).filter(function (t) {
      return plain(data.guests[t].name).indexOf(q) !== -1;
    }).slice(0, 8);
    if (!found.length) {
      els.matches.innerHTML = "<li class='muted'>Aucun invité confirmé à ce nom.</li>";
      return;
    }
    found.forEach(function (t) {
      var g = data.guests[t];
      var li = document.createElement("li");
      var info = g.seats + " place(s)" + (g.table ? " · Table " + escapeHtml(g.table) : "");
      var state;
      if (!(ceremony in g.ceremonies)) state = "<span class='chip chip-attente'>Pas invité à cette cérémonie</span>";
      else if (g.ceremonies[ceremony]) state = "<span class='chip chip-ok'>Arrivé à " + time(g.ceremonies[ceremony]) + "</span>";
      else state = "<button type='button' class='btn btn-small' data-token='" + escapeHtml(t) + "'>Marquer arrivé</button>";
      li.innerHTML = "<div><strong>" + escapeHtml(g.name) + "</strong><div class='small muted'>" + info + "</div></div>" + state;
      els.matches.appendChild(li);
    });
  }

  // --- Caméra ---
  var detector = null, jsQRReady = false;
  function startCamera() {
    if (!navigator.mediaDevices) { els.result.textContent = "Caméra indisponible : utilisez la saisie manuelle."; return; }
    navigator.mediaDevices.getUserMedia({ video: { facingMode: "environment" } }).then(function (stream) {
      els.video.srcObject = stream; els.video.play();
      if ("BarcodeDetector" in window) {
        detector = new window.BarcodeDetector({ formats: ["qr_code"] });
      } else {
        var s = document.createElement("script");
        s.src = app.dataset.jsqrUrl; // hébergé sur le site, gardé hors ligne par le service worker
        s.onload = function () { jsQRReady = true; };
        document.head.appendChild(s);
      }
      requestAnimationFrame(loop);
    }).catch(function () { els.result.textContent = "Accès à la caméra refusé : utilisez la saisie manuelle."; });
  }

  var busy = false;
  function loop() {
    if (!busy && els.video.readyState >= 2) {
      busy = true;
      if (detector) {
        detector.detect(els.video).then(function (codes) {
          if (codes.length) handle(codes[0].rawValue);
        }).catch(function () {}).finally(function () { busy = false; });
      } else if (jsQRReady) {
        var c = els.canvas, w = els.video.videoWidth, h = els.video.videoHeight;
        c.width = w; c.height = h;
        var ctx = c.getContext("2d", { willReadFrequently: true });
        ctx.drawImage(els.video, 0, 0, w, h);
        var code = window.jsQR(ctx.getImageData(0, 0, w, h).data, w, h);
        if (code) handle(code.data);
        busy = false;
      } else { busy = false; }
    }
    setTimeout(function () { requestAnimationFrame(loop); }, 200);
  }

  document.getElementById("manual").addEventListener("submit", function (e) {
    e.preventDefault();
    var input = document.getElementById("manual-code");
    last.payload = null;
    handle(input.value); input.value = "";
  });
  els.search.addEventListener("input", renderMatches);
  els.ceremony.addEventListener("change", renderMatches);
  els.matches.addEventListener("click", function (e) {
    var button = e.target.closest("button[data-token]");
    if (button) check(button.dataset.token, { token: button.dataset.token });
  });
  document.getElementById("refresh").addEventListener("click", function () { sync().then(loadList); });
  window.addEventListener("online", function () { setNet(); sync().then(loadList); });
  window.addEventListener("offline", setNet);
  setInterval(sync, 30000);

  // Service worker : garde la page et ses fichiers sur le téléphone pour
  // qu'elle s'ouvre même sans réseau le jour J.
  if ("serviceWorker" in navigator && app.dataset.swUrl) {
    navigator.serviceWorker.register(app.dataset.swUrl, { scope: app.dataset.swScope }).catch(function () {});
  }

  setNet(); save();
  sync().then(loadList);
  startCamera();
})();
