"""
Explorador de bases de datos de los SaaS.

El Hub no se conecta a las bases: le pide los datos a la API CoreX de cada SaaS (`/corex/v1/db/…`), que ya
enmascara contraseñas, tokens y certificados. Cada consulta queda en el log de integración con el usuario,
la tabla y los filtros, pero sin el contenido.

Edición: solo superusuarios, y solo en los SaaS con COREX_DB_EDITABLE = True. Siempre en dos pasos (revisar y
confirmar); borrar muestra antes qué arrastra en cascada y pide escribir el id. Cada cambio queda en CambioBase
con los valores anteriores.
"""
import json
from urllib.parse import urlencode

from django.contrib import messages
from django.core.cache import cache
from django.shortcuts import redirect, render
from django.urls import reverse

from dashboard.models import CambioBase, Servicio, Tenant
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
        clave_cache = f'devpanel:dbtablas:{servicio.pk}:{tenant.pk if tenant else 0}'
        try:
            if tabla:
                datos = cliente.db_filas(tabla, tenant=tenant, params=params)
                # La lista de tablas del panel izquierdo: de la caché, o se pide (si falla, no importa)
                tablas = cache.get(clave_cache)
                if tablas is None:
                    try:
                        tablas = cliente.db_tablas(tenant=tenant).get('tablas') or []
                        cache.set(clave_cache, tablas, 120)
                    except IntegracionError:
                        tablas = []
            else:
                tablas = cliente.db_tablas(tenant=tenant).get('tablas') or []
                cache.set(clave_cache, tablas, 120)
        except IntegracionError as e:
            if e.status_code == 404 and not tabla and 'apagada' not in str(e):
                error = (f'{servicio.nombre} todavía no tiene la API de inspección. Actualizá su agente CoreX '
                         f'(endpoints /db/ del contrato).')
            else:
                error = str(e)

    total_tablas = len(tablas or [])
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
        buscar=request.GET.get('buscar', ''), total_tablas=total_tablas,
        puede_editar=request.user.is_superuser and bool(datos and datos.get('editable')),
        cambios=(CambioBase.objects.filter(servicio=servicio).select_related('usuario', 'tenant')[:15]
                 if servicio and request.user.is_superuser else []),
    ))


# ===================================================================== edición (solo superusuarios)
def _contexto_fila(request):
    """(servicio, tenant, tabla, pk) desde GET o POST. Error si el SaaS no sirve."""
    fuente = request.POST if request.method == 'POST' else request.GET
    servicio = Servicio.objects.filter(activo=True, pk=_entero(fuente.get('servicio'))).first()
    tenant = servicio.tenants.filter(pk=_entero(fuente.get('tenant'))).first() if servicio else None
    tabla = (fuente.get('tabla') or '').strip().lower()
    pk = (fuente.get('pk') or '').strip() or None
    return servicio, tenant, tabla, pk


def _url_tabla(servicio, tenant, tabla, **extra):
    q = {'servicio': servicio.id, **({'tenant': tenant.id} if tenant else {}), **({'tabla': tabla} if tabla else {}), **extra}
    return reverse('devpanel:bases') + '?' + urlencode(q)


def _texto(valor):
    """Valor del SaaS -> texto del formulario (None = vacío)."""
    if valor is None:
        return ''
    if valor is True:
        return 'true'
    if valor is False:
        return 'false'
    return str(valor)


def _desde_form(col, crudo):
    """Texto del formulario -> valor para la API (vacío en un campo que admite nulo = None)."""
    if col['tipo'] == 'BooleanField' or col['tipo'] == 'NullBooleanField':
        return None if crudo == '' else crudo == 'true'
    if crudo == '' and col.get('nulo'):
        return None
    return crudo


