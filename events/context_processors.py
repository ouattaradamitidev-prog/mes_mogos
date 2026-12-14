from django.conf import settings


def platform(request):
    return {
        "PLATFORM_NAME": settings.PLATFORM_NAME,
        "PLATFORM_DOMAIN": settings.PLATFORM_DOMAIN,
        "STUDIO_NAME": settings.STUDIO_NAME,
        "CONTACT_EMAIL": settings.CONTACT_EMAIL,
    }
