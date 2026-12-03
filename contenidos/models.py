"""
Plan de contenidos de marketing: ideas, piezas en producción y calendario de publicación.

Cada pieza pertenece a un sistema (Servicio) o a CoreX (servicio vacío). Las piezas de Instagram
se programan en una cuenta conectada y salen solas; las de otros canales mandan un aviso cuando
llega su fecha.
"""
from django.conf import settings
from django.db import models
from django.utils import timezone


class Pieza(models.Model):
    ESTADOS = [
        ('idea', 'Idea'),
        ('produccion', 'En producción'),
        ('lista', 'Lista'),
        ('programada', 'Programada'),
        ('publicada', 'Publicada'),
        ('descartada', 'Descartada'),
    ]
    # Columnas del tablero, en orden (las descartadas se ven aparte).
    TABLERO = ['idea', 'produccion', 'lista', 'programada', 'publicada']
    FORMATOS = [
        ('post', 'Post (foto)'),
        ('carrusel', 'Carrusel'),
        ('reel', 'Reel / video'),
        ('historia', 'Historia'),
        ('texto', 'Texto / artículo'),
        ('email', 'Email'),
        ('otro', 'Otro'),
    ]
    CANALES = [
        ('instagram', 'Instagram'),
        ('tiktok', 'TikTok'),
        ('facebook', 'Facebook'),
        ('linkedin', 'LinkedIn'),
        ('youtube', 'YouTube'),
        ('blog', 'Blog / web'),
        ('email', 'Email'),
        ('whatsapp', 'WhatsApp'),
        ('otro', 'Otro'),
    ]
    # Formato de la pieza → tipo de publicación de Instagram que se puede programar sola.
    TIPO_INSTAGRAM = {'post': 'IMAGE', 'reel': 'REELS', 'historia': 'STORIES'}

    servicio = models.ForeignKey('dashboard.Servicio', null=True, blank=True, on_delete=models.SET_NULL,
                                 related_name='piezas_contenido', verbose_name='Sistema',
                                 help_text='Vacío = contenido de CoreX (la marca).')
    titulo = models.CharField('Título', max_length=140)
    idea = models.TextField('Idea / guion', blank=True,
                            help_text='De qué se trata, gancho, referencias, guion del video…')
    copy = models.TextField('Texto de la publicación', blank=True, max_length=2200)
    pilar = models.CharField('Pilar / categoría', max_length=60, blank=True,
                             help_text='Ej: educativo, venta, comunidad, novedades.')
    formato = models.CharField(max_length=10, choices=FORMATOS, default='post')
    canal = models.CharField(max_length=10, choices=CANALES, default='instagram')
    cuenta = models.ForeignKey('igportal.ConfiguracionInstagram', null=True, blank=True, on_delete=models.SET_NULL,
                               related_name='piezas', verbose_name='Cuenta de Instagram')
    media_url = models.URLField('URL pública del archivo', max_length=500, blank=True,
                                help_text='Para publicar sola en Instagram: foto JPG o video MP4 con https://')
    fecha = models.DateTimeField('Sale el', null=True, blank=True, db_index=True)
    estado = models.CharField(max_length=12, choices=ESTADOS, default='idea', db_index=True)
    responsable = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL,
                                    related_name='piezas_a_cargo')
    publicacion = models.OneToOneField('igportal.PublicacionInstagram', null=True, blank=True,
                                       on_delete=models.SET_NULL, related_name='pieza')
    avisada = models.BooleanField(default=False, help_text='Ya se mandó el aviso de que llegó su fecha.')
    orden = models.PositiveIntegerField(default=0)
    creado_por = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL,
                                   related_name='piezas_creadas')
    creado = models.DateTimeField(auto_now_add=True)
    actualizado = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['orden', '-creado']
        verbose_name = 'pieza de contenido'
        verbose_name_plural = 'piezas de contenido'

    def __str__(self):
        return self.titulo

    # ------------------------------------------------------------------ ayudas para las plantillas
    @property
    def color(self):
        return self.servicio.color if self.servicio_id else '#6366f1'

    @property
    def sistema(self):
        return self.servicio.nombre if self.servicio_id else 'CoreX'

    @property
    def editable(self):
        """Se puede cambiar de fecha o de contenido mientras no salió (ni se está subiendo)."""
        if self.publicacion_id and self.publicacion.estado in ('procesando', 'publicada'):
            return False
        return self.estado != 'publicada'

    @property
    def automatica(self):
        """True si sale sola en Instagram (está programada en una cuenta)."""
        return bool(self.publicacion_id) and self.publicacion.estado in ('programada', 'procesando')

    @property
    def puede_automatizarse(self):
        return self.canal == 'instagram' and self.formato in self.TIPO_INSTAGRAM

    @property
    def atrasada(self):
        return (self.fecha and self.fecha < timezone.now()
                and self.estado in ('idea', 'produccion', 'lista', 'programada'))

    @property
    def error_publicacion(self):
        return self.publicacion.error if self.publicacion_id and self.publicacion.estado == 'error' else ''
