"""
Mercado Pago: suscripciones con débito automático para los planes del Hub.

Flujo
1. Checkout → `crear_suscripcion(contratacion, ...)` crea una suscripción «sin plan asociado» y con pago pendiente
   (POST /preapproval, status=pending). Mercado Pago devuelve `init_point`: ahí el cliente elige cómo pagar.
2. Al terminar, Mercado Pago lo manda a `back_url` (/portal/checkout/<id>/resultado/) y además avisa por webhook
   (/webhooks/mercadopago/) con los tópicos:
     - subscription_preapproval          → la suscripción cambió (authorized / paused / cancelled)
     - subscription_authorized_payment   → se cobró (o falló) una cuota
     - payment                           → el pago en sí
3. `procesar_notificacion()` consulta a Mercado Pago el recurso (nunca confía en el cuerpo del aviso), y:
     - suscripción autorizada  → activa la contratación (y con eso se aprovisiona el sistema)
     - suscripción pausada/cancelada → suspende la contratación
     - cuota cobrada → marca pagada la factura pendiente más vieja de esa contratación y extiende el vencimiento

La referencia externa de cada suscripción es «contratacion-<id>».
"""
import hashlib
import hmac
import json
import logging
import urllib.error
import urllib.request
from datetime import timedelta
from decimal import Decimal

from django.conf import settings
from django.db import transaction
from django.utils import timezone

from ..models import Contratacion, FacturaCliente, PagoMercadoPago

log = logging.getLogger(__name__)
API = 'https://api.mercadopago.com'
TIMEOUT = 15
PREFIJO_REF = 'contratacion-'


class ErrorMP(Exception):
    pass


def configurado():
    return bool(getattr(settings, 'MP_ACCESS_TOKEN', ''))


def _pedir(metodo, ruta, cuerpo=None):
    if not configurado():
        raise ErrorMP('Mercado Pago no está configurado (falta MP_ACCESS_TOKEN).')
    datos = json.dumps(cuerpo).encode() if cuerpo is not None else None
    req = urllib.request.Request(f'{API}{ruta}', data=datos, method=metodo, headers={
        'Authorization': f'Bearer {settings.MP_ACCESS_TOKEN}', 'Content-Type': 'application/json',
        'Accept': 'application/json'})
    try:
        with urllib.request.urlopen(req, timeout=TIMEOUT) as r:
            return json.loads(r.read().decode() or '{}')
    except urllib.error.HTTPError as e:
        texto = e.read().decode('utf-8', 'replace')
        try:
            j = json.loads(texto)
            texto = j.get('message') or j.get('error') or texto
        except ValueError:
            pass
        raise ErrorMP(f'Mercado Pago respondió {e.code}: {texto}') from None
    except (urllib.error.URLError, TimeoutError, OSError) as e:
        raise ErrorMP(f'No se pudo conectar con Mercado Pago: {getattr(e, "reason", e)}') from None


def referencia(contratacion):
    return f'{PREFIJO_REF}{contratacion.pk}'


def contratacion_de(recurso):
    """Busca la contratación por el ID de la suscripción o por la referencia externa."""
    pid = recurso.get('preapproval_id') or (recurso.get('id') if recurso.get('init_point') or recurso.get('auto_recurring') else None)
    if pid:
        c = Contratacion.objects.filter(mp_preapproval_id=pid).first()
        if c:
            return c
    ref = str(recurso.get('external_reference') or '')
    if ref.startswith(PREFIJO_REF) and ref[len(PREFIJO_REF):].isdigit():
        return Contratacion.objects.filter(pk=int(ref[len(PREFIJO_REF):])).first()
    return None


