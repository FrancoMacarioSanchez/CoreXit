from django.urls import reverse
from django.utils.html import strip_tags

from .models import Lectura, Novedad


def avisar(novedad):
    """Manda la notificación de una novedad publicada (una sola vez)."""
    from notificaciones.servicio import notificar

    if not (novedad.notificar and not novedad.notificada and novedad.en_linea):
        return 0
    destinatarios = list(novedad.destinatarios())
    if destinatarios:
        resumen = strip_tags(novedad.cuerpo).replace('\n', ' ').strip()
        notificar(destinatarios, novedad.titulo, resumen[:140] + ('…' if len(resumen) > 140 else ''),
                  url=reverse('novedades:detalle', args=[novedad.pk]), categoria='sistema', tag=f'novedad-{novedad.pk}')
    Novedad.objects.filter(pk=novedad.pk).update(notificada=True)
    return len(destinatarios)


def avisar_pendientes():
    """Para las programadas: avisa las que ya llegaron a su fecha. Lo corre el cron cada 5 minutos."""
    n = 0
    for nov in Novedad.en_linea_qs().filter(notificar=True, notificada=False):
        avisar(nov)
        n += 1
    return n


def sin_leer(user):
    return Novedad.visibles_para(user).exclude(lecturas__usuario=user)


def marcar_leida(novedad, user):
    Lectura.objects.get_or_create(novedad=novedad, usuario=user)
