"""
Facturación del Hub: consumo de tokens de IA por tenant y borradores de factura mensuales.

Los SaaS (hoy EntrenAR) mandan por día las métricas de consumo (docs/API_SAAS.md):
    ia_analisis, ia_tokens, ia_importe (lo que CoreX factura) e ia_costo_google (lo que le cuesta a CoreX).
Acá se suman por período y se convierten en líneas de factura.
"""
from collections import OrderedDict
from datetime import date, timedelta
from decimal import Decimal

from django.db import transaction
from django.utils import timezone

from ..models import Contratacion, FacturaCliente, ItemFactura, MetricaTenant, Tenant

CERO = Decimal('0')
MESES_ES = ['Enero', 'Febrero', 'Marzo', 'Abril', 'Mayo', 'Junio', 'Julio', 'Agosto', 'Septiembre', 'Octubre',
            'Noviembre', 'Diciembre']
CLAVES_IA = {'analisis': 'ia_analisis', 'tokens': 'ia_tokens', 'tokens_entrada': 'ia_tokens_entrada',
             'tokens_salida': 'ia_tokens_salida', 'importe': 'ia_importe', 'costo': 'ia_costo_google'}


# ------------------------------------------------------------------ períodos
def primer_dia(d=None):
    d = d or timezone.localdate()
    return date(d.year, d.month, 1)


def mes_siguiente(m):
    return date(m.year + 1, 1, 1) if m.month == 12 else date(m.year, m.month + 1, 1)


def mes_anterior(m):
    return date(m.year - 1, 12, 1) if m.month == 1 else date(m.year, m.month - 1, 1)


def rango_mes(m):
    return m, mes_siguiente(m) - timedelta(days=1)


def nombre_mes(m):
    return f'{MESES_ES[m.month - 1]} {m.year}'


def parsear_mes(valor, default=None):
    try:
        a, m = (int(x) for x in str(valor or '').split('-')[:2])
        return date(a, m, 1)
    except (TypeError, ValueError):
        return default or primer_dia()


def ultimos_meses(n=12):
    m, out = primer_dia(), []
    for _ in range(n):
        out.append(m)
        m = mes_anterior(m)
    return out


# ------------------------------------------------------------------ consumo
def _dec(v):
    try:
        return Decimal(str(v or 0))
    except Exception:  # noqa: BLE001
        return CERO


def consumo_ia(tenant, desde, hasta):
    """Suma el consumo de IA de un tenant entre dos fechas (inclusive)."""
    total = {k: CERO for k in CLAVES_IA}
    dias = []
    if tenant is None:
        return {**total, 'margen': CERO, 'margen_pct': None, 'precio_1k': None, 'dias': dias, 'tiene_datos': False}
    for m in MetricaTenant.objects.filter(tenant=tenant, fecha__gte=desde, fecha__lte=hasta).order_by('fecha'):
        fila = {k: _dec(m.datos.get(clave)) for k, clave in CLAVES_IA.items()}
        if any(fila.values()):
            dias.append({'fecha': m.fecha, **fila})
        for k in total:
            total[k] += fila[k]
    total['importe'] = total['importe'].quantize(Decimal('0.01'))
    total['costo'] = total['costo'].quantize(Decimal('0.01'))
    total['margen'] = total['importe'] - total['costo']
    total['margen_pct'] = round(total['margen'] / total['importe'] * 100) if total['importe'] else None
    total['precio_1k'] = (total['importe'] / total['tokens'] * 1000).quantize(Decimal('0.0001')) if total['tokens'] else None
    total['dias'] = dias
    total['tiene_datos'] = bool(dias)
    return total


