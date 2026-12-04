"""
Lógica compartida por la API REST y el endpoint MCP.

Las publicaciones se guardan como igportal.PublicacionInstagram, así las publica el mismo
comando `publicar_instagram` de siempre y el equipo las ve en /instagram/publicaciones/.
"""
import io
import ipaddress
import os
import re
import socket
import tempfile
import urllib.error
import urllib.parse
import urllib.request
from datetime import timedelta

from django.conf import settings
from django.core.files import File
from django.core.files.base import ContentFile
from django.db import IntegrityError, transaction
from django.utils import timezone
from django.utils.dateparse import parse_datetime

from igportal.models import PublicacionInstagram

from .models import Medio, PublicacionAgente

MAX_CAPTION = 2200
MAX_HASHTAGS = 30
MAX_MENCIONES = 20
MB = 1024 * 1024

# Nombres que acepta la API (en castellano o como los llama Instagram) -> código de igportal
TIPOS = {
    'IMAGEN': 'IMAGE', 'IMAGE': 'IMAGE',
    'REEL': 'REELS', 'REELS': 'REELS', 'VIDEO': 'REELS',
    'HISTORIA': 'STORIES', 'STORY': 'STORIES', 'STORIES': 'STORIES',
}
NOMBRE_TIPO = {'IMAGE': 'IMAGEN', 'REELS': 'REEL', 'STORIES': 'HISTORIA'}


class ErrorAPI(Exception):
    def __init__(self, mensaje, status=400):
        super().__init__(mensaje)
        self.status = status


def _max(nombre, por_defecto_mb):
    return getattr(settings, nombre, por_defecto_mb) * MB


# ------------------------------------------------------------------ cuentas
def cuentas_de(clave):
    hace_24h = timezone.now() - timedelta(hours=24)
    datos = []
    for c in clave.cuentas.filter(activa=True).select_related('servicio'):
        if not c.conectado:
            continue
        datos.append({
            'id': c.pk,
            'nombre': c.etiqueta,
            'username': c.username or None,
            'sistema': c.servicio.nombre if c.servicio_id else 'CoreX',
            'usadas_24h': _usadas(clave, c, hace_24h),
            'max_por_dia': clave.max_por_dia,
        })
    return {'requiere_aprobacion': clave.requiere_aprobacion, 'cuentas': datos}


def _usadas(clave, cuenta, desde):
    return (PublicacionAgente.objects
            .filter(clave=clave, publicacion__cuenta=cuenta, creada__gte=desde)
            .exclude(publicacion__estado='error').count())


# ------------------------------------------------------------------ medios
def _detectar(cabecera):
    """Devuelve (tipo, extension) mirando los primeros bytes del archivo."""
    if cabecera[:3] == b'\xff\xd8\xff':
        return 'imagen', 'jpg'
    if cabecera[:8] == b'\x89PNG\r\n\x1a\n':
        return 'imagen', 'png'
    if cabecera[:4] == b'RIFF' and cabecera[8:12] == b'WEBP':
        return 'imagen', 'webp'
    if cabecera[4:8] == b'ftyp':
        return 'video', 'mov' if cabecera[8:10] == b'qt' else 'mp4'
    return None, None


def _a_jpeg(f):
    """Instagram solo acepta JPEG por URL. Convierte PNG/WebP si Pillow está instalado."""
    try:
        from PIL import Image
    except ImportError:
        raise ErrorAPI('Solo se aceptan imágenes JPG (para PNG/WebP instalá Pillow en el Hub).') from None
    try:
        img = Image.open(f)
        img.load()
        if img.mode != 'RGB':
            img = img.convert('RGB')
        buf = io.BytesIO()
        img.save(buf, 'JPEG', quality=90, optimize=True)
        return ContentFile(buf.getvalue())
    except Exception:
        raise ErrorAPI('No se pudo leer la imagen.') from None


def guardar_medio(clave, f, origen_url=''):
    """Guarda un archivo (UploadedFile o File abierto en binario) como Medio."""
    f.seek(0)
    tipo, ext = _detectar(f.read(16))
    f.seek(0)
    if not tipo:
        raise ErrorAPI('Formato no soportado. Imágenes: JPG, PNG o WebP. Videos: MP4 o MOV.')
    tamano = f.size if hasattr(f, 'size') else os.fstat(f.fileno()).st_size
    if tipo == 'imagen' and tamano > _max('AGENTES_MAX_IMAGEN_MB', 8):
        raise ErrorAPI('La imagen supera los 8 MB.')
    if tipo == 'video' and tamano > _max('AGENTES_MAX_VIDEO_MB', 300):
        raise ErrorAPI('El video supera los 300 MB.')
    contenido = f
    if tipo == 'imagen' and ext != 'jpg':
        contenido, ext = _a_jpeg(f), 'jpg'
        tamano = contenido.size
    medio = Medio(clave=clave, tipo=tipo, extension=ext, tamano=tamano, origen_url=origen_url[:1000])
    medio.archivo.save(f'{medio.id.hex}.{ext}', contenido if isinstance(contenido, File) else File(contenido),
                       save=True)
    return medio


