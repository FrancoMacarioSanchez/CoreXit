import json

from django.conf import settings
from django.contrib.auth.decorators import login_required
from django.http import HttpResponse, JsonResponse
from django.shortcuts import render
from django.templatetags.static import static
from django.urls import reverse
from django.views.decorators.cache import cache_control, never_cache
from django.views.decorators.http import require_GET, require_POST

from dashboard.permisos import es_dev, es_staff

from .models import CATEGORIAS, Preferencias, Suscripcion
from .servicio import configurado, enviar_ahora

VERSION_SW = '3'


def _vapid():
    return getattr(settings, 'WEBPUSH_VAPID_PUBLIC', '')


def _categorias_para(user):
    """Qué tipos de aviso tienen sentido para cada rol."""
    if es_staff(user):
        claves = ['correo', 'soporte', 'ventas'] + (['sistema'] if es_dev(user) else [])
        if not hasattr(user, 'casilla'):
            claves.remove('correo')
    elif es_dev(user):
        claves = ['sistema', 'soporte']
    else:
        claves = ['soporte']
    return [c for c in CATEGORIAS if c[0] in claves]


# ----------------------------------------------------------------- PWA
@require_GET
@cache_control(max_age=3600)
def manifest(request):
    datos = {
        'id': '/',
        'name': 'CoreX Hub',
        'short_name': 'CoreX',
        'description': 'Panel de CoreX: clientes, soporte, correo y sistemas.',
        'lang': 'es-AR',
        'start_url': reverse('redirect_post_login') + '?origen=pwa',
        'scope': '/',
        'display': 'standalone',
        'display_override': ['window-controls-overlay', 'standalone'],
        'orientation': 'any',
        'background_color': '#0b1020',
        'theme_color': '#0b1020',
        'categories': ['business', 'productivity'],
        'icons': [
            {'src': static('notificaciones/icono-192.png'), 'sizes': '192x192', 'type': 'image/png', 'purpose': 'any'},
            {'src': static('notificaciones/icono-512.png'), 'sizes': '512x512', 'type': 'image/png', 'purpose': 'any'},
            {'src': static('notificaciones/maskable-512.png'), 'sizes': '512x512', 'type': 'image/png', 'purpose': 'maskable'},
        ],
        'shortcuts': [
            {'name': 'Correo', 'url': reverse('correo:app'),
             'icons': [{'src': static('notificaciones/icono-192.png'), 'sizes': '192x192'}]},
            {'name': 'Soporte', 'url': reverse('staff:soporte'),
             'icons': [{'src': static('notificaciones/icono-192.png'), 'sizes': '192x192'}]},
            {'name': 'Notificaciones', 'url': reverse('notificaciones:preferencias'),
             'icons': [{'src': static('notificaciones/icono-192.png'), 'sizes': '192x192'}]},
        ],
    }
    return HttpResponse(json.dumps(datos, ensure_ascii=False), content_type='application/manifest+json')


@require_GET
@never_cache
def service_worker(request):
    r = render(request, 'notificaciones/sw.js', {'version': VERSION_SW, 'vapid_publica': _vapid()},
               content_type='application/javascript; charset=utf-8')
    r['Service-Worker-Allowed'] = '/'
    return r


@require_GET
@cache_control(max_age=86400)
def offline(request):
    return render(request, 'notificaciones/offline.html')


# ----------------------------------------------------------------- suscripciones
def _leer(request):
    try:
        return json.loads(request.body or b'{}')
    except ValueError:
        return None


def _guardar(user, sub, dispositivo):
    claves = (sub or {}).get('keys') or {}
    endpoint = (sub or {}).get('endpoint') or ''
    if not endpoint.startswith('https://') or not claves.get('p256dh') or not claves.get('auth') or len(endpoint) > 2000:
        return None
    s, _ = Suscripcion.objects.update_or_create(
        endpoint=endpoint,
        defaults={'usuario': user, 'p256dh': claves['p256dh'][:200], 'auth': claves['auth'][:100],
                  'dispositivo': (dispositivo or '')[:200], 'fallos': 0})
    return s


@login_required
@require_POST
def suscribir(request):
    datos = _leer(request)
    if datos is None:
        return JsonResponse({'error': 'Pedido inválido.'}, status=400)
    s = _guardar(request.user, datos.get('suscripcion'), datos.get('dispositivo') or request.META.get('HTTP_USER_AGENT', ''))
    if not s:
        return JsonResponse({'error': 'Suscripción inválida.'}, status=400)
    return JsonResponse({'ok': True, 'id': s.pk})


@login_required
@require_POST
def desuscribir(request):
    datos = _leer(request) or {}
    filtro = Suscripcion.objects.filter(usuario=request.user)
    if datos.get('endpoint'):
        filtro = filtro.filter(endpoint=datos['endpoint'])
    elif datos.get('id'):
        filtro = filtro.filter(pk=datos['id'])
    else:
        return JsonResponse({'error': 'Falta el dispositivo.'}, status=400)
    filtro.delete()
    return JsonResponse({'ok': True})


@login_required
@require_POST
def renovar(request):
    """Lo llama el service worker cuando el navegador cambia la suscripción."""
    datos = _leer(request) or {}
    if datos.get('anterior'):
        Suscripcion.objects.filter(usuario=request.user, endpoint=datos['anterior']).delete()
    s = _guardar(request.user, datos.get('nueva'), request.META.get('HTTP_USER_AGENT', ''))
    return JsonResponse({'ok': bool(s)}, status=200 if s else 400)


@login_required
@require_POST
def probar(request):
    subs = list(Suscripcion.objects.filter(usuario=request.user))
    if not configurado():
        return JsonResponse({'error': 'Las notificaciones no están configuradas en el servidor.'}, status=503)
    if not subs:
        return JsonResponse({'error': 'Este usuario no tiene dispositivos activados.'}, status=400)
    n = enviar_ahora(subs, {'titulo': 'Notificaciones activadas ✓', 'cuerpo': 'Así te vamos a avisar de mails y soporte.',
                            'url': reverse('notificaciones:preferencias'), 'tag': 'prueba',
                            'icono': static('notificaciones/icono-192.png'), 'badge': static('notificaciones/badge-96.png')})
    return JsonResponse({'ok': True, 'entregadas': n, 'total': len(subs)})


# ----------------------------------------------------------------- preferencias
def _base(user):
    if es_staff(user):
        return 'staff/base.html'
    if es_dev(user):
        return 'devpanel/base.html'
    return 'portal/base.html'


@login_required
def preferencias(request):
    prefs = Preferencias.de(request.user)
    categorias = _categorias_para(request.user)
    if request.method == 'POST':
        for clave, _, _ in categorias:
            setattr(prefs, clave, request.POST.get(clave) == '1')
        prefs.save()
        if request.headers.get('x-requested-with') == 'fetch':
            return JsonResponse({'ok': True})
    return render(request, 'notificaciones/preferencias.html', {
        'base': _base(request.user),
        'categorias': [{'clave': c, 'nombre': n, 'detalle': d, 'activa': prefs.quiere(c)} for c, n, d in categorias],
        'dispositivos': Suscripcion.objects.filter(usuario=request.user),
        'configurado': configurado(),
        'seccion': 'notificaciones',
    })
