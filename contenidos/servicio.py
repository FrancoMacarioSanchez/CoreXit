"""Reglas del plan de contenidos: programar en Instagram, mover fechas y disparar avisos."""
from django.db import transaction
from django.urls import reverse
from django.utils import timezone

from igportal.models import ConfiguracionInstagram, PublicacionInstagram

from .models import Pieza


class ErrorPlan(Exception):
    """Algo que impide programar o mover una pieza. El mensaje se muestra tal cual."""


def cuenta_sugerida(pieza):
    """La cuenta elegida, o la del sistema de la pieza, o cualquiera conectada."""
    if pieza.cuenta_id:
        return pieza.cuenta
    return ConfiguracionInstagram.por_defecto(pieza.servicio_id)


def faltantes_para_instagram(pieza):
    """Lista de lo que falta para que la pieza salga sola en Instagram (vacía = se puede programar)."""
    falta = []
    if pieza.canal != 'instagram':
        falta.append('que el canal sea Instagram')
    elif pieza.formato not in Pieza.TIPO_INSTAGRAM:
        falta.append(f'un formato que Instagram permita publicar solo (post, reel o historia; '
                     f'«{pieza.get_formato_display()}» se publica a mano)')
    cuenta = cuenta_sugerida(pieza)
    if not cuenta:
        falta.append('una cuenta de Instagram conectada')
    elif not (cuenta.activa and cuenta.conectado):
        falta.append(f'que la cuenta {cuenta.etiqueta} esté activa y conectada')
    if not pieza.media_url.lower().startswith('https://'):
        falta.append('la URL pública del archivo (https://)')
    if not pieza.fecha:
        falta.append('fecha y hora')
    elif pieza.fecha <= timezone.now():
        falta.append('una fecha futura')
    return falta


@transaction.atomic
def programar_en_instagram(pieza, usuario=None):
    """Crea o actualiza la publicación de Instagram de la pieza para que salga sola en su fecha."""
    if pieza.canal != 'instagram':
        raise ErrorPlan(f'Solo lo de Instagram sale solo. Las piezas de {pieza.get_canal_display()} se publican a mano: '
                        'dejala en «Lista» con su fecha y ese día le llega el aviso al responsable.')
    falta = faltantes_para_instagram(pieza)
    if falta:
        raise ErrorPlan('Para que salga sola en Instagram falta: ' + '; '.join(falta) + '.')
    pub = pieza.publicacion
    if pub and pub.estado in ('procesando', 'publicada'):
        raise ErrorPlan('Esa pieza ya se está publicando o ya salió.')
    pub = pub or PublicacionInstagram(creado_por=usuario)
    pub.cuenta = cuenta_sugerida(pieza)
    pub.tipo = Pieza.TIPO_INSTAGRAM[pieza.formato]
    pub.media_url = pieza.media_url
    pub.caption = pieza.copy if pub.tipo != 'STORIES' else ''
    pub.programada_para = pieza.fecha
    pub.estado, pub.error, pub.container_id = 'programada', '', ''
    pub.save()
    pieza.publicacion, pieza.cuenta, pieza.estado, pieza.avisada = pub, pub.cuenta, 'programada', False
    pieza.save()
    return pub


@transaction.atomic
def quitar_programacion(pieza):
    """La pieza deja de salir sola: su publicación vuelve a borrador y la pieza queda «Lista»."""
    pub = pieza.publicacion
    if pub and pub.estado in ('procesando', 'publicada'):
        raise ErrorPlan('Ya se está publicando o ya salió: no se puede desprogramar.')
    if pub:
        pub.estado, pub.programada_para = 'borrador', None
        pub.save(update_fields=['estado', 'programada_para'])
    pieza.estado = 'lista'
    pieza.save(update_fields=['estado', 'actualizado'])


@transaction.atomic
def mover(pieza, fecha):
    """Cambia la fecha (o la quita con None). Si salía sola en Instagram, la publicación se mueve con ella."""
    if not pieza.editable:
        raise ErrorPlan('Esa pieza ya salió o se está publicando: no se puede mover.')
    pub = pieza.publicacion
    if pub and pub.estado == 'programada':
        if not fecha:
            raise ErrorPlan('Está programada en Instagram: quitale la programación antes de dejarla sin fecha.')
        if fecha <= timezone.now():
            raise ErrorPlan('Está programada en Instagram: elegí una fecha futura.')
        pub.programada_para = fecha
        pub.save(update_fields=['programada_para'])
    pieza.fecha, pieza.avisada = fecha, False
    pieza.save(update_fields=['fecha', 'avisada', 'actualizado'])


def sincronizar():
    """
    Refleja en las piezas lo que pasó con sus publicaciones de Instagram, también los cambios
    hechos desde Instagram → Publicaciones (otra fecha, quitar la programación o borrarla).
    """
    n = 0
    for pieza in Pieza.objects.filter(estado='programada', publicacion__isnull=True):
        pieza.estado = 'lista'      # borraron la publicación desde Instagram → Publicaciones
        pieza.save(update_fields=['estado', 'actualizado'])
        n += 1
    for pieza in Pieza.objects.filter(publicacion__isnull=False).exclude(estado__in=['publicada', 'descartada']) \
            .select_related('publicacion'):
        pub = pieza.publicacion
        if pub.estado == 'publicada':
            pieza.estado = 'publicada'
            pieza.fecha = pub.publicada_en or pieza.fecha
            pieza.save(update_fields=['estado', 'fecha', 'actualizado'])
            n += 1
        elif pub.estado == 'borrador' and pieza.estado == 'programada':
            pieza.estado = 'lista'
            pieza.save(update_fields=['estado', 'actualizado'])
            n += 1
        elif pub.estado == 'programada' and pub.programada_para and pub.programada_para != pieza.fecha:
            pieza.fecha = pub.programada_para
            pieza.save(update_fields=['fecha', 'actualizado'])
            n += 1
    return n


def disparar(ahora=None):
    """
    Avisa por notificación las piezas cuya fecha llegó y que no salen solas (otros canales, carruseles,
    o Instagram sin programar). Se corre cada 5 minutos junto con `publicar_instagram`.
    Devuelve cuántos avisos mandó.
    """
    from django.contrib.auth import get_user_model

    from notificaciones.servicio import notificar

    sincronizar()
    ahora = ahora or timezone.now()
    pendientes = Pieza.objects.filter(fecha__lte=ahora, avisada=False, estado__in=['idea', 'produccion', 'lista', 'programada']) \
        .select_related('servicio', 'publicacion', 'responsable', 'creado_por')
    staff = None
    avisos = 0
    for p in pendientes:
        if p.automatica:
            continue    # Instagram la publica sola
        destino = p.responsable or p.creado_por
        if destino is None:
            if staff is None:
                staff = list(get_user_model().objects.filter(is_staff=True, is_active=True))
            destino = staff
        listo = 'Lista para publicar' if p.estado in ('lista', 'programada') else f'Todavía está en «{p.get_estado_display()}»'
        notificar(destino, f'Hoy sale: {p.titulo}', f'{p.sistema} · {p.get_canal_display()} · {listo}',
                  url=reverse('contenidos:editar', args=[p.pk]), categoria='sistema', tag=f'pieza-{p.pk}')
        p.avisada = True
        p.save(update_fields=['avisada'])
        avisos += 1
    return avisos
