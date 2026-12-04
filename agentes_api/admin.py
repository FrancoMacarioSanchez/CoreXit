from django.contrib import admin, messages
from django.utils.html import format_html

from .models import ClaveAgente, Medio, PublicacionAgente


@admin.register(ClaveAgente)
class ClaveAgenteAdmin(admin.ModelAdmin):
    list_display = ('nombre', 'prefijo', 'requiere_aprobacion', 'max_por_dia', 'activa', 'ultimo_uso')
    list_filter = ('activa', 'requiere_aprobacion')
    filter_horizontal = ('cuentas',)
    readonly_fields = ('prefijo', 'ultimo_uso', 'creada_por', 'creada')

    def save_model(self, request, obj, form, change):
        if not change:
            clave = obj.generar()
            obj.creada_por = request.user
            messages.warning(request, format_html(
                'Clave del agente (copiala ahora, no se vuelve a mostrar): <code>{}</code><br>'
                'MCP para OpenBot: <code>https://corexit.tech/api/agentes/v1/mcp/</code> con el header '
                '<code>Authorization: Bearer {}</code>', clave, clave))
        super().save_model(request, obj, form, change)


@admin.register(Medio)
class MedioAdmin(admin.ModelAdmin):
    list_display = ('creado', 'tipo', 'clave', 'tamano', 'ver')
    list_filter = ('tipo', 'clave')
    readonly_fields = ('id', 'clave', 'tipo', 'extension', 'archivo', 'tamano', 'origen_url', 'creado')

    @admin.display(description='Archivo')
    def ver(self, obj):
        return format_html('<a href="{}" target="_blank">abrir</a>', obj.url_publica())


@admin.register(PublicacionAgente)
class PublicacionAgenteAdmin(admin.ModelAdmin):
    list_display = ('creada', 'clave', 'publicacion', 'referencia_externa')
    list_filter = ('clave',)
    readonly_fields = ('publicacion', 'clave', 'medio', 'referencia_externa', 'idempotency_key', 'creada')
