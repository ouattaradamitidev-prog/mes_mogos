from django.core.exceptions import ValidationError


def normalize_name(value):
    return " ".join((value or "").split())


def is_full_name(value):
    """Au moins deux mots d'au moins deux lettres : prénom et nom."""
    words = [w for w in normalize_name(value).replace("-", " ").split() if sum(ch.isalpha() for ch in w) >= 2]
    return len(words) >= 2


def clean_full_name(value):
    value = normalize_name(value)
    if not is_full_name(value):
        raise ValidationError("Indiquez votre prénom et votre nom.")
    return value
