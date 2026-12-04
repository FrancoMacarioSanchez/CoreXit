"""
Servidor MCP (Model Context Protocol) del Hub, transporte "streamable HTTP" con respuestas JSON.

URL:   https://corexit.tech/api/agentes/v1/mcp/
Auth:  Authorization: Bearer cxa_...   (si el cliente MCP no deja poner headers:
       https://corexit.tech/api/agentes/v1/mcp/cxa_.../  — la clave queda en los logs del servidor,
       usar solo si no hay otra opción)

Pensado para OpenBot: se agrega en /admin/plugins como servidor MCP propio y se le dan las
herramientas a los Bots que corresponda.
"""
import json

from django.http import HttpResponse, JsonResponse
from django.views.decorators.csrf import csrf_exempt

from . import servicio
from .servicio import ErrorAPI
from .views import clave_desde_request

VERSIONES = ('2025-11-25', '2025-06-18', '2025-03-26', '2024-11-05')
INFO = {'name': 'corex-hub-instagram', 'title': 'CoreX Hub · Instagram', 'version': '1.0.0'}
INSTRUCCIONES = (
    'Publica imágenes y videos en las cuentas de Instagram de CoreX. Primero llamá a listar_cuentas_instagram '
    'para saber el id de la cuenta. Las imágenes van como IMAGEN (JPG/PNG/WebP, proporción entre 4:5 y 1.91:1), '
    'los videos como REEL (MP4 9:16, hasta 90 s) y las historias como HISTORIA. Si la cuenta requiere aprobación, '
    'la publicación queda pendiente hasta que alguien del equipo la apruebe; no la vuelvas a crear.'
)

_MEDIO = {
    'type': 'object',
    'description': 'El archivo a publicar: el id que devolvió subir_medio_desde_url, o directamente una URL https pública '
                   '(el Hub la descarga y la guarda, así no importa si el link vence).',
    'properties': {
        'medio_id': {'type': 'string'},
        'url': {'type': 'string', 'format': 'uri'},
    },
}

HERRAMIENTAS = [
    {
        'name': 'listar_cuentas_instagram',
        'title': 'Listar cuentas de Instagram',
        'description': 'Cuentas de Instagram donde este agente puede publicar, con su id, el sistema al que pertenecen '
                       '(CoreX, EntrenAR, Rumbo...) y cuántas publicaciones usó en las últimas 24 h.',
        'inputSchema': {'type': 'object', 'properties': {}},
        'annotations': {'readOnlyHint': True},
    },
    {
        'name': 'subir_medio_desde_url',
        'title': 'Subir imagen o video',
        'description': 'Descarga una imagen (JPG/PNG/WebP, máx 8 MB) o un video (MP4/MOV, máx 300 MB) desde una URL https '
                       'pública y lo guarda en el Hub. Devuelve medio_id para usar al programar.',
        'inputSchema': {'type': 'object', 'properties': {'url': {'type': 'string', 'format': 'uri'}},
                        'required': ['url']},
    },
    {
        'name': 'programar_publicacion_instagram',
        'title': 'Programar publicación de Instagram',
        'description': 'Crea una publicación. Sin programada_para sale en los próximos minutos (o queda pendiente de '
                       'aprobación si la clave lo requiere). Usá idempotency_key para no duplicar si reintentás.',
        'inputSchema': {
            'type': 'object',
            'properties': {
                'cuenta': {'type': 'integer', 'description': 'id de listar_cuentas_instagram'},
                'tipo': {'type': 'string', 'enum': ['IMAGEN', 'REEL', 'HISTORIA']},
                'medio': _MEDIO,
                'caption': {'type': 'string', 'description': 'Texto del post: máx 2200 caracteres, 30 hashtags y 20 '
                                                             'menciones. Se ignora en historias.'},
                'programada_para': {'type': 'string', 'description': 'ISO 8601 con zona, ej 2026-12-05T18:30:00-03:00'},
                'referencia_externa': {'type': 'string', 'description': 'Id propio (pieza del plan de contenidos, etc.)'},
                'idempotency_key': {'type': 'string'},
            },
            'required': ['cuenta', 'tipo', 'medio'],
        },
    },
    {
        'name': 'consultar_publicacion',
        'title': 'Consultar publicación',
        'description': 'Estado de una publicación: pendiente_aprobacion, programada, procesando, publicada (con permalink) '
                       'o error (con el motivo).',
        'inputSchema': {'type': 'object', 'properties': {'id': {'type': 'integer'}}, 'required': ['id']},
        'annotations': {'readOnlyHint': True},
    },
    {
        'name': 'listar_publicaciones',
        'title': 'Listar publicaciones',
        'description': 'Publicaciones creadas por este agente, de la más nueva a la más vieja.',
        'inputSchema': {
            'type': 'object',
            'properties': {
                'estado': {'type': 'string', 'enum': ['pendiente_aprobacion', 'programada', 'procesando', 'publicada',
                                                      'error']},
                'cuenta': {'type': 'integer'},
                'limite': {'type': 'integer', 'minimum': 1, 'maximum': 100},
            },
        },
        'annotations': {'readOnlyHint': True},
    },
    {
        'name': 'cancelar_publicacion',
        'title': 'Cancelar publicación',
        'description': 'Cancela y borra una publicación que todavía no empezó a publicarse '
                       '(pendiente_aprobacion o programada).',
        'inputSchema': {'type': 'object', 'properties': {'id': {'type': 'integer'}}, 'required': ['id']},
        'annotations': {'destructiveHint': True},
    },
]

