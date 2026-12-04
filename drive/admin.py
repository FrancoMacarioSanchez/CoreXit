from django.contrib import admin

from .models import ArchivoTemporal, ConexionDrive


@admin.register(ConexionDrive)
class ConexionDriveAdmin(admin.ModelAdmin):
    list_display = ('email', 'carpeta_raiz_nombre', 'conectado', 'conectado_por')
    readonly_fields = ('email', 'nombre', 'conectado', 'conectado_por', 'actualizado')
    exclude = ('refresh_token_cifrado',)   # se conecta desde /drive/, nunca se muestra


@admin.register(ArchivoTemporal)
class ArchivoTemporalAdmin(admin.ModelAdmin):
    list_display = ('creado', 'nombre', 'tipo', 'tamano', 'creado_por', 'borrado', 'motivo_borrado')
    list_filter = ('tipo', 'borrado')
    readonly_fields = [f.name for f in ArchivoTemporal._meta.fields]
