"""Gestor de archivos de Google Drive en el backoffice + copias temporales para Instagram."""
import mimetypes
import secrets
from urllib.parse import quote, urlencode

from django.contrib import messages
from django.core import signing
from django.core.cache import cache
from django.http import FileResponse, Http404, HttpResponse, StreamingHttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_GET, require_POST

from dashboard.permisos import es_dev, staff_required
from staff.views import _ctx as _ctx_staff

from . import google, servicio
from .google import CARPETA, DriveError
from .models import ArchivoTemporal, ConexionDrive

TIPOS_IG = {'video': 'REELS', 'imagen': 'IMAGE'}
SAL_STATE = 'drive.oauth.state'


def _ctx(**extra):
    return _ctx_staff('drive', **extra)


def _puede_configurar(user):
    return user.is_superuser or es_dev(user)


def _error_drive(request, e, destino='drive:explorador'):
    messages.error(request, str(e))
    if e.reconectar:
        servicio.olvidar_token()
    return redirect(destino)


def _formatear(f):
    """Datos listos para la plantilla."""
    mime = f.get('mimeType', '')
    tamano = int(f.get('size') or 0)
    video = f.get('videoMediaMetadata') or {}
    return {
        **f,
        'es_carpeta': mime == CARPETA,
        'es_video': mime.startswith('video/'),
        'es_imagen': mime.startswith('image/'),
        'es_google': mime.startswith('application/vnd.google-apps.') and mime != CARPETA,
        'publicable': servicio.es_publicable(f),
        'tamano': tamano,
        'duracion': int(video.get('durationMillis') or 0) // 1000,
    }


# ------------------------------------------------------------------ explorador
@staff_required
def explorador(request):
    conexion = ConexionDrive.cargar()
    if not conexion.activa:
        return render(request, 'drive/conexion.html', _ctx(
            conexion=conexion, configurado=servicio.configurado(), puede=_puede_configurar(request.user),
            redirect_uri=servicio.redirect_uri()))
    carpeta = request.GET.get('carpeta') or conexion.carpeta_raiz_id
    buscar = request.GET.get('q', '').strip()[:100]
    vista = 'lista' if request.GET.get('vista') == 'lista' else 'grilla'
    try:
        cli = servicio.cliente(conexion)
        if not servicio.dentro_de_raiz(cli, carpeta, conexion):
            messages.warning(request, 'Esa carpeta está fuera de la carpeta conectada.')
            return redirect('drive:explorador')
        d = cli.listar(carpeta, buscar=buscar, page_token=request.GET.get('pagina'))
        camino = servicio.migas(cli, carpeta, conexion)
    except DriveError as e:
        if e.reconectar:
            servicio.olvidar_token()
        return render(request, 'drive/explorador.html', _ctx(
            conexion=conexion, error=str(e), reconectar=e.reconectar, archivos=[], camino=[],
            carpeta=carpeta, buscar=buscar, vista=vista, puede=_puede_configurar(request.user)))
    archivos = [_formatear(f) for f in d.get('files', [])]
    # Lo que está en una carpeta válida también es válido: se recuerda para no consultar a Drive de nuevo
    # al pedir miniaturas, descargas o acciones sobre estos archivos.
    raiz = conexion.carpeta_raiz_id
    cache.set_many({f'drive:dentro:{raiz}:{f["id"]}': True for f in archivos}, 600)
    cache.set_many({f'drive:link:{f["id"]}': f['thumbnailLink'] for f in archivos if f.get('thumbnailLink')}, 1800)
    return render(request, 'drive/explorador.html', _ctx(
        conexion=conexion, archivos=archivos, camino=camino, carpeta=carpeta, buscar=buscar, vista=vista,
        siguiente=d.get('nextPageToken'), puede=_puede_configurar(request.user),
        temporales=ArchivoTemporal.objects.filter(borrado__isnull=True).count(),
        para_instagram=request.GET.get('para') == 'instagram'))


def _volver(request):
    params = {k: request.POST.get(k) for k in ('carpeta', 'q', 'vista') if request.POST.get(k)}
    return redirect(reverse('drive:explorador') + ('?' + urlencode(params) if params else ''))


