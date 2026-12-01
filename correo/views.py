"""Correo del equipo CoreX: la app (una página) y su API JSON."""
import json
import re
from functools import wraps
from urllib.parse import quote

from django.conf import settings
from django.contrib import messages
from django.contrib.auth import get_user_model
from django.contrib.auth.decorators import user_passes_test
from django.http import HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_GET, require_POST

from dashboard.permisos import es_staff, staff_required

from . import cuentas, mime
from .backends import NOMBRES, CorreoError, backend_para
from .models import Casilla

EMAIL_RE = re.compile(r'^[^@\s<>]+@[^@\s<>]+\.[^@\s<>]+$')
MAX_ADJUNTOS = 20 * 1024 * 1024   # 20 MB por mensaje
INLINE_OK = {'image/png', 'image/jpeg', 'image/gif', 'image/webp', 'application/pdf'}
ACCIONES = {
    'leido': ('marcar', 'leido', True), 'no_leido': ('marcar', 'leido', False),
    'destacar': ('marcar', 'destacado', True), 'quitar_destacado': ('marcar', 'destacado', False),
    'archivar': ('mover', 'archive'), 'spam': ('mover', 'junk'), 'no_spam': ('mover', 'inbox'),
    'papelera': ('mover', 'trash'), 'recuperar': ('mover', 'inbox'), 'eliminar': ('eliminar',),
}


def _casilla(user):
    return Casilla.objects.filter(usuario=user, activa=True).first()


def _error(msg, status=400):
    return JsonResponse({'error': msg}, status=status)


def api(vista):
    """Solo staff con casilla activa; abre y cierra la conexión; los errores vuelven como JSON."""
    @wraps(vista)
    def env(request, *args, **kwargs):
        if not request.user.is_authenticated:
            return _error('Tu sesión venció. Volvé a ingresar.', 401)
        if not es_staff(request.user):
            return _error('Solo para el equipo CoreX.', 403)
        casilla = _casilla(request.user)
        if casilla is None:
            return _error('No tenés una casilla de correo activa.', 403)
        try:
            with backend_para(casilla) as correo:
                return vista(request, casilla, correo, *args, **kwargs)
        except CorreoError as e:
            return _error(str(e), 502)
    return env


def _carpeta(valor):
    valor = valor or 'inbox'
    if valor in NOMBRES or valor.startswith('f:'):
        return valor
    raise CorreoError('Carpeta desconocida.')


def _uids(valores):
    try:
        uids = [int(u) for u in valores]
    except (TypeError, ValueError):
        raise CorreoError('Mensajes inválidos.') from None
    if not uids:
        raise CorreoError('No elegiste ningún mensaje.')
    return uids


# ----------------------------------------------------------------- páginas
@staff_required
def app(request):
    casilla = _casilla(request.user)
    if casilla is None:
        return render(request, 'correo/sin_casilla.html', {'es_admin': request.user.is_superuser})
    return render(request, 'correo/app.html', {
        'casilla': casilla,
        'config': {
            'direccion': casilla.direccion, 'nombre': casilla.nombre, 'firma': casilla.firma,
            'es_admin': request.user.is_superuser, 'max_adjuntos': MAX_ADJUNTOS,
            'host': getattr(settings, 'CORREO_HOST_PUBLICO', 'mail.corexit.tech'),
        },
    })


# ----------------------------------------------------------------- API de lectura
@require_GET
@api
def carpetas(request, casilla, correo):
    return JsonResponse({'carpetas': correo.carpetas()})


@require_GET
@api
def mensajes(request, casilla, correo):
    return JsonResponse(correo.listar(_carpeta(request.GET.get('carpeta')), request.GET.get('pagina', 1),
                                      (request.GET.get('q') or '').strip()[:200]))


@require_GET
@api
def mensaje(request, casilla, correo, carpeta, uid):
    datos = correo.leer(_carpeta(carpeta), uid, cargar_remotas=request.GET.get('imagenes') == '1')
    return JsonResponse(datos)


