import base64
import hashlib
import uuid

from cryptography.fernet import Fernet, InvalidToken
from django.conf import settings
from django.db import models
from django.urls import reverse
from django.utils import timezone


def _fernet():
    k = hashlib.sha256(('drive:' + settings.SECRET_KEY).encode()).digest()
    return Fernet(base64.urlsafe_b64encode(k))


def url_base():
    return (getattr(settings, 'DRIVE_PUBLIC_BASE_URL', '')
            or getattr(settings, 'AGENTES_PUBLIC_BASE_URL', '') or 'https://corexit.tech').rstrip('/')


class ConexionDrive(models.Model):
    """La cuenta de Google conectada al Hub (una sola) y la carpeta raíz que se muestra en el gestor."""
    email = models.EmailField(blank=True)
    nombre = models.CharField(max_length=120, blank=True)
    refresh_token_cifrado = models.TextField(blank=True, editable=False)
    carpeta_raiz_id = models.CharField('ID de la carpeta raíz', max_length=120, default='root',
                                       help_text='"root" = Mi unidad completa.')
    carpeta_raiz_nombre = models.CharField(max_length=255, default='Mi unidad')
    conectado_por = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True,
                                      on_delete=models.SET_NULL, related_name='+')
    conectado = models.DateTimeField(null=True, blank=True)
    actualizado = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = 'conexión con Google Drive'
        verbose_name_plural = 'conexión con Google Drive'

    def __str__(self):
        return self.email or 'Google Drive (sin conectar)'

    @classmethod
    def cargar(cls):
        obj, _ = cls.objects.get_or_create(pk=1)
        return obj

    @property
    def refresh_token(self):
        if not self.refresh_token_cifrado:
            return ''
        try:
            return _fernet().decrypt(self.refresh_token_cifrado.encode()).decode()
        except (InvalidToken, ValueError):
            return ''

    @refresh_token.setter
    def refresh_token(self, valor):
        self.refresh_token_cifrado = _fernet().encrypt(valor.encode()).decode() if valor else ''

    @property
    def activa(self):
        return bool(self.refresh_token)


def _ruta_temporal(instancia, nombre):
    return f'drive_tmp/{timezone.now():%Y/%m}/{instancia.id.hex}.{instancia.extension}'


class ArchivoTemporal(models.Model):
    """
    Copia en el servidor de un archivo de Drive, servida en una URL pública para que Instagram la descargue.
    Se borra sola cuando ya no la necesita ninguna publicación (ver servicio.limpiar_temporales). Drive no se toca.
    """
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    drive_id = models.CharField(max_length=120)
    nombre = models.CharField(max_length=255)
    mime = models.CharField(max_length=100)
    tipo = models.CharField(max_length=10, choices=[('imagen', 'Imagen'), ('video', 'Video')])
    extension = models.CharField(max_length=5)
    archivo = models.FileField(upload_to=_ruta_temporal, blank=True)
    tamano = models.PositiveBigIntegerField(default=0)
    creado_por = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True,
                                   on_delete=models.SET_NULL, related_name='+')
    creado = models.DateTimeField(auto_now_add=True)
    borrado = models.DateTimeField(null=True, blank=True, help_text='Cuándo se quitó del servidor.')
    motivo_borrado = models.CharField(max_length=120, blank=True)

    class Meta:
        ordering = ['-creado']
        verbose_name = 'archivo temporal de Drive'
        verbose_name_plural = 'archivos temporales de Drive'

    def __str__(self):
        return self.nombre

    def url_publica(self):
        return url_base() + reverse('drive:publico', args=[self.id, self.extension])

    def publicaciones(self):
        from igportal.models import PublicacionInstagram
        return PublicacionInstagram.objects.filter(media_url=self.url_publica())

    @property
    def disponible(self):
        return self.borrado is None and bool(self.archivo)

    def quitar_del_servidor(self, motivo):
        if self.archivo:
            self.archivo.delete(save=False)
        self.borrado, self.motivo_borrado = timezone.now(), motivo[:120]
        self.save(update_fields=['archivo', 'borrado', 'motivo_borrado'])
