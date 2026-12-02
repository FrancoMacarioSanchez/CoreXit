"""
Explorador de bases de datos de los SaaS (solo lectura).

El Hub no se conecta a las bases: le pide los datos a la API CoreX de cada SaaS (`/corex/v1/db/…`), que ya
enmascara contraseñas, tokens y certificados. Cada consulta queda en el log de integración con el usuario,
la tabla y los filtros, pero sin el contenido.
"""
from django.contrib import messages
from django.shortcuts import render

from dashboard.models import Servicio, Tenant
from dashboard.permisos import dev_required
from dashboard.servicios.integracion import IntegracionError, SaaSClient

from .views import _ctx


def _entero(valor):
    try:
        return int(valor)
    except (TypeError, ValueError):
        return None


@dev_required
def bases(request):
    servicios = Servicio.objects.filter(activo=True).order_by('nombre')
    servicio = servicios.filter(pk=_entero(request.GET.get('servicio'))).first()
    tenant = None
    tenants = Tenant.objects.none()
    if servicio:
        tenants = servicio.tenants.exclude(estado='baja').select_related('cliente').order_by('nombre')
        tenant = tenants.filter(pk=_entero(request.GET.get('tenant'))).first()

    tabla = (request.GET.get('tabla') or '').strip().lower()
    params = {k: request.GET.get(k, '') for k in ('q', 'orden', 'pagina')}
    tablas, datos, error = None, None, None

    if servicio and not servicio.tiene_api:
        error = f'{servicio.nombre} no tiene la API CoreX configurada (Panel dev → SaaS → Integración).'
    elif servicio:
        cliente = SaaSClient(servicio, usuario=request.user)
        try:
            if tabla:
                datos = cliente.db_filas(tabla, tenant=tenant, params=params)
            else:
                tablas = cliente.db_tablas(tenant=tenant).get('tablas') or []
        except IntegracionError as e:
            if e.status_code == 404 and not tabla and 'apagada' not in str(e):
                error = (f'{servicio.nombre} todavía no tiene la API de inspección. Actualizá su agente CoreX '
                         f'(endpoints /db/ del contrato).')
            else:
                error = str(e)

    if tablas is not None:
        q = (request.GET.get('buscar') or '').strip().lower()
        if q:
            tablas = [t for t in tablas if q in t['tabla'] or q in (t.get('nombre') or '').lower()]
        apps = {}
        for t in tablas:
            apps.setdefault(t['app'], []).append(t)
        tablas = sorted(apps.items())

    if error:
        messages.error(request, error)

    paginas = []
    if datos:
        columnas = datos.get('columnas') or []
        datos['celdas'] = [[{'valor': fila.get(c['nombre']), 'col': c} for c in columnas] for fila in datos.get('filas') or []]
        actual, total = datos.get('pagina') or 1, datos.get('paginas') or 1
        paginas = sorted({p for p in (1, actual - 2, actual - 1, actual, actual + 1, actual + 2, total) if 1 <= p <= total})

    return render(request, 'devpanel/bases.html', _ctx(
        'bases',
        servicios=servicios, servicio=servicio, tenants=tenants, tenant=tenant,
        tabla=tabla, tablas=tablas, datos=datos, paginas=paginas, params=params,
        buscar=request.GET.get('buscar', ''),
    ))
