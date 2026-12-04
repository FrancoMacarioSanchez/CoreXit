from django.contrib import admin, messages

from .models import DosPasos


@admin.register(DosPasos)
class DosPasosAdmin(admin.ModelAdmin):
    list_display = ('user', 'activo', 'activado', 'ultimo_uso', 'quedan_respaldo')
    list_filter = ('activo',)
    search_fields = ('user__username', 'user__email')
    fields = ('user', 'activo', 'activado', 'ultimo_uso')
    readonly_fields = fields
    actions = ['resetear']

    @admin.display(description='Códigos de respaldo')
    def quedan_respaldo(self, obj):
        return len(obj.respaldo or [])

    @admin.action(description='Resetear (perdió el celular): la próxima vez la configura de nuevo')
    def resetear(self, request, queryset):
        for c in queryset:
            c.desactivar()
        messages.success(request, f'{queryset.count()} usuario(s) reseteados.')

    def has_add_permission(self, request):
        return False
