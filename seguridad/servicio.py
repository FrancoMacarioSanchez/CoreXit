from django.conf import settings
from django.core import signing

from .models import DosPasos

SESION = 'dos_pasos_ok'
COOKIE = 'corex_2fa'
SAL = 'seguridad.dispositivo'
DIAS_RECORDAR = 30


def obligatorio_para(user):
    """HUB_2FA_OBLIGATORIO: '' (opcional), 'staff' (equipo y desarrolladores) o 'todos'."""
    modo = (getattr(settings, 'HUB_2FA_OBLIGATORIO', '') or '').strip().lower()
    if modo == 'todos':
        return True
    if modo == 'staff':
        from dashboard.permisos import es_dev, es_staff
        return bool(user.is_staff or user.is_superuser or es_staff(user) or es_dev(user))
    return False


def config_de(user):
    return DosPasos.objects.filter(user=user, activo=True).first()


def verificada(request):
    return request.session.get(SESION) == request.user.pk


def marcar_verificada(request):
    request.session[SESION] = request.user.pk


def recordar_dispositivo(response, config):
    valor = signing.dumps({'u': config.user_id, 'v': config.version}, salt=SAL)
    response.set_cookie(COOKIE, valor, max_age=DIAS_RECORDAR * 86400, httponly=True, samesite='Lax',
                        secure=not settings.DEBUG)


def dispositivo_recordado(request, config):
    valor = request.COOKIES.get(COOKIE)
    if not valor:
        return False
    try:
        d = signing.loads(valor, salt=SAL, max_age=DIAS_RECORDAR * 86400)
    except signing.BadSignature:
        return False
    return d.get('u') == config.user_id and d.get('v') == config.version
