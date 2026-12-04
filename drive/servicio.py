"""Conexión con Drive, copias temporales para Instagram y su limpieza."""
import io
import tempfile
from datetime import timedelta

from django.conf import settings
from django.core.cache import cache
from django.core.files import File
from django.core.files.base import ContentFile
from django.urls import reverse
from django.utils import timezone

from . import google
from .google import CARPETA, DriveError
from .models import ArchivoTemporal, ConexionDrive, url_base

MB = 1024 * 1024
CLAVE_CACHE_TOKEN = 'drive:access_token'
# Instagram solo acepta JPG para fotos y MP4/MOV para videos.
VIDEOS = {'video/mp4': 'mp4', 'video/quicktime': 'mov'}
IMAGENES_CONVERTIBLES = {'image/png', 'image/webp', 'image/heic', 'image/heif', 'image/gif', 'image/bmp', 'image/tiff'}


# ------------------------------------------------------------------ credenciales
def credenciales():
    cid = getattr(settings, 'GOOGLE_DRIVE_CLIENT_ID', '')
    secreto = getattr(settings, 'GOOGLE_DRIVE_CLIENT_SECRET', '')
    return cid, secreto


def configurado():
    return all(credenciales())


def redirect_uri():
    return getattr(settings, 'GOOGLE_DRIVE_REDIRECT_URI', '') or url_base() + reverse('drive:oauth_callback')


def cliente(conexion=None):
    """ClienteDrive con un access token vigente (cacheado ~55 min)."""
    conexion = conexion or ConexionDrive.cargar()
    if not conexion.activa:
        raise DriveError('Google Drive no está conectado.', reconectar=True)
    token = cache.get(CLAVE_CACHE_TOKEN)
    if not token:
        cid, secreto = credenciales()
        if not (cid and secreto):
            raise DriveError('Faltan GOOGLE_DRIVE_CLIENT_ID y GOOGLE_DRIVE_CLIENT_SECRET en el .env del Hub.')
        token, vida = google.renovar_acceso(cid, secreto, conexion.refresh_token)
        cache.set(CLAVE_CACHE_TOKEN, token, max(vida - 300, 60))
    return google.ClienteDrive(token)


def olvidar_token():
    cache.delete(CLAVE_CACHE_TOKEN)


# ------------------------------------------------------------------ límites de la carpeta raíz
def dentro_de_raiz(cli, file_id, conexion=None):
    """
    True si file_id es la carpeta raíz o está adentro (a cualquier profundidad).
    Así el gestor no deja navegar el resto de la cuenta de Google.
    """
    conexion = conexion or ConexionDrive.cargar()
    raiz = conexion.carpeta_raiz_id
    if raiz == 'root' or file_id == raiz:
        return True
    clave = f'drive:dentro:{raiz}:{file_id}'
    en_cache = cache.get(clave)
    if en_cache is not None:
        return en_cache
    actual, resultado = file_id, False
    for _ in range(25):
        padres = cli.obtener(actual).get('parents') or []
        if not padres:
            break
        if raiz in padres:
            resultado = True
            break
        actual = padres[0]
    cache.set(clave, resultado, 600)
    return resultado


def migas(cli, carpeta_id, conexion=None):
    """Ruta desde la raíz hasta la carpeta actual: [{'id', 'nombre'}, ...]."""
    conexion = conexion or ConexionDrive.cargar()
    raiz = conexion.carpeta_raiz_id
    camino, actual = [], carpeta_id
    for _ in range(25):
        if actual == raiz or (raiz == 'root' and not actual):
            break
        meta = cli.obtener(actual)
        if raiz == 'root' and not meta.get('parents'):
            break  # llegamos a "Mi unidad"
        camino.append({'id': meta['id'], 'nombre': meta['name']})
        actual = (meta.get('parents') or [raiz])[0]
    camino.append({'id': raiz, 'nombre': conexion.carpeta_raiz_nombre})
    return list(reversed(camino))


# ------------------------------------------------------------------ copias temporales para Instagram
def es_publicable(meta):
    mime = meta.get('mimeType', '')
    return mime == 'image/jpeg' or mime in VIDEOS or mime in IMAGENES_CONVERTIBLES


