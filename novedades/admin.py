from django.contrib import admin

from .models import Lectura, Novedad


@admin.register(Novedad)
class NovedadAdmin(admin.ModelAdmin):
    list_display = ('titulo', 'tipo', 'audiencia', 'alcance', 'servicio', 'estado', 'publicar_desde', 'fijada')
    list_filter = ('estado', 'audiencia', 'tipo', 'servicio')
    filter_horizontal = ('clientes',)


admin.site.register(Lectura)
