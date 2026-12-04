"""Portal de Instagram: panel, publicaciones (con programación), comentarios y conexión."""
import time
from datetime import timedelta

from django.contrib import messages
from django.core.cache import cache
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.utils.dateparse import parse_datetime
from django.views.decorators.http import require_POST

from dashboard.permisos import dev_required, staff_required
from staff.views import _ctx as _ctx_staff

from . import estadisticas as est
from . import publicador
from .client import ClienteInstagram, InstagramError
from .forms import ComentarioForm, ConexionForm, PublicacionForm
from .models import ConfiguracionInstagram, PublicacionInstagram

CACHE_SEG = 300


def _ctx(**extra):
    return _ctx_staff('instagram', **extra)


def _fecha(valor):
    # Instagram manda "2026-11-13T18:00:00+0000"; Django necesita "+00:00".
    if not valor:
        return None
    if len(valor) > 5 and valor[-5] in '+-' and valor[-3] != ':':
        valor = valor[:-2] + ':' + valor[-2:]
    return parse_datetime(valor)


def _cargar_panel(cli):
    d = {'perfil': None, 'medios': [], 'metricas': {}, 'alcance': [], 'avisos': []}
    try:
        d['perfil'] = cli.perfil()
    except InstagramError as e:
        d['avisos'].append(str(e))
        return d
    try:
        d['medios'] = cli.medios(12)
        for m in d['medios']:
            m['fecha'] = _fecha(m.get('timestamp'))
            m['imagen'] = m.get('thumbnail_url') or m.get('media_url')
    except InstagramError as e:
        d['avisos'].append(f'Publicaciones: {e}')
    ahora = time.time()
    desde = ahora - 7 * 86400
    for clave, nombre in (('profile_views', 'Visitas al perfil'), ('accounts_engaged', 'Cuentas que interactuaron'),
                          ('total_interactions', 'Interacciones')):
        try:
            d['metricas'][nombre] = cli.metrica_total(clave, desde, ahora)
        except InstagramError as e:
            d['avisos'].append(f'{nombre}: {e}')
    try:
        d['alcance'] = [{'dia': (_fecha(v.get('end_time')) or timezone.now()).strftime('%d/%m'), 'valor': v.get('value', 0)}
                        for v in cli.alcance_diario(desde, ahora)]
    except InstagramError as e:
        d['avisos'].append(f'Alcance: {e}')
    return d


def _url_parcial(request):
    """La misma URL con ?parcial=1: devuelve solo el bloque de datos (para la carga diferida con skeleton)."""
    q = request.GET.copy()
    q['parcial'] = '1'
    return f'{request.path}?{q.urlencode()}'


def _cuentas():
    return list(ConfiguracionInstagram.objects.select_related('servicio').order_by('-activa', 'servicio__nombre', 'pk'))


def _elegida(request, cuentas):
    """Cuenta pedida por ?cuenta=, o la primera conectada, o la primera."""
    pedido = request.GET.get('cuenta') or request.POST.get('cuenta')
    if pedido:
        for c in cuentas:
            if str(c.pk) == str(pedido):
                return c
    return next((c for c in cuentas if c.activa and c.conectado), cuentas[0] if cuentas else None)


@staff_required
def panel(request):
    cuentas = _cuentas()
    config = _elegida(request, cuentas)
    datos = None
    parcial = bool(request.GET.get('parcial'))
    if config and config.conectado:
        clave = f'ig_panel_{config.pk}_{int(config.actualizado.timestamp())}'
        if request.GET.get('refrescar') and not parcial:
            cache.delete(clave)
        datos = cache.get(clave)
        if datos is None and parcial:
            try:
                datos = _cargar_panel(ClienteInstagram.desde_config(config))
            except InstagramError as e:
                datos = {'perfil': None, 'medios': [], 'metricas': {}, 'alcance': [], 'avisos': [str(e)]}
            if datos['perfil']:
                cache.set(clave, datos, CACHE_SEG)
    ctx = _ctx(config=config or ConfiguracionInstagram(), cuentas=cuentas, datos=datos,
               puede_conectar=request.user.is_superuser or _es_dev(request.user), url_parcial=_url_parcial(request))
    # Sin datos en caché: la página sale ya con un skeleton y el navegador pide el bloque con ?parcial=1.
    return render(request, 'igportal/_panel_datos.html' if parcial else 'igportal/panel.html', ctx)


