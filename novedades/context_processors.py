from django.utils.functional import SimpleLazyObject


def novedades(request):
    user = getattr(request, 'user', None)
    if user is None or not user.is_authenticated:
        return {}
    from .models import puede_publicar
    from .servicio import sin_leer

    pendientes = SimpleLazyObject(lambda: list(sin_leer(user).select_related('servicio')[:20]))
    return {
        'novedades_sin_leer': SimpleLazyObject(lambda: len(pendientes)),
        'novedades_destacadas': SimpleLazyObject(lambda: pendientes[:3]),
        'puede_publicar_novedades': SimpleLazyObject(lambda: puede_publicar(user)),
    }