def _campos(columnas, valores=None):
    """Columnas preparadas para el template, con el valor actual como texto y el widget a usar."""
    out = []
    for c in columnas:
        t = c['tipo']
        if c.get('opciones'):
            widget = 'select'
        elif t in ('BooleanField', 'NullBooleanField'):
            widget = 'bool'
        elif t in ('TextField', 'JSONField'):
            widget = 'textarea'
        elif t == 'DateField':
            widget = 'date'
        elif t in ('IntegerField', 'BigIntegerField', 'SmallIntegerField', 'PositiveIntegerField',
                   'PositiveSmallIntegerField', 'PositiveBigIntegerField', 'DecimalField', 'FloatField', 'ForeignKey',
                   'OneToOneField'):
            widget = 'number'
        else:
            widget = 'text'
        out.append({**c, 'widget': widget, 'valor': _texto((valores or {}).get(c['nombre']))})
    return out


def _cambios_del_form(request, columnas, valores=None):
    """{campo: valor nuevo} solo con lo que cambió respecto de `valores` (o lo cargado, al crear)."""
    cambios = {}
    for c in columnas:
        if not c.get('editable'):
            continue
        clave = f'campo_{c["nombre"]}'
        if clave not in request.POST:
            continue
        crudo = request.POST.get(clave, '')
        if valores is None:  # crear: se mandan solo los campos completados
            if crudo != '':
                cambios[c['nombre']] = _desde_form(c, crudo)
        elif crudo != _texto(valores.get(c['nombre'])):
            cambios[c['nombre']] = _desde_form(c, crudo)
    return cambios


def _errores_saas(e):
    campos = (e.respuesta or {}).get('campos') if isinstance(e.respuesta, dict) else None
    return campos or {}


def _solo_superusuario(request):
    if not request.user.is_superuser:
        messages.warning(request, 'Modificar bases de los SaaS es solo para superusuarios.')
        return True
    return False


@dev_required
def bases_fila(request):
    """Ver una fila y, si se puede, editarla (revisar → confirmar)."""
    servicio, tenant, tabla, pk = _contexto_fila(request)
    if not (servicio and tabla and pk):
        return redirect('devpanel:bases')
    cliente = SaaSClient(servicio, usuario=request.user)
    volver = _url_tabla(servicio, tenant, tabla)
    try:
        fila = cliente.db_fila(tabla, pk, tenant=tenant)
    except IntegracionError as e:
        messages.error(request, str(e))
        return redirect(volver)

    columnas = fila.get('columnas') or []
    puede = request.user.is_superuser and fila.get('editable')
    errores, revisar = {}, None
    paso = request.POST.get('paso')

    if request.method == 'POST':
        if _solo_superusuario(request) or not fila.get('editable'):
            return redirect(volver)
        if paso == 'confirmar':
            try:
                cambios = json.loads(request.POST.get('cambios') or '{}')
                resp = cliente.db_escribir(tabla, {'valores': cambios}, tenant=tenant, pk=pk)
            except (ValueError, IntegracionError) as e:
                messages.error(request, str(e))
                errores = _errores_saas(e) if isinstance(e, IntegracionError) else {}
            else:
                if resp.get('cambios'):
                    CambioBase.objects.create(usuario=request.user, servicio=servicio, tenant=tenant, tabla=tabla,
                                              pk_fila=str(pk), accion='editar', cambios=resp['cambios'])
                    messages.success(request, f'Fila #{pk} actualizada ({len(resp["cambios"])} campo/s).')
                else:
                    messages.info(request, 'No había nada para cambiar.')
                return redirect(volver + '&' + urlencode({'q': pk}))
        else:  # revisar
            cambios = _cambios_del_form(request, columnas, fila.get('valores'))
            if not cambios:
                messages.info(request, 'No cambiaste ningún campo.')
            else:
                revisar = {
                    'cambios_json': json.dumps(cambios),
                    'lista': [{'campo': k, 'antes': _texto(fila['valores'].get(k)), 'despues': _texto(v)}
                              for k, v in cambios.items()],
                }

    return render(request, 'devpanel/bases_fila.html', _ctx(
        'bases', modo='editar', servicio=servicio, tenant=tenant, tabla=tabla, pk=pk, fila=fila,
        campos=_campos(columnas, fila.get('valores')), puede=puede, errores=errores, error_general=errores.get('__all__'), revisar=revisar, volver=volver,
    ))


