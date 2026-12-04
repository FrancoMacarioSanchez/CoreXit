from django.conf import settings
from django.db import models


class Repositorio(models.Model):
    """Último estado conocido del repositorio de cada sistema en el servidor (lo informa el agente)."""
    clave = models.CharField(max_length=40, unique=True)
    nombre = models.CharField(max_length=100)
    datos = models.JSONField(default=dict, blank=True)
    pendientes = models.PositiveIntegerField(default=0)
    revisado = models.DateTimeField(null=True, blank=True)
    avisado_hasta = models.CharField(max_length=40, blank=True, help_text='Último commit remoto ya avisado.')
    error = models.TextField(blank=True)

    class Meta:
        ordering = ['nombre']
        verbose_name = 'Repositorio'
        verbose_name_plural = 'Repositorios'

    def __str__(self):
        return self.nombre


class Despliegue(models.Model):
    TIPOS = [('actualizar', 'Actualización'), ('revertir', 'Deshacer')]
    ESTADOS = [('en_curso', 'En curso'), ('ok', 'Completado'), ('error', 'Con error')]

    clave = models.CharField(max_length=40, db_index=True)
    nombre = models.CharField(max_length=100)
    tipo = models.CharField(max_length=12, choices=TIPOS, default='actualizar')
    tarea = models.CharField(max_length=40, unique=True)
    desde = models.CharField(max_length=40, blank=True)
    hasta = models.CharField(max_length=40, blank=True)
    commits = models.JSONField(default=list, blank=True)
    plan = models.JSONField(default=dict, blank=True)
    estado = models.CharField(max_length=10, choices=ESTADOS, default='en_curso', db_index=True)
    pasos = models.JSONField(default=list, blank=True)
    log = models.TextField(blank=True)
    log_bytes = models.PositiveIntegerField(default=0)
    error = models.TextField(blank=True)
    autorizado_por = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL,
                                       related_name='despliegues')
    usuario_nombre = models.CharField(max_length=150, blank=True)
    creado = models.DateTimeField(auto_now_add=True)
    terminado = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ['-creado']
        verbose_name = 'Actualización'
        verbose_name_plural = 'Actualizaciones'
        permissions = [('autorizar_despliegue', 'Puede autorizar actualizaciones de los sistemas')]

    def __str__(self):
        return f'{self.nombre} · {self.get_tipo_display()} · {self.creado:%d/%m/%Y %H:%M}'

    @property
    def terminado_bool(self):
        return self.estado in ('ok', 'error')

    @property
    def duracion(self):
        if not self.terminado:
            return None
        return int((self.terminado - self.creado).total_seconds())
