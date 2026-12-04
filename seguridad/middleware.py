"""Exige el segundo paso en cualquier ingreso al Hub (login, registro, /admin/…): mientras la sesión no esté
verificada, solo se puede ir a la pantalla del código o salir."""
from urllib.parse import urlencode

from django.conf import settings
from django.shortcuts import redirect

from . import servicio

LIBRES = ('/cuenta/2fa/', '/cuenta/logout/', '/webhooks/', '/api/', '/favicon', '/sw.js', '/manifest')


class DosPasosMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        user = getattr(request, 'user', None)
        if user is not None and user.is_authenticated:
            r = self._controlar(request, user)
            if r is not None:
                return r
        return self.get_response(request)

    def _controlar(self, request, user):
        path = request.path
        if path.startswith(LIBRES) or path.startswith(settings.STATIC_URL or '/static/') or \
                path.startswith(getattr(settings, 'MEDIA_URL', '/media/') or '/media/'):
            return None
        if servicio.verificada(request):
            return None
        config = servicio.config_de(user)
        if config:
            if servicio.dispositivo_recordado(request, config):
                servicio.marcar_verificada(request)
                return None
            return redirect('/cuenta/2fa/?' + urlencode({'next': request.get_full_path()}))
        if servicio.obligatorio_para(user) and not path.startswith('/cuenta/seguridad/'):
            return redirect('/cuenta/seguridad/?obligatorio=1')
        return None
