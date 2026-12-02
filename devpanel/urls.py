from django.urls import path

from . import bases_views, tenants_views, views

app_name = 'devpanel'

urlpatterns = [
    path('', views.inicio, name='inicio'),
    path('saas/<int:servicio_id>/', views.servicio, name='servicio'),
    path('tenants/', tenants_views.tenants, name='tenants'),
    path('tenants/conciliar/', tenants_views.conciliar, name='conciliar'),
    path('tenants/nuevo/', views.tenant_form, name='tenant_nuevo'),
    path('tenants/<int:tenant_id>/', views.tenant, name='tenant'),
    path('tenants/<int:tenant_id>/editar/', views.tenant_form, name='tenant_editar'),
    path('eventos/', views.eventos, name='eventos'),
    path('bases/', bases_views.bases, name='bases'),
    path('bases/fila/', bases_views.bases_fila, name='bases_fila'),
    path('bases/nueva/', bases_views.bases_nueva, name='bases_nueva'),
    path('bases/borrar/', bases_views.bases_borrar, name='bases_borrar'),
    path('api/', views.documentacion, name='docs'),
]