@require_GET
@api
def adjunto(request, casilla, correo, carpeta, uid, idx):
    parte = correo.adjunto(_carpeta(carpeta), uid, idx)
    if not parte:
        return _error('El adjunto ya no existe.', 404)
    nombre, tipo, datos = parte
    ver = request.GET.get('ver') == '1' and tipo in INLINE_OK
    resp = HttpResponse(datos, content_type=tipo if ver else 'application/octet-stream')
    disposicion = 'inline' if ver else 'attachment'
    resp['Content-Disposition'] = f"{disposicion}; filename*=UTF-8''{quote(nombre)}"
    resp['X-Content-Type-Options'] = 'nosniff'
    resp['Content-Security-Policy'] = "default-src 'none'; img-src 'self' data:; style-src 'unsafe-inline'; sandbox"
    return resp


@require_GET
@api
def contador(request, casilla, correo):
    return JsonResponse({'no_leidos': correo.no_leidos()})


# ----------------------------------------------------------------- API de escritura
@require_POST
@api
def accion(request, casilla, correo):
    try:
        datos = json.loads(request.body or b'{}')
    except ValueError:
        return _error('Pedido inválido.')
    carpeta, uids = _carpeta(datos.get('carpeta')), _uids(datos.get('uids') or [])
    nombre = datos.get('accion')
    if nombre == 'mover':
        destino = _carpeta(datos.get('destino'))
        if destino == 'starred':
            return _error('No se puede mover a Destacados.')
        correo.mover(carpeta, uids, destino)
        return JsonResponse({'ok': True})
    if nombre not in ACCIONES:
        return _error('Acción desconocida.')
    que = ACCIONES[nombre]
    if que[0] == 'marcar':
        correo.marcar(carpeta, uids, que[1], que[2])
    elif que[0] == 'mover':
        correo.mover('inbox' if carpeta == 'starred' else carpeta, uids, que[1])
    else:
        correo.eliminar(carpeta, uids)
    return JsonResponse({'ok': True})


def _lista_direcciones(texto):
    """'Ana <ana@x.com>, b@y.com' -> ['ana@x.com', 'b@y.com']; error si alguna no es válida."""
    salida = []
    for trozo in (texto or '').replace(';', ',').split(','):
        trozo = trozo.strip()
        if not trozo:
            continue
        encontradas = [d['email'] for d in mime.direcciones(trozo) if d['email']]
        if not encontradas or not all(EMAIL_RE.match(e) for e in encontradas):
            raise CorreoError(f'La dirección «{trozo}» no es válida.')
        salida.extend(encontradas)
    return salida


def _armar(request, casilla, correo):
    p = request.POST
    para, cc, cco = _lista_direcciones(p.get('para')), _lista_direcciones(p.get('cc')), _lista_direcciones(p.get('cco'))
    archivos, total = [], 0
    for f in request.FILES.getlist('adjuntos'):
        total += f.size
        if total > MAX_ADJUNTOS:
            raise CorreoError('Los adjuntos superan los 20 MB.')
        archivos.append((f.name, f.content_type or 'application/octet-stream', f.read()))
    if p.get('reenviar_carpeta') and p.get('reenviar_uid'):
        original = correo.leer(_carpeta(p['reenviar_carpeta']), int(p['reenviar_uid']))
        for a in original['adjuntos']:
            parte = correo.adjunto(_carpeta(p['reenviar_carpeta']), int(p['reenviar_uid']), a['idx'])
            if parte:
                total += len(parte[2])
                if total > MAX_ADJUNTOS:
                    raise CorreoError('Los adjuntos superan los 20 MB.')
                archivos.append(parte)
    msg = mime.armar(casilla.nombre, casilla.direccion, para, p.get('asunto', '').strip(), p.get('cuerpo', ''),
                     cc=cc, cco=cco, archivos=archivos, en_respuesta_a=p.get('en_respuesta_a', '').strip(),
                     referencias=p.get('referencias', '').strip(), firma='' if p.get('sin_firma') else casilla.firma)
    return msg, para + cc + cco


