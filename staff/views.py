"""Backoffice del equipo CoreX: clientes, contrataciones, facturación, soporte y tareas."""
from datetime import timedelta

from django.contrib import messages
from django.db.models import Count, Q
from django.http import FileResponse, Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.utils.http import url_has_allowed_host_and_scheme

from dashboard.forms import (FacturaEditForm, GenerarBorradoresForm, ItemFormSet, MensajeForm,
                             NotasInternasForm, TareaForm, TicketStaffForm)
from dashboard.models import ClienteProfile, Contratacion, FacturaCliente, ItemFactura, Tenant, Ticket, TicketMensaje
from dashboard.permisos import staff_required
from dashboard.servicios import aprovisionamiento, finanzas, metricas
from dashboard.servicios import facturacion as fact


def _ctx(seccion, **extra):
    return {
        'seccion': seccion,
        'tickets_abiertos_count': Ticket.objects.filter(tipo='soporte', estado='abierto').count(),
        'tareas_abiertas_count': Ticket.objects.filter(tipo='desarrollo', estado__in=['abierto', 'en_proceso']).count(),
        **extra,
    }


@staff_required
def inicio(request):
    hoy = timezone.localdate()
    contrataciones = Contratacion.objects.select_related('plan__servicio', 'cliente')
    mrr = finanzas.mrr(contrataciones)
    cobranza = finanzas.resumen_cobranza()
    from novedades.models import Lectura, Novedad
    novedades = list(Novedad.visibles_para(request.user).select_related('servicio')[:5])
    leidas = set(Lectura.objects.filter(usuario=request.user, novedad__in=novedades).values_list('novedad_id', flat=True))
    for n in novedades:
        n.leida = n.pk in leidas
    return render(request, 'staff/inicio.html', _ctx(
        'inicio',
        novedades_panel=novedades,
        kpis={
            'mrr': mrr, 'arr': mrr * 12,
            'clientes': ClienteProfile.objects.count(),
            'clientes_activos': ClienteProfile.objects.filter(contrataciones__estado='activo').distinct().count(),
            'contrataciones_activas': contrataciones.filter(estado='activo').count(),
            'pendientes_pago': contrataciones.filter(estado='pendiente').count(),
            **cobranza,
        },
        chart_ingresos=finanzas.serie_facturacion(FacturaCliente.objects.all(), meses=12),
        chart_servicios=finanzas.suscripciones_por_servicio(),
        chart_planes=finanzas.suscripciones_por_plan(),
        por_vencer=contrataciones.filter(estado='activo', fecha_vencimiento__lte=hoy + timedelta(days=15))
                                 .order_by('fecha_vencimiento')[:8],
        pendientes=contrataciones.filter(estado='pendiente').order_by('-fecha_inicio')[:8],
        ultimos_tickets=Ticket.objects.filter(tipo='soporte', estado__in=['abierto', 'en_proceso'])
                                      .select_related('cliente')[:6],
        tenants_problema=Tenant.objects.filter(estado__in=['error', 'pendiente', 'aprovisionando'])
                                       .select_related('servicio', 'cliente')[:6],
    ))


@staff_required
def clientes(request):
    q = request.GET.get('q', '').strip()
    filtro = request.GET.get('filtro', '')
    hoy = timezone.localdate()
    qs = (ClienteProfile.objects.select_related('user')
          .annotate(n_activos=Count('contrataciones', filter=Q(contrataciones__estado='activo'), distinct=True),
                    n_vencidas=Count('facturas', filter=Q(facturas__estado__in=['pendiente', 'vencido'],
                                                          facturas__fecha_vencimiento__lt=hoy), distinct=True),
                    n_tickets=Count('tickets', filter=Q(tickets__estado__in=['abierto', 'en_proceso'],
                                                        tickets__tipo='soporte'), distinct=True)))
    if q:
        qs = qs.filter(Q(nombre__icontains=q) | Q(empresa__icontains=q) | Q(cuit_cuil__icontains=q) |
                       Q(email__icontains=q) | Q(user__username__icontains=q))
    if filtro == 'mora':
        qs = qs.filter(n_vencidas__gt=0)
    elif filtro == 'activos':
        qs = qs.filter(n_activos__gt=0)
    elif filtro == 'sin_servicio':
        qs = qs.filter(n_activos=0)
    return render(request, 'staff/clientes.html', _ctx('clientes', clientes=qs.prefetch_related('contrataciones__plan__servicio'),
                                                       q=q, filtro=filtro))