NOMBRES = {h['name'] for h in HERRAMIENTAS}


def _ejecutar(clave, nombre, args):
    if nombre == 'listar_cuentas_instagram':
        return servicio.cuentas_de(clave)
    if nombre == 'subir_medio_desde_url':
        medio = servicio.descargar_medio(clave, str(args.get('url') or ''))
        return {'medio_id': str(medio.id), 'tipo': medio.tipo, 'url': medio.url_publica()}
    if nombre == 'programar_publicacion_instagram':
        pub, creada = servicio.crear_publicacion(clave, args)
        return {**servicio.como_dict(pub), 'ya_existia': not creada}
    if nombre == 'consultar_publicacion':
        return servicio.como_dict(servicio.obtener(clave, int(args.get('id'))))
    if nombre == 'listar_publicaciones':
        return servicio.listar(clave, args.get('estado'), args.get('cuenta'), args.get('limite', 20))
    if nombre == 'cancelar_publicacion':
        return servicio.cancelar(clave, int(args.get('id')))
    raise ValueError(f'Herramienta desconocida: {nombre}')


def _resultado(id_, result):
    return {'jsonrpc': '2.0', 'id': id_, 'result': result}


def _fallo(id_, codigo, mensaje):
    return {'jsonrpc': '2.0', 'id': id_, 'error': {'code': codigo, 'message': mensaje}}


def _atender(clave, msg):
    """Procesa un mensaje JSON-RPC. Devuelve la respuesta, o None si era una notificación."""
    if not isinstance(msg, dict) or msg.get('jsonrpc') != '2.0' or 'method' not in msg:
        return _fallo(msg.get('id') if isinstance(msg, dict) else None, -32600, 'Pedido JSON-RPC inválido')
    id_, metodo, params = msg.get('id'), msg['method'], msg.get('params') or {}
    if 'id' not in msg:  # notificación (notifications/initialized, cancelled...)
        return None
    if metodo == 'initialize':
        pedida = params.get('protocolVersion')
        return _resultado(id_, {
            'protocolVersion': pedida if pedida in VERSIONES else VERSIONES[0],
            'capabilities': {'tools': {'listChanged': False}},
            'serverInfo': INFO,
            'instructions': INSTRUCCIONES,
        })
    if metodo == 'ping':
        return _resultado(id_, {})
    if metodo == 'tools/list':
        return _resultado(id_, {'tools': HERRAMIENTAS})
    if metodo == 'tools/call':
        nombre, args = params.get('name'), params.get('arguments') or {}
        if nombre not in NOMBRES or not isinstance(args, dict):
            return _fallo(id_, -32602, f'Herramienta desconocida o argumentos inválidos: {nombre}')
        try:
            datos = _ejecutar(clave, nombre, args)
            return _resultado(id_, {
                'content': [{'type': 'text', 'text': json.dumps(datos, ensure_ascii=False)}],
                'structuredContent': datos,
                'isError': False,
            })
        except (ErrorAPI, TypeError, ValueError) as e:
            # Errores de uso: se devuelven al modelo para que corrija y reintente.
            return _resultado(id_, {'content': [{'type': 'text', 'text': f'Error: {e}'}], 'isError': True})
    return _fallo(id_, -32601, f'Método no soportado: {metodo}')


@csrf_exempt
def endpoint(request, clave_url=None):
    if request.method == 'GET':
        # No ofrecemos stream SSE iniciado por el servidor.
        return HttpResponse(status=405, headers={'Allow': 'POST, DELETE'})
    if request.method == 'DELETE':
        return HttpResponse(status=204)
    if request.method != 'POST':
        return HttpResponse(status=405, headers={'Allow': 'POST, DELETE'})

    clave = clave_desde_request(request, clave_url)
    if not clave:
        return JsonResponse(_fallo(None, -32001, 'Clave de agente inválida o inactiva'), status=401,
                            headers={'WWW-Authenticate': 'Bearer'})
    try:
        cuerpo = json.loads(request.body or b'')
    except ValueError:
        return JsonResponse(_fallo(None, -32700, 'JSON inválido'), status=400)

    if isinstance(cuerpo, list):
        respuestas = [r for r in (_atender(clave, m) for m in cuerpo) if r is not None]
        return JsonResponse(respuestas, safe=False) if respuestas else HttpResponse(status=202)
    respuesta = _atender(clave, cuerpo)
    return JsonResponse(respuesta) if respuesta is not None else HttpResponse(status=202)