@staff_required
@require_POST
def subir(request):
    carpeta = request.POST.get('carpeta') or ConexionDrive.cargar().carpeta_raiz_id
    archivos = request.FILES.getlist('archivos')
    if not archivos:
        messages.warning(request, 'Elegí al menos un archivo.')
        return _volver(request)
    try:
        cli = servicio.cliente()
        if not servicio.dentro_de_raiz(cli, carpeta):
            raise DriveError('Esa carpeta está fuera de la carpeta conectada.')
        for f in archivos:
            mime = f.content_type or mimetypes.guess_type(f.name)[0]
            cli.subir(f, f.name, mime, carpeta)
        messages.success(request, f'{len(archivos)} archivo(s) subidos a Drive.')
    except DriveError as e:
        messages.error(request, str(e))
    return _volver(request)


@staff_required
@require_POST
def nueva_carpeta(request):
    nombre = request.POST.get('nombre', '').strip()[:200]
    carpeta = request.POST.get('carpeta') or ConexionDrive.cargar().carpeta_raiz_id
    if not nombre:
        messages.warning(request, 'Poné un nombre para la carpeta.')
        return _volver(request)
    try:
        cli = servicio.cliente()
        if not servicio.dentro_de_raiz(cli, carpeta):
            raise DriveError('Esa carpeta está fuera de la carpeta conectada.')
        cli.crear_carpeta(nombre, carpeta)
        messages.success(request, f'Carpeta «{nombre}» creada.')
    except DriveError as e:
        messages.error(request, str(e))
    return _volver(request)


@staff_required
@require_POST
def renombrar(request, file_id):
    nombre = request.POST.get('nombre', '').strip()[:250]
    if not nombre:
        messages.warning(request, 'El nombre no puede quedar vacío.')
        return _volver(request)
    try:
        cli = servicio.cliente()
        if not servicio.dentro_de_raiz(cli, file_id):
            raise DriveError('Ese archivo está fuera de la carpeta conectada.')
        cli.renombrar(file_id, nombre)
        messages.success(request, f'Renombrado a «{nombre}».')
    except DriveError as e:
        messages.error(request, str(e))
    return _volver(request)


@staff_required
@require_POST
def papelera(request, file_id):
    conexion = ConexionDrive.cargar()
    if file_id in (conexion.carpeta_raiz_id, 'root'):
        messages.error(request, 'La carpeta raíz no se puede borrar desde el Hub.')
        return _volver(request)
    try:
        cli = servicio.cliente(conexion)
        if not servicio.dentro_de_raiz(cli, file_id, conexion):
            raise DriveError('Ese archivo está fuera de la carpeta conectada.')
        nombre = cli.obtener(file_id).get('name', '')
        cli.a_papelera(file_id)
        messages.success(request, f'«{nombre}» se movió a la papelera de Drive (se puede recuperar desde Drive).')
    except DriveError as e:
        messages.error(request, str(e))
    return _volver(request)


@staff_required
@require_GET
def descargar(request, file_id):
    """Descarga (o muestra, con ?ver=1) un archivo de Drive pasando por el Hub."""
    try:
        cli = servicio.cliente()
        if not servicio.dentro_de_raiz(cli, file_id):
            raise Http404
        meta = cli.obtener(file_id)
        if meta.get('mimeType', '').startswith('application/vnd.google-apps.'):
            return redirect(meta.get('webViewLink') or 'drive:explorador')
        r = cli.descargar(file_id)
    except DriveError as e:
        return _error_drive(request, e)

    def bloques():
        with r:
            while True:
                b = r.read(256 * 1024)
                if not b:
                    break
                yield b

    resp = StreamingHttpResponse(bloques(), content_type=meta.get('mimeType') or 'application/octet-stream')
    if meta.get('size'):
        resp['Content-Length'] = meta['size']
    mime = meta.get('mimeType') or ''
    # Solo se muestran en el navegador tipos inofensivos; HTML, SVG, etc. siempre se descargan.
    seguro = (mime.startswith(('image/', 'video/', 'audio/')) and 'svg' not in mime) or mime == 'application/pdf'
    modo = 'inline' if request.GET.get('ver') and seguro else 'attachment'
    resp['Content-Disposition'] = f"{modo}; filename*=UTF-8''{quote(meta.get('name', 'archivo'))}"
    resp['X-Content-Type-Options'] = 'nosniff'
    return resp


