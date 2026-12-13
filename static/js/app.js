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
