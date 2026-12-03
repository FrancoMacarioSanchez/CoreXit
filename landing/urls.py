from django.urls import path

from . import views

urlpatterns = [
    path('', views.index_view, name='landing-home'),
    path('facturar/', views.facturar_view, name='facturar'),
    path('gestionar/', views.gestionar_view, name='gestionar'),
    path('nexoretail/', views.nexoretail_view, name='nexoretail'),
    path('entrenar/', views.entrenar_view, name='entrenar'),
    path('rumbo/', views.rumbo_view, name='rumbo'),
    path('contacto/', views.contacto_view, name='landing-contacto'),
]
