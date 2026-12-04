from django.conf import settings
from django.contrib import admin
from django.http import HttpResponse
from django.urls import include, path

from notificaciones import views as notificaciones_views
from django.views.generic import RedirectView

from dashboard import views as dashboard_views
from dashboard import webhooks as dashboard_webhooks


def ads_txt(request):
    """ads.txt de Google AdSense: autoriza a corexit.tech a mostrar anuncios de la cuenta ca-pub-4869483688453087."""
    return HttpResponse('google.com, pub-4869483688453087, DIRECT, f08c47fec0942fa0\n', content_type='text/plain')


admin.site.site_header = 'CoreX · Administración'
admin.site.site_title = 'CoreX Admin'

urlpatterns = [
    path('ads.txt', ads_txt),
    path('admin/', admin.site.urls),

    # Autenticación, registro desde la landing y redirección por rol
    path('cuenta/', include('seguridad.urls')),
    path('cuenta/', include('dashboard.urls')),

    # Cada rol tiene su propia área
    path('portal/', include('portal.urls')),     # clientes
    path('staff/', include('staff.urls')),       # equipo CoreX
    path('dev/monitoreo/', include('monitoreo.urls')),  # métricas del servidor y actividad (antes que dev/)
    path('dev/actualizaciones/', include('despliegues.urls')),  # pull/migrate/build/restart de cada sistema
    path('dev/', include('devpanel.urls')),      # desarrolladores
    path('instagram/', include('igportal.urls')),  # portal de Instagram (staff)
    path('marketing/contenidos/', include('contenidos.urls')),  # plan de contenidos (staff)
    path('drive/', include('drive.urls')),  # Google Drive: gestor de archivos (staff) y copias públicas temporales
    path('novedades/', include('novedades.urls')),  # novedades (equipo y clientes)
    path('correo/', include('correo.urls')),      # correo del equipo
    path('notificaciones/', include('notificaciones.urls')),
    path('manifest.webmanifest', notificaciones_views.manifest, name='pwa_manifest'),
    path('sw.js', notificaciones_views.service_worker, name='pwa_sw'),
    path('offline/', notificaciones_views.offline, name='pwa_offline'),

    # API para que los SaaS empujen métricas / estados
    path('api/v1/', include('dashboard.api_urls')),
    path('api/agentes/v1/', include('agentes_api.urls')),  # agentes de IA -> Instagram (REST + MCP)
    path('webhooks/mercadopago/', dashboard_webhooks.mercadopago, name='webhook_mercadopago'),

    # Compatibilidad con links viejos
    path('dashboard/portal/', RedirectView.as_view(pattern_name='portal:inicio', permanent=False)),
    path('dashboard/staff/', RedirectView.as_view(pattern_name='staff:inicio', permanent=False)),
    path('dashboard/login/', RedirectView.as_view(pattern_name='login', permanent=False)),
    path('dashboard/terminos-condiciones/', RedirectView.as_view(pattern_name='terminos_condiciones', permanent=False)),
    path('registro/<int:plan_id>/<str:frecuencia>/', RedirectView.as_view(pattern_name='registro_plan', permanent=False)),

    # Entrada para contratar desde cada SaaS: /contratar/entrenar/?plan=Pro
    path('contratar/<slug:servicio_slug>/', dashboard_views.contratar_servicio_view, name='contratar_servicio'),

    path('', include('landing.urls')),
]

if settings.DEBUG:
    from django.conf.urls.static import static
    # Solo estáticos en DEBUG; los PDF de facturas van por vistas protegidas.
    urlpatterns += static(settings.STATIC_URL, document_root=settings.STATIC_ROOT)
