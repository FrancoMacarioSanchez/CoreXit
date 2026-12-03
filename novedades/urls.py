from django.urls import path

from . import views

app_name = 'novedades'

urlpatterns = [
    path('', views.feed, name='feed'),
    path('<int:pk>/', views.detalle, name='detalle'),
    path('leidas/', views.marcar_todas, name='marcar_todas'),
    path('gestion/', views.gestion, name='gestion'),
    path('gestion/nueva/', views.editar, name='nueva'),
    path('gestion/<int:pk>/', views.editar, name='editar'),
    path('gestion/<int:pk>/eliminar/', views.eliminar, name='eliminar'),
]
