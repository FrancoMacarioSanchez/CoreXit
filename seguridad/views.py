from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.cache import cache
from django.shortcuts import redirect, render
from django.utils import timezone
from django.utils.http import url_has_allowed_host_and_scheme

from dashboard.permisos import inicio_para

from . import servicio, totp
from .models import DosPasos

MAX_INTENTOS = 5
BLOQUEO = 15 * 60
PENDIENTE = 'dos_pasos_nuevo'


def _siguiente(request):
    n = request.POST.get('next') or request.GET.get('next') or ''
    if n and url_has_allowed_host_and_scheme(n, {request.get_host()}, request.is_secure()):
        return n
    return None


def _intentos(user):
    return f'2fa-fallos:{user.pk}'


@login_required
def verificar(request):
    """Segundo paso del ingreso: código de la app o código de respaldo."""
    config = servicio.config_de(request.user)
    if not config or servicio.verificada(request):
        return redirect(_siguiente(request) or inicio_para(request.user))
    error = None
    fallos = cache.get(_intentos(request.user), 0)
    if request.method == 'POST':
        if fallos >= MAX_INTENTOS:
            error = 'Demasiados intentos. Esperá 15 minutos y probá de nuevo.'
        else:
            tipo = config.verificar(request.POST.get('codigo'))
            if tipo:
                cache.delete(_intentos(request.user))
                servicio.marcar_verificada(request)
                if tipo == 'respaldo':
                    messages.warning(request, f'Usaste un código de respaldo. Te quedan {len(config.respaldo)}.')
                resp = redirect(_siguiente(request) or inicio_para(request.user))
                if request.POST.get('recordar'):
                    servicio.recordar_dispositivo(resp, config)
                return resp
            cache.set(_intentos(request.user), fallos + 1, BLOQUEO)
            error = 'Código incorrecto. Fijate que la hora del celular esté bien.'
    return render(request, 'seguridad/verificar.html', {
        'error': error, 'next': _siguiente(request) or '', 'dias': servicio.DIAS_RECORDAR,
    })


@login_required
def panel(request):
    """Activar, desactivar y administrar la verificación en dos pasos de la propia cuenta."""
    user = request.user
    config = DosPasos.objects.filter(user=user).first()
    activo = bool(config and config.activo)
    obligatorio = servicio.obligatorio_para(user)
    codigos = None
    error = None

    if request.method == 'POST':
        accion = request.POST.get('accion')
        valor = request.POST.get('codigo')
        if accion == 'activar' and not activo:
            secreto = totp.descifrar(request.session.get(PENDIENTE, ''))
            paso = totp.verificar(secreto, valor) if secreto else None
            if not paso:
                error = 'El código no coincide. Escaneá el QR de nuevo y probá con el código que se ve ahora.'
            else:
                config = config or DosPasos(user=user)
                config.secreto_cifrado = totp.cifrar(secreto)
                config.activo, config.activado, config.ultimo_paso = True, timezone.now(), paso
                config.version = (config.version or 0) + 1
                config.save()
                request.session.pop(PENDIENTE, None)
                servicio.marcar_verificada(request)
                codigos = config.generar_respaldo()
                activo = True
                messages.success(request, 'Verificación en dos pasos activada.')
        elif accion in ('desactivar', 'respaldo', 'olvidar') and activo:
            if not config.verificar(valor):
                error = 'Código incorrecto.'
            elif accion == 'desactivar':
                if obligatorio:
                    error = 'En tu cuenta la verificación en dos pasos es obligatoria: no se puede desactivar.'
                else:
                    config.desactivar()
                    activo = False
                    messages.success(request, 'Desactivaste la verificación en dos pasos.')
                    return redirect('seguridad:panel')
            elif accion == 'respaldo':
                codigos = config.generar_respaldo()
                messages.success(request, 'Generamos códigos de respaldo nuevos. Los anteriores ya no sirven.')
            else:
                config.version += 1
                config.save(update_fields=['version'])
                messages.success(request, 'Listo: los demás dispositivos te van a pedir el código de nuevo.')
                resp = redirect('seguridad:panel')
                servicio.recordar_dispositivo(resp, config)
                return resp

    ctx = {'activo': activo, 'config': config, 'obligatorio': obligatorio, 'codigos': codigos, 'error': error,
           'pedido_obligatorio': request.GET.get('obligatorio') and not activo}
    if not activo:
        secreto = totp.descifrar(request.session.get(PENDIENTE, '')) or totp.nuevo_secreto()
        request.session[PENDIENTE] = totp.cifrar(secreto)
        cuenta = user.email or user.username
        ctx.update(secreto=' '.join(secreto[i:i + 4] for i in range(0, len(secreto), 4)),
                   uri=totp.uri(secreto, cuenta), cuenta=cuenta)
    else:
        ctx['quedan_respaldo'] = len(config.respaldo or [])
    return render(request, 'seguridad/panel.html', ctx)