class _SinRedirecciones(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        # Se sigue la redirección solo si el destino también es público (evita SSRF).
        _validar_url_publica(newurl)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def _validar_url_publica(url):
    p = urllib.parse.urlparse(url)
    if p.scheme != 'https' or not p.hostname:
        raise ErrorAPI('La URL tiene que empezar con https://')
    try:
        ips = {i[4][0] for i in socket.getaddrinfo(p.hostname, p.port or 443, proto=socket.IPPROTO_TCP)}
    except socket.gaierror:
        raise ErrorAPI(f'No se encontró el servidor {p.hostname}.') from None
    if not ips or any(not ipaddress.ip_address(ip.split('%')[0]).is_global for ip in ips):
        raise ErrorAPI('La URL apunta a una red interna.')


def descargar_medio(clave, url):
    """Baja un archivo de una URL https pública y lo guarda como Medio (así no depende de links que vencen)."""
    _validar_url_publica(url)
    limite = _max('AGENTES_MAX_VIDEO_MB', 300)
    opener = urllib.request.build_opener(_SinRedirecciones)
    req = urllib.request.Request(url, headers={'User-Agent': 'CoreX-Hub/1.0'})
    with tempfile.TemporaryFile() as tmp:
        try:
            with opener.open(req, timeout=60) as r:
                total = 0
                while True:
                    bloque = r.read(MB)
                    if not bloque:
                        break
                    total += len(bloque)
                    if total > limite:
                        raise ErrorAPI('El archivo supera los 300 MB.')
                    tmp.write(bloque)
        except urllib.error.HTTPError as e:
            raise ErrorAPI(f'No se pudo descargar el archivo (HTTP {e.code}).') from None
        except (urllib.error.URLError, TimeoutError, OSError) as e:
            raise ErrorAPI(f'No se pudo descargar el archivo: {getattr(e, "reason", e)}') from None
        tmp.flush()
        return guardar_medio(clave, File(tmp), origen_url=url)


def _medio(clave, m):
    if not isinstance(m, dict):
        raise ErrorAPI('`medio` debe ser un objeto con `medio_id` o `url`.')
    if m.get('medio_id'):
        try:
            medio = Medio.objects.filter(pk=m['medio_id'], clave=clave).first()
        except Exception:  # UUID mal formado
            medio = None
        if not medio:
            raise ErrorAPI(f'medio_id no encontrado: {m["medio_id"]}', 404)
        return medio
    if m.get('url'):
        return descargar_medio(clave, str(m['url']))
    raise ErrorAPI('`medio` necesita `medio_id` o `url`.')


# ------------------------------------------------------------------ publicaciones
def como_dict(pub):
    origen = getattr(pub, 'origen_agente', None)
    estado = pub.estado
    if estado == 'borrador':
        estado = 'pendiente_aprobacion'
    return {
        'id': pub.pk,
        'cuenta': pub.cuenta_id,
        'cuenta_nombre': pub.cuenta.etiqueta if pub.cuenta_id else None,
        'tipo': NOMBRE_TIPO.get(pub.tipo, pub.tipo),
        'caption': pub.caption,
        'media_url': pub.media_url,
        'estado': estado,
        'programada_para': pub.programada_para.isoformat() if pub.programada_para else None,
        'permalink': pub.permalink or None,
        'error': pub.error or None,
        'referencia_externa': (origen.referencia_externa or None) if origen else None,
        'creada': pub.creado.isoformat(),
        'publicada_en': pub.publicada_en.isoformat() if pub.publicada_en else None,
    }


def _validar_caption(caption):
    if len(caption) > MAX_CAPTION:
        raise ErrorAPI(f'El texto supera los {MAX_CAPTION} caracteres.')
    if len(re.findall(r'(?<!\w)#\w+', caption)) > MAX_HASHTAGS:
        raise ErrorAPI(f'Máximo {MAX_HASHTAGS} hashtags.')
    if len(re.findall(r'(?<!\w)@[\w.]+', caption)) > MAX_MENCIONES:
        raise ErrorAPI(f'Máximo {MAX_MENCIONES} menciones.')


def _fecha(valor):
    if not valor:
        return None
    cuando = parse_datetime(str(valor))
    if cuando is None:
        raise ErrorAPI('programada_para debe ser ISO 8601, ej: 2026-12-05T18:30:00-03:00')
    if timezone.is_naive(cuando):
        cuando = timezone.make_aware(cuando)
    if cuando < timezone.now() - timedelta(minutes=5):
        raise ErrorAPI('programada_para ya pasó.')
    return cuando


def crear_publicacion(clave, datos, idempotency_key=''):
    """Devuelve (PublicacionInstagram, creada: bool). Lanza ErrorAPI si algo no es válido."""
    if not isinstance(datos, dict):
        raise ErrorAPI('El cuerpo debe ser un objeto JSON.')
    idem = (idempotency_key or str(datos.get('idempotency_key') or ''))[:80]
    if idem:
        previa = PublicacionAgente.objects.filter(clave=clave, idempotency_key=idem).select_related(
            'publicacion__cuenta').first()
        if previa:
            return previa.publicacion, False

    try:
        cuenta = clave.cuentas.filter(pk=int(datos.get('cuenta')), activa=True).first()
    except (TypeError, ValueError):
        cuenta = None
    if not cuenta or not cuenta.conectado:
        raise ErrorAPI('Cuenta inexistente, desconectada o no habilitada para esta clave.', 403)

    tipo = TIPOS.get(str(datos.get('tipo', '')).upper())
    if not tipo:
        raise ErrorAPI('`tipo` debe ser IMAGEN, REEL o HISTORIA.')

    caption = '' if tipo == 'STORIES' else str(datos.get('caption') or '')
    _validar_caption(caption)
    cuando = _fecha(datos.get('programada_para'))

    if _usadas(clave, cuenta, timezone.now() - timedelta(hours=24)) >= clave.max_por_dia:
        raise ErrorAPI('Se alcanzó el máximo diario de esta clave para esa cuenta.', 429)

    medio = _medio(clave, datos.get('medio') or {})
    if tipo == 'IMAGE' and medio.tipo != 'imagen':
        raise ErrorAPI('Una publicación IMAGEN necesita una imagen. Para video usá REEL o HISTORIA.')
    if tipo == 'REELS' and medio.tipo != 'video':
        raise ErrorAPI('Un REEL necesita un video.')

    if clave.requiere_aprobacion:
        estado = 'borrador'           # el equipo la revisa y la programa desde /instagram/
    else:
        estado, cuando = 'programada', cuando or timezone.now()

    try:
        with transaction.atomic():
            pub = PublicacionInstagram.objects.create(
                cuenta=cuenta, tipo=tipo, media_url=medio.url_publica(), caption=caption,
                estado=estado, programada_para=cuando,
            )
            PublicacionAgente.objects.create(
                publicacion=pub, clave=clave, medio=medio, idempotency_key=idem,
                referencia_externa=str(datos.get('referencia_externa') or '')[:120],
            )
    except IntegrityError:
        # Dos pedidos con la misma Idempotency-Key a la vez: devolver la que ganó.
        previa = PublicacionAgente.objects.get(clave=clave, idempotency_key=idem)
        return previa.publicacion, False
    return pub, True


def _de_la_clave(clave):
    return (PublicacionInstagram.objects.filter(origen_agente__clave=clave)
            .select_related('cuenta', 'origen_agente'))


def listar(clave, estado=None, cuenta=None, limite=20, desde=0):
    qs = _de_la_clave(clave)
    if estado:
        qs = qs.filter(estado='borrador' if estado == 'pendiente_aprobacion' else estado)
    if cuenta:
        qs = qs.filter(cuenta_id=cuenta)
    limite, desde = min(max(int(limite), 1), 100), max(int(desde), 0)
    return {'total': qs.count(), 'resultados': [como_dict(p) for p in qs[desde:desde + limite]]}


def obtener(clave, pub_id):
    pub = _de_la_clave(clave).filter(pk=pub_id).first()
    if not pub:
        raise ErrorAPI('No encontrada. Si estaba pendiente, puede que el equipo la haya rechazado y borrado.', 404)
    return pub


def cancelar(clave, pub_id):
    with transaction.atomic():
        pub = _de_la_clave(clave).select_for_update(of=('self',)).filter(pk=pub_id).first()
        if not pub:
            raise ErrorAPI('No encontrada.', 404)
        if pub.estado not in ('borrador', 'programada'):
            raise ErrorAPI(f'No se puede cancelar: está {pub.get_estado_display().lower()}.', 409)
        pub.delete()
    return {'ok': True, 'id': pub_id, 'cancelada': True}