# ---------------------------------------------------------------------------- crear la suscripción
def crear_suscripcion(contratacion, email, back_url):
    """Crea la suscripción en Mercado Pago y devuelve el link de pago (init_point)."""
    plan = contratacion.plan
    monto = contratacion.precio
    if not plan or monto <= 0:
        raise ErrorMP('Este plan no tiene precio para cobrar.')
    anual = contratacion.frecuencia_pago == 'anual'
    cuerpo = {
        'reason': f'{plan.servicio.nombre} · Plan {plan.nombre} ({"anual" if anual else "mensual"})'[:255],
        'external_reference': referencia(contratacion),
        'payer_email': email,
        'auto_recurring': {
            'frequency': 12 if anual else 1, 'frequency_type': 'months',
            'transaction_amount': float(monto), 'currency_id': getattr(settings, 'MP_MONEDA', 'ARS'),
        },
        'back_url': back_url,
        'status': 'pending',
    }
    r = _pedir('POST', '/preapproval', cuerpo)
    contratacion.mp_preapproval_id = r.get('id', '')
    contratacion.mp_init_point = r.get('init_point', '')
    contratacion.mp_estado = r.get('status', 'pending')
    contratacion.save(update_fields=['mp_preapproval_id', 'mp_init_point', 'mp_estado'])
    return contratacion.mp_init_point


# ---------------------------------------------------------------------------- webhooks
def firma_valida(headers, data_id):
    """Valida el header x-signature (HMAC-SHA256 con la clave secreta de Webhooks).
    Sin MP_WEBHOOK_SECRET configurado se acepta (igual siempre se consulta el recurso a Mercado Pago)."""
    secreto = getattr(settings, 'MP_WEBHOOK_SECRET', '')
    if not secreto:
        return True
    partes = dict(p.split('=', 1) for p in (headers.get('x-signature') or '').split(',') if '=' in p)
    ts, v1 = partes.get('ts', '').strip(), partes.get('v1', '').strip()
    if not ts or not v1:
        return False
    manifiesto = ''
    if data_id:
        manifiesto += f'id:{str(data_id).lower()};'
    if headers.get('x-request-id'):
        manifiesto += f'request-id:{headers["x-request-id"]};'
    manifiesto += f'ts:{ts};'
    esperado = hmac.new(secreto.encode(), manifiesto.encode(), hashlib.sha256).hexdigest()
    return hmac.compare_digest(esperado, v1)


def procesar_notificacion(tipo, data_id):
    """Devuelve un texto corto con lo que se hizo (para el log de integración)."""
    tipo = (tipo or '').replace('topic_', '')
    if not data_id:
        return 'sin id'
    if tipo in ('subscription_preapproval', 'preapproval'):
        return _suscripcion(_pedir('GET', f'/preapproval/{data_id}'))
    if tipo in ('subscription_authorized_payment', 'authorized_payment'):
        return _cuota(_pedir('GET', f'/authorized_payments/{data_id}'))
    if tipo == 'payment':
        return _pago(_pedir('GET', f'/v1/payments/{data_id}'))
    return f'tópico ignorado: {tipo}'


@transaction.atomic
def _suscripcion(r):
    c = contratacion_de(r)
    registro, _ = PagoMercadoPago.objects.update_or_create(
        tipo='preapproval', mp_id=str(r.get('id')),
        defaults={'contratacion': c, 'estado': r.get('status', ''), 'datos': r,
                  'monto': Decimal(str((r.get('auto_recurring') or {}).get('transaction_amount') or 0)) or None})
    if not c:
        return 'suscripción sin contratación'
    c = Contratacion.objects.select_for_update().get(pk=c.pk)
    c.mp_preapproval_id = str(r.get('id') or c.mp_preapproval_id)
    c.mp_estado = r.get('status', '')
    estado = r.get('status')
    if estado == 'authorized' and c.estado in ('pendiente', 'suspendido'):
        c.estado = 'activo'          # la señal aprovisiona o reactiva el sistema
        c.save()
        registro.aplicado = True
        registro.save(update_fields=['aplicado'])
        return f'contratación {c.pk} activada'
    if estado in ('paused', 'cancelled') and c.estado == 'activo':
        c.estado = 'suspendido'
        c.save()
        return f'contratación {c.pk} suspendida ({estado})'
    c.save(update_fields=['mp_preapproval_id', 'mp_estado'])
    return f'suscripción {estado}'


