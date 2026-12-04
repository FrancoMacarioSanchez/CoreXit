from django.urls import path

from . import banco_fotos_views, planes_views, views

app_name = 'staff'

urlpatterns = [
    path('', views.inicio, name='inicio'),
    path('reportes/', views.reportes, name='reportes'),
    path('clientes/', views.clientes, name='clientes'),
    path('clientes/<int:cliente_id>/', views.cliente_detalle, name='cliente'),
    path('planes/', planes_views.planes, name='planes'),
    path('planes/nuevo/', planes_views.plan_nuevo, name='plan_nuevo'),
    path('planes/<int:plan_id>/', planes_views.plan, name='plan'),
    path('facturacion/', views.facturacion, name='facturacion'),
    path('facturacion/nueva/', views.factura_editar, name='factura_nueva'),
    path('facturacion/<int:factura_id>/', views.factura_editar, name='factura_editar'),
    path('facturacion/<int:factura_id>/pdf/', views.factura_pdf, name='factura_pdf'),
    path('facturacion/consumo-ia/', views.consumo_ia, name='consumo_ia'),
    path('soporte/', views.soporte, name='soporte'),
    path('tickets/<int:ticket_id>/', views.ticket, name='ticket'),
    path('tareas/', views.tareas, name='tareas'),
    path('banco-de-fotos/', banco_fotos_views.banco_fotos, name='banco_fotos'),
]
