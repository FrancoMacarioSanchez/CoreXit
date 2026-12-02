from django.urls import path

from . import views

urlpatterns = [
    path('health/', views.health),
    path('tenants/', views.tenants),
    path('tenants/<str:schema>/', views.tenant_detalle),
    path('tenants/<str:schema>/metricas/', views.metricas),
    path('tenants/<str:schema>/suspender/', views.suspender),
    path('tenants/<str:schema>/reactivar/', views.reactivar),
    path('tenants/<str:schema>/plan/', views.plan),
    # Inspección de la base de solo lectura (panel dev del Hub)
    path('db/', views.db_general),
    path('db/<str:tabla>/', views.db_general_tabla),
    path('db/<str:tabla>/<str:pk>/', views.db_general_fila),
    path('tenants/<str:schema>/db/', views.db_tenant),
    path('tenants/<str:schema>/db/<str:tabla>/', views.db_tenant_tabla),
    path('tenants/<str:schema>/db/<str:tabla>/<str:pk>/', views.db_tenant_fila),
]
