"""
Gestión global de tenants (las bases de datos de cada cliente en cada SaaS).

* Listado de todos los tenants de todos los SaaS con filtros, tamaño de base y último sync.
* Acciones masivas: sincronizar métricas, suspender, reactivar, reenviar plan, dar de baja.
* Conciliación Hub ⇄ SaaS: qué existe de un solo lado y qué estados no coinciden.
"""
from datetime import timedelta

from django.contrib import messages
from django.db.models import Count, Q
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone

from dashboard.models import MetricaTenant, Servicio, Tenant
from dashboard.permisos import dev_required
from dashboard.servicios import aprovisionamiento, metricas
from dashboard.servicios.integracion import IntegracionError, SaaSClient

from .views import _ctx, _importar_tenants

ACCIONES = {
    'sync': 'Sincronizar métricas (7 días)',
    'suspender': 'Suspender',
    'reactivar': 'Reactivar',
    'plan': 'Reenviar plan y límites',
    'baja': 'Dar de baja (suspende en el SaaS)',
}


def _ultimas_metricas(tenant_ids):
    """{tenant_id: (fecha, datos)} con el último snapshot de cada tenant."""
    out = {}
    desde = timezone.localdate() - timedelta(days=45)
    for m in (MetricaTenant.objects.filter(tenant_id__in=tenant_ids, fecha__gte=desde).order_by('tenant_id', '-fecha')
              .only('tenant_id', 'fecha', 'datos')):
        out.setdefault(m.tenant_id, (m.fecha, m.datos))
    return out


@dev_required
def tenants(request):
    if request.method == 'POST':
        return _acciones(request)

    qs = Tenant.objects.select_related('servicio', 'cliente', 'contratacion__plan').order_by('servicio__nombre', 'nombre')
    servicio_id = request.GET.get('servicio', '')
    estado = request.GET.get('estado', '')
    problema = request.GET.get('problema', '')
    q = request.GET.get('q', '').strip()
    hace_un_dia = timezone.now() - timedelta(hours=26)
    if servicio_id:
        qs = qs.filter(servicio_id=servicio_id)
    if estado:
        qs = qs.filter(estado=estado)
    else:
        qs = qs.exclude(estado='baja') if not request.GET.get('con_bajas') else qs
    if q:
        qs = qs.filter(Q(nombre__icontains=q) | Q(schema_name__icontains=q) | Q(dominio__icontains=q) |
                       Q(cliente__nombre__icontains=q) | Q(cliente__empresa__icontains=q))
    if problema == 'error':
        qs = qs.filter(Q(estado='error') | ~Q(ultimo_error=''))
    elif problema == 'sin_sync':
        qs = qs.filter(estado='activo').filter(Q(ultimo_sync__isnull=True) | Q(ultimo_sync__lt=hace_un_dia))
    elif problema == 'sin_cliente':
        qs = qs.filter(cliente__isnull=True)

    lista = list(qs[:500])
    ultimas = _ultimas_metricas([t.pk for t in lista])
    filas = []
    for t in lista:
        fecha, datos = ultimas.get(t.pk, (None, {}))
        filas.append({'t': t, 'db_mb': datos.get('db_mb'), 'ultima_metrica': fecha,
                      'atrasado': t.estado == 'activo' and (not t.ultimo_sync or t.ultimo_sync < hace_un_dia)})

    todos = Tenant.objects.all()
    resumen = dict(todos.values_list('estado').annotate(n=Count('id')))
    ids_activos = list(todos.exclude(estado='baja').values_list('id', flat=True))
    db_total = sum((d.get('db_mb') or 0) for _, d in _ultimas_metricas(ids_activos).values())
    return render(request, 'devpanel/tenants.html', _ctx(
        'tenants', filas=filas, servicios=Servicio.objects.filter(activo=True), estados=Tenant.ESTADOS,
        servicio_id=servicio_id, estado=estado, problema=problema, q=q, acciones=ACCIONES,
        kpis={
            'total': len(ids_activos), 'activos': resumen.get('activo', 0), 'suspendidos': resumen.get('suspendido', 0),
            'error': todos.filter(Q(estado='error') | ~Q(ultimo_error='')).exclude(estado='baja').count(),
            'sin_sync': todos.filter(estado='activo').filter(Q(ultimo_sync__isnull=True) | Q(ultimo_sync__lt=hace_un_dia)).count(),
            'sin_cliente': todos.filter(cliente__isnull=True).exclude(estado='baja').count(),
            'db_mb': db_total,
        },
    ))


