/* =====================================================================
   MES MÔGÔS — landing page
   Animations reprises de la maquette « Colibri » :
   GSAP 3.13 + ScrollTrigger + SplitText + DrawSVG + Inertia, Lenis 1.3.17
   ===================================================================== */
(() => {
"use strict";
const root = document.documentElement;
const $ = (s, r = document) => r.querySelector(s);
const $$ = (s, r = document) => [...r.querySelectorAll(s)];
const RMQ = matchMedia("(prefers-reduced-motion: reduce)");
const RM = RMQ.matches;
const FINE = matchMedia("(hover: hover) and (pointer: fine)").matches;
const TOUCHY = matchMedia("(hover: none), (pointer: coarse)").matches;
const clamp = (v, a, b) => Math.min(b, Math.max(a, v));

/* ---------------- failsafes: the page must never stay hidden ---------------- */
function revealAll() {
  root.setAttribute("data-page-ready", "");
  $("#main").style.visibility = "visible";
  $$("[data-text-reveal],[data-scroll-reveal]").forEach((e) => (e.style.visibility = "visible"));
  $("#wipe").setAttribute("data-transition-ready", "");
}
setTimeout(() => { if (!root.hasAttribute("data-page-ready")) revealAll(); }, 4000);

/* ---------------- petits visuels de l'application ---------------- */
// QR code décoratif (motif déterministe, pas un vrai code)
function qrSvg(seed) {
  let s = 0; for (const c of String(seed)) s = (s * 31 + c.charCodeAt(0)) >>> 0;
  const rnd = () => ((s = (s * 1664525 + 1013904223) >>> 0) / 4294967296);
  const N = 21, cells = [];
  const finder = (x, y) => `<path d="M${x} ${y}h7v7h-7z M${x + 1} ${y + 1}v5h5v-5z" fill-rule="evenodd"/><rect x="${x + 2}" y="${y + 2}" width="3" height="3"/>`;
  const inFinder = (x, y) => (x < 8 && y < 8) || (x > 12 && y < 8) || (x < 8 && y > 12);
  for (let y = 0; y < N; y++) for (let x = 0; x < N; x++) if (!inFinder(x, y) && rnd() > 0.52) cells.push(`M${x} ${y}h1v1h-1z`);
  return `<svg viewBox="-1 -1 23 23" aria-hidden="true"><rect x="-1" y="-1" width="23" height="23" fill="#fff"/><g fill="#141110">${finder(0, 0)}${finder(14, 0)}${finder(0, 14)}<path d="${cells.join("")}"/></g></svg>`;
}
// carton d'invitation miniature
function invHtml(k, extra = "") {
  return `<div class="inv ${k.style || ""} ${extra}" style="--accent:${k.accent};--paper:${k.paper || "var(--cream)"}">
    <span class="inv-type">${k.type}</span>
    <span class="inv-names">${k.names}</span>
    <span class="inv-sub">${k.sub}</span>
    ${k.guest ? `<span class="inv-guest">${k.guest}</span>` : ""}
    <span class="inv-qr">${qrSvg(k.names + k.guest)}</span>
  </div>`;
}

/* ---------------- build repeated parts ---------------- */
// cartons qui suivent le curseur dans le hero
const HERO_CARDS = [
  { type: "Mariage", names: "Awa & Yao", sub: "Samedi 9 janvier · Cocody", guest: "Koffi · 2 places", accent: "#ef4a23" },
  { type: "Anniversaire", names: "Les 30 ans d'Aïcha", sub: "Vendredi 14 mars · Marcory", guest: "Mariam · 1 place", accent: "#2f7fb5", paper: "#fff6dc" },
  { type: "Baptême", names: "Petit Ismaël", sub: "Dimanche 2 février · Plateau", guest: "Tantie Adjoua", accent: "#6b8a2e" },
  { type: "Dot", names: "Famille Kouassi", sub: "Samedi 2 janvier · Bingerville", guest: "Junior · 3 places", accent: "#c2185b", style: "pagne" },
  { type: "Soirée", names: "Gala ROOT", sub: "Jeudi 20 mars · Riviera", guest: "Yannick · 1 place", accent: "#141110", paper: "#ffd46e" },
  { type: "Remise de diplôme", names: "Promo 2027", sub: "Samedi 5 juillet · Yamoussoukro", guest: "Adjoua · 2 places", accent: "#ef4a23", paper: "#f6e1ea" },
];
const heroMedia = $("#heroMedia");
HERO_CARDS.forEach((k, i) => {
  const d = document.createElement("div");
  d.className = "crop" + (i === 0 ? " on" : "");
  d.style.setProperty("--fs", "1.15rem");
  d.innerHTML = invHtml(k);
  heroMedia.append(d);
});

// « Une page pour chaque fête » : une diapositive par type d'événement
const CASES = [
  { t: "Mariage", c: "var(--tomato)", card: { type: "Mariage", names: "Awa & Yao", sub: "Dot · Civil · Religieux · Réception", guest: "Koffi Yao · 2 places", accent: "#ef4a23" }, phone: ["Bienvenue", "Koffi Yao", "2 places"] },
  { t: "Anniversaire", c: "var(--sky)", card: { type: "Anniversaire", names: "Les 30 ans d'Aïcha", sub: "Vendredi 14 mars · 20 h", guest: "Mariam Traoré", accent: "#2f7fb5", paper: "#fff6dc" }, phone: ["Je confirme", "ma venue", "J−12"] },
  { t: "Baptême", c: "var(--butter)", card: { type: "Baptême", names: "Petit Ismaël", sub: "Cérémonie · Réception", guest: "Tantie Adjoua", accent: "#6b8a2e" }, phone: ["Les photos", "sont en ligne", "Voir"] },
  { t: "Funérailles", c: "var(--sage)", card: { type: "Funérailles", names: "Hommage à Papa Kouadio", sub: "Veillée · Levée du corps · Inhumation", guest: "Famille Bamba", accent: "#3d3a36", paper: "#f6f3ec", style: "sober" }, phone: ["Programme", "et lieux", "Plan"] },
  { t: "Vos soirées", c: "var(--pink)", card: { type: "Soirée", names: "Gala ROOT", sub: "Jeudi 20 mars · Riviera", guest: "Yannick · 1 place", accent: "#141110", paper: "#ffd46e" }, phone: ["Scan", "à l'entrée", "OK"] },
];
const stack = $("#stack");
const slides = CASES.map((k, i) => {
  const a = document.createElement("a");
  a.className = "slide"; a.href = stack.dataset.href || "#tarifs"; a.style.setProperty("--c", k.c);
  a.dataset.cursorMarqueeText = "Créer le mien →";
  const art = document.createElement("div"); art.className = "slide-art";
  const second = CASES[(i + 1) % CASES.length].card;
  art.innerHTML = `<div class="slide-phone"><div><b>${k.phone[0]}</b><span>${k.phone[1]}</span><i>${k.phone[2]}</i></div></div>
    <div class="slide-card">${invHtml(k.card)}</div><div class="slide-card">${invHtml({ ...k.card, guest: second.guest })}</div>`;
  a.append(art);
  const h = document.createElement("h3"); h.textContent = k.t; a.append(h);
  stack.append(a);
  return a;
});

// « Voici vos môgôs » : fiches d'invités qui flottent autour du titre
const GUESTS = [
  ["l", "2.5vw", "3%", 14, -4, 1, "Awa Koné", "ok", "2 places · Réception", "var(--pink)", "Awa", -7],
  ["l", "21vw", "19%", 11, 3, 0.6, "Koffi Yao", "in", "Arrivé à 19 h 42", "var(--sky)", "Arrivé à 19 h 42"],
  ["l", "3vw", "33%", 13, 5, 1.3, "Mariam Traoré", "ok", "1 place · Table 4", "var(--butter)", "Mariam", 4],
  ["l", "23vw", "49%", 13.5, -3, 0.8, "Tantie Adjoua", "wait", "Inscrite par l'organisateur", "var(--sage)", "Tantie", -5],
  ["l", "2vw", "64%", 11.5, -6, 1.15, "Junior Bamba", "ok", "3 places · Dot", "var(--tomato)", "Dot + réception"],
  ["l", "20vw", "79%", 14, 4, 0.7, "Yannick Aka", "ok", "Menu : poisson braisé", "var(--pink)", "Yannick", 6],
  ["r", "3vw", "2%", 13.5, 4, 0.75, "Aïcha Diallo", "ok", "2 places · Mariage civil", "var(--butter)", "Aïcha", 5],
  ["r", "22vw", "17%", 11, -5, 1.25, "Ismaël Touré", "wait", "En attente", "var(--sky)", "Depuis Paris"],
  ["r", "2.5vw", "32%", 14, -3, 0.9, "Adjoua Kouassi", "in", "Arrivée à 20 h 05", "var(--sage)", "Adjoua", -6],
  ["r", "23vw", "48%", 13, 5, 1.4, "Serge Bamba", "ok", "1 place · Réception", "var(--pink)", "Serge", 4],
  ["r", "3vw", "63%", 11.5, 6, 0.65, "Fatou Cissé", "ok", "Carton téléchargé", "var(--tomato)", "Carton en PDF"],
  ["r", "20vw", "78%", 14, -4, 1.05, "Brice N'Guessan", "ok", "2 places · Table 9", "var(--butter)", "Brice", -4],
];
const STATUS = { ok: "Confirmé", wait: "En attente", in: "Arrivé" };
const MOB_TOP = { l: [1, 17, 33, 49, 65, 81], r: [9, 25, 41, 57, 73, 89] };
const teamPhotos = $("#teamPhotos");
const counters = { l: 0, r: 0 };
const initials = (n) => n.split(/\s+/).map((w) => w[0]).slice(0, 2).join("").toUpperCase();
const tps = GUESTS.map(([side, off, top, w, rot, speed, name, st, meta, color, label, nr]) => {
  const n = counters[side]++;
  const d = document.createElement("div");
  d.className = "tp " + side; d.dataset.speed = speed;
  d.style.cssText = `--o:${off};--t:${top};--w:${w}rem;--r:${rot}deg;--tm:${MOB_TOP[side][n]}%;--om:${n % 2 === 0 ? "-1rem" : "4rem"}`;
  const inner = document.createElement("div"); inner.className = "tp-in"; inner.dataset.momentum = "";
  inner.innerHTML = `<div class="ticket" style="--c:${color}">
      <div class="t-top"><span class="t-av">${initials(name)}</span><span class="t-name">${name}</span></div>
      <span class="t-chip ${st}">${STATUS[st]}</span>
      <span class="t-meta">${meta}</span>
      <span class="t-qr">${qrSvg(name)}</span>
    </div>`;
  const tag = document.createElement("span");
  if (nr != null) { tag.className = "tp-name"; tag.textContent = label; tag.style.setProperty("--nr", nr + "deg"); }
  else { tag.className = "tp-cap"; tag.textContent = label; }
  inner.append(tag); d.append(inner); teamPhotos.append(d);
  return d;
});

// bandeau d'icônes : pour tous les événements
const MARKS = [
  // alliances
  '<g fill="none" stroke="currentColor" stroke-width="7"><circle cx="38" cy="58" r="22"/><circle cx="62" cy="58" r="22"/><path d="M52 24l10-10 10 10" stroke-linejoin="round"/></g>',
  // gâteau
  '<g fill="currentColor"><rect x="16" y="52" width="68" height="34"/><rect x="24" y="36" width="52" height="16" opacity=".75"/><rect x="47" y="18" width="6" height="16"/><circle cx="50" cy="13" r="5"/></g>',
  // colombe (baptême)
  '<path fill="currentColor" d="M12 56c18-2 30-14 36-30 4 12 12 20 26 22l14-8-6 14c-6 20-26 30-48 26l-14 8 6-14c-6-4-10-10-14-18z"/>',
  // bougie (funérailles)
  '<g fill="currentColor"><rect x="38" y="40" width="24" height="48"/><path d="M50 10c8 10 10 16 6 22-2 3-10 3-12 0-4-6-2-12 6-22z"/></g>',
  // verres (soirée)
  '<g fill="none" stroke="currentColor" stroke-width="7" stroke-linecap="round"><path d="M22 14h24l-4 30a8 8 0 0 1-16 0zM34 52v30M24 84h20"/><path d="M54 14h24l-4 30a8 8 0 0 1-16 0zM66 52v30M56 84h20"/></g>',
  // QR code
  '<g fill="currentColor"><path d="M10 10h32v32H10zM20 20v12h12V20zM58 10h32v32H58zM68 20v12h12V20zM10 58h32v32H10zM20 68v12h12V68z" fill-rule="evenodd"/><path d="M58 58h12v12H58zM78 58h12v12H78zM68 70h10v10H68zM58 80h10v10H58zM80 80h10v10H80z"/></g>',
  // appareil photo (galerie)
  '<g fill="currentColor"><path d="M10 32h20l8-12h24l8 12h20v52H10z" /><circle cx="50" cy="56" r="16" fill="var(--cream)"/><circle cx="50" cy="56" r="9"/></g>',
  // cœur
  '<path fill="currentColor" d="M50 88C20 66 8 50 8 34a20 20 0 0 1 42-10 20 20 0 0 1 42 10c0 16-12 32-42 54z"/>',
];
$("#mqCol").innerHTML = MARKS.map((m) => `<div class="mq-it"><svg viewBox="0 0 100 100" aria-hidden="true">${m}</svg></div>`).join("");
$$("[data-qr]").forEach((el) => (el.innerHTML = qrSvg(el.dataset.qr)));

/* ---------------- hero video (re-checked if the setting changes) ---------------- */
const VIDEO = "https://d8j0ntlcm91z4.cloudfront.net/user_38xzZboKViGWJOttwIXH07lWA1P/hf_20261110_231342_88260d66-aa30-4612-9157-d7f1b5a66d8c.mp4";
const video = $("#heroVideo");
function syncVideo() {
  if (RMQ.matches) { video.pause(); video.removeAttribute("src"); video.load(); }
  else if (!video.getAttribute("src")) { video.src = VIDEO; video.play().catch(() => {}); }
}
syncVideo();
RMQ.addEventListener?.("change", syncVideo);

/* ---------------- no GSAP → show everything ---------------- */
if (!window.gsap) { revealAll(); return; }
const plugins = [window.ScrollTrigger, window.SplitText, window.DrawSVGPlugin, window.InertiaPlugin].filter(Boolean);
gsap.registerPlugin(...plugins);
const HAS = { split: !!window.SplitText, draw: !!window.DrawSVGPlugin, inertia: !!window.InertiaPlugin, st: !!window.ScrollTrigger };

/* ---------------- Lenis ---------------- */
let lenis = null;
if (!RM && window.Lenis) {
  lenis = new Lenis({ lerp: 0.165, wheelMultiplier: 1.25 });
  gsap.ticker.add((t) => lenis.raf(t * 1000));
  gsap.ticker.lagSmoothing(0);
  if (HAS.st) lenis.on("scroll", ScrollTrigger.update);
}
$$('a[href^="#"]').forEach((a) => a.addEventListener("click", (e) => {
  const id = a.getAttribute("href"); const t = id.length > 1 ? $(id) : null;
  if (!t) return;
  e.preventDefault();
  if (lenis) lenis.scrollTo(t, { duration: 1.4 });
  else t.scrollIntoView({ behavior: RM ? "auto" : "smooth" });
}));

/* =====================================================================
   SPLITS & REVEALS
   ===================================================================== */
function doSplit(el, mode) {
  if (!HAS.split) return null;
  const hover = el.hasAttribute("data-font-weight-hover");
  const sp = new SplitText(el, {
    type: mode === "chars" ? "chars,words,lines" : "lines,words",
    linesClass: "line", charsClass: "char", mask: "lines",
    autoSplit: !hover,
  });
  el._split = sp;
  return sp;
}
function revealTween(el, mode) {
  if (mode === "element") return gsap.fromTo(el, { y: 24, autoAlpha: 0 }, { y: 0, autoAlpha: 1, duration: 0.8, ease: "expo.out" });
  const sp = el._split || doSplit(el, mode);
  gsap.set(el, { autoAlpha: 1 });
  if (!sp) return gsap.fromTo(el, { autoAlpha: 0 }, { autoAlpha: 1, duration: 0.6 });
  const targets = mode === "chars" ? sp.chars : sp.lines;
  return gsap.fromTo(targets, { yPercent: 135 }, { yPercent: 0, duration: 1, ease: "expo.out", stagger: mode === "chars" ? 0.07 * 0.25 : 0.07 });
}
function textRevealOnLoad(base) {
  const done = [];
  const groups = new Map();
  $$("[data-text-reveal]").forEach((el) => {
    const g = el.closest("[data-text-reveal-group]") || el;
    const n = groups.get(g) || 0; groups.set(g, n + 1);
    const t = revealTween(el, el.dataset.textReveal);
    t.delay(base + n * 0.12);
    t.eventCallback("onComplete", () => el.dispatchEvent(new CustomEvent("reveal:done")));
    done.push(el);
  });
}
function scrollReveals() {
  if (RM) return;
  const grouped = new Set();
  $$("[data-scroll-reveal-group]").forEach((g) => {
    const els = $$("[data-scroll-reveal]", g);
    els.forEach((e) => grouped.add(e));
    // split now so the font-weight hover can reuse the same chars
    els.forEach((e) => { if (e.dataset.scrollReveal !== "element") doSplit(e, e.dataset.scrollReveal); gsap.set(e, { autoAlpha: 0 }); });
    const tl = gsap.timeline({ paused: true });
    els.forEach((e, i) => tl.add(revealTween(e, e.dataset.scrollReveal), i * 0.12));
    if (HAS.st) ScrollTrigger.create({ trigger: g, start: "top 85%", once: true, onEnter: () => tl.play() });
    else tl.play();
  });
  $$("[data-scroll-reveal]").forEach((e) => {
    if (grouped.has(e)) return;
    if (e.dataset.scrollReveal !== "element") doSplit(e, e.dataset.scrollReveal);
    gsap.set(e, { autoAlpha: 0 });
    const t = revealTween(e, e.dataset.scrollReveal); t.pause();
    if (HAS.st) ScrollTrigger.create({ trigger: e, start: "top 85%", once: true, onEnter: () => t.play() });
    else t.play();
  });
}

/* =====================================================================
   DRAW UNDERLINE
   ===================================================================== */
const LINES = [
  "M5 20.9999C26.7762 16.2245 49.5532 11.5572 71.7979 14.6666C84.9553 16.5057 97.0392 21.8432 109.987 24.3888C116.413 25.6523 123.012 25.5143 129.042 22.6388C135.981 19.3303 142.586 15.1422 150.092 13.3333C156.799 11.7168 161.702 14.6225 167.887 16.8333C181.562 21.7212 194.975 22.6234 209.252 21.3888C224.678 20.0548 239.912 17.991 255.42 18.3055C272.027 18.6422 288.409 18.867 305 17.9999",
  "M5 24.2592C26.233 20.2879 47.7083 16.9968 69.135 13.8421C98.0469 9.5853 128.407 4.02322 158.059 5.14674C172.583 5.69708 187.686 8.66104 201.598 11.9696C207.232 13.3093 215.437 14.9471 220.137 18.3619C224.401 21.4596 220.737 25.6575 217.184 27.6168C208.309 32.5097 197.199 34.281 186.698 34.8486C183.159 35.0399 147.197 36.2657 155.105 26.5837C158.11 22.9053 162.993 20.6229 167.764 18.7924C178.386 14.7164 190.115 12.1115 201.624 10.3984C218.367 7.90626 235.528 7.06127 252.521 7.49276C258.455 7.64343 264.389 7.92791 270.295 8.41825C280.321 9.25056 296 10.8932 305 13.0242",
  "M5 29.5014C9.61174 24.4515 12.9521 17.9873 20.9532 17.5292C23.7742 17.3676 27.0987 17.7897 29.6575 19.0014C33.2644 20.7093 35.6481 24.0004 39.4178 25.5014C48.3911 29.0744 55.7503 25.7731 63.3048 21.0292C67.9902 18.0869 73.7668 16.1366 79.3721 17.8903C85.1682 19.7036 88.2173 26.2464 94.4121 27.2514C102.584 28.5771 107.023 25.5064 113.276 20.6125C119.927 15.4067 128.83 12.3333 137.249 15.0014C141.418 16.3225 143.116 18.7528 146.581 21.0014C149.621 22.9736 152.78 23.6197 156.284 24.2514C165.142 25.8479 172.315 17.5185 179.144 13.5014C184.459 10.3746 191.785 8.74853 195.868 14.5292C199.252 19.3205 205.597 22.9057 211.621 22.5014C215.553 22.2374 220.183 17.8356 222.979 15.5569C225.4 13.5845 227.457 11.1105 230.742 10.5292C232.718 10.1794 234.784 12.9691 236.164 14.0014C238.543 15.7801 240.717 18.4775 243.356 19.8903C249.488 23.1729 255.706 21.2551 261.079 18.0014C266.571 14.6754 270.439 11.5202 277.146 13.6125C280.725 14.7289 283.221 17.209 286.393 19.0014C292.321 22.3517 298.255 22.5014 305 22.5014",
  "M17.0039 32.6826C32.2307 32.8412 47.4552 32.8277 62.676 32.8118C67.3044 32.807 96.546 33.0555 104.728 32.0775C113.615 31.0152 104.516 28.3028 102.022 27.2826C89.9573 22.3465 77.3751 19.0254 65.0451 15.0552C57.8987 12.7542 37.2813 8.49399 44.2314 6.10216C50.9667 3.78422 64.2873 5.81914 70.4249 5.96641C105.866 6.81677 141.306 7.58809 176.75 8.59886C217.874 9.77162 258.906 11.0553 300 14.4892",
  "M4.99805 20.9998C65.6267 17.4649 126.268 13.845 187.208 12.8887C226.483 12.2723 265.751 13.2796 304.998 13.9998",
  "M5 29.8857C52.3147 26.9322 99.4329 21.6611 146.503 17.1765C151.753 16.6763 157.115 15.9505 162.415 15.6551C163.28 15.6069 165.074 15.4123 164.383 16.4275C161.704 20.3627 157.134 23.7551 153.95 27.4983C153.209 28.3702 148.194 33.4751 150.669 34.6605C153.638 36.0819 163.621 32.6063 165.039 32.2029C178.55 28.3608 191.49 23.5968 204.869 19.5404C231.903 11.3436 259.347 5.83254 288.793 5.12258C294.094 4.99476 299.722 4.82265 305 5.45025",
];
let lineIdx = Math.floor(Math.random() * LINES.length);
function insertLine(box) {
  box.innerHTML = `<svg viewBox="0 0 310 40" preserveAspectRatio="none" aria-hidden="true"><path d="${LINES[lineIdx]}" fill="none" stroke="currentColor" stroke-width="10" stroke-linecap="round"/></svg>`;
  lineIdx = (lineIdx + 1) % LINES.length;
  return $("path", box);
}
function initDrawLines() {
  $$("[data-draw-line]").forEach((link) => {
    const box = $(".dl", link); if (!box) return;
    if (link.dataset.drawLine === "always") {
      gsap.delayedCall(RM ? 0 : 1.3, () => {
        const p = insertLine(box);
        if (HAS.draw && !RM) gsap.fromTo(p, { drawSVG: "0%" }, { drawSVG: "100%", duration: 0.6, ease: "power2.inOut" });
      });
      return;
    }
    if (!HAS.draw) return;
    let tw = null;
    link.addEventListener("mouseenter", () => {
      if (tw) tw.kill();
      const p = insertLine(box);
      tw = gsap.fromTo(p, { drawSVG: "0%" }, { drawSVG: "100%", duration: RM ? 0 : 0.5, ease: "power2.inOut" });
    });
    link.addEventListener("mouseleave", () => {
      const p = $("path", box); if (!p) return;
      const out = () => { tw = gsap.to(p, { drawSVG: "100% 100%", duration: RM ? 0 : 0.5, ease: "power2.inOut", onComplete: () => { if (box.contains(p)) box.innerHTML = ""; } }); };
      if (tw && tw.isActive()) tw.eventCallback("onComplete", out); else out();
    });
  });
}

/* =====================================================================
   FONT WEIGHT FOLLOWS THE CURSOR
   ===================================================================== */
const ptr = { x: -9999, y: -9999, has: false };
addEventListener("pointermove", (e) => { ptr.x = e.clientX + scrollX; ptr.y = e.clientY + scrollY; ptr.has = true; }, { passive: true });
let lastScrollY = scrollY;
function initWeightHover() {
  if (TOUCHY || RM || !HAS.split) return;
  const tops = $$("[data-font-weight-hover]").filter((e) => !e.parentElement.closest("[data-font-weight-hover]"));
  const all = [];
  const setup = (el) => {
    const sp = el._split || doSplit(el, "chars");
    const chars = sp ? sp.chars : [];
    chars.forEach((ch) => {
      const host = ch.closest("[data-font-weight-hover]");
      const rest = +host.dataset.rest, near = +host.dataset.near, radius = +host.dataset.radius;
      const fvs = getComputedStyle(ch).fontVariationSettings;
      ch.style.setProperty("--wght", rest);
      ch.style.fontVariationSettings = /"wght"/.test(fvs) ? fvs.replace(/"wght"\s+[\d.]+/, '"wght" var(--wght)') : `"wght" var(--wght)`;
      all.push({ ch, rest, near, radius, cur: rest, cx: 0, cy: 0, q: gsap.quickTo(ch, "--wght", { duration: 0.4, ease: "power2.out" }) });
    });
    measure();
  };
  const measure = () => all.forEach((o) => { const r = o.ch.getBoundingClientRect(); o.cx = r.left + r.width / 2 + scrollX; o.cy = r.top + r.height / 2 + scrollY; });
  tops.forEach((el) => {
    if (el.hasAttribute("data-text-reveal") && !el._revealed) el.addEventListener("reveal:done", () => setup(el), { once: true });
    else setup(el);
  });
  addEventListener("resize", measure);
  const onScroll = () => { const y = scrollY; if (ptr.has) ptr.y += y - lastScrollY; lastScrollY = y; measure(); };
  if (lenis) lenis.on("scroll", onScroll); else addEventListener("scroll", onScroll, { passive: true });
  gsap.ticker.add(() => {
    if (!ptr.has) return;
    for (const o of all) {
      const d = Math.hypot(o.cx - ptr.x, o.cy - ptr.y);
      const f = d >= o.radius ? 0 : 1 - d / o.radius;
      const lo = Math.min(o.rest, o.near), hi = Math.max(o.rest, o.near);
      const t = clamp(o.rest + (o.near - o.rest) * f, lo, hi);
      if (Math.abs(t - o.cur) >= 1) { o.cur = t; o.q(t); }
    }
  });
}

/* =====================================================================
   HERO CURSOR CARD
   ===================================================================== */
function initHeroCard() {
  if (!matchMedia("(min-width: 992px) and (hover: hover) and (pointer: fine)").matches) return;
  const hero = $("[data-cursor-cards]"), card = $("#heroCard"), media = $("#heroMedia");
  const pics = $$(".crop", media);
  const threshold = +hero.dataset.threshold || 300;
  gsap.set(card, { autoAlpha: 0 });
  const qx = gsap.quickTo(card, "x", { duration: 1, ease: "power4" });
  const qy = gsap.quickTo(card, "y", { duration: 1, ease: "power4" });
  const qr = gsap.quickTo(card, "rotation", { duration: 1, ease: "power4" });
  const mx = gsap.quickTo(media, "xPercent", { duration: 0.6, ease: "power2" });
  const my = gsap.quickTo(media, "yPercent", { duration: 0.7, ease: "power2" });
  let first = true, lx = 0, ly = 0, travel = 0, idx = 0, idle = 0, hidden = false;
  hero.addEventListener("mousemove", (e) => {
    const top = hero.getBoundingClientRect().top;
    const x = e.clientX - innerWidth / 2, y = e.clientY - innerHeight / 2 - top;
    if (e.target.closest("a, button")) { if (!hidden) { hidden = true; gsap.to(card, { autoAlpha: 0, duration: 0.25, ease: "power2.out" }); } return; }
    if (hidden) { hidden = false; gsap.to(card, { autoAlpha: 1, duration: 0.3 }); }
    if (first) { first = false; gsap.set(card, { x, y }); qx(x); qy(y); lx = x; ly = y; gsap.to(card, { autoAlpha: 1, duration: 0.3 }); return; }
    const dx = (x - lx) / 2, dy = (y - ly) / 2;
    qr((x - lx) / 4); qx(x); qy(y);
    mx(-clamp(dx, -8, 8)); my(-clamp(dy, -8, 8));
    travel += Math.abs(dx) + Math.abs(dy);
    if (travel > threshold) { travel = 0; pics[idx].classList.remove("on"); idx = (idx + 1) % pics.length; pics[idx].classList.add("on"); }
    lx = x; ly = y;
    clearTimeout(idle);
    idle = setTimeout(() => { qr(0); mx(0); my(0); }, 66);
  });
  hero.addEventListener("mouseleave", () => { first = true; travel = 0; qr(0); mx(0); my(0); gsap.to(card, { autoAlpha: 0, duration: 0.3 }); });
}

/* =====================================================================
   CLIENT MARQUEE
   ===================================================================== */
function initMarquee() {
  const mq = $("#marquee"), scroller = $(".mq-scroll", mq), col = $("#mqCol");
  const dir = mq.dataset.direction === "right" ? 1 : -1;
  for (let i = 0; i < (+mq.dataset.duplicate || 2); i++) scroller.append(col.cloneNode(true));
  if (RM) return;
  const cols = $$(".mq-col", scroller);
  const f = innerWidth < 479 ? 0.25 : innerWidth < 991 ? 0.5 : 1;
  const dur = (+mq.dataset.speed || 30) * (col.offsetWidth / innerWidth) * f;
  gsap.set(cols, { xPercent: dir === -1 ? 0 : -100 });
  const tl = gsap.to(cols, { xPercent: dir === -1 ? -100 : 0, repeat: -1, ease: "none", duration: dur });
  tl.totalProgress(0.5);
  if (!HAS.st) return;
  ScrollTrigger.create({ trigger: mq, start: "top bottom", end: "bottom top", onUpdate: (s) => tl.timeScale(s.direction === 1 ? -dir : dir) });
  gsap.fromTo(scroller, { x: "10vw" }, { x: "-10vw", ease: "none", scrollTrigger: { trigger: mq, start: "top bottom", end: "bottom top", scrub: 0 } });
}

/* =====================================================================
   "UNE PAGE POUR CHAQUE FÊTE" 3D STACK
   ===================================================================== */
function initStack() {
  const mm = gsap.matchMedia();
  mm.add("(min-width: 992px)", () => {
    const DEPTH = 120, OFF = 40, TX = 6, TY = 10, SPIN = 180, n = slides.length;
    const section = $("[data-featured-stack]"), pin = $("#workPin"), badge = $("#badge");
    const factor = +section.dataset.scrollFactor || 1.2;
    slides.forEach((s, b) => gsap.set(s, { z: -b * DEPTH, y: -b * OFF, zIndex: n - b, autoAlpha: 1 }));
    const tl = gsap.timeline({ paused: true });
    slides.forEach((s, b) => {
      if (b === n - 1) return;
      tl.to(s, { y: "+=" + innerHeight * 0.9, duration: 1, ease: "power2.in" }, b);
      tl.to(s, { autoAlpha: 0, duration: 0.25, ease: "none" }, b + 0.7);
      for (let j = b + 1; j < n; j++) { const C = j - b - 1; tl.to(slides[j], { z: -C * DEPTH, y: -C * OFF, duration: 1, ease: "none" }, b); }
    });
    tl.fromTo(badge, { rotation: 0 }, { rotation: SPIN, duration: n - 1, ease: "none" }, 0);
    const st = ScrollTrigger.create({
      trigger: section, start: "top top", end: () => "+=" + innerHeight * factor * (n - 1),
      pin, pinSpacing: true, scrub: 0.3, refreshPriority: 1, invalidateOnRefresh: true,
      onUpdate: (self) => tl.progress(self.progress),
    });
    let onMove, onLeave;
    if (!RM) {
      const rx = gsap.quickTo(stack, "rotationX", { duration: 0.6, ease: "power3" });
      const ry = gsap.quickTo(stack, "rotationY", { duration: 0.6, ease: "power3" });
      onMove = (e) => { const r = pin.getBoundingClientRect(); rx(-((e.clientY - r.top) / r.height - 0.5) * TX); ry(((e.clientX - r.left) / r.width - 0.5) * TY); };
      onLeave = () => { rx(0); ry(0); };
      pin.addEventListener("mousemove", onMove); pin.addEventListener("mouseleave", onLeave);
    }
    return () => { st.kill(); tl.kill(); if (onMove) { pin.removeEventListener("mousemove", onMove); pin.removeEventListener("mouseleave", onLeave); } gsap.set(slides, { clearProps: "all" }); gsap.set(stack, { clearProps: "transform" }); };
  });
}

/* =====================================================================
   "CRÉER LE MIEN →" CURSOR LABEL
   ===================================================================== */
function initCursorLabel() {
  if (!FINE) return;
  const wrap = $("#cursor"), spans = $$(".cursor-run span", wrap);
  const qx = gsap.quickTo(wrap, "x", { duration: 0.4, ease: "power3" });
  const qy = gsap.quickTo(wrap, "y", { duration: 0.4, ease: "power3" });
  let first = true, cur = null, lastX = 0, lastY = 0, pauseT = 0;
  const check = () => {
    const el = document.elementFromPoint(lastX, lastY);
    const t = el && el.closest("[data-cursor-marquee-text]");
    if (t === cur) return;
    cur = t;
    clearTimeout(pauseT);
    if (t) {
      const txt = t.dataset.cursorMarqueeText;
      spans.forEach((s) => (s.textContent = txt));
      wrap.style.setProperty("--dur", txt.length / 5 + "s");
      wrap.classList.add("run");
      wrap.dataset.cursorMarqueeStatus = "active";
    } else {
      wrap.dataset.cursorMarqueeStatus = "not-active";
      pauseT = setTimeout(() => wrap.classList.remove("run"), 400);
    }
  };
  addEventListener("pointermove", (e) => {
    lastX = e.clientX; lastY = e.clientY;
    if (first) { first = false; gsap.set(wrap, { x: lastX, y: lastY }); }
    qx(lastX); qy(lastY); check();
  }, { passive: true });
  if (lenis) lenis.on("scroll", check); else addEventListener("scroll", check, { passive: true });
}

/* =====================================================================
   TEAM PARALLAX, MOMENTUM HOVER, PAGE THEME
   ===================================================================== */
function initParallax() {
  const mm = gsap.matchMedia();
  const run = (k) => {
    const dist = 320 * k;
    tps.forEach((p) => {
      const s = +p.dataset.speed;
      gsap.fromTo(p, { y: dist * s }, { y: -dist * s, ease: "none", scrollTrigger: { trigger: "#team", start: "clamp(top bottom)", end: "clamp(bottom top)", scrub: true, invalidateOnRefresh: true, refreshPriority: -1 } });
    });
  };
  mm.add("(min-width: 992px) and (prefers-reduced-motion: no-preference)", () => run(1));
  mm.add("(min-width: 480px) and (max-width: 991px) and (prefers-reduced-motion: no-preference)", () => run(0.5));
  mm.add("(max-width: 479px) and (prefers-reduced-motion: no-preference)", () => run(0.3));
}
function initMomentum() {
  if (!FINE || RM || !HAS.inertia) return;
  let px = 0, py = 0, vx = 0, vy = 0, lx = null, ly = null;
  addEventListener("pointermove", (e) => { px = e.clientX; py = e.clientY; }, { passive: true });
  gsap.ticker.add(() => { if (lx !== null) { vx = px - lx; vy = py - ly; } lx = px; ly = py; });
  $$("[data-momentum]").forEach((t) => t.addEventListener("pointerenter", (e) => {
    const r = t.getBoundingClientRect();
    const F = e.clientX - (r.left + r.width / 2), R = e.clientY - (r.top + r.height / 2);
    const torque = (F * vy - R * vx) / (Math.hypot(F, R) || 1);
    gsap.to(t, { inertia: {
      x: { velocity: clamp(vx * 30, -1080, 1080), end: 0 },
      y: { velocity: clamp(vy * 30, -1080, 1080), end: 0 },
      rotation: { velocity: clamp(torque * 20, -60, 60), end: 0 },
      resistance: 200,
    } });
  }));
}
function initFootLogo() {
  // le logo tomate disparaîtrait sur le pied de page tomate : on le passe en crème
  ScrollTrigger.create({ trigger: "#contact", start: "top 90px", end: "bottom top", toggleClass: { targets: root, className: "on-foot" } });
}
function initTheme() {
  $$("[data-page-theme]").forEach((el) => ScrollTrigger.create({
    trigger: el, start: "top 55%", end: "bottom 45%", refreshPriority: -1,
    onToggle: (s) => { if (s.isActive) root.setAttribute("data-theme", el.dataset.pageTheme); else root.removeAttribute("data-theme"); },
  }));
}

/* =====================================================================
   INIT + LOAD SEQUENCE
   ===================================================================== */
let inited = false;
function initPage() {
  if (inited) return; inited = true;
  initDrawLines();
  if (HAS.st) { initMarquee(); initStack(); initParallax(); initTheme(); initFootLogo(); }
  scrollReveals();
  initWeightHover();
  initHeroCard();
  initCursorLabel();
  initMomentum();
  if (HAS.st) ScrollTrigger.refresh();
}
let started = false;
function start() {
  if (started) return; started = true;
  root.setAttribute("data-page-ready", "");
  const main = $("#main"), wipe = $("#wipe"), path = $("#wipePath");
  if (RM || !HAS.draw) {
    wipe.setAttribute("data-transition-ready", "");
    gsap.set(main, { autoAlpha: 1 });
    $$("[data-text-reveal]").forEach((e) => { gsap.set(e, { autoAlpha: 1 }); if (!RM) { doSplit(e, e.dataset.textReveal); } e._revealed = true; });
    initPage();
    return;
  }
  const tl = gsap.timeline();
  tl.set(main, { autoAlpha: 0 })
    .set(path, { drawSVG: "0% 100%", strokeWidth: "30%" })
    .addLabel("reveal", 0.4)
    .set(main, { autoAlpha: 1 }, "reveal")
    .call(() => { textRevealOnLoad(0.6); initPage(); }, null, "reveal")
    .to(path, { drawSVG: "100% 100%", strokeWidth: "5%", duration: 1.25, ease: "power1.inOut", onComplete: () => wipe.setAttribute("data-transition-ready", "") }, "reveal");
}
// the scribble covers the screen as early as possible
if (!RM && HAS.draw) gsap.set("#wipePath", { drawSVG: "0% 100%", strokeWidth: "30%" });
Promise.race([document.fonts.ready, new Promise((r) => setTimeout(r, 1500))]).then(start);
})();