def _cuota(r):
    pago = r.get('payment') or {}
    aprobado = pago.get('status') == 'approved' or r.get('status') in ('processed', 'approved')
    preapproval = r.get('preapproval_id')
    c = Contratacion.objects.filter(mp_preapproval_id=preapproval).first() if preapproval else None
    return _aplicar_cobro('authorized_payment', str(r.get('id')), c, aprobado, r.get('transaction_amount'),
                          pago.get('id') or r.get('id'), r)


def _pago(r):
    """Pagos sueltos o de suscripciones: se asocian por la suscripción o por la referencia externa."""
    c = None
    pid = (r.get('metadata') or {}).get('preapproval_id') or (r.get('point_of_interaction') or {}).get(
        'transaction_data', {}).get('subscription_id')
    if pid:
        c = Contratacion.objects.filter(mp_preapproval_id=pid).first()
    if not c:
        c = contratacion_de({'external_reference': r.get('external_reference')})
    return _aplicar_cobro('payment', str(r.get('id')), c, r.get('status') == 'approved', r.get('transaction_amount'),
                          r.get('id'), r)


@transaction.atomic
def _aplicar_cobro(tipo, mp_id, c, aprobado, monto, referencia_pago, datos):
    registro, _ = PagoMercadoPago.objects.select_for_update().get_or_create(tipo=tipo, mp_id=mp_id)
    registro.contratacion, registro.datos = c, {**datos, 'pago_ref': str(referencia_pago)}
    registro.estado = 'approved' if aprobado else str(datos.get('status') or '')
    registro.monto = Decimal(str(monto)) if monto not in (None, '') else None
    registro.save()
    if not aprobado or registro.aplicado or not c:
        return 'sin cambios' if registro.aplicado else ('cobro no aprobado' if not aprobado else 'cobro sin contratación')
    # Un mismo cobro llega como cuota y como pago: se aplica una sola vez.
    if PagoMercadoPago.objects.filter(aplicado=True, datos__pago_ref=str(referencia_pago)).exclude(pk=registro.pk).exists() or \
            FacturaCliente.objects.filter(referencia_pago=str(referencia_pago)).exists():
        registro.aplicado = True
        registro.save(update_fields=['aplicado'])
        return 'cobro ya aplicado'
    c = Contratacion.objects.select_for_update().get(pk=c.pk)
    factura = c.facturas.filter(estado__in=['pendiente', 'vencido']).order_by('fecha_emision', 'pk').first()
    if factura:
        factura.estado, factura.fecha_pago, factura.metodo_pago = 'pagado', timezone.now(), 'mercadopago'
        factura.referencia_pago = str(referencia_pago)
        factura.save(update_fields=['estado', 'fecha_pago', 'metodo_pago', 'referencia_pago', 'actualizada'])
    dias = 365 if c.frecuencia_pago == 'anual' else 30
    base = max(c.fecha_vencimiento, timezone.localdate())
    c.fecha_vencimiento = base + timedelta(days=dias)
    if c.estado in ('pendiente', 'suspendido'):
        c.estado = 'activo'
    c.save()
    registro.aplicado = True
    registro.save(update_fields=['aplicado'])
    return f'cobro aplicado a la contratación {c.pk}' + (f' (factura {factura.pk})' if factura else '')


def sincronizar_contratacion(c):
    """Para la página de regreso: pregunta a Mercado Pago cómo quedó la suscripción y aplica el cambio."""
    if not (configurado() and c.mp_preapproval_id):
        return c
    try:
        _suscripcion(_pedir('GET', f'/preapproval/{c.mp_preapproval_id}'))
    except ErrorMP as e:
        log.warning('MP: no se pudo sincronizar la contratación %s: %s', c.pk, e)
    c.refresh_from_db()
    return c
