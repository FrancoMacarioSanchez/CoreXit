from django.urls import path

from . import views

app_name = 'correo'

urlpatterns = [
    path('', views.app, name='app'),
    path('administrar/', views.administrar, name='administrar'),
    path('api/carpetas/', views.carpetas, name='carpetas'),
    path('api/mensajes/', views.mensajes, name='mensajes'),
    path('api/mensaje/<str:carpeta>/<int:uid>/', views.mensaje, name='mensaje'),
    path('api/adjunto/<str:carpeta>/<int:uid>/<int:idx>/', views.adjunto, name='adjunto'),
    path('api/contador/', views.contador, name='contador'),
    path('api/accion/', views.accion, name='accion'),
    path('api/enviar/', views.enviar, name='enviar'),
    path('api/borrador/', views.borrador, name='borrador'),
    path('api/ajustes/', views.ajustes, name='ajustes'),
]
