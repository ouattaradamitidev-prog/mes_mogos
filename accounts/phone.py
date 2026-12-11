"""Normalisation des numéros de téléphone.

Un numéro ivoirien local (10 chiffres, ex. 07 08 09 10 11) devient +2250708091011.
Un numéro déjà au format international (+33…, +1…) est gardé tel quel : la
diaspora doit pouvoir s'inscrire.
"""

import re

from django.core.exceptions import ValidationError

DEFAULT_COUNTRY_CODE = "225"


def normalize_phone(raw: str) -> str:
    if raw is None:
        raise ValidationError("Numéro de téléphone manquant.")
    value = re.sub(r"[\s.\-()]", "", str(raw))
    if value.startswith("00"):
        value = "+" + value[2:]
    if value.startswith("+"):
        digits = value[1:]
    elif value.startswith(DEFAULT_COUNTRY_CODE) and len(value) == 13:
        digits = value
    elif len(value) == 10:
        digits = DEFAULT_COUNTRY_CODE + value
    else:
        raise ValidationError("Numéro de téléphone invalide.")
    if not digits.isdigit() or not 8 <= len(digits) <= 15:
        raise ValidationError("Numéro de téléphone invalide.")
    return "+" + digits
