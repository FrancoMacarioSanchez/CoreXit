import hashlib
import secrets
import uuid

from django.conf import settings
from django.db import models
from django.urls import reverse
from django.utils import timezone


class ClaveAgente(models.Model):
    """
    Clave de API para un agente de IA (por ejemplo un bot de OpenBot).
    Solo se guarda el hash: la clave completa se muestra una única vez al crearla.
    """
    nombre = models.CharField(max_length=100, help_text='Ej: OpenBot · contenido EntrenAR')
    prefijo = models.CharField(max_length=12, unique=True, editable=False)
    hash = models.CharField(max_length=64, editable=False)
    cuentas = models.ManyToManyField('igportal.ConfiguracionInstagram', related_name='claves_agente',
                                     help_text='Cuentas de Instagram en las que este agente puede publicar.')
    requiere_aprobacion = models.BooleanField(
        default=True, help_text='Las publicaciones llegan como borrador y alguien del equipo las programa o publica.')
    max_por_dia = models.PositiveIntegerField('Máximo por día', default=10,
                                              help_text='Publicaciones por cuenta cada 24 h.')
    activa = models.BooleanField(default=True)
    ultimo_uso = models.DateTimeField(null=True, blank=True)
    creada_por = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True,
                                   on_delete=models.SET_NULL, related_name='+')
    creada = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = 'clave de agente'
        verbose_name_plural = 'claves de agentes'

    def __str__(self):
        return f'{self.nombre} (cxa_{self.prefijo}…)'

    @staticmethod
    def _hashear(clave):
        return hashlib.sha256(clave.encode()).hexdigest()

    def generar(self):
        """Asigna prefijo y hash. Devuelve la clave en texto plano (mostrarla una sola vez)."""
        self.prefijo = secrets.token_hex(4)
        clave = f'cxa_{self.prefijo}_{secrets.token_urlsafe(32)}'
        self.hash = self._hashear(clave)
        return clave

    @classmethod
    def autenticar(cls, clave):
        partes = (clave or '').split('_', 2)
        if len(partes) != 3 or partes[0] != 'cxa':
            return None
        obj = cls.objects.filter(prefijo=partes[1], activa=True).first()
        if obj and secrets.compare_digest(obj.hash, cls._hashear(clave)):
            return obj
        return None


def _ruta_medio(instancia, nombre):
    return f'agentes/{timezone.now():%Y/%m}/{instancia.id.hex}.{instancia.extension}'


class Medio(models.Model):
    """Archivo subido (o descargado) por un agente. Se sirve en una URL pública para que Instagram lo baje."""
    TIPOS = [('imagen', 'Imagen'), ('video', 'Video')]
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    clave = models.ForeignKey(ClaveAgente, on_delete=models.CASCADE, related_name='medios')
    tipo = models.CharField(max_length=10, choices=TIPOS)
    extension = models.CharField(max_length=5)
    archivo = models.FileField(upload_to=_ruta_medio)
    tamano = models.PositiveBigIntegerField(default=0)
    origen_url = models.URLField(max_length=1000, blank=True)
    creado = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = 'archivo de agente'
        verbose_name_plural = 'archivos de agentes'

    def url_publica(self):
        base = getattr(settings, 'AGENTES_PUBLIC_BASE_URL', 'https://corexit.tech').rstrip('/')
        return base + reverse('agentes_api:archivo', args=[self.id, self.extension])


class PublicacionAgente(models.Model):
    """Vincula una PublicacionInstagram (igportal) con el agente que la pidió."""
    publicacion = models.OneToOneField('igportal.PublicacionInstagram', on_delete=models.CASCADE,
                                       related_name='origen_agente')
    clave = models.ForeignKey(ClaveAgente, null=True, on_delete=models.SET_NULL, related_name='publicaciones')
    medio = models.ForeignKey(Medio, null=True, blank=True, on_delete=models.SET_NULL, related_name='+')
    referencia_externa = models.CharField(max_length=120, blank=True,
                                          help_text='ID de la pieza en el plan de contenidos, del bot, etc.')
    idempotency_key = models.CharField(max_length=80, blank=True)
    creada = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = 'publicación de agente'
        verbose_name_plural = 'publicaciones de agentes'
        constraints = [
            models.UniqueConstraint(fields=['clave', 'idempotency_key'], condition=~models.Q(idempotency_key=''),
                                    name='agentes_idempotencia_por_clave'),
        ]

    def __str__(self):
        return f'{self.clave} → {self.publicacion}'
