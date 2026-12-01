from django.conf import settings


def pwa(request):
    return {'corex_vapid_publica': getattr(settings, 'WEBPUSH_VAPID_PUBLIC', '')}
