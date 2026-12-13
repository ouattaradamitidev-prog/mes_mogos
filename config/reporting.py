"""Rapports d'erreur envoyés aux administrateurs (ADMINS) en production.

Le filtre de Django masque déjà les réglages sensibles (clés, mots de passe)
mais recopie tel quel le formulaire envoyé. Une erreur sur la page de code
de connexion mettrait le code et le numéro dans l'e-mail : ces champs sont
remplacés par des étoiles, quelle que soit la page.
"""

from django.views.debug import SafeExceptionReporterFilter

# Noms des champs de formulaire qui portent un code ou une donnée personnelle.
PERSONAL_FIELDS = frozenset({
    "code", "phone", "new_phone", "email", "name", "lines", "password", "password1", "password2",
})


class PersonalDataReporterFilter(SafeExceptionReporterFilter):
    def get_post_parameters(self, request):
        params = super().get_post_parameters(request)
        if request is None or not self.is_active(request):
            return params
        cleansed = params.copy()
        for key in cleansed:
            if key in PERSONAL_FIELDS:
                cleansed[key] = self.cleansed_substitute
        return cleansed
