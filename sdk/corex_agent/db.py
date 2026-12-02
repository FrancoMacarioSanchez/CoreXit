"""
Inspección (y edición controlada) de la base para el panel de desarrolladores del CoreX Hub.

Es el mismo archivo en todos los SaaS de CoreX: si lo cambiás, copialo a los demás.
Contrato: «API de inspección de la base» en docs/API_SAAS.md del Hub.

- Las consultas son count / select con el ORM.
- La escritura (crear, editar, borrar filas) está APAGADA salvo COREX_DB_EDITABLE = True. Pasa por el ORM
  (full_clean + save / delete, con sus señales), dentro de una transacción, y nunca toca la clave primaria,
  los campos sensibles ni los archivos. Borrar primero devuelve una vista previa de lo que arrastra en cascada.
- Los campos que parecen secretos (password, token, clave, certificado, firma…) salen enmascarados.
- Los textos largos salen recortados y los archivos solo con su nombre.
- Se apaga con COREX_DB_INSPECTOR = False en el settings del SaaS.
"""
import datetime
import decimal
import json
import re
import uuid

from django.apps import apps
from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.paginator import EmptyPage, Paginator
from django.db import models, router, transaction
from django.db.models import Q
from django.db.models.deletion import Collector, ProtectedError, RestrictedError

# Un campo es sensible si alguna palabra de su nombre (separadas por _) está acá, o si contiene alguna de SENSIBLE_EN
SENSIBLE_PALABRAS = {
    'pass', 'password', 'passwd', 'contrasena', 'contraseña', 'secret', 'secreto', 'token', 'clave', 'key',
    'apikey', 'cert', 'certificado', 'certificate', 'private', 'privada', 'privado', 'hash', 'firma', 'signature',
    'salt', 'otp', 'totp', 'cvv', 'cvc', 'tarjeta', 'card', 'cbu', 'cvu', 'session', 'cookie', 'credencial',
    'credential', 'credentials', 'refresh', 'bearer', 'pin',
}
SENSIBLE_EN = ('password', 'secret', 'apitoken', 'authtoken', 'apikey', 'api_key', 'private_key', 'access_key')
# Tablas que no se muestran nunca (sesiones y credenciales de terceros)
EXCLUIDAS = {
    'sessions.session', 'authtoken.token', 'authtoken.tokenproxy', 'socialaccount.socialtoken',
    'socialaccount.socialapp', 'account.emailconfirmation', 'otp_totp.totpdevice', 'otp_static.staticdevice',
    'otp_static.statictoken', 'admin.logentry',
}
POR_PAGINA = 25
MAX_POR_PAGINA = 100
TEXTO_MAX = 200
OCULTO = '••••••'


def habilitado():
    return getattr(settings, 'COREX_DB_INSPECTOR', True)


def escritura_habilitada():
    return habilitado() and getattr(settings, 'COREX_DB_EDITABLE', False)


# ------------------------------------------------------------------ modelos
def modelos(app_names=None):
    """Modelos concretos (sin proxies) de las apps indicadas por nombre de módulo; None = todas."""
    nombres = set(app_names) if app_names is not None else None
    out = []
    for cfg in apps.get_app_configs():
        # En SHARED_APPS / TENANT_APPS puede figurar el módulo («ventas») o la clase («ventas.apps.VentasConfig»)
        if nombres is not None and cfg.name not in nombres and f'{cfg.__module__}.{type(cfg).__name__}' not in nombres:
            continue
        for m in cfg.get_models():
            if m._meta.proxy or m._meta.label_lower in EXCLUIDAS:
                continue
            out.append(m)
    return sorted(out, key=lambda m: m._meta.label_lower)


def apps_compartidas():
    """django-tenants: apps que viven en el schema public."""
    return list(getattr(settings, 'SHARED_APPS', []))


def apps_de_tenant():
    """django-tenants: apps que viven en el schema de cada tenant."""
    return list(getattr(settings, 'TENANT_APPS', []))


def buscar(label, candidatos):
    label = (label or '').lower()
    return next((m for m in candidatos if m._meta.label_lower == label), None)


