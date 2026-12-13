from django.conf import settings
from django.utils.functional import SimpleLazyObject


def _is_organizer(user):
    if not user.is_authenticated:
        return False
    if user.is_superuser:
        return True
    from .permissions import events_for

    return events_for(user).exists()


def platform(request):
    user = getattr(request, "user", None)
    return {
        "PLATFORM_NAME": settings.PLATFORM_NAME,
        "PLATFORM_DOMAIN": settings.PLATFORM_DOMAIN,
        "STUDIO_NAME": settings.STUDIO_NAME,
        "CONTACT_EMAIL": settings.CONTACT_EMAIL,
        # Calculé seulement si un gabarit s'en sert (menu de navigation).
        "is_organizer": SimpleLazyObject(lambda: bool(user and _is_organizer(user))),
    }