@require_POST
@api
def enviar(request, casilla, correo):
    msg, destinos = _armar(request, casilla, correo)
    if not destinos:
        return _error('Agregá al menos un destinatario.')
    responde = None
    if request.POST.get('responde_carpeta') and request.POST.get('responde_uid'):
        responde = {'carpeta': _carpeta(request.POST['responde_carpeta']), 'uid': request.POST['responde_uid']}
    resultado = correo.enviar(msg, responde_a=responde)
    if request.POST.get('borrador_uid'):
        try:
            correo.eliminar('drafts', [int(request.POST['borrador_uid'])])
        except (CorreoError, ValueError):
            pass
    return JsonResponse({'ok': True, **resultado})


@require_POST
@api
def borrador(request, casilla, correo):
    msg, _ = _armar(request, casilla, correo)
    uid = correo.guardar_borrador(msg, reemplaza_uid=request.POST.get('borrador_uid') or None)
    return JsonResponse({'ok': True, 'uid': uid})


@require_POST
@api
def ajustes(request, casilla, correo):
    try:
        datos = json.loads(request.body or b'{}')
    except ValueError:
        return _error('Pedido inválido.')
    if 'nombre' in datos:
        casilla.nombre_visible = str(datos['nombre'])[:120].strip()
    if 'firma' in datos:
        casilla.firma = str(datos['firma'])[:2000]
    casilla.save(update_fields=['nombre_visible', 'firma'])
    if datos.get('password'):
        try:
            cuentas.guardar(casilla.direccion, datos['password'])
        except cuentas.CuentaError as e:
            return _error(str(e))
    return JsonResponse({'ok': True, 'nombre': casilla.nombre, 'firma': casilla.firma})


# ----------------------------------------------------------------- administración
def _solo_admin(user):
    return user.is_authenticated and user.is_superuser


@user_passes_test(_solo_admin)
def administrar(request):
    User = get_user_model()
    if request.method == 'POST':
        op = request.POST.get('op')
        try:
            if op == 'crear':
                usuario = get_object_or_404(User, pk=request.POST.get('usuario'), is_staff=True)
                local = (request.POST.get('local') or '').strip().lower()
                direccion = cuentas.validar_direccion(f'{local}@{request.POST.get("dominio") or cuentas.dominios()[0]}')
                if Casilla.objects.filter(direccion=direccion).exists():
                    raise cuentas.CuentaError('Esa dirección ya existe.')
                if Casilla.objects.filter(usuario=usuario).exists():
                    raise cuentas.CuentaError(f'{usuario} ya tiene una casilla.')
                password = cuentas.generar_password()
                cuentas.guardar(direccion, password)
                Casilla.objects.create(usuario=usuario, direccion=direccion,
                                       nombre_visible=(request.POST.get('nombre') or usuario.get_full_name()).strip())
                messages.success(request, f'Casilla {direccion} creada. Contraseña para el celular: {password} '
                                          '(anotala: no se vuelve a mostrar).')
            else:
                casilla = get_object_or_404(Casilla, pk=request.POST.get('casilla'))
                if op == 'password':
                    password = cuentas.generar_password()
                    cuentas.guardar(casilla.direccion, password)
                    messages.success(request, f'Nueva contraseña de {casilla.direccion}: {password} (no se vuelve a mostrar).')
                elif op == 'desactivar':
                    cuentas.quitar(casilla.direccion)
                    casilla.activa = False
                    casilla.save(update_fields=['activa'])
                    messages.success(request, f'{casilla.direccion} desactivada. Los mails quedan guardados en el servidor.')
                elif op == 'reactivar':
                    password = cuentas.generar_password()
                    cuentas.guardar(casilla.direccion, password)
                    casilla.activa = True
                    casilla.save(update_fields=['activa'])
                    messages.success(request, f'{casilla.direccion} reactivada. Contraseña nueva: {password}')
        except cuentas.CuentaError as e:
            messages.error(request, str(e))
        return redirect('correo:administrar')
    return render(request, 'correo/administrar.html', {
        'casillas': Casilla.objects.select_related('usuario'),
        'sin_casilla': User.objects.filter(is_staff=True, is_active=True, casilla__isnull=True).order_by('username'),
        'dominios': cuentas.dominios(),
        'archivo_ok': bool(cuentas.archivo()),
    })