def filtro_por_relacion(objeto):
    """Para SaaS sin schemas (multi-tenant por filas): devuelve queryset(model) que filtra cada tabla por su
    vínculo con `objeto` (el comercio, la cuenta…): FK directa o a través de otra tabla (detalle → venta → comercio).
    Las tablas sin vínculo se saltean."""
    destino = type(objeto)._meta.concrete_model

    def _fks(model, a):
        return [f for f in model._meta.concrete_fields
                if f.is_relation and f.related_model and f.related_model._meta.concrete_model is a]

    def queryset(model):
        mgr = model._default_manager
        if model._meta.concrete_model is destino:
            return mgr.filter(pk=objeto.pk)
        directas = _fks(model, destino)
        if directas:
            q = Q()
            for f in directas:
                q |= Q(**{f.name: objeto})
            return mgr.filter(q)
        q = Q()
        for f in model._meta.concrete_fields:
            if not (f.is_relation and f.related_model) or f.related_model is model:
                continue
            for g in _fks(f.related_model, destino):
                q |= Q(**{f'{f.name}__{g.name}': objeto})
        return mgr.filter(q).distinct() if q else None

    queryset.objeto = objeto
    return queryset


def valores_iniciales(queryset, model):
    """Al crear una fila dentro de un tenant «por filas», completa sola la FK directa al dueño (comercio, cuenta)."""
    objeto = getattr(queryset, 'objeto', None)
    if objeto is None:
        return {}
    destino = type(objeto)._meta.concrete_model
    return {f.attname: objeto.pk for f in model._meta.concrete_fields
            if f.is_relation and f.related_model and f.related_model._meta.concrete_model is destino}


# ------------------------------------------------------------------ campos
def _es_sensible(field):
    nombre = field.name.lower()
    if isinstance(field, models.BinaryField) or any(x in nombre for x in SENSIBLE_EN):
        return True
    return any(p in SENSIBLE_PALABRAS for p in re.split(r'[_\W]+', nombre))


def _editable(field):
    return (field.editable and not field.primary_key and not _es_sensible(field)
            and not isinstance(field, (models.FileField, models.BinaryField))
            and not getattr(field, 'auto_now', False) and not getattr(field, 'auto_now_add', False))


def columnas(model):
    cols = []
    for f in model._meta.concrete_fields:
        rel = f.related_model._meta.label_lower if f.is_relation and f.related_model else None
        cols.append({
            'nombre': f.attname,
            'etiqueta': str(getattr(f, 'verbose_name', f.name)),
            'tipo': f.get_internal_type(),
            'oculto': _es_sensible(f),
            'relacion': rel,
            'pk': f.primary_key,
            'editable': _editable(f),
            'nulo': f.null,
            'requerido': not f.blank and not f.null and not f.has_default(),
            'opciones': [[str(k), str(v)] for k, v in f.flatchoices] if f.choices else None,
            'max_length': getattr(f, 'max_length', None),
        })
    return cols


def _valor(obj, f, completo=False):
    v = getattr(obj, f.attname, None)
    if v is None:
        return None
    if _es_sensible(f):
        return OCULTO if v not in ('', b'') else ''
    if isinstance(f, models.FileField):
        return getattr(v, 'name', str(v)) or None
    if isinstance(v, (bytes, bytearray, memoryview)):
        return f'<{len(v)} bytes>'
    if isinstance(v, (dict, list)):
        v = json.dumps(v, ensure_ascii=False, default=str)
    if isinstance(v, (datetime.date, datetime.time, decimal.Decimal, uuid.UUID)):
        return v.isoformat() if hasattr(v, 'isoformat') else str(v)
    if isinstance(v, (bool, int, float)):
        return v
    v = str(v)
    return v if completo or len(v) <= TEXTO_MAX else v[:TEXTO_MAX] + '…'


# ------------------------------------------------------------------ respuestas
def resumen(lista_modelos, queryset=None):
    """[{tabla, nombre, app, db_table, filas}] — queryset(model) puede devolver None para saltear el modelo."""
    queryset = queryset or (lambda m: m._default_manager.all())
    out = []
    for m in lista_modelos:
        qs = queryset(m)
        if qs is None:
            continue
        try:
            filas = qs.count()
        except Exception as e:  # noqa: BLE001 - una tabla rota (migración pendiente) no tira abajo el listado
            filas, error = None, str(e)[:200]
        else:
            error = None
        out.append({
            'tabla': m._meta.label_lower,
            'nombre': str(m._meta.verbose_name_plural),
            'app': m._meta.app_label,
            'db_table': m._meta.db_table,
            'filas': filas,
            **({'error': error} if error else {}),
        })
    return out