@staff_required
@require_GET
def miniatura(request, file_id):
    clave = f'drive:mini:{file_id}'
    guardada = cache.get(clave)
    if not guardada:
        try:
            cli = servicio.cliente()
            if not servicio.dentro_de_raiz(cli, file_id):
                raise Http404
            link = cache.get(f'drive:link:{file_id}') or cli.obtener(file_id).get('thumbnailLink')
            if not link:
                raise Http404
            guardada = cli.miniatura(link, 400)
            cache.set(clave, guardada, 3600)
        except DriveError:
            raise Http404 from None
    datos, tipo = guardada
    resp = HttpResponse(datos, content_type=tipo)
    resp['Cache-Control'] = 'private, max-age=3600'
    return resp


# ------------------------------------------------------------------ Instagram
@staff_required
@require_POST
def usar_en_instagram(request, file_id):
    try:
        t = servicio.preparar_temporal(file_id, request.user)
    except DriveError as e:
        messages.error(request, str(e))
        return _volver(request)
    destino = request.POST.get('destino', 'instagram')
    if destino == 'url':
        messages.success(request, f'Listo: «{t.nombre}» tiene una URL pública temporal.')
        return redirect(reverse('drive:temporales') + f'#t-{t.id}')
    params = urlencode({'media_url': t.url_publica(), 'tipo': TIPOS_IG[t.tipo], 'origen': 'drive'})
    return redirect(reverse('igportal:nueva') + '?' + params)


@staff_required
def temporales(request):
    if request.method == 'POST':
        t = get_object_or_404(ArchivoTemporal, pk=request.POST.get('id'), borrado__isnull=True)
        pendientes = t.publicaciones().filter(estado__in=servicio.PENDIENTES).count()
        if pendientes and not request.POST.get('forzar'):
            messages.warning(request, f'«{t.nombre}» lo usa(n) {pendientes} publicación(es) pendiente(s). '
                                      'Si lo borrás, van a fallar.')
        else:
            t.quitar_del_servidor(f'Borrado a mano por {request.user.get_username()}')
            messages.success(request, f'«{t.nombre}» se borró del servidor (en Drive sigue estando).')
        return redirect('drive:temporales')
    activos = list(ArchivoTemporal.objects.filter(borrado__isnull=True).select_related('creado_por'))
    for t in activos:
        t.pubs = list(t.publicaciones().select_related('cuenta'))
        t.pendientes = any(p.estado in servicio.PENDIENTES for p in t.pubs)
    historial = ArchivoTemporal.objects.filter(borrado__isnull=False)[:30]
    return render(request, 'drive/temporales.html', _ctx(activos=activos, historial=historial))


def publico(request, temporal_id, ext):
    """Público y sin login: Instagram descarga desde acá. Solo copias temporales vigentes."""
    t = ArchivoTemporal.objects.filter(pk=temporal_id, extension=ext, borrado__isnull=True).first()
    if not t or not t.archivo:
        raise Http404
    tipo = mimetypes.types_map.get(f'.{ext}', 'application/octet-stream')
    resp = FileResponse(t.archivo.open('rb'), content_type=tipo)
    resp['Cache-Control'] = 'no-store'
    return resp


# ------------------------------------------------------------------ conexión (superusuarios y devs)
def _solo_config(vista):
    @staff_required
    def envoltura(request, *args, **kwargs):
        if not _puede_configurar(request.user):
            messages.error(request, 'Solo un administrador o desarrollador puede cambiar la conexión con Drive.')
            return redirect('drive:explorador')
        return vista(request, *args, **kwargs)
    envoltura.__name__ = vista.__name__
    return envoltura


