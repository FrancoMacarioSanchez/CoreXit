from django.contrib import admin

from .models import Pieza


@admin.register(Pieza)
class PiezaAdmin(admin.ModelAdmin):
    list_display = ('titulo', 'servicio', 'canal', 'formato', 'estado', 'fecha', 'responsable')
    list_filter = ('estado', 'canal', 'servicio')
    search_fields = ('titulo', 'idea', 'copy')
    raw_id_fields = ('publicacion',)