@staff_required
def cliente_detalle(request, cliente_id):
    cliente = get_object_or_404(ClienteProfile.objects.select_related('user'), pk=cliente_id)
    notas_form = NotasInternasForm(instance=cliente)

    if request.method == 'POST':
        accion = request.POST.get('accion')
        if accion == 'notas':
            notas_form = NotasInternasForm(request.POST, instance=cliente)
            if notas_form.is_valid():
                notas_form.save()
                messages.success(request, 'Notas guardadas.')
        elif accion in ('activar', 'suspender', 'finalizar', 'renovar'):
            c = get_object_or_404(Contratacion, pk=request.POST.get('contratacion_id'), cliente=cliente)
            if accion == 'activar':
                aprovisionamiento.activar_contratacion(c)
                messages.success(request, f'{c} activada. Se pidió el alta del sistema.')
            elif accion == 'suspender':
                c.estado = 'suspendido'
                c.save()
                messages.warning(request, f'{c} suspendida.')
            elif accion == 'finalizar':
                c.estado = 'historico'
                c.save()
                messages.info(request, f'{c} finalizada.')
            elif accion == 'renovar':
                dias = 365 if c.frecuencia_pago == 'anual' else 30
                c.fecha_vencimiento = max(c.fecha_vencimiento, timezone.localdate()) + timedelta(days=dias)
                c.save(update_fields=['fecha_vencimiento'])
                messages.success(request, f'Renovada hasta {c.fecha_vencimiento:%d/%m/%Y}.')
        return redirect('staff:cliente', cliente_id=cliente.id)

    contrataciones = list(cliente.contrataciones.select_related('plan__servicio', 'tenant'))
    sistemas = []
    for c in contrataciones:
        t = getattr(c, 'tenant', None)
        sistemas.append({'c': c, 'tenant': t, 'consumo': metricas.consumo(t) if t else []})
    facturas = cliente.facturas.select_related('contratacion__plan__servicio')
    return render(request, 'staff/cliente_detalle.html', _ctx(
        'clientes', cliente=cliente, sistemas=sistemas, facturas=facturas,
        cobranza=finanzas.resumen_cobranza(facturas),
        tickets=cliente.tickets.select_related('contratacion__plan__servicio')[:15],
        notas_form=notas_form,
        mrr_cliente=sum((c.valor_mensual for c in contrataciones if c.estado == 'activo'), 0),
    ))


def _volver(request, default):
    volver = request.POST.get('volver', '')
    if volver and url_has_allowed_host_and_scheme(volver, {request.get_host()}):
        return redirect(volver)
    return redirect(default)


@staff_required
def facturacion(request):
    hoy = timezone.localdate()
    mes_actual = fact.primer_dia(hoy)
    gen_form = GenerarBorradoresForm(request.POST if request.POST.get('accion') == 'generar' else None,
                                     initial={'mes': mes_actual.strftime('%Y-%m')})
    if request.method == 'POST':
        accion = request.POST.get('accion')
        if accion == 'generar' and gen_form.is_valid():
            mes = fact.parsear_mes(gen_form.cleaned_data['mes'])
            creadas = fact.generar_borradores(mes, usuario=request.user,
                                              dias_vencimiento=gen_form.cleaned_data['dias_vencimiento'])
            if creadas:
                messages.success(request, f'{len(creadas)} borradores de {fact.nombre_mes(mes)} creados. Revisalos y emitilos.')
            else:
                messages.info(request, f'No hay nada nuevo para facturar en {fact.nombre_mes(mes)}.')
            return redirect(f"{request.path}?estado=borrador")
        if accion in ('pagada', 'anular', 'emitir'):
            f = get_object_or_404(FacturaCliente, pk=request.POST.get('factura_id'))
            if accion == 'pagada':
                f.estado = 'pagado'
                f.fecha_pago = timezone.now()
                f.metodo_pago = request.POST.get('metodo_pago') or f.metodo_pago or 'transferencia'
                f.save()
                messages.success(request, f'Factura {f.numero_comprobante} marcada como pagada.')
            elif accion == 'emitir':
                _emitir(request, f)
            else:
                f.estado = 'anulado'
                f.save(update_fields=['estado', 'actualizada'])
                messages.info(request, f'Factura {f.numero_comprobante or f.pk} anulada.')
            return _volver(request, 'staff:facturacion')

    filtro = request.GET.get('estado', '')
    qs = FacturaCliente.objects.select_related('cliente', 'contratacion__plan__servicio').prefetch_related('items')
    if filtro == 'borrador':
        qs = qs.filter(estado='borrador')
    elif filtro == 'pendiente':
        qs = qs.filter(estado__in=['pendiente', 'vencido'])
    elif filtro == 'vencido':
        qs = qs.filter(estado__in=['pendiente', 'vencido'], fecha_vencimiento__lt=hoy)
    elif filtro == 'pagado':
        qs = qs.filter(estado='pagado')
    elif filtro == 'anulado':
        qs = qs.filter(estado='anulado')
    q = request.GET.get('q', '').strip()
    if q:
        qs = qs.filter(Q(numero_comprobante__icontains=q) | Q(cliente__nombre__icontains=q) |
                       Q(cliente__empresa__icontains=q) | Q(periodo_facturado__icontains=q))
    ia_mes = fact.consumo_por_tenant(fact.mes_anterior(mes_actual))['totales']
    return render(request, 'staff/facturacion.html', _ctx(
        'facturacion', facturas=qs[:300], filtro=filtro, q=q, gen_form=gen_form,
        cobranza=finanzas.resumen_cobranza(), metodos=FacturaCliente.METODO_PAGO_CHOICES,
        borradores_count=FacturaCliente.objects.filter(estado='borrador').count(),
        ia_mes=ia_mes, ia_mes_nombre=fact.nombre_mes(fact.mes_anterior(mes_actual)),
        preview=fact.previsualizar_borradores(mes_actual) if request.GET.get('previsualizar') else None,
    ))