def consumo_por_tenant(mes, servicio=None):
    """Consumo de IA de todos los tenants en un mes, con lo ya facturado. Para la vista «Consumo de IA»."""
    desde, hasta = rango_mes(mes)
    tenants = Tenant.objects.select_related('servicio', 'cliente', 'contratacion__plan').exclude(estado='baja')
    if servicio:
        tenants = tenants.filter(servicio=servicio)
    # Tenants con alguna métrica de IA en el mes
    con_datos = set(MetricaTenant.objects.filter(fecha__gte=desde, fecha__lte=hasta, datos__has_key='ia_tokens')
                    .values_list('tenant_id', flat=True))
    facturado = {}
    for it in (ItemFactura.objects.filter(tipo='consumo', factura__consumo_desde=desde)
               .exclude(factura__estado='anulado').select_related('factura')):
        tid = it.detalle.get('tenant_id')
        if tid:
            facturado.setdefault(tid, []).append(it)
    filas = []
    for t in tenants:
        if t.pk not in con_datos:
            continue
        c = consumo_ia(t, desde, hasta)
        items = facturado.get(t.pk, [])
        filas.append({'tenant': t, 'consumo': c, 'items': items,
                      'facturado': sum((i.subtotal for i in items), CERO)})
    filas.sort(key=lambda f: f['consumo']['importe'], reverse=True)
    tot = {k: sum((f['consumo'][k] for f in filas), CERO) for k in ('analisis', 'tokens', 'importe', 'costo')}
    tot['margen'] = tot['importe'] - tot['costo']
    tot['margen_pct'] = round(tot['margen'] / tot['importe'] * 100) if tot['importe'] else None
    tot['facturado'] = sum((f['facturado'] for f in filas), CERO)
    tot['sin_facturar'] = sum((1 for f in filas if f['consumo']['importe'] and not f['items']), 0)
    return {'mes': mes, 'filas': filas, 'totales': tot}


def serie_consumo(meses=6):
    """Importe facturable vs. costo de IA por mes (gráfico)."""
    lista = list(reversed(ultimos_meses(meses)))
    importe, costo, tokens = OrderedDict(), OrderedDict(), OrderedDict()
    for m in lista:
        importe[m], costo[m], tokens[m] = CERO, CERO, CERO
    for mt in MetricaTenant.objects.filter(fecha__gte=lista[0], datos__has_key='ia_tokens').only('fecha', 'datos'):
        m = primer_dia(mt.fecha)
        if m in importe:
            importe[m] += _dec(mt.datos.get('ia_importe'))
            costo[m] += _dec(mt.datos.get('ia_costo_google'))
            tokens[m] += _dec(mt.datos.get('ia_tokens'))
    return {'labels': [f'{MESES_ES[m.month - 1][:3]} {str(m.year)[2:]}' for m in lista],
            'importe': [float(v) for v in importe.values()], 'costo': [float(v) for v in costo.values()],
            'tokens': [float(v) for v in tokens.values()]}


# ------------------------------------------------------------------ líneas de factura
def item_consumo_ia(factura, tenant, desde, hasta, orden=10):
    """Crea (o actualiza) la línea «Consumo de IA» de una factura. Devuelve el ítem o None si no hubo consumo."""
    c = consumo_ia(tenant, desde, hasta)
    if not c['tokens'] and not c['importe']:
        return None
    tokens = int(c['tokens'])
    desc = (f'Consumo de IA {tenant.servicio.nombre} · {desde:%d/%m} al {hasta:%d/%m/%Y} · '
            f'{int(c["analisis"])} análisis')
    datos = {
        'tipo': 'cantidad', 'cantidad': (Decimal(tokens) / 1000).quantize(Decimal('0.001')), 'unidad': '1.000 tokens',
        'precio_unitario': (c['importe'] / (Decimal(tokens) / 1000)).quantize(Decimal('0.0001')) if tokens else c['importe'],
    }
    item = ItemFactura.objects.filter(factura=factura, tipo='consumo', detalle__tenant_id=tenant.pk).first()
    if item is None:
        item = ItemFactura(factura=factura, tipo='consumo', orden=orden)
    item.descripcion = desc[:200]
    item.cantidad, item.unidad, item.precio_unitario = datos['cantidad'], datos['unidad'], datos['precio_unitario']
    item.costo = c['costo']
    item.detalle = {'tenant_id': tenant.pk, 'schema': tenant.schema_name, 'desde': desde.isoformat(),
                    'hasta': hasta.isoformat(), 'tokens': tokens, 'analisis': int(c['analisis']),
                    'importe': str(c['importe']), 'costo_google': str(c['costo'])}
    item.save()
    # Ajuste por redondeo: la línea tiene que dar exactamente el importe informado por el SaaS
    if item.subtotal != c['importe'] and tokens:
        item.cantidad, item.unidad, item.precio_unitario = 1, 'período', c['importe']
        item.save(update_fields=['cantidad', 'unidad', 'precio_unitario'])
    return item


