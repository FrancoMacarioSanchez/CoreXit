from django.urls import path

from . import views

app_name = 'drive'

urlpatterns = [
    path('', views.explorador, name='explorador'),
    path('subir/', views.subir, name='subir'),
    path('carpeta/', views.nueva_carpeta, name='nueva_carpeta'),
    path('archivo/<str:file_id>/renombrar/', views.renombrar, name='renombrar'),
    path('archivo/<str:file_id>/papelera/', views.papelera, name='papelera'),
    path('archivo/<str:file_id>/descargar/', views.descargar, name='descargar'),
    path('archivo/<str:file_id>/miniatura/', views.miniatura, name='miniatura'),
    path('archivo/<str:file_id>/instagram/', views.usar_en_instagram, name='usar_en_instagram'),
    path('temporales/', views.temporales, name='temporales'),
    path('configuracion/', views.configuracion, name='configuracion'),
    path('conectar/', views.conectar, name='conectar'),
    path('oauth/callback/', views.oauth_callback, name='oauth_callback'),
    # Público (sin login): Instagram descarga las copias temporales desde acá.
    path('publico/<uuid:temporal_id>.<slug:ext>', views.publico, name='publico'),
]