def _emitir(request, f):
    """Borrador → pendiente (visible en el portal). Exige número de comprobante y monto."""
    f.recalcular()
    faltan = []
    if not f.numero_comprobante:
        faltan.append('el número de comprobante')
    if not f.monto or f.monto <= 0:
        faltan.append('un monto mayor a cero')
    if faltan:
        messages.error(request, f'Para emitir falta {" y ".join(faltan)}.')
        return False
    f.estado = 'pendiente'
    f.save(update_fields=['estado', 'actualizada'])
    messages.success(request, f'Factura {f.numero_comprobante} emitida: ya la ve {f.cliente.nombre_visible} en su portal.')
    return True


@staff_required
def factura_editar(request, factura_id=None):
    """Crear o editar una factura con sus líneas, viendo el consumo de tokens del período."""
    f = get_object_or_404(FacturaCliente.objects.select_related('cliente', 'contratacion__plan__servicio'),
                          pk=factura_id) if factura_id else None
    nueva = f is None
    if nueva:
        hoy = timezone.localdate()
        f = FacturaCliente(estado='borrador', fecha_emision=hoy, fecha_vencimiento=hoy + timedelta(days=10),
                           periodo_facturado=fact.nombre_mes(hoy), monto=0, creada_por=request.user)
        cli = request.GET.get('cliente')
        if cli:
            f.cliente = get_object_or_404(ClienteProfile, pk=cli)
        con = request.GET.get('contratacion')
        if con:
            f.contratacion = get_object_or_404(Contratacion, pk=con)
            f.cliente = f.contratacion.cliente
    solo_lectura = not nueva and not f.editable

    if request.method == 'POST' and not solo_lectura:
        accion = request.POST.get('accion', 'guardar')
        if accion == 'eliminar' and not nueva and f.es_borrador:
            f.delete()
            messages.info(request, 'Borrador eliminado.')
            return redirect('staff:facturacion')
        form = FacturaEditForm(request.POST, request.FILES, instance=f)
        formset = ItemFormSet(request.POST, instance=f, prefix='items')
        if form.is_valid() and formset.is_valid():
            f = form.save(commit=False)
            if nueva:
                f.creada_por = request.user
            f.save()
            formset.save()
            if accion == 'agregar_consumo':
                t = f.tenant
                if not t:
                    messages.error(request, 'La factura no tiene una contratación con tenant: no hay consumo para traer.')
                elif not (f.consumo_desde and f.consumo_hasta):
                    messages.error(request, 'Completá el período de consumo (desde / hasta).')
                elif fact.item_consumo_ia(f, t, f.consumo_desde, f.consumo_hasta):
                    messages.success(request, 'Línea de consumo de IA actualizada con los tokens del período.')
                else:
                    messages.warning(request, 'No hubo consumo de IA en ese período.')
            elif accion == 'agregar_abono' and f.contratacion:
                fact.item_abono(f, f.contratacion, fact.primer_dia(f.fecha_emision), orden=0)
            f.recalcular()
            if accion == 'emitir':
                if _emitir(request, f):
                    return redirect('staff:facturacion')
            elif accion not in ('agregar_consumo',):
                messages.success(request, 'Factura guardada.' if not f.es_borrador else 'Borrador guardado.')
            return redirect('staff:factura_editar', factura_id=f.pk)
        messages.error(request, 'Revisá los datos marcados.')
    else:
        form = FacturaEditForm(instance=f)
        formset = ItemFormSet(instance=f if not nueva else FacturaCliente(), prefix='items')

    consumo = None
    t = f.tenant if f.contratacion_id else None
    if t:
        if f.consumo_desde and f.consumo_hasta:
            desde, hasta = f.consumo_desde, f.consumo_hasta
        else:
            desde, hasta = fact.rango_mes(fact.mes_anterior(fact.primer_dia(f.fecha_emision)))
        consumo = {'tenant': t, 'desde': desde, 'hasta': hasta, **fact.consumo_ia(t, desde, hasta)}
    items = list(f.items.all()) if f.pk else []
    costo = sum((i.costo or 0 for i in items), 0)
    return render(request, 'staff/factura_editar.html', _ctx(
        'facturacion', f=f, nueva=nueva, form=form, formset=formset, consumo=consumo, solo_lectura=solo_lectura,
        items=items, costo_total=costo, margen=(f.monto or 0) - costo,
        tipos_item=ItemFactura.TIPOS,
    ))


