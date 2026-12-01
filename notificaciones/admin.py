from django.contrib import admin

from .models import Preferencias, Suscripcion


@admin.register(Suscripcion)
class SuscripcionAdmin(admin.ModelAdmin):
    list_display = ('usuario', 'dispositivo', 'creada', 'ultimo_envio', 'fallos')
    search_fields = ('usuario__username', 'dispositivo')


admin.site.register(Preferencias)
