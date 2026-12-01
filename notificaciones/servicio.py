"""
Mandar notificaciones a personas del Hub.

    from notificaciones.servicio import notificar, notificar_staff
    notificar(usuario, 'Título', 'Texto', url='/staff/', categoria='soporte', tag='ticket-12')

Se envía en un hilo aparte después del commit, para no demorar la respuesta.
Si un navegador dio de baja la suscripción, se borra sola.
"""
import logging
import threading

from django.conf import settings
from django.contrib.auth import get_user_model
from django.db import close_old_connections, transaction
from django.utils import timezone

from . import webpush
from .models import Preferencias, Suscripcion

log = logging.getLogger(__name__)
ICONO = '/static/notificaciones/icono-192.png'
BADGE = '/static/notificaciones/badge-96.png'


def configurado():
    return bool(getattr(settings, 'WEBPUSH_VAPID_PUBLIC', '') and getattr(settings, 'WEBPUSH_VAPID_PRIVATE', ''))


def _destinos(usuarios, categoria):
    ids = [u.pk if hasattr(u, 'pk') else int(u) for u in usuarios]
    if not ids:
        return []
    sin_ganas = set(Preferencias.objects.filter(usuario_id__in=ids, **{categoria: False}).values_list('usuario_id', flat=True)) \
        if categoria in ('correo', 'soporte', 'ventas', 'sistema') else set()
    return list(Suscripcion.objects.filter(usuario_id__in=[i for i in ids if i not in sin_ganas]))


def enviar_ahora(suscripciones, datos, tema=None):
    """Envía ya (bloqueante). Devuelve cuántas se entregaron."""
    if not configurado():
        return 0
    ok = 0
    for s in suscripciones:
        try:
            webpush.enviar(s.endpoint, s.p256dh, s.auth, datos, settings.WEBPUSH_VAPID_PUBLIC,
                           settings.WEBPUSH_VAPID_PRIVATE, getattr(settings, 'WEBPUSH_CONTACTO', 'mailto:postmaster@corexit.tech'),
                           tema=tema)
            Suscripcion.objects.filter(pk=s.pk).update(ultimo_envio=timezone.now(), fallos=0)
            ok += 1
        except webpush.SuscripcionVencida:
            Suscripcion.objects.filter(pk=s.pk).delete()
        except webpush.PushError as e:
            log.warning('Push a %s falló: %s', s, e)
            Suscripcion.objects.filter(pk=s.pk).update(fallos=s.fallos + 1)
            if s.fallos + 1 >= 10:
                Suscripcion.objects.filter(pk=s.pk).delete()
    return ok


def _en_hilo(suscripciones, datos, tema):
    def tarea():
        try:
            enviar_ahora(suscripciones, datos, tema)
        except Exception:  # noqa: BLE001 - nunca romper por una notificación
            log.exception('Error mandando notificaciones')
        finally:
            close_old_connections()
    if getattr(settings, 'WEBPUSH_SINCRONICO', False):
        tarea()
    else:
        threading.Thread(target=tarea, daemon=True).start()


def notificar(usuarios, titulo, cuerpo='', url='/', categoria='sistema', tag=None, badge=None):
    """usuarios: un User, una lista o un queryset."""
    if not configurado():
        return
    if hasattr(usuarios, 'pk') and not hasattr(usuarios, '__iter__'):
        usuarios = [usuarios]
    suscripciones = _destinos(list(usuarios), categoria)
    if not suscripciones:
        return
    datos = {'titulo': titulo[:120], 'cuerpo': (cuerpo or '')[:240], 'url': url, 'tag': tag or categoria,
             'icono': ICONO, 'badge': BADGE, 'categoria': categoria}
    if badge is not None:
        datos['contador'] = int(badge)
    transaction.on_commit(lambda: _en_hilo(suscripciones, datos, tag))


def notificar_staff(titulo, cuerpo='', url='/staff/', categoria='soporte', tag=None, excepto=None):
    User = get_user_model()
    qs = User.objects.filter(is_staff=True, is_active=True)
    if excepto is not None:
        qs = qs.exclude(pk=excepto.pk)
    notificar(qs, titulo, cuerpo, url=url, categoria=categoria, tag=tag)