@dev_required
def bases_nueva(request):
    """Crear una fila (revisar → confirmar)."""
    servicio, tenant, tabla, _ = _contexto_fila(request)
    if not (servicio and tabla):
        return redirect('devpanel:bases')
    volver = _url_tabla(servicio, tenant, tabla)
    if _solo_superusuario(request):
        return redirect(volver)
    cliente = SaaSClient(servicio, usuario=request.user)
    try:
        meta = cliente.db_filas(tabla, tenant=tenant, params={'por_pagina': 1})
    except IntegracionError as e:
        messages.error(request, str(e))
        return redirect(volver)
    if not meta.get('editable'):
        messages.warning(request, f'{servicio.nombre} no tiene habilitada la edición (COREX_DB_EDITABLE).')
        return redirect(volver)

    columnas = meta.get('columnas') or []
    errores, revisar = {}, None
    valores_form = {c['nombre']: request.POST.get(f'campo_{c["nombre"]}', '') for c in columnas} if request.method == 'POST' else {}
    if request.method == 'POST':
        if request.POST.get('paso') == 'confirmar':
            try:
                valores = json.loads(request.POST.get('cambios') or '{}')
                resp = cliente.db_escribir(tabla, {'valores': valores}, tenant=tenant)
            except (ValueError, IntegracionError) as e:
                messages.error(request, str(e))
                errores = _errores_saas(e) if isinstance(e, IntegracionError) else {}
            else:
                CambioBase.objects.create(usuario=request.user, servicio=servicio, tenant=tenant, tabla=tabla,
                                          pk_fila=str(resp.get('pk')), accion='crear', despues=resp.get('despues') or {})
                messages.success(request, f'Fila #{resp.get("pk")} creada.')
                return redirect(volver + '&' + urlencode({'q': resp.get('pk')}))
        else:
            valores = _cambios_del_form(request, columnas)
            revisar = {'cambios_json': json.dumps(valores),
                       'lista': [{'campo': k, 'antes': '', 'despues': _texto(v)} for k, v in valores.items()]}

    campos = _campos(columnas)
    for c in campos:
        if c['nombre'] in valores_form:
            c['valor'] = valores_form[c['nombre']]
    return render(request, 'devpanel/bases_fila.html', _ctx(
        'bases', modo='crear', servicio=servicio, tenant=tenant, tabla=tabla, pk=None, fila=meta,
        campos=campos, puede=True, errores=errores, error_general=errores.get('__all__'), revisar=revisar, volver=volver,
    ))


@dev_required
def bases_borrar(request):
    """Vista previa de lo que se borra en cascada y confirmación escribiendo el id."""
    servicio, tenant, tabla, pk = _contexto_fila(request)
    if not (servicio and tabla and pk):
        return redirect('devpanel:bases')
    volver = _url_tabla(servicio, tenant, tabla)
    if _solo_superusuario(request):
        return redirect(volver)
    cliente = SaaSClient(servicio, usuario=request.user)

    if request.method == 'POST':
        if request.POST.get('confirmacion', '').strip() != str(pk):
            messages.error(request, 'Para borrar tenés que escribir el id exacto de la fila.')
        else:
            try:
                resp = cliente.db_escribir(tabla, {'accion': 'borrar', 'confirmar': True}, tenant=tenant, pk=pk)
            except IntegracionError as e:
                messages.error(request, str(e))
                return redirect(volver)
            CambioBase.objects.create(usuario=request.user, servicio=servicio, tenant=tenant, tabla=tabla,
                                      pk_fila=str(pk), accion='borrar', antes=resp.get('antes') or {},
                                      afectados=resp.get('afectados') or {})
            messages.success(request, f'Fila #{pk} borrada.')
            return redirect(volver)

    try:
        previa = cliente.db_escribir(tabla, {'accion': 'borrar'}, tenant=tenant, pk=pk)
    except IntegracionError as e:
        messages.error(request, str(e))
        return redirect(volver)
    return render(request, 'devpanel/bases_borrar.html', _ctx(
        'bases', servicio=servicio, tenant=tenant, tabla=tabla, pk=pk, previa=previa, volver=volver,
        total=sum((previa.get('afectados') or {}).values()),
    ))
