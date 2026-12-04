from django.contrib import admin

from .models import Despliegue, Repositorio


@admin.register(Repositorio)
class RepositorioAdmin(admin.ModelAdmin):
    list_display = ('nombre', 'clave', 'pendientes', 'revisado')
    readonly_fields = ('datos',)


@admin.register(Despliegue)
class DespliegueAdmin(admin.ModelAdmin):
    list_display = ('nombre', 'tipo', 'estado', 'usuario_nombre', 'creado', 'terminado')
    list_filter = ('estado', 'tipo', 'clave')
    readonly_fields = [f.name for f in Despliegue._meta.fields]

    def has_add_permission(self, request):
        return False
