"""
API REST para agentes de IA -> publicaciones de Instagram (ver docs/API_AGENTES_INSTAGRAM.md).

Autenticación: header  Authorization: Bearer <clave cxa_...>  (se crea en Admin -> Claves de agentes)
"""
import json
import mimetypes
from functools import wraps

from django.http import FileResponse, Http404, JsonResponse
from django.utils import timezone
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_GET, require_http_methods, require_POST

from . import servicio
from .models import ClaveAgente, Medio
from .servicio import ErrorAPI


def _error(mensaje, status):
    return JsonResponse({'ok': False, 'error': mensaje}, status=status)


def clave_desde_request(request, clave_url=None):
    auth = request.headers.get('Authorization', '')
    clave = auth[7:].strip() if auth.startswith('Bearer ') else (clave_url or '')
    obj = ClaveAgente.autenticar(clave)
    if obj:
        ClaveAgente.objects.filter(pk=obj.pk).update(ultimo_uso=timezone.now())
    return obj


def api_agente(vista):
    @csrf_exempt
    @wraps(vista)
    def envoltura(request, *args, **kwargs):
        clave = clave_desde_request(request)
        if not clave:
            return _error('Clave de agente inválida o inactiva', 401)
        try:
            return vista(request, clave, *args, **kwargs)
        except ErrorAPI as e:
            return _error(str(e), e.status)
    return envoltura


@require_GET
@api_agente
def cuentas(request, clave):
    return JsonResponse({'ok': True, **servicio.cuentas_de(clave)})


@require_POST
@api_agente
def subir_medio(request, clave):
    """multipart/form-data con el campo `archivo`, o JSON {"url": "https://..."} para que el Hub lo descargue."""
    if request.FILES.get('archivo'):
        medio = servicio.guardar_medio(clave, request.FILES['archivo'])
    else:
        try:
            url = json.loads(request.body or b'{}').get('url')
        except (ValueError, AttributeError):
            url = None
        if not url:
            raise ErrorAPI('Mandá el archivo en el campo `archivo` (multipart) o un JSON con `url`.')
        medio = servicio.descargar_medio(clave, str(url))
    return JsonResponse({'ok': True, 'id': str(medio.id), 'tipo': medio.tipo, 'url': medio.url_publica(),
                         'tamano': medio.tamano}, status=201)


@require_GET
def archivo(request, medio_id, ext):
    """Público: Instagram descarga desde acá. Solo archivos subidos por agentes (no el resto de /media/)."""
    medio = Medio.objects.filter(pk=medio_id, extension=ext).first()
    if not medio:
        raise Http404
    tipo = mimetypes.types_map.get(f'.{ext}', 'application/octet-stream')
    return FileResponse(medio.archivo.open('rb'), content_type=tipo)


@require_http_methods(['GET', 'POST'])
@api_agente
def publicaciones(request, clave):
    if request.method == 'GET':
        try:
            datos = servicio.listar(clave, request.GET.get('estado'), request.GET.get('cuenta'),
                                    request.GET.get('limite', 20), request.GET.get('desde', 0))
        except ValueError:
            raise ErrorAPI('`limite` y `desde` deben ser números.') from None
        return JsonResponse({'ok': True, **datos})
    try:
        datos = json.loads(request.body or b'{}')
    except ValueError:
        raise ErrorAPI('El cuerpo debe ser JSON.') from None
    pub, creada = servicio.crear_publicacion(clave, datos, request.headers.get('Idempotency-Key', ''))
    return JsonResponse({'ok': True, **servicio.como_dict(pub)}, status=201 if creada else 200)


@require_GET
@api_agente
def detalle(request, clave, pub_id):
    return JsonResponse({'ok': True, **servicio.como_dict(servicio.obtener(clave, pub_id))})


@require_POST
@api_agente
def cancelar(request, clave, pub_id):
    return JsonResponse(servicio.cancelar(clave, pub_id))
