from django.urls import path

from . import views

app_name = 'contenidos'

urlpatterns = [
    path('', views.calendario, name='calendario'),
    path('ideas/', views.tablero, name='tablero'),
    path('nueva/', views.editar, name='nueva'),
    path('<int:pieza_id>/', views.editar, name='editar'),
    path('<int:pieza_id>/mover/', views.mover, name='mover'),
    path('<int:pieza_id>/estado/', views.cambiar_estado, name='estado'),
]
