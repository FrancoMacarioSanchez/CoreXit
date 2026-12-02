"""
Inspección de la base de SOLO LECTURA para el panel de desarrolladores del CoreX Hub.

Es el mismo archivo en todos los SaaS de CoreX: si lo cambiás, copialo a los demás.
Contrato: «API de inspección de la base» en docs/API_SAAS.md del Hub.

- Solo hace consultas (count / select) con el ORM: no hay forma de escribir.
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
from django.core.paginator import EmptyPage, Paginator
from django.db import models
from django.db.models import Q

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


# ------------------------------------------------------------------ modelos
def modelos(app_names=None):
    """Modelos concretos (sin proxies) de las apps indicadas por nombre de módulo; None = todas."""
    nombres = set(app_names) if app_names is not None else None
    out = []
    for cfg in apps.get_app_configs():
        if nombres is not None and cfg.name not in nombres:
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

    return queryset


# ------------------------------------------------------------------ campos
def _es_sensible(field):
    nombre = field.name.lower()
    if isinstance(field, models.BinaryField) or any(x in nombre for x in SENSIBLE_EN):
        return True
    return any(p in SENSIBLE_PALABRAS for p in re.split(r'[_\W]+', nombre))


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
        })
    return cols


def _valor(obj, f):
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
    return v if len(v) <= TEXTO_MAX else v[:TEXTO_MAX] + '…'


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
    }
