"""
Avisa por push de los mails nuevos de cada casilla.

    python manage.py correo_notificar            # una pasada
    python manage.py correo_notificar --loop 30  # cada 30 s (lo corre el servicio corexit-correo-push)

La primera vez que ve una casilla solo anota el último mail, para no avisar de todo lo viejo.
"""
import logging
import time

from django.core.management.base import BaseCommand
from django.db import close_old_connections

from correo.backends import CorreoError, backend_para
from correo.models import Casilla
from notificaciones.servicio import configurado, notificar

log = logging.getLogger(__name__)


def _remitente(r):
    de = r.get('de') or {}
    return de.get('nombre') or de.get('email') or 'Sin remitente'


def revisar(casilla):
    """Devuelve cuántos mails nuevos se avisaron."""
    with backend_para(casilla) as correo:
        ultimo, nuevos = correo.nuevos(casilla.ultimo_uid_notificado or 0)
        no_leidos = correo.no_leidos() if nuevos else None
    primera_vez = casilla.ultimo_uid_notificado is None
    # Si el servidor renumeró la casilla (UIDVALIDITY), el último UID baja: reiniciamos sin avisar
    reinicio = casilla.ultimo_uid_notificado is not None and ultimo < casilla.ultimo_uid_notificado
    if ultimo != casilla.ultimo_uid_notificado:
        Casilla.objects.filter(pk=casilla.pk).update(ultimo_uid_notificado=ultimo)
    if primera_vez or reinicio or not nuevos:
        return 0
    if len(nuevos) == 1:
        r = nuevos[0]
        titulo, cuerpo = _remitente(r), f"{r.get('asunto') or '(sin asunto)'}\n{r.get('snippet') or ''}".strip()
    else:
        titulo = f'{len(nuevos)} mails nuevos'
        cuerpo = ' · '.join(f"{_remitente(r)}: {r.get('asunto') or '(sin asunto)'}" for r in nuevos[:3])
    notificar(casilla.usuario, titulo, cuerpo, url='/correo/', categoria='correo', tag='correo', badge=no_leidos)
    return len(nuevos)


class Command(BaseCommand):
    help = 'Manda notificaciones push de los mails nuevos.'

    def add_arguments(self, parser):
        parser.add_argument('--loop', type=int, default=0, help='Repetir cada N segundos.')

    def handle(self, *args, loop=0, **opts):
        if not configurado():
            self.stderr.write('Faltan WEBPUSH_VAPID_PUBLIC / WEBPUSH_VAPID_PRIVATE en el .env (ver notificaciones_vapid).')
        while True:
            close_old_connections()
            # Se revisan todas (aunque no tengan dispositivos) para que el puntero avance
            # y nadie reciba un aluvión de mails viejos al activar las notificaciones.
            for casilla in Casilla.objects.filter(activa=True).select_related('usuario'):
                try:
                    n = revisar(casilla)
                    if n and not loop:
                        self.stdout.write(f'{casilla.direccion}: {n} nuevo(s)')
                except CorreoError as e:
                    log.warning('Correo %s: %s', casilla.direccion, e)
                except Exception:  # noqa: BLE001
                    log.exception('Revisando %s', casilla.direccion)
            if not loop:
                break
            time.sleep(max(10, loop))
