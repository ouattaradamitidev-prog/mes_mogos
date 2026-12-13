/* Comportements communs, sans JavaScript dans les pages (la politique de
   sécurité du contenu interdit les onclick="…") :
   - data-confirm="Question ?" sur un bouton : demande confirmation avant l'envoi ;
   - data-select-on-click sur un champ : sélectionne le lien à copier. */
document.addEventListener("click", function (e) {
  var confirmer = e.target.closest("[data-confirm]");
  if (confirmer && !window.confirm(confirmer.dataset.confirm)) {
    e.preventDefault();
    return;
  }
  var field = e.target.closest("[data-select-on-click]");
  if (field) field.select();
});

/* Application installable (PWA) : service worker du site pour les comptes
   connectés, et bouton « Installer l'application » quand le navigateur le
   propose (Android, ordinateur ; sur iPhone : Partager → Sur l'écran d'accueil). */
(function () {
  var url = document.body && document.body.dataset.swUrl;
  if (url && "serviceWorker" in navigator) {
    navigator.serviceWorker.register(url, { scope: "/" }).catch(function () {});
  }
  var button = document.getElementById("install-app");
  if (!button) return;
  var prompt = null;
  window.addEventListener("beforeinstallprompt", function (e) {
    e.preventDefault();
    prompt = e;
    button.hidden = false;
  });
  button.addEventListener("click", function () {
    if (!prompt) return;
    prompt.prompt();
    prompt.userChoice.finally(function () { prompt = null; button.hidden = true; });
  });
  window.addEventListener("appinstalled", function () { button.hidden = true; });
})();
