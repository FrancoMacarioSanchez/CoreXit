from django.conf import settings
from django.db import models


class Casilla(models.Model):
    """Casilla de correo propia (@corexit.tech) de un integrante del equipo."""
    usuario = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='casilla')
    direccion = models.EmailField(unique=True)
    nombre_visible = models.CharField(max_length=120, blank=True, help_text='Nombre que ven los destinatarios')
    firma = models.TextField(blank=True)
    activa = models.BooleanField(default=True)
    creada = models.DateTimeField(auto_now_add=True)
    ultimo_uid_notificado = models.PositiveBigIntegerField(null=True, blank=True, editable=False,
                                                           help_text='Último mail de Recibidos avisado por push')

    class Meta:
        ordering = ['direccion']

    def __str__(self):
        return self.direccion

    @property
    def nombre(self):
        return self.nombre_visible or self.usuario.get_full_name() or self.direccion.split('@')[0]