@_solo_config
@require_POST
def conectar(request):
    cid, _ = servicio.credenciales()
    if not servicio.configurado():
        messages.error(request, 'Faltan GOOGLE_DRIVE_CLIENT_ID y GOOGLE_DRIVE_CLIENT_SECRET en el .env del Hub.')
        return redirect('drive:explorador')
    # El state va firmado y atado al usuario: no depende de la sesión, así funciona aunque el navegador
    # vuelva de Google con otro host (localhost vs 127.0.0.1) y haya que iniciar sesión de nuevo.
    state = signing.dumps({'u': request.user.pk, 'n': secrets.token_urlsafe(8)}, salt=SAL_STATE)
    return redirect(google.url_autorizacion(cid, servicio.redirect_uri(), state, ConexionDrive.cargar().email))


@_solo_config
def oauth_callback(request):
    try:
        datos = signing.loads(request.GET.get('state', ''), salt=SAL_STATE, max_age=900)
    except signing.BadSignature:  # incluye SignatureExpired
        datos = {}
    if datos.get('u') != request.user.pk:
        messages.error(request, 'La conexión con Google no se pudo verificar (o pasaron más de 15 minutos). '
                                'Probá de nuevo.')
        return redirect('drive:explorador')
    if request.GET.get('error'):
        messages.warning(request, 'Cancelaste la conexión con Google Drive.')
        return redirect('drive:explorador')
    cid, secreto = servicio.credenciales()
    try:
        d = google.canjear_codigo(cid, secreto, servicio.redirect_uri(), request.GET.get('code', ''))
        cuenta = google.ClienteDrive(d['access_token']).cuenta().get('user', {})
    except DriveError as e:
        messages.error(request, str(e))
        return redirect('drive:explorador')
    conexion = ConexionDrive.cargar()
    if conexion.email and conexion.email != cuenta.get('emailAddress'):
        conexion.carpeta_raiz_id, conexion.carpeta_raiz_nombre = 'root', 'Mi unidad'  # otra cuenta: otra raíz
    conexion.refresh_token = d['refresh_token']
    conexion.email, conexion.nombre = cuenta.get('emailAddress', ''), cuenta.get('displayName', '')
    conexion.conectado_por, conexion.conectado = request.user, timezone.now()
    conexion.save()
    servicio.olvidar_token()
    messages.success(request, f'Google Drive conectado con {conexion.email}.')
    return redirect('drive:configuracion')


@_solo_config
def configuracion(request):
    conexion = ConexionDrive.cargar()
    if request.method == 'POST':
        accion = request.POST.get('accion')
        if accion == 'raiz':
            valor = google.id_desde_url(request.POST.get('carpeta', ''))
            if not valor:
                messages.error(request, 'Pegá el link o el ID de una carpeta de Drive.')
                return redirect('drive:configuracion')
            try:
                if valor == 'root':
                    nombre = 'Mi unidad'
                else:
                    meta = servicio.cliente(conexion).obtener(valor)
                    if meta.get('mimeType') != CARPETA:
                        raise DriveError('Ese link no es de una carpeta.')
                    nombre = meta['name']
            except DriveError as e:
                messages.error(request, str(e))
                return redirect('drive:configuracion')
            conexion.carpeta_raiz_id, conexion.carpeta_raiz_nombre = valor, nombre[:255]
            conexion.save(update_fields=['carpeta_raiz_id', 'carpeta_raiz_nombre', 'actualizado'])
            messages.success(request, f'El gestor ahora muestra la carpeta «{nombre}».')
            return redirect('drive:explorador')
        if accion == 'desconectar':
            if conexion.refresh_token:
                google.revocar(conexion.refresh_token)
            conexion.refresh_token = ''
            conexion.save(update_fields=['refresh_token_cifrado', 'actualizado'])
            servicio.olvidar_token()
            messages.success(request, 'Google Drive desconectado.')
            return redirect('drive:explorador')
    cuota = None
    if conexion.activa:
        try:
            cuota = servicio.cliente(conexion).cuenta().get('storageQuota')
        except DriveError as e:
            messages.error(request, str(e))
    return render(request, 'drive/configuracion.html', _ctx(
        conexion=conexion, cuota=cuota, configurado=servicio.configurado(), redirect_uri=servicio.redirect_uri()))
