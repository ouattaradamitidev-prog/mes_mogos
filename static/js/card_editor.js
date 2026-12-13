/* Placement du QR code et du nom sur le carton envoyé.
 * Les positions sont des pourcentages (centre du cadre) : elles restent
 * justes quelle que soit la taille d'affichage ou de l'image d'origine. */
(function () {
  "use strict";
  var editor = document.getElementById("card-editor");
  var form = document.getElementById("placement-form");
  if (!editor || !form) return;
  var img = editor.querySelector("img");
  var qr = editor.querySelector(".qr-box");
  var name = editor.querySelector(".name-box");
  function field(n) { return form.elements[n]; }
  function num(n) { return parseFloat(String(field(n).value).replace(",", ".")) || 0; }

  function layout() {
    var w = img.clientWidth;
    if (!w) return;
    if (qr) { // absent si la formule n'inclut pas les QR codes
      var side = w * num("qr_size") / 100;
      qr.style.width = qr.style.height = side + "px";
      place(qr, "qr_x", "qr_y");
    }
    var show = field("print_guest_name").checked;
    name.style.display = show ? "" : "none";
    name.style.fontSize = (w * num("name_size") / 100) + "px";
    name.style.color = field("name_color").value;
    place(name, "name_x", "name_y");
  }

  function place(el, fx, fy) {
    el.style.left = num(fx) + "%";
    el.style.top = num(fy) + "%";
  }

  function drag(el) {
    el.addEventListener("pointerdown", function (e) {
      e.preventDefault();
      el.setPointerCapture(e.pointerId);
      el.classList.add("dragging");
      function move(ev) {
        var r = img.getBoundingClientRect();
        var x = Math.min(100, Math.max(0, (ev.clientX - r.left) / r.width * 100));
        var y = Math.min(100, Math.max(0, (ev.clientY - r.top) / r.height * 100));
        field(el.dataset.x).value = x.toFixed(2);
        field(el.dataset.y).value = y.toFixed(2);
        place(el, el.dataset.x, el.dataset.y);
      }
      function up() {
        el.classList.remove("dragging");
        el.removeEventListener("pointermove", move);
        el.removeEventListener("pointerup", up);
      }
      el.addEventListener("pointermove", move);
      el.addEventListener("pointerup", up);
    });
  }

  if (qr) drag(qr);
  drag(name);
  form.addEventListener("input", layout);
  window.addEventListener("resize", layout);
  if (img.complete) layout(); else img.addEventListener("load", layout);
})();
