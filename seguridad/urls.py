from django.urls import path

from . import views

app_name = 'seguridad'
urlpatterns = [
    path('2fa/', views.verificar, name='verificar'),
    path('seguridad/', views.panel, name='panel'),
]