def filas(model, qs, params):
    """Página de filas de una tabla. params: q (búsqueda), orden (campo o -campo), pagina, por_pagina."""
    campos = {f.attname: f for f in model._meta.concrete_fields}

    q = (params.get('q') or '').strip()[:100]
    if q:
        filtro = Q()
        textos = [f for f in model._meta.concrete_fields
                  if isinstance(f, (models.CharField, models.TextField, models.EmailField)) and not _es_sensible(f)][:10]
        for f in textos:
            filtro |= Q(**{f'{f.name}__icontains': q})
        if q.isdigit():
            filtro |= Q(pk=int(q))
        qs = qs.filter(filtro) if filtro else qs.none()

    orden = params.get('orden') or ''
    nombre_orden = orden.lstrip('-')
    if nombre_orden in campos and not _es_sensible(campos[nombre_orden]):
        qs = qs.order_by(orden)
    else:
        orden = '-' + model._meta.pk.attname
        qs = qs.order_by(orden)

    try:
        por_pagina = max(1, min(MAX_POR_PAGINA, int(params.get('por_pagina') or POR_PAGINA)))
    except ValueError:
        por_pagina = POR_PAGINA
    try:
        pagina = max(1, int(params.get('pagina') or 1))
    except ValueError:
        pagina = 1

    paginador = Paginator(qs, por_pagina)
    try:
        page = paginador.page(pagina)
    except EmptyPage:
        page = paginador.page(paginador.num_pages or 1)

    concretos = list(model._meta.concrete_fields)
    return {
        'tabla': model._meta.label_lower,
        'nombre': str(model._meta.verbose_name_plural),
        'db_table': model._meta.db_table,
        'columnas': columnas(model),
        'filas': [{f.attname: _valor(obj, f) for f in concretos} for obj in page.object_list],
        'total': paginador.count,
        'pagina': page.number,
        'paginas': paginador.num_pages,
        'por_pagina': por_pagina,
        'orden': orden,
        'q': q,
        'editable': escritura_habilitada(),
    }


# ------------------------------------------------------------------ escritura (COREX_DB_EDITABLE)
class ErrorEscritura(Exception):
    def __init__(self, mensaje, status=400, campos=None):
        super().__init__(mensaje)
        self.status = status
        self.campos = campos


def _mensajes(e):
    if isinstance(e, ValidationError):
        return ' '.join(e.messages)
    return str(e)


def _a_python(field, crudo):
    if crudo is None:
        return None
    textos = (models.CharField, models.TextField)
    if crudo == '' and not isinstance(field, textos):
        return None
    if isinstance(field, models.JSONField):
        return json.loads(crudo) if isinstance(crudo, str) else crudo
    if field.is_relation:
        return field.target_field.to_python(crudo)
    return field.to_python(crudo)


def _asignar(obj, model, valores):
    campos = {f.attname: f for f in model._meta.concrete_fields}
    errores = {}
    if not isinstance(valores, dict):
        raise ErrorEscritura('«valores» tiene que ser un objeto {campo: valor}')
    for clave, crudo in valores.items():
        f = campos.get(clave)
        if f is None or not _editable(f):
            errores[clave] = 'Campo inexistente o que no se puede editar'
            continue
        try:
            setattr(obj, f.attname, _a_python(f, crudo))
        except (ValidationError, ValueError, TypeError) as e:
            errores[clave] = _mensajes(e)
    if errores:
        raise ErrorEscritura('Datos inválidos', 400, errores)


def _validar(obj):
    try:
        obj.full_clean()
    except ValidationError as e:
        campos = {k: ' '.join(v) for k, v in e.message_dict.items()} if hasattr(e, 'error_dict') else {'__all__': _mensajes(e)}
        raise ErrorEscritura('Datos inválidos', 400, campos)


def _foto(obj):
    """Valores de la fila para la auditoría del Hub (los sensibles siguen ocultos)."""
    return {f.attname: _valor(obj, f, completo=True) for f in obj._meta.concrete_fields}


def _buscar_fila(model, qs, pk):
    try:
        pk = model._meta.pk.to_python(pk)
    except ValidationError:
        raise ErrorEscritura('Id inválido', 400)
    obj = qs.filter(pk=pk).first()
    if obj is None:
        raise ErrorEscritura('Fila inexistente (o de otro tenant)', 404)
    return obj