def _a_jpeg(f):
    try:
        from PIL import Image
    except ImportError:
        raise DriveError('Instagram solo acepta fotos JPG y este archivo no lo es. Instalá Pillow en el Hub para '
                         'convertirlo solo, o subí la imagen en JPG a Drive.') from None
    try:
        try:
            import pillow_heif  # opcional, para fotos HEIC de iPhone
            pillow_heif.register_heif_opener()
        except ImportError:
            pass
        img = Image.open(f)
        img.load()
        if img.mode != 'RGB':
            img = img.convert('RGB')
        buf = io.BytesIO()
        img.save(buf, 'JPEG', quality=92, optimize=True)
        return ContentFile(buf.getvalue())
    except Exception:
        raise DriveError('No se pudo convertir la imagen a JPG.') from None


def preparar_temporal(file_id, usuario=None, cli=None):
    """Baja el archivo de Drive al servidor y devuelve el ArchivoTemporal (o uno vigente del mismo archivo)."""
    cli = cli or cliente()
    if not dentro_de_raiz(cli, file_id):
        raise DriveError('Ese archivo está fuera de la carpeta conectada.', 403)
    meta = cli.obtener(file_id)
    mime = meta.get('mimeType', '')
    if mime == CARPETA:
        raise DriveError('Elegí un archivo, no una carpeta.')
    if not es_publicable(meta):
        raise DriveError('Para Instagram sirven fotos (JPG, PNG, WebP, HEIC) o videos MP4/MOV.')
    limite = getattr(settings, 'DRIVE_TEMP_MAX_MB', 500) * MB
    if int(meta.get('size') or 0) > limite:
        raise DriveError(f'El archivo supera los {limite // MB} MB permitidos para copias temporales.')

    previo = ArchivoTemporal.objects.filter(drive_id=file_id, borrado__isnull=True).first()
    if previo and previo.disponible:
        return previo

    tipo = 'video' if mime in VIDEOS else 'imagen'
    ext = VIDEOS.get(mime, 'jpg')
    temporal = ArchivoTemporal(drive_id=file_id, nombre=meta['name'][:255], mime=mime, tipo=tipo, extension=ext,
                               creado_por=usuario if getattr(usuario, 'is_authenticated', False) else None)
    with tempfile.TemporaryFile() as tmp:
        total = 0
        with cli.descargar(file_id) as r:
            while True:
                bloque = r.read(MB)
                if not bloque:
                    break
                total += len(bloque)
                if total > limite:
                    raise DriveError(f'El archivo supera los {limite // MB} MB.')
                tmp.write(bloque)
        tmp.flush()
        tmp.seek(0)
        contenido = File(tmp) if mime in VIDEOS or mime == 'image/jpeg' else _a_jpeg(tmp)
        temporal.tamano = contenido.size
        temporal.archivo.save(f'{temporal.id.hex}.{ext}', contenido, save=True)
    return temporal


# ------------------------------------------------------------------ limpieza
PENDIENTES = ('borrador', 'programada', 'procesando')


def limpiar_temporales(ahora=None):
    """
    Quita del servidor las copias que ya no hacen falta:
      - si alguna publicación que la usa ya salió y no queda ninguna pendiente → se borra;
      - si nadie la usa → se borra a las DRIVE_TEMP_HORAS (48 por defecto);
      - si solo la usan publicaciones con error → se borra a los DRIVE_TEMP_DIAS_ERROR (7).
    Mientras haya una publicación en borrador, programada o procesando, se conserva.
    Devuelve cuántas se borraron.
    """
    ahora = ahora or timezone.now()
    horas = getattr(settings, 'DRIVE_TEMP_HORAS', 48)
    dias_error = getattr(settings, 'DRIVE_TEMP_DIAS_ERROR', 7)
    borradas = 0
    for t in ArchivoTemporal.objects.filter(borrado__isnull=True):
        estados = set(t.publicaciones().values_list('estado', flat=True))
        if estados & set(PENDIENTES):
            continue
        if 'publicada' in estados:
            motivo = 'Ya se publicó en Instagram'
        elif estados and t.creado < ahora - timedelta(days=dias_error):
            motivo = 'La publicación falló y pasó el plazo'
        elif not estados and t.creado < ahora - timedelta(hours=horas):
            motivo = 'No se usó en ninguna publicación'
        else:
            continue
        t.quitar_del_servidor(motivo)
        borradas += 1
    # El historial (sin archivo) se guarda 30 días.
    ArchivoTemporal.objects.filter(borrado__lt=ahora - timedelta(days=30)).delete()
    return borradas