def _es_dev(user):
    from dashboard.permisos import es_dev
    return es_dev(user)


@staff_required
def publicaciones(request):
    estado = request.GET.get('estado', '')
    cuentas = _cuentas()
    cuenta = request.GET.get('cuenta', '')
    base = PublicacionInstagram.objects.select_related('creado_por', 'cuenta')
    if cuenta.isdigit():
        base = base.filter(cuenta_id=int(cuenta))
    qs = base.filter(estado=estado) if estado in dict(PublicacionInstagram.ESTADOS) else base
    conteo = {e: base.filter(estado=e).count() for e, _ in PublicacionInstagram.ESTADOS}
    return render(request, 'igportal/publicaciones.html', _ctx(
        publicaciones=qs[:100], estado=estado, estados=PublicacionInstagram.ESTADOS, conteo=conteo,
        cuentas=cuentas, cuenta=cuenta, hay_conectada=any(c.conectado and c.activa for c in cuentas)))


@staff_required
def publicacion_form(request, pub_id=None):
    pub = get_object_or_404(PublicacionInstagram, pk=pub_id) if pub_id else None
    if pub and not pub.editable:
        messages.warning(request, 'Esa publicación ya no se puede editar.')
        return redirect('igportal:publicaciones')
    inicial = {}
    if not pub:
        elegida = _elegida(request, [c for c in _cuentas() if c.activa])
        inicial = {'cuenta': elegida.pk} if elegida else {}
        # Desde Google Drive (u otro módulo) se puede abrir el formulario con el archivo ya cargado.
        media_url = request.GET.get('media_url', '').strip()
        if media_url.startswith('https://'):
            inicial['media_url'] = media_url[:500]
        if request.GET.get('tipo') in dict(PublicacionInstagram.TIPOS):
            inicial['tipo'] = request.GET['tipo']
    form = PublicacionForm(request.POST or None, instance=pub, initial=inicial)
    if request.method == 'POST' and form.is_valid():
        obj = form.save(commit=False)
        if not obj.pk:
            obj.creado_por = request.user
        obj.estado = 'programada' if obj.programada_para else 'borrador'
        obj.error, obj.container_id = '', ''
        obj.save()
        if request.POST.get('accion') == 'publicar':
            return _publicar_y_avisar(request, obj)
        messages.success(request, 'Programada para %s.' % timezone.localtime(obj.programada_para).strftime('%d/%m/%Y %H:%M')
                         if obj.programada_para else 'Guardada como borrador.')
        return redirect('igportal:publicaciones')
    return render(request, 'igportal/publicacion_form.html', _ctx(
        form=form, pub=pub, hay_conectada=any(c.conectado and c.activa for c in _cuentas())))


def _publicar_y_avisar(request, pub, esperar=True):
    estado = publicador.avanzar(pub, esperar=esperar)
    if estado == 'publicada':
        messages.success(request, '¡Publicada en Instagram!')
    elif estado == 'procesando':
        messages.info(request, 'Instagram sigue procesando el archivo (los videos tardan). Tocá «Verificar» en un momento.')
    else:
        messages.error(request, f'No se pudo publicar: {pub.error}')
    return redirect('igportal:publicaciones')


@staff_required
@require_POST
def publicar(request, pub_id):
    pub = get_object_or_404(PublicacionInstagram, pk=pub_id)
    if pub.estado == 'publicada':
        messages.info(request, 'Esa publicación ya está publicada.')
        return redirect('igportal:publicaciones')
    return _publicar_y_avisar(request, pub)


@staff_required
@require_POST
def verificar(request, pub_id):
    pub = get_object_or_404(PublicacionInstagram, pk=pub_id)
    return _publicar_y_avisar(request, pub, esperar=False)