@staff_required
def consumo_ia(request):
    """Tokens de IA consumidos por cada tenant en el mes: lo que se factura, lo que cuesta y si ya se facturó."""
    mes = fact.parsear_mes(request.GET.get('mes'), default=fact.mes_anterior(fact.primer_dia()))
    if request.method == 'POST' and request.POST.get('accion') == 'facturar':
        t = get_object_or_404(Tenant.objects.select_related('contratacion', 'cliente', 'servicio'),
                              pk=request.POST.get('tenant_id'))
        if not t.cliente:
            messages.error(request, 'El tenant no está vinculado a un cliente del Hub.')
            return redirect(f"{request.path}?mes={mes:%Y-%m}")
        desde, hasta = fact.rango_mes(mes)
        # Si ya hay un borrador abierto para esa contratación, la línea se suma ahí
        f = (FacturaCliente.objects.filter(estado='borrador', cliente=t.cliente, contratacion=t.contratacion)
             .order_by('-id').first())
        if f is None:
            hoy = timezone.localdate()
            f = FacturaCliente.objects.create(
                cliente=t.cliente, contratacion=t.contratacion, estado='borrador', creada_por=request.user,
                tipo_comprobante=fact._tipo_habitual(t.cliente), periodo_facturado=f'Consumo {fact.nombre_mes(mes)}',
                fecha_emision=hoy, fecha_vencimiento=hoy + timedelta(days=10), monto=0)
        f.consumo_desde, f.consumo_hasta = desde, hasta
        f.save(update_fields=['consumo_desde', 'consumo_hasta', 'actualizada'])
        fact.item_consumo_ia(f, t, desde, hasta)
        f.recalcular()
        messages.success(request, f'Consumo de {t.nombre} agregado al borrador.')
        return redirect('staff:factura_editar', factura_id=f.pk)
    datos = fact.consumo_por_tenant(mes)
    return render(request, 'staff/consumo_ia.html', _ctx(
        'consumo_ia', datos=datos, t=datos['totales'], mes=mes, meses=fact.ultimos_meses(12),
        chart=fact.serie_consumo(6), mes_nombre=fact.nombre_mes(mes),
    ))


@staff_required
def factura_pdf(request, factura_id):
    f = get_object_or_404(FacturaCliente, pk=factura_id)
    if not f.archivo_pdf:
        raise Http404
    return FileResponse(f.archivo_pdf.open('rb'), filename=f'factura-{f.numero_comprobante}.pdf')


@staff_required
def soporte(request):
    estado = request.GET.get('estado', 'activos')
    qs = Ticket.objects.filter(tipo='soporte').select_related('cliente', 'contratacion__plan__servicio', 'asignado_a') \
        .annotate(n_mensajes=Count('mensajes'))
    if estado == 'activos':
        qs = qs.filter(estado__in=['abierto', 'en_proceso'])
    elif estado in dict(Ticket.ESTADOS):
        qs = qs.filter(estado=estado)
    if request.GET.get('mios'):
        qs = qs.filter(asignado_a=request.user)
    return render(request, 'staff/soporte.html', _ctx('soporte', tickets=qs, estado=estado, estados=Ticket.ESTADOS))


