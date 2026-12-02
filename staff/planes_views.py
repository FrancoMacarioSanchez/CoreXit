"""Staff → Planes: precios, aumentos programados, links de Mercado Pago y límites de cada plan."""
from decimal import Decimal, InvalidOperation

from django.contrib import messages
from django.db.models import Count, Q
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone

from dashboard.forms import CambioPrecioForm, PlanForm
from dashboard.models import CambioPrecio, PlanServicio, Servicio
from dashboard.permisos import staff_required
from dashboard.servicios import precios

from .views import _ctx


@staff_required
def planes(request):
    aplicados = precios.aplicar_vencidos()
    if aplicados:
        messages.info(request, f'Se aplicaron {aplicados} aumento(s) programado(s) que ya estaban vigentes.')

    servicio_id = request.GET.get('servicio', '')
    ver_inactivos = request.GET.get('inactivos') == '1'
    qs = (PlanServicio.objects.select_related('servicio')
          .annotate(activas=Count('contratacion', filter=Q(contratacion__estado='activo')),
                    pendientes=Count('contratacion', filter=Q(contratacion__estado='pendiente'))))
    if servicio_id:
        qs = qs.filter(servicio_id=servicio_id)
    if not ver_inactivos:
        qs = qs.filter(activo=True)
    programados = {c.plan_id: c for c in CambioPrecio.objects.filter(estado='programado')}

    grupos = {}
    for p in qs:
        p.programado = programados.get(p.pk)
        p.mrr = (p.precio_mensual or Decimal('0')) * p.activas  # aproximado: no prorratea las anuales
        p.sin_link = not (p.link_mercadopago_mensual or p.link_mercadopago_anual) and (p.precio_mensual or p.precio_anual)
        grupos.setdefault(p.servicio, []).append(p)

    return render(request, 'staff/planes.html', _ctx(
        'planes',
        grupos=sorted(grupos.items(), key=lambda kv: kv[0].nombre),
        servicios=Servicio.objects.filter(activo=True), servicio_id=servicio_id, ver_inactivos=ver_inactivos,
        proximos=CambioPrecio.objects.filter(estado='programado').select_related('plan__servicio').order_by('vigencia'),
    ))


@staff_required
def plan_nuevo(request):
    form = PlanForm(request.POST or None, nuevo=True, initial={'servicio': request.GET.get('servicio')})
    if request.method == 'POST' and form.is_valid():
        plan = form.save()
        messages.success(request, f'Plan «{plan}» creado. Cargá sus límites y los links de Mercado Pago.')
        return redirect('staff:plan', plan.pk)
    return render(request, 'staff/plan_nuevo.html', _ctx('planes', form=form))


def _limites_del_post(request, metricas):
    valores, errores = {}, []
    for m in metricas:
        crudo = (request.POST.get(f'limite_{m.pk}') or '').strip().replace(',', '.')
        if crudo == '':
            valores[m.pk] = None
            continue
        try:
            v = Decimal(crudo)
            if v < 0:
                raise InvalidOperation
            valores[m.pk] = v
        except InvalidOperation:
            errores.append(m.nombre)
    return valores, errores


@staff_required
def plan(request, plan_id):
    p = get_object_or_404(PlanServicio.objects.select_related('servicio'), pk=plan_id)
    precios.aplicar_vencidos()
    p.refresh_from_db()
    metricas = list(p.servicio.metricas_definidas.all())
    accion = request.POST.get('accion')

    form = PlanForm(instance=p)
    precio_form = CambioPrecioForm(initial={'precio_mensual': p.precio_mensual, 'precio_anual': p.precio_anual,
                                            'vigencia': timezone.localdate(), 'avisar': True})

    if request.method == 'POST' and accion == 'datos':
        form = PlanForm(request.POST, instance=p)
        if form.is_valid():
            form.save()
            messages.success(request, 'Datos del plan guardados.')
            return redirect('staff:plan', p.pk)

    elif request.method == 'POST' and accion == 'precio':
        precio_form = CambioPrecioForm(request.POST)
        if precio_form.is_valid():
            d = precio_form.cleaned_data
            if d['precio_mensual'] == p.precio_mensual and d['precio_anual'] == p.precio_anual:
                messages.info(request, 'Los precios son iguales a los actuales: no se registró ningún cambio.')
                return redirect('staff:plan', p.pk)
            cambio = precios.cambiar(p, d['precio_mensual'], d['precio_anual'], vigencia=d['vigencia'],
                                     motivo=d['motivo'], avisar=d['avisar'], usuario=request.user)
            n = precios.contrataciones_del_plan(p).count()
            cuando = 'desde hoy' if cambio.estado == 'aplicado' else f'desde el {cambio.vigencia:%d/%m/%Y}'
            aviso = f' Se avisa a {n} cliente(s).' if d['avisar'] and n else ''
            messages.success(request, f'Nuevo precio {cuando}.{aviso}')
            if p.link_mercadopago_mensual or p.link_mercadopago_anual:
                messages.warning(request, 'Acordate de actualizar el monto en Mercado Pago (o pegar los links nuevos): '
                                          'los links de suscripción no cambian solos.')
            return redirect('staff:plan', p.pk)

    elif request.method == 'POST' and accion == 'cancelar_cambio':
        cambio = get_object_or_404(CambioPrecio, pk=request.POST.get('cambio_id'), plan=p)
        precios.cancelar(cambio)
        messages.success(request, 'Aumento programado cancelado. Los clientes que ya fueron avisados no reciben otro aviso.')
        return redirect('staff:plan', p.pk)

    elif request.method == 'POST' and accion == 'limites':
        valores, errores = _limites_del_post(request, metricas)
        if errores:
            messages.error(request, 'Revisá los límites de: ' + ', '.join(errores))
        else:
            if precios.guardar_limites(p, valores):
                n = precios.enviar_limites_a_tenants(p, usuario=request.user) if request.POST.get('enviar') else 0
                messages.success(request, 'Límites guardados.' + (f' Se están enviando a {n} tenant(s).' if n else ''))
            else:
                messages.info(request, 'No cambió ningún límite.')
            return redirect('staff:plan', p.pk)

    limites = {l.metrica_id: l.limite for l in p.limites.all()}
    contrataciones = precios.contrataciones_del_plan(p).order_by('cliente__empresa', 'cliente__nombre')
    return render(request, 'staff/plan.html', _ctx(
        'planes', p=p, form=form, precio_form=precio_form,
        metricas=[(m, limites.get(m.pk)) for m in metricas],
        programado=p.cambios_precio.filter(estado='programado').first(),
        historial=p.cambios_precio.exclude(estado='programado').select_related('creado_por')[:30],
        contrataciones=contrataciones[:50], total_contrataciones=contrataciones.count(),
    ))
