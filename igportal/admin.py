from django.contrib import admin

from .models import ConfiguracionInstagram, PublicacionInstagram


@admin.register(PublicacionInstagram)
class PublicacionAdmin(admin.ModelAdmin):
    list_display = ('creado', 'cuenta', 'tipo', 'estado', 'programada_para', 'creado_por')
    list_filter = ('estado', 'tipo', 'cuenta')
    readonly_fields = ('container_id', 'ig_media_id', 'permalink', 'error', 'intentos', 'publicada_en')


@admin.register(ConfiguracionInstagram)
class ConfiguracionAdmin(admin.ModelAdmin):
    exclude = ('access_token',)     # el token se carga desde el portal y no se ve en el admin
    readonly_fields = ('username', 'token_expira')
    list_display = ('__str__', 'username', 'servicio', 'activa', 'token_expira')