@staff_required
@require_POST
def cancelar(request, pub_id):
    pub = get_object_or_404(PublicacionInstagram, pk=pub_id, estado='programada')
    pub.estado, pub.programada_para = 'borrador', None
    pub.save(update_fields=['estado', 'programada_para'])
    messages.success(request, 'Volvió a borrador: no se publicará sola.')
    return redirect('igportal:publicaciones')


@staff_required
@require_POST
def eliminar(request, pub_id):
    pub = get_object_or_404(PublicacionInstagram, pk=pub_id)
    if pub.estado == 'procesando':
        messages.warning(request, 'Está procesándose en Instagram: esperá a que termine.')
    else:
        aviso = ' (el post sigue en Instagram: se borra desde la app)' if pub.estado == 'publicada' else ''
        pub.delete()
        messages.success(request, 'Eliminada del portal' + aviso + '.')
    return redirect('igportal:publicaciones')


@staff_required
def comentarios(request, media_id):
    config = _elegida(request, _cuentas())
    if not config or not config.conectado:
        messages.warning(request, 'Conectá la cuenta de Instagram primero.')
        return redirect('igportal:panel')
    cli = ClienteInstagram.desde_config(config)
    if request.method == 'POST':
        accion = request.POST.get('accion')
        cid = request.POST.get('comment_id', '')
        try:
            if accion == 'responder':
                form = ComentarioForm(request.POST)
                if form.is_valid():
                    cli.responder(form.cleaned_data['comment_id'], form.cleaned_data['texto'])
                    messages.success(request, 'Respuesta enviada.')
                else:
                    messages.error(request, 'Escribí la respuesta antes de enviar.')
            elif accion in ('ocultar', 'mostrar') and cid:
                cli.ocultar(cid, accion == 'ocultar')
                messages.success(request, 'Comentario oculto.' if accion == 'ocultar' else 'Comentario visible otra vez.')
        except InstagramError as e:
            messages.error(request, str(e))
        return redirect(f"{reverse('igportal:comentarios', args=[media_id])}?cuenta={config.pk}")
    lista, error = [], ''
    try:
        lista = cli.comentarios(media_id)
        for c in lista:
            c['fecha'] = _fecha(c.get('timestamp'))
            c['respuestas'] = (c.get('replies') or {}).get('data', [])
    except InstagramError as e:
        error = str(e)
    return render(request, 'igportal/comentarios.html', _ctx(comentarios=lista, error=error, media_id=media_id, config=config))


@dev_required
def conexion(request):
    """Lista de cuentas conectadas."""
    cuentas = _cuentas()
    for c in cuentas:
        c.programadas = c.publicaciones.filter(estado__in=['programada', 'procesando']).count()
    return render(request, 'igportal/cuentas.html', _ctx(cuentas=cuentas))


