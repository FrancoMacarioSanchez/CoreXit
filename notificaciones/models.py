from django.conf import settings
from django.db import models

CATEGORIAS = [
    ('correo', 'Correo', 'Cada mail nuevo en tu casilla @corexit.tech'),
    ('soporte', 'Soporte', 'Tickets nuevos y mensajes en los tickets'),
    ('ventas', 'Ventas', 'Contrataciones y altas de clientes'),
    ('sistema', 'Sistema', 'Errores de aprovisionamiento y avisos técnicos'),
]


class Suscripcion(models.Model):
    """Un navegador o dispositivo que aceptó recibir notificaciones."""
    usuario = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='suscripciones_push')
    endpoint = models.TextField(unique=True)
    p256dh = models.CharField(max_length=200)
    auth = models.CharField(max_length=100)
    dispositivo = models.CharField(max_length=200, blank=True)
    creada = models.DateTimeField(auto_now_add=True)
    ultimo_envio = models.DateTimeField(null=True, blank=True)
    fallos = models.PositiveIntegerField(default=0)

    class Meta:
        ordering = ['-creada']
        verbose_name = 'suscripción push'
        verbose_name_plural = 'suscripciones push'

    def __str__(self):
        return f'{self.usuario} · {self.dispositivo or "dispositivo"}'


class Preferencias(models.Model):
    usuario = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='preferencias_push')
    correo = models.BooleanField(default=True)
    soporte = models.BooleanField(default=True)
    ventas = models.BooleanField(default=True)
    sistema = models.BooleanField(default=True)

    class Meta:
        verbose_name = 'preferencias de notificación'
        verbose_name_plural = 'preferencias de notificación'

    def __str__(self):
        return f'Preferencias de {self.usuario}'

    @classmethod
    def de(cls, usuario):
        return cls.objects.get_or_create(usuario=usuario)[0]

    def quiere(self, categoria):
        return bool(getattr(self, categoria, True))