def fila(model, qs, pk):
    """Una fila completa (textos sin recortar) para el formulario de edición del Hub."""
    obj = _buscar_fila(model, qs, pk)
    return {'tabla': model._meta.label_lower, 'nombre': str(model._meta.verbose_name), 'pk': obj.pk,
            'columnas': columnas(model), 'valores': _foto(obj), 'editable': escritura_habilitada()}


def crear(model, qs, valores, iniciales=None):
    db = router.db_for_write(model)
    with transaction.atomic(using=db):
        obj = model()
        for clave, valor in (iniciales or {}).items():
            setattr(obj, clave, valor)
        _asignar(obj, model, valores)
        _validar(obj)
        obj.save()
        if not qs.filter(pk=obj.pk).exists():  # en SaaS por filas: la fila nueva tiene que ser de este tenant
            raise ErrorEscritura('La fila nueva no queda vinculada a este tenant', 400)
    return {'ok': True, 'pk': obj.pk, 'despues': _foto(obj)}


def editar(model, qs, pk, valores):
    db = router.db_for_write(model)
    with transaction.atomic(using=db):
        actual = _buscar_fila(model, qs, pk)
        obj = model._default_manager.select_for_update().get(pk=actual.pk)
        antes = _foto(obj)
        _asignar(obj, model, valores)
        _validar(obj)
        despues = _foto(obj)
        cambios = {k: {'antes': antes[k], 'despues': despues[k]} for k in valores if antes.get(k) != despues.get(k)}
        if cambios:
            campos = {f.attname: f.name for f in model._meta.concrete_fields}
            obj.save(update_fields=[campos[k] for k in cambios])
            if not qs.filter(pk=obj.pk).exists():
                raise ErrorEscritura('Con ese cambio la fila dejaría de pertenecer a este tenant', 400)
    return {'ok': True, 'pk': obj.pk, 'cambios': cambios}


def borrar(model, qs, pk, confirmar=False):
    """Sin confirmar devuelve la vista previa: cuántas filas de cada tabla se borrarían en cascada."""
    db = router.db_for_write(model)
    obj = _buscar_fila(model, qs, pk)
    antes = _foto(obj)
    try:
        collector = Collector(using=db)
        collector.collect([obj])
    except (ProtectedError, RestrictedError) as e:
        bloqueantes = sorted({o._meta.label_lower for o in getattr(e, 'protected_objects', None) or
                              getattr(e, 'restricted_objects', None) or []})
        raise ErrorEscritura('No se puede borrar: otras filas dependen de esta'
                             + (f' ({", ".join(bloqueantes)})' if bloqueantes else ''), 409)
    afectados = {}
    for m, objs in collector.data.items():
        afectados[m._meta.label_lower] = afectados.get(m._meta.label_lower, 0) + len(objs)
    for qs_rapido in collector.fast_deletes:
        n = qs_rapido.count()
        if n:
            etiqueta = qs_rapido.model._meta.label_lower
            afectados[etiqueta] = afectados.get(etiqueta, 0) + n
    if not confirmar:
        return {'ok': True, 'vista_previa': True, 'pk': obj.pk, 'afectados': afectados, 'antes': antes}
    with transaction.atomic(using=db):
        obj.delete()
    return {'ok': True, 'borrado': True, 'pk': pk, 'afectados': afectados, 'antes': antes}


def atender(metodo, datos, model, qs, pk=None, iniciales=None):
    """Lo usan las vistas de cada SaaS. GET fila · POST sin pk = crear · POST con pk = editar (o borrar si
    datos['accion'] == 'borrar'). `iniciales`: valores_iniciales(filtro, model) en los SaaS por filas.
    Devuelve (cuerpo, status)."""
    try:
        if metodo == 'GET':
            return fila(model, qs, pk), 200
        if not escritura_habilitada():
            return {'error': 'La edición de la base está apagada en este SaaS (COREX_DB_EDITABLE)'}, 403
        datos = datos or {}
        if pk is None:
            return crear(model, qs, datos.get('valores') or {}, iniciales), 201
        if datos.get('accion') == 'borrar':
            return borrar(model, qs, pk, bool(datos.get('confirmar'))), 200
        return editar(model, qs, pk, datos.get('valores') or {}), 200
    except ErrorEscritura as e:
        cuerpo = {'error': str(e)}
        if e.campos:
            cuerpo['campos'] = e.campos
        return cuerpo, e.status
