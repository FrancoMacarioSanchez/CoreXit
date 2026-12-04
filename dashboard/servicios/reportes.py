"""
Reportes del Hub (Staff → Reportes): ingresos, suscripciones, clientes y soporte, con comparación contra el
período anterior. Todo se calcula con los datos reales del Hub; nada se inventa ni se estima.
"""
from collections import OrderedDict, defaultdict
from datetime import date, timedelta
from decimal import Decimal

from django.db.models import Count, Q, Sum
from django.utils import timezone

from ..models import ClienteProfile, Contratacion, FacturaCliente, Servicio, Ticket
from .finanzas import MESES

PERIODOS = OrderedDict([('3', '3 meses'), ('6', '6 meses'), ('12', '12 meses'), ('24', '24 meses')])


def _inicio_mes(d):
    return d.replace(day=1)


def _restar_meses(d, n):
    """Primer día del mes que está n meses antes (n negativo: después)."""
    total = d.year * 12 + (d.month - 1) - n
    return date(total // 12, total % 12 + 1, 1)


def _meses(desde, n):
    return [_restar_meses(desde, -i) for i in range(n)]


def _variacion(actual, anterior):
    actual, anterior = float(actual or 0), float(anterior or 0)
    if not anterior:
        return None if not actual else 100.0
    return round((actual - anterior) * 100 / anterior, 1)


def _kpi(valor, anterior=None, formato='numero', invertir=False):
    """invertir=True: que suba es malo (bajas, vencidas)."""
    var = _variacion(valor, anterior) if anterior is not None else None
    tendencia = None
    if var is not None and var != 0:
        bueno = (var > 0) != invertir
        tendencia = 'buena' if bueno else 'mala'
    return {'valor': valor, 'anterior': anterior, 'variacion': var, 'tendencia': tendencia, 'formato': formato}


class Reporte:
    def __init__(self, meses=12, servicio=None):
        self.n = meses
        self.servicio = servicio
        hoy = timezone.localdate()
        self.hoy = hoy
        self.desde = _restar_meses(_inicio_mes(hoy), meses - 1)       # primer día del primer mes
        self.hasta = hoy
        self.ant_desde = _restar_meses(self.desde, meses)
        self.ant_hasta = self.desde - timedelta(days=1)
        self.lista_meses = _meses(self.desde, meses)

    # ------------------------------------------------------------------ bases filtradas por servicio
    def facturas(self):
        qs = FacturaCliente.objects.exclude(estado__in=['anulado', 'borrador'])
        return qs.filter(contratacion__plan__servicio=self.servicio) if self.servicio else qs

    def contrataciones(self):
        qs = Contratacion.objects.select_related('plan__servicio', 'cliente')
        return qs.filter(plan__servicio=self.servicio) if self.servicio else qs

    def tickets(self):
        qs = Ticket.objects.all()
        return qs.filter(contratacion__plan__servicio=self.servicio) if self.servicio else qs

    def clientes(self):
        qs = ClienteProfile.objects.all()
        return qs.filter(contrataciones__plan__servicio=self.servicio).distinct() if self.servicio else qs

    # ------------------------------------------------------------------ helpers
    def _etiqueta(self, m):
        return f'{MESES[m.month - 1]} {str(m.year)[2:]}'

    def _cobrado(self, desde, hasta):
        return self.facturas().filter(estado='pagado', fecha_pago__date__gte=desde, fecha_pago__date__lte=hasta) \
                   .aggregate(t=Sum('monto'))['t'] or Decimal('0')

    def _facturado(self, desde, hasta):
        return self.facturas().filter(fecha_emision__gte=desde, fecha_emision__lte=hasta) \
                   .aggregate(t=Sum('monto'))['t'] or Decimal('0')

    def _altas(self, desde, hasta):
        return self.contrataciones().exclude(estado='pendiente').filter(fecha_inicio__gte=desde, fecha_inicio__lte=hasta).count()

    def _bajas(self, desde, hasta):
        return self.contrataciones().filter(estado__in=['historico', 'suspendido'], fecha_vencimiento__gte=desde,
                                            fecha_vencimiento__lte=hasta).count()

    # ------------------------------------------------------------------ KPIs
    def kpis(self):
        d, h, ad, ah = self.desde, self.hasta, self.ant_desde, self.ant_hasta
        activas = self.contrataciones().filter(estado='activo')
        mrr = sum((c.valor_mensual for c in activas), Decimal('0'))
        clientes_activos = activas.values('cliente').distinct().count()
        cobrado, cobrado_ant = self._cobrado(d, h), self._cobrado(ad, ah)
        facturado = self._facturado(d, h)
        nuevos = self.clientes().filter(created_at__date__gte=d, created_at__date__lte=h).count()
        nuevos_ant = self.clientes().filter(created_at__date__gte=ad, created_at__date__lte=ah).count()
        altas, altas_ant = self._altas(d, h), self._altas(ad, ah)
        bajas, bajas_ant = self._bajas(d, h), self._bajas(ad, ah)
        base_churn = activas.count() + bajas
        vencidas = self.facturas().filter(estado__in=['pendiente', 'vencido'], fecha_vencimiento__lt=self.hoy)
        resueltos = self.tickets().filter(estado__in=['resuelto', 'cerrado'], updated_at__date__gte=d, updated_at__date__lte=h)
        horas = [(t.updated_at - t.created_at).total_seconds() / 3600 for t in resueltos.only('created_at', 'updated_at')
                 if t.updated_at and t.created_at]
        return {
            'cobrado': _kpi(cobrado, cobrado_ant, 'pesos'),
            'facturado': _kpi(facturado, self._facturado(ad, ah), 'pesos'),
            'mrr': _kpi(mrr, None, 'pesos'),
            'arr': mrr * 12,
            'arpa': _kpi((mrr / clientes_activos) if clientes_activos else Decimal('0'), None, 'pesos'),
            'clientes_activos': clientes_activos,
            'nuevos': _kpi(nuevos, nuevos_ant),
            'altas': _kpi(altas, altas_ant),
            'bajas': _kpi(bajas, bajas_ant, invertir=True),
            'churn': round(bajas * 100 / base_churn, 1) if base_churn else 0,
            'tasa_cobro': round(float(cobrado) * 100 / float(facturado), 1) if facturado else None,
            'vencido_monto': vencidas.aggregate(t=Sum('monto'))['t'] or Decimal('0'),
            'vencido_count': vencidas.count(),
            'tickets_abiertos': self.tickets().filter(estado__in=['abierto', 'en_proceso']).count(),
            'tickets_creados': _kpi(self.tickets().filter(created_at__date__gte=d, created_at__date__lte=h).count(),
                                    self.tickets().filter(created_at__date__gte=ad, created_at__date__lte=ah).count(),
                                    invertir=True),
            'resolucion_horas': round(sum(horas) / len(horas), 1) if horas else None,
        }

    # ------------------------------------------------------------------ series mensuales
    def series(self):
        meses = self.lista_meses
        idx = {m: i for i, m in enumerate(meses)}
        vacio = lambda: [0.0] * len(meses)  # noqa: E731
        facturado, cobrado = vacio(), vacio()
        for f in self.facturas().filter(fecha_emision__gte=self.desde).only('monto', 'fecha_emision'):
            i = idx.get(_inicio_mes(f.fecha_emision))
            if i is not None:
                facturado[i] += float(f.monto)
        for f in self.facturas().filter(estado='pagado', fecha_pago__date__gte=self.desde).only('monto', 'fecha_pago'):
            i = idx.get(_inicio_mes(timezone.localtime(f.fecha_pago).date()))
            if i is not None:
                cobrado[i] += float(f.monto)
        altas, bajas = vacio(), vacio()
        for c in self.contrataciones().exclude(estado='pendiente').filter(fecha_inicio__gte=self.desde).select_related(None).only('fecha_inicio'):
            i = idx.get(_inicio_mes(c.fecha_inicio))
            if i is not None:
                altas[i] += 1
        for c in self.contrataciones().filter(estado__in=['historico', 'suspendido'], fecha_vencimiento__gte=self.desde,
                                              fecha_vencimiento__lte=self.hoy).select_related(None).only('fecha_vencimiento'):
            i = idx.get(_inicio_mes(c.fecha_vencimiento))
            if i is not None:
                bajas[i] -= 1
        nuevos = vacio()
        for cl in self.clientes().filter(created_at__date__gte=self.desde).only('created_at'):
            i = idx.get(_inicio_mes(timezone.localtime(cl.created_at).date()))
            if i is not None:
                nuevos[i] += 1
        t_creados, t_resueltos = vacio(), vacio()
        for t in self.tickets().filter(created_at__date__gte=self.desde).only('created_at'):
            i = idx.get(_inicio_mes(timezone.localtime(t.created_at).date()))
            if i is not None:
                t_creados[i] += 1
        for t in self.tickets().filter(estado__in=['resuelto', 'cerrado'], updated_at__date__gte=self.desde).only('updated_at'):
            i = idx.get(_inicio_mes(timezone.localtime(t.updated_at).date()))
            if i is not None:
                t_resueltos[i] += 1
        # MRR al cierre de cada mes: contrataciones vigentes en esa fecha (inicio <= fin de mes < vencimiento o activas)
        mrr = vacio()
        todas = list(self.contrataciones().exclude(estado='pendiente').filter(fecha_inicio__lte=self.hoy))
        for i, m in enumerate(meses):
            fin = min(_restar_meses(m, -1) - timedelta(days=1), self.hoy)
            mrr[i] = float(sum((c.valor_mensual for c in todas if c.fecha_inicio <= fin and
                                (c.estado == 'activo' or (fin < self.hoy and c.fecha_vencimiento >= fin))), Decimal('0')))
        return {
            'labels': [self._etiqueta(m) for m in meses],
            'facturado': facturado, 'cobrado': cobrado, 'mrr': mrr,
            'altas': altas, 'bajas': bajas, 'nuevos': nuevos,
            'tickets_creados': t_creados, 'tickets_resueltos': t_resueltos,
        }

    # ------------------------------------------------------------------ distribuciones
    def distribuciones(self):
        mrr_servicio = defaultdict(lambda: [Decimal('0'), '#6d6af2'])
        planes = defaultdict(int)
        for c in self.contrataciones().filter(estado='activo', plan__isnull=False):
            s = c.plan.servicio
            mrr_servicio[s.nombre][0] += c.valor_mensual
            mrr_servicio[s.nombre][1] = s.color or '#6d6af2'
            planes[f'{s.nombre} · {c.plan.nombre}'] += 1
        mrr_ord = sorted(mrr_servicio.items(), key=lambda x: -x[1][0])
        planes_ord = sorted(planes.items(), key=lambda x: -x[1])[:10]
        metodos = (self.facturas().filter(estado='pagado', fecha_pago__date__gte=self.desde)
                   .values('metodo_pago').annotate(t=Sum('monto'), n=Count('id')).order_by('-t'))
        nombres_metodo = dict(FacturaCliente.METODO_PAGO_CHOICES)
        estados = (self.facturas().filter(fecha_emision__gte=self.desde).values('estado').annotate(n=Count('id'), t=Sum('monto')))
        hoy = self.hoy
        cartera = {'Al día': 0, 'Vence en 7 días': 0, 'Vencida': 0}
        for f in self.facturas().filter(estado__in=['pendiente', 'vencido']).only('fecha_vencimiento', 'monto'):
            if f.fecha_vencimiento < hoy:
                cartera['Vencida'] += float(f.monto)
            elif f.fecha_vencimiento <= hoy + timedelta(days=7):
                cartera['Vence en 7 días'] += float(f.monto)
            else:
                cartera['Al día'] += float(f.monto)
        return {
            'mrr_servicio': {'labels': [k for k, _ in mrr_ord], 'data': [float(v[0]) for _, v in mrr_ord],
                             'colores': [v[1] for _, v in mrr_ord]},
            'planes': {'labels': [k for k, _ in planes_ord], 'data': [v for _, v in planes_ord]},
            'metodos': {'labels': [nombres_metodo.get(m['metodo_pago'], 'Sin indicar') for m in metodos],
                        'data': [float(m['t'] or 0) for m in metodos]},
            'estados_factura': {e['estado']: {'n': e['n'], 't': float(e['t'] or 0)} for e in estados},
            'cartera': {'labels': list(cartera), 'data': list(cartera.values())},
        }

    def top_clientes(self, n=10):
        filas = (self.facturas().filter(estado='pagado', fecha_pago__date__gte=self.desde)
                 .values('cliente_id', 'cliente__nombre', 'cliente__empresa')
                 .annotate(total=Sum('monto'), facturas=Count('id')).order_by('-total')[:n])
        maximo = float(filas[0]['total']) if filas else 0
        return [{**f, 'nombre': f['cliente__empresa'] or f['cliente__nombre'],
                 'porcentaje': round(float(f['total']) * 100 / maximo) if maximo else 0} for f in filas]

    def tabla_mensual(self, series):
        return [{'mes': series['labels'][i], 'facturado': series['facturado'][i], 'cobrado': series['cobrado'][i],
                 'mrr': series['mrr'][i], 'altas': int(series['altas'][i]), 'bajas': -int(series['bajas'][i]),
                 'nuevos': int(series['nuevos'][i]), 'tickets': int(series['tickets_creados'][i])}
                for i in range(len(series['labels']))]


def servicios_para_filtro():
    return Servicio.objects.filter(activo=True).order_by('nombre')
