import os
from datetime import timedelta

from django.conf import settings
from django.db import models
from django.utils import timezone


class ConfiguracionInstagram(models.Model):
    """
    Una cuenta de Instagram conectada al Hub. Puede haber varias (por ejemplo una por sistema:
    @corex, @entrenar, @rumbo); cada una tiene su propio token.
    """
    nombre = models.CharField('Nombre interno', max_length=80, blank=True,
                              help_text='Para reconocerla en el Hub. Vacío = se usa el @usuario.')
    servicio = models.ForeignKey('dashboard.Servicio', null=True, blank=True, on_delete=models.SET_NULL,
                                 related_name='cuentas_instagram', verbose_name='Sistema',
                                 help_text='Sistema al que pertenece la cuenta. Vacío = cuenta de CoreX.')
    activa = models.BooleanField(default=True, help_text='Las cuentas inactivas no aparecen para publicar.')
    ig_user_id = models.CharField('ID de usuario de Instagram', max_length=40, blank=True)
    username = models.CharField(max_length=100, blank=True)
    access_token = models.TextField(blank=True, help_text='Token de acceso de larga duración. Nunca se muestra en pantalla.')
    token_expira = models.DateTimeField(null=True, blank=True)
    api_host = models.CharField(max_length=100, default='https://graph.instagram.com')
    api_version = models.CharField(max_length=10, default='v21.0')
    actualizado = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['pk']
        verbose_name = 'cuenta de Instagram'
        verbose_name_plural = 'cuentas de Instagram'

    def __str__(self):
        return self.etiqueta

    @property
    def etiqueta(self):
        if self.nombre:
            return self.nombre
        return f'@{self.username}' if self.username else f'Cuenta #{self.pk or "nueva"}'

    @classmethod
    def cargar(cls):
        """La primera cuenta (la que existía antes de que hubiera varias). Se crea vacía si no existe."""
        obj, _ = cls.objects.get_or_create(pk=1)
        return obj

    @classmethod
    def por_defecto(cls, servicio=None):
        """Cuenta activa y conectada para un sistema (o la primera disponible). Puede devolver None."""
        cuentas = [c for c in cls.objects.filter(activa=True).select_related('servicio') if c.conectado]
        if servicio is not None:
            propias = [c for c in cuentas if c.servicio_id == getattr(servicio, 'pk', servicio)]
            if propias:
                return propias[0]
        return cuentas[0] if cuentas else None

    @property
    def token(self):
        """Para la primera cuenta, la variable de entorno INSTAGRAM_ACCESS_TOKEN tiene prioridad (compatibilidad)."""
        if self.pk == 1:
            return os.environ.get('INSTAGRAM_ACCESS_TOKEN') or getattr(settings, 'INSTAGRAM_ACCESS_TOKEN', '') or self.access_token
        return self.access_token

    @property
    def conectado(self):
        return bool(self.token)

    @property
    def dias_para_vencer(self):
        if not self.token_expira:
            return None
        return (self.token_expira - timezone.now()).days

    @property
    def por_vencer(self):
        d = self.dias_para_vencer
        return d is not None and d <= 7


class PublicacionInstagram(models.Model):
    TIPOS = [('IMAGE', 'Imagen'), ('REELS', 'Reel'), ('STORIES', 'Historia')]
    ESTADOS = [
        ('borrador', 'Borrador'),
        ('programada', 'Programada'),
        ('procesando', 'Procesando en Instagram'),
        ('publicada', 'Publicada'),
        ('error', 'Con error'),
    ]
    cuenta = models.ForeignKey(ConfiguracionInstagram, null=True, blank=True, on_delete=models.SET_NULL,
                               related_name='publicaciones', verbose_name='Cuenta')
    tipo = models.CharField(max_length=8, choices=TIPOS, default='IMAGE')
    media_url = models.URLField('URL pública del archivo', max_length=500)
    caption = models.TextField('Texto', blank=True, max_length=2200)
    estado = models.CharField(max_length=12, choices=ESTADOS, default='borrador', db_index=True)
    programada_para = models.DateTimeField(null=True, blank=True, db_index=True)
    container_id = models.CharField(max_length=60, blank=True)
    ig_media_id = models.CharField(max_length=60, blank=True)
    permalink = models.URLField(blank=True)
    error = models.TextField(blank=True)
    intentos = models.PositiveSmallIntegerField(default=0)
    creado_por = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL,
                                   related_name='publicaciones_instagram')
    creado = models.DateTimeField(auto_now_add=True)
    publicada_en = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ['-creado']
        verbose_name = 'publicación de Instagram'
        verbose_name_plural = 'publicaciones de Instagram'

    def __str__(self):
        return f'{self.get_tipo_display()} · {self.get_estado_display()} · {self.caption[:40]}'

    @property
    def editable(self):
        return self.estado in ('borrador', 'programada', 'error')

    @property
    def es_video(self):
        ruta = self.media_url.split('?')[0].lower()
        return self.tipo == 'REELS' or ruta.endswith(('.mp4', '.mov', '.m4v'))

    @property
    def vencida(self):
        return self.estado == 'programada' and self.programada_para and self.programada_para <= timezone.now() - timedelta(hours=1)
