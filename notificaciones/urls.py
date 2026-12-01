from django.urls import path

from . import views

app_name = 'notificaciones'

urlpatterns = [
    path('', views.preferencias, name='preferencias'),
    path('suscribir/', views.suscribir, name='suscribir'),
    path('desuscribir/', views.desuscribir, name='desuscribir'),
    path('renovar/', views.renovar, name='renovar'),
    path('probar/', views.probar, name='probar'),
]