@staff_required
def ticket(request, ticket_id):
    t = get_object_or_404(Ticket.objects.select_related('cliente', 'contratacion__plan__servicio', 'tenant__servicio'),
                          pk=ticket_id)
    form = MensajeForm(request.POST or None)
    gestion = TicketStaffForm(request.POST or None, instance=t, prefix='g')
    if request.method == 'POST':
        if request.POST.get('accion') == 'gestion':
            if gestion.is_valid():
                gestion.save()
                messages.success(request, 'Ticket actualizado.')
        elif form.is_valid():
            interno = bool(request.POST.get('interno'))
            TicketMensaje.objects.create(ticket=t, autor=request.user, mensaje=form.cleaned_data['mensaje'], interno=interno)
            if not interno and t.estado == 'abierto':
                t.estado = 'en_proceso'
            if not t.asignado_a:
                t.asignado_a = request.user
            t.save()
        return redirect('staff:ticket', ticket_id=t.id)
    return render(request, 'staff/ticket.html', _ctx(
        'tareas' if t.tipo == 'desarrollo' else 'soporte',
        ticket=t, form=form, gestion=gestion, mensajes=t.mensajes.select_related('autor'),
    ))


@staff_required
def tareas(request):
    form = TareaForm(request.POST or None, initial={'asignado_a': request.user})
    if request.method == 'POST':
        if request.POST.get('accion') == 'mover':
            t = get_object_or_404(Ticket, pk=request.POST.get('ticket_id'), tipo='desarrollo')
            if request.POST.get('estado') in dict(Ticket.ESTADOS):
                t.estado = request.POST['estado']
                t.save(update_fields=['estado', 'updated_at'])
            return redirect('staff:tareas')
        if form.is_valid():
            t = form.save(commit=False)
            t.tipo = 'desarrollo'
            t.save()
            messages.success(request, 'Tarea creada.')
            return redirect('staff:tareas')
    qs = Ticket.objects.filter(tipo='desarrollo').select_related('cliente', 'asignado_a', 'tenant__servicio')
    if request.GET.get('mias'):
        qs = qs.filter(asignado_a=request.user)
    columnas = [
        ('abierto', 'Pendiente', qs.filter(estado='abierto')),
        ('en_proceso', 'En desarrollo', qs.filter(estado='en_proceso')),
        ('resuelto', 'Hecho (últimas)', qs.filter(estado__in=['resuelto', 'cerrado']).order_by('-updated_at')[:15]),
    ]
    return render(request, 'staff/tareas.html', _ctx('tareas', columnas=columnas, form=form))


@staff_required
def reportes(request):
    """Reportes con gráficos: ingresos, suscripciones, clientes y soporte (con exportación CSV)."""
    import csv

    from django.http import HttpResponse

    from dashboard.servicios.reportes import PERIODOS, Reporte, servicios_para_filtro

    periodo = request.GET.get('periodo') if request.GET.get('periodo') in PERIODOS else '12'
    servicios = servicios_para_filtro()
    servicio = servicios.filter(pk=request.GET.get('servicio') or 0).first() if (request.GET.get('servicio') or '').isdigit() else None
    rep = Reporte(int(periodo), servicio)
    series = rep.series()
    tabla = rep.tabla_mensual(series)

    if request.GET.get('formato') == 'csv':
        resp = HttpResponse(content_type='text/csv; charset=utf-8')
        nombre = f'reporte-corex-{periodo}m{"-" + servicio.slug if servicio else ""}.csv'
        resp['Content-Disposition'] = f'attachment; filename="{nombre}"'
        resp.write('﻿')
        w = csv.writer(resp, delimiter=';')
        w.writerow(['Mes', 'Facturado', 'Cobrado', 'MRR al cierre', 'Altas', 'Bajas', 'Clientes nuevos', 'Tickets'])
        for f in tabla:
            w.writerow([f['mes'], f"{f['facturado']:.2f}".replace('.', ','), f"{f['cobrado']:.2f}".replace('.', ','),
                        f"{f['mrr']:.2f}".replace('.', ','), f['altas'], f['bajas'], f['nuevos'], f['tickets']])
        return resp

    return render(request, 'staff/reportes.html', _ctx(
        'reportes', periodo=periodo, periodos=PERIODOS, servicios=servicios, servicio=servicio,
        kpis=rep.kpis(), series=series, dist=rep.distribuciones(), top=rep.top_clientes(), tabla=tabla,
        desde=rep.desde, hasta=rep.hasta,
    ))