@dev_required
def cuenta(request, cuenta_id=None):
    config = get_object_or_404(ConfiguracionInstagram, pk=cuenta_id) if cuenta_id else ConfiguracionInstagram()
    form = ConexionForm(instance=config)
    if request.method == 'POST':
        accion = request.POST.get('accion', 'guardar')
        if accion == 'guardar':
            form = ConexionForm(request.POST, instance=config)
            if form.is_valid():
                config = form.save()
                cache.clear()
                messages.success(request, 'Datos guardados. Probá la conexión para confirmar que funciona.')
                return redirect('igportal:cuenta', cuenta_id=config.pk)
        elif not config.pk:
            return redirect('igportal:conexion')
        elif accion == 'probar':
            try:
                cli = ClienteInstagram.desde_config(config)
                p = cli.perfil()
                config.username = p.get('username', '')
                config.ig_user_id = str(p.get('user_id') or config.ig_user_id)
                config.save()
                msg = f'Conectado como @{config.username}.'
                if p.get('otras'):
                    msg += (f' Tu token también ve: {", ".join("@" + x for x in p["otras"] if x)}. Si querías otra, '
                            'poné su ID de usuario de Instagram en los datos de la cuenta.')
                pruebas = cli.diagnostico()
                fallan = [(n, d) for n, ok, d in pruebas if not ok]
                if fallan:
                    msg += ' Pero Meta bloquea: ' + '; '.join(f'{n} ({d})' for n, d in fallan) + '.'
                    msg += (' Revisá en developers.facebook.com que la app tenga esos permisos (en «Permisos y '
                            'funciones») y que la cuenta haya aceptado la invitación de probador.')
                    messages.warning(request, msg)
                else:
                    messages.success(request, msg + ' Lectura, estadísticas y publicación funcionan.')
            except InstagramError as e:
                messages.error(request, str(e))
            return redirect('igportal:cuenta', cuenta_id=config.pk)
        elif accion == 'renovar':
            try:
                nuevo, seg = ClienteInstagram.desde_config(config).renovar_token()
                config.access_token = nuevo
                config.token_expira = timezone.now() + timedelta(seconds=seg or 60 * 86400)
                config.save()
                cache.clear()
                messages.success(request, 'Token renovado por otros 60 días.')
            except InstagramError as e:
                messages.error(request, str(e))
            return redirect('igportal:cuenta', cuenta_id=config.pk)
        elif accion == 'desconectar':
            config.access_token, config.token_expira = '', None
            config.save()
            cache.clear()
            messages.success(request, 'Token borrado: la cuenta quedó desconectada.')
            return redirect('igportal:cuenta', cuenta_id=config.pk)
        elif accion == 'eliminar':
            pendientes = config.publicaciones.filter(estado__in=['programada', 'procesando']).count()
            if pendientes:
                messages.error(request, f'Tiene {pendientes} publicación(es) programadas o en proceso. '
                                        'Pasalas a otra cuenta o cancelalas antes de eliminarla.')
                return redirect('igportal:cuenta', cuenta_id=config.pk)
            nombre = config.etiqueta
            config.delete()
            cache.clear()
            messages.success(request, f'Cuenta {nombre} eliminada del Hub. Su historial de publicaciones se conserva.')
            return redirect('igportal:conexion')
    return render(request, 'igportal/conexion.html', _ctx(form=form, config=config))


@staff_required
def estadisticas(request):
    """Métricas por publicación (vistas, alcance, interacción, tiempo visto) de la cuenta elegida."""
    cuentas = _cuentas()
    config = _elegida(request, cuentas)
    tipo = 'todo' if request.GET.get('tipo') == 'todo' else 'videos'
    cantidad = int(request.GET['cantidad']) if request.GET.get('cantidad') in ('10', '25', '50') else 25
    orden = request.GET.get('orden', 'fecha')
    datos = {'medios': [], 'resumen': {}, 'avisos': []}
    parcial = bool(request.GET.get('parcial'))
    cargado = True
    if config and config.conectado:
        clave = f'ig_est_{config.pk}_{tipo}_{cantidad}'
        refrescar = bool(request.GET.get('refrescar'))
        guardados = None if refrescar else cache.get(clave)
        if guardados is None and not parcial:
            # Sin caché: la página sale con skeleton y los datos llegan aparte (?parcial=1).
            cargado, guardados = False, {'medios': [], 'resumen': {}, 'avisos': []}
        elif guardados is None:
            try:
                guardados = est.cargar(ClienteInstagram.desde_config(config), config, tipo == 'videos', cantidad,
                                       refrescar)
            except InstagramError as e:
                guardados = {'medios': [], 'resumen': {}, 'avisos': [str(e)]}
            if guardados['medios']:
                cache.set(clave, guardados, CACHE_SEG)
        datos = guardados
        desde_hub = set(PublicacionInstagram.objects.filter(
            ig_media_id__in=[m['id'] for m in datos['medios']]).values_list('ig_media_id', flat=True))
        for m in datos['medios']:
            m['desde_hub'] = m['id'] in desde_hub
        datos['medios'] = est.ordenar(datos['medios'], orden)
    ctx = _ctx(
        config=config or ConfiguracionInstagram(), cuentas=cuentas, datos=datos, tipo=tipo, cantidad=cantidad,
        orden=orden, columnas=est.COLUMNAS, opciones_cantidad=(10, 25, 50), grafico=est.grafico(datos['medios']),
        pie_total=f'en {len(datos["medios"])} publicaciones', cargado=cargado, url_parcial=_url_parcial(request))
    return render(request, 'igportal/_estadisticas_datos.html' if parcial else 'igportal/estadisticas.html', ctx)
