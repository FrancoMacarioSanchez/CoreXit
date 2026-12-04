from django.urls import path

from . import mcp, views

app_name = 'agentes_api'

urlpatterns = [
    path('cuentas/', views.cuentas, name='cuentas'),
    path('medios/', views.subir_medio, name='subir_medio'),
    path('archivos/<uuid:medio_id>.<slug:ext>', views.archivo, name='archivo'),
    path('publicaciones/', views.publicaciones, name='publicaciones'),
    path('publicaciones/<int:pub_id>/', views.detalle, name='detalle'),
    path('publicaciones/<int:pub_id>/cancelar/', views.cancelar, name='cancelar'),
    # MCP (streamable HTTP, respuestas JSON) para OpenBot u otros clientes MCP
    path('mcp/', mcp.endpoint, name='mcp'),
    path('mcp/<str:clave_url>/', mcp.endpoint, name='mcp_con_clave'),
]
