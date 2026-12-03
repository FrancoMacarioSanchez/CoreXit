"""Webhook de Mercado Pago: https://<hub>/webhooks/mercadopago/  (configurarlo en Tus integraciones → Webhooks)."""
import json
import logging

from django.http import HttpResponse
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_http_methods

from .servicios import mercadopago as mp

log = logging.getLogger(__name__)


@csrf_exempt
@require_http_methods(['GET', 'POST'])
def mercadopago(request):
    try:
        cuerpo = json.loads(request.body or b'{}') if request.method == 'POST' else {}
    except ValueError:
        cuerpo = {}
    tipo = request.GET.get('type') or request.GET.get('topic') or cuerpo.get('type') or cuerpo.get('topic') or ''
    data_id = request.GET.get('data.id') or request.GET.get('id') or (cuerpo.get('data') or {}).get('id') or ''
    if not mp.firma_valida(request.headers, request.GET.get('data.id') or data_id):
        log.warning('MP webhook con firma inválida (%s %s)', tipo, data_id)
        return HttpResponse('firma inválida', status=401)
    try:
        resultado = mp.procesar_notificacion(tipo, str(data_id))
    except mp.ErrorMP as e:
        log.error('MP webhook %s %s: %s', tipo, data_id, e)
        return HttpResponse('reintentar', status=502)   # Mercado Pago reintenta
    log.info('MP webhook %s %s: %s', tipo, data_id, resultado)
    return HttpResponse('ok')