def _acciones(request):
    accion = request.POST.get('accion')
    volver = request.POST.get('volver') or 'devpanel:tenants'

    if accion == 'importar_todos':
        for s in Servicio.objects.filter(activo=True):
            if not s.tiene_api:
                continue
            try:
                creados, existentes = _importar_tenants(s, SaaSClient(s, usuario=request.user).listar_tenants())
                messages.success(request, f'{s.nombre}: {creados} nuevos, {existentes} ya estaban.')
            except IntegracionError as e:
                messages.error(request, f'{s.nombre}: {e}')
        return redirect('devpanel:tenants')

    ids = [int(i) for i in request.POST.getlist('ids') if str(i).isdigit()]
    if accion not in ACCIONES or not ids:
        messages.warning(request, 'Elegí al menos un tenant y una acción.')
        return redirect(volver if volver.startswith('/') else 'devpanel:tenants')
    ok, errores = 0, []
    motivo = request.POST.get('motivo', '').strip() or 'Desde la gestión de tenants del Hub'
    for t in Tenant.objects.filter(pk__in=ids).select_related('servicio', 'contratacion__plan'):
        try:
            if accion == 'sync':
                metricas.sincronizar_tenant(t, dias=7, usuario=request.user)
            elif accion == 'suspender':
                aprovisionamiento.suspender(t, usuario=request.user, motivo=motivo)
            elif accion == 'reactivar':
                aprovisionamiento.reactivar(t, usuario=request.user)
            elif accion == 'plan':
                SaaSClient(t.servicio, usuario=request.user).actualizar_plan(t)
            elif accion == 'baja':
                if t.estado == 'activo' and t.servicio.tiene_api:
                    aprovisionamiento.suspender(t, usuario=request.user, motivo=f'Baja: {motivo}')
                t.estado = 'baja'
                t.save(update_fields=['estado', 'actualizado'])
            ok += 1
        except IntegracionError as e:
            t.ultimo_error = str(e)
            t.save(update_fields=['ultimo_error', 'actualizado'])
            errores.append(f'{t.schema_name}: {e}')
    if ok:
        messages.success(request, f'{ACCIONES[accion]}: {ok} tenant(s) OK.')
    for e in errores[:8]:
        messages.error(request, e)
    return redirect(volver if volver.startswith('/') else 'devpanel:tenants')


@dev_required
def conciliar(request):
    """Compara los tenants del Hub con los que informa cada SaaS (GET tenants/)."""
    if request.method == 'POST':
        t_accion = request.POST.get('accion')
        s = get_object_or_404(Servicio, pk=request.POST.get('servicio_id'))
        schema = request.POST.get('schema', '')
        if t_accion == 'importar':
            try:
                lista = [x for x in SaaSClient(s, usuario=request.user).listar_tenants() if x.get('schema_name') == schema]
                creados, _ = _importar_tenants(s, lista)
                messages.success(request, f'{schema} importado.' if creados else f'{schema} ya estaba en el Hub.')
            except IntegracionError as e:
                messages.error(request, str(e))
        elif t_accion in ('estado_saas', 'estado_hub'):
            t = get_object_or_404(Tenant, servicio=s, schema_name=schema)
            try:
                if t_accion == 'estado_saas':
                    t.estado = request.POST.get('estado_saas')
                    t.ultimo_error = ''
                    t.save(update_fields=['estado', 'ultimo_error', 'actualizado'])
                    messages.success(request, f'{schema}: el Hub ahora dice «{t.get_estado_display()}».')
                elif t.estado == 'suspendido':
                    aprovisionamiento.suspender(t, usuario=request.user, motivo='Conciliación con el Hub')
                    messages.success(request, f'{schema}: suspendido en el SaaS.')
                elif t.estado == 'activo':
                    aprovisionamiento.reactivar(t, usuario=request.user)
                    messages.success(request, f'{schema}: reactivado en el SaaS.')
            except IntegracionError as e:
                messages.error(request, str(e))
        elif t_accion == 'baja_hub':
            Tenant.objects.filter(servicio=s, schema_name=schema).update(estado='baja', actualizado=timezone.now())
            messages.info(request, f'{schema} marcado como baja en el Hub.')
        return redirect('devpanel:conciliar')

    reportes = []
    for s in Servicio.objects.filter(activo=True):
        rep = {'s': s, 'error': '', 'solo_saas': [], 'solo_hub': [], 'distinto': [], 'ok': 0}
        if not s.tiene_api:
            rep['error'] = 'Sin API configurada'
            reportes.append(rep)
            continue
        try:
            remotos = {str(x.get('schema_name')): x for x in SaaSClient(s, usuario=request.user).listar_tenants()
                       if x.get('schema_name') and x.get('schema_name') != 'public'}
        except IntegracionError as e:
            rep['error'] = str(e)
            reportes.append(rep)
            continue
        locales = {t.schema_name: t for t in s.tenants.select_related('cliente')}
        for schema, r in sorted(remotos.items()):
            t = locales.get(schema)
            if not t:
                rep['solo_saas'].append(r)
            elif t.estado == 'baja' and r.get('estado') != 'baja':
                rep['distinto'].append({'t': t, 'r': r, 'campo': 'estado'})
            elif r.get('estado') and r.get('estado') != t.estado and t.estado not in ('pendiente', 'aprovisionando'):
                rep['distinto'].append({'t': t, 'r': r, 'campo': 'estado'})
            elif r.get('dominio') and t.dominio and r['dominio'].split(':')[0] != t.dominio.split(':')[0]:
                rep['distinto'].append({'t': t, 'r': r, 'campo': 'dominio'})
            else:
                rep['ok'] += 1
        rep['solo_hub'] = [t for schema, t in sorted(locales.items())
                           if schema not in remotos and t.estado not in ('baja', 'pendiente', 'error')]
        reportes.append(rep)
    return render(request, 'devpanel/conciliar.html', _ctx('conciliar', reportes=reportes, estados=dict(Tenant.ESTADOS)))