def item_abono(factura, contratacion, mes, orden=0):
    plan = contratacion.plan
    if not plan:
        return None
    anual = contratacion.frecuencia_pago == 'anual'
    precio = plan.precio_anual if anual else plan.precio_mensual
    return ItemFactura.objects.create(
        factura=factura, tipo='abono', orden=orden, cantidad=1, unidad='año' if anual else 'mes',
        precio_unitario=precio or CERO,
        descripcion=f'{plan.servicio.nombre} · Plan {plan.nombre} · {"abono anual" if anual else nombre_mes(mes)}'[:200],
        detalle={'contratacion_id': contratacion.pk, 'plan_id': plan.pk, 'mes': mes.isoformat()},
    )


# ------------------------------------------------------------------ borradores mensuales
def _ya_facturada(contratacion, mes):
    return FacturaCliente.objects.filter(contratacion=contratacion, items__tipo='abono',
                                         items__detalle__mes=mes.isoformat()).exclude(estado='anulado').exists()


def _consumo_ya_facturado(tenant, desde):
    return ItemFactura.objects.filter(tipo='consumo', detalle__tenant_id=tenant.pk,
                                      detalle__desde=desde.isoformat()).exclude(factura__estado='anulado').exists()


def previsualizar_borradores(mes):
    """Qué se generaría para `mes`: abono de `mes` + consumo de IA del mes anterior."""
    consumo_mes = mes_anterior(mes)
    c_desde, c_hasta = rango_mes(consumo_mes)
    filas = []
    for c in (Contratacion.objects.filter(estado='activo', plan__isnull=False)
              .select_related('cliente', 'plan__servicio', 'tenant')):
        abono = (c.frecuencia_pago == 'mensual' and not _ya_facturada(c, mes))
        tenant = getattr(c, 'tenant', None)
        ia = None
        if tenant and not _consumo_ya_facturado(tenant, c_desde):
            ia = consumo_ia(tenant, c_desde, c_hasta)
            if not ia['importe']:
                ia = None
        if abono or ia:
            filas.append({'contratacion': c, 'abono': c.plan.precio_mensual if abono else None, 'ia': ia,
                          'total': (c.plan.precio_mensual if abono else CERO) + (ia['importe'] if ia else CERO)})
    return {'mes': mes, 'consumo_mes': consumo_mes, 'filas': filas,
            'total': sum((f['total'] for f in filas), CERO)}


def _tipo_habitual(perfil):
    """El tipo de la última factura emitida al cliente (depende de la condición de CoreX y del cliente); si no, C."""
    ultima = perfil.facturas.exclude(estado__in=['borrador', 'anulado']).order_by('-fecha_emision', '-id').first()
    return ultima.tipo_comprobante if ultima else 'C'


@transaction.atomic
def generar_borradores(mes, usuario=None, dias_vencimiento=10, ids=None):
    """Crea un borrador por contratación (abono + consumo de IA del mes anterior). Idempotente. Devuelve la lista."""
    prev = previsualizar_borradores(mes)
    c_desde, c_hasta = rango_mes(prev['consumo_mes'])
    hoy = timezone.localdate()
    creadas = []
    for fila in prev['filas']:
        c = fila['contratacion']
        if ids is not None and c.pk not in ids:
            continue
        perfil = c.cliente
        f = FacturaCliente.objects.create(
            cliente=perfil, contratacion=c, estado='borrador', creada_por=usuario,
            tipo_comprobante=_tipo_habitual(perfil),
            periodo_facturado=nombre_mes(mes), fecha_emision=hoy, fecha_vencimiento=hoy + timedelta(days=dias_vencimiento),
            monto=CERO, consumo_desde=c_desde if fila['ia'] else None, consumo_hasta=c_hasta if fila['ia'] else None,
            link_pago=c.link_pago or None,
        )
        if fila['abono'] is not None:
            item_abono(f, c, mes)
        if fila['ia']:
            item_consumo_ia(f, c.tenant, c_desde, c_hasta)
        f.recalcular()
        creadas.append(f)
    return creadas
