/* Dépôt des photos : un fichier à la fois, nouvel essai automatique en cas
 * de coupure (jusqu'à 5 fois, avec attente croissante). */
(function () {
  "use strict";
  var root = document.getElementById("uploader");
  if (!root) return;
  var url = root.dataset.url;
  var csrf = (document.cookie.match(/csrftoken=([^;]+)/) || [])[1] || "";
  var queue = [], done = 0, total = 0, failed = 0, running = false;
  var bar = document.getElementById("bar"), status = document.getElementById("upload-status");

  function update() {
    bar.style.width = total ? (100 * (done + failed) / total) + "%" : "0";
    status.textContent = total ? done + " / " + total + " envoyé(s)" + (failed ? " · " + failed + " échec(s)" : "") +
      (navigator.onLine ? "" : " · réseau coupé, reprise automatique…") : "";
  }

  function send(file, attempt) {
    return new Promise(function (resolve, reject) {
      var fd = new FormData();
      fd.append("file", file);
      fd.append("album", document.getElementById("album").value);
      if (document.getElementById("watermark").checked) fd.append("watermark", "1");
      var xhr = new XMLHttpRequest();
      xhr.open("POST", url);
      xhr.setRequestHeader("X-CSRFToken", csrf);
      xhr.onload = function () {
        if (xhr.status === 200) return resolve(JSON.parse(xhr.responseText));
        var msg = "Erreur " + xhr.status;
        try { msg = JSON.parse(xhr.responseText).error || msg; } catch (e) {}
        // 4xx = refus définitif (format, quota) ; 5xx = on réessaie.
        if (xhr.status >= 400 && xhr.status < 500) return reject({ fatal: true, msg: msg });
        reject({ fatal: false, msg: msg });
      };
      xhr.onerror = function () { reject({ fatal: false, msg: "Réseau" }); };
      xhr.send(fd);
    }).catch(function (err) {
      if (err.fatal || attempt >= 5) throw err;
      var wait = Math.min(30000, 1000 * Math.pow(2, attempt));
      return new Promise(function (r) { setTimeout(r, wait); }).then(function () { return send(file, attempt + 1); });
    });
  }

  function next() {
    if (!queue.length) { running = false; return; }
    running = true;
    var file = queue.shift();
    send(file, 0).then(function (res) {
      done++;
      if (res.thumb) {
        var img = document.createElement("img"); img.src = res.thumb; img.loading = "lazy";
        document.getElementById("thumbs").prepend(img);
      }
    }).catch(function (err) {
      failed++;
      var p = document.createElement("p"); p.className = "small msg msg-error";
      p.textContent = file.name + " : " + err.msg;
      root.appendChild(p);
    }).finally(function () { update(); next(); });
  }

  function add(files) {
    for (var i = 0; i < files.length; i++) queue.push(files[i]);
    total += files.length; update();
    if (!running) next();
  }

  document.getElementById("files").addEventListener("change", function (e) { add(e.target.files); e.target.value = ""; });
  var drop = document.getElementById("drop");
  ["dragenter", "dragover"].forEach(function (t) { drop.addEventListener(t, function (e) { e.preventDefault(); drop.classList.add("over"); }); });
  ["dragleave", "drop"].forEach(function (t) { drop.addEventListener(t, function (e) { e.preventDefault(); drop.classList.remove("over"); }); });
  drop.addEventListener("drop", function (e) { add(e.dataTransfer.files); });
  window.addEventListener("beforeunload", function (e) { if (running) { e.preventDefault(); e.returnValue = ""; } });
  window.addEventListener("online", update); window.addEventListener("offline", update);
})();
