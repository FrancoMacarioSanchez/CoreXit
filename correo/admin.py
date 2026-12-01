from django.contrib import admin

from .models import Casilla


@admin.register(Casilla)
class CasillaAdmin(admin.ModelAdmin):
    list_display = ('direccion', 'usuario', 'nombre_visible', 'activa', 'creada')
    list_filter = ('activa',)
    search_fields = ('direccion', 'usuario__username', 'nombre_visible')
