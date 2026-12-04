from django.urls import path

from . import views

app_name = 'despliegues'

urlpatterns = [
    path('', views.lista, name='lista'),
    path('revisar/', views.revisar, name='revisar'),
    path('<slug:clave>/actualizar/', views.autorizar, {'tipo': 'actualizar'}, name='actualizar'),
    path('<slug:clave>/deshacer/', views.autorizar, {'tipo': 'revertir'}, name='deshacer'),
    path('d/<int:pk>/', views.detalle, name='detalle'),
    path('d/<int:pk>/estado/', views.detalle_estado, name='detalle_estado'),
]
