from django.conf import settings
from django.db import models
from django.utils import timezone

from . import totp


class DosPasos(models.Model):
    """Verificación en dos pasos de un usuario del Hub (app de autenticación + códigos de respaldo)."""
    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='dos_pasos')
    secreto_cifrado = models.TextField(blank=True)
    activo = models.BooleanField(default=False)
    activado = models.DateTimeField(null=True, blank=True)
    ultimo_paso = models.BigIntegerField(default=0, help_text='Evita reutilizar el mismo código.')
    respaldo = models.JSONField(default=list, blank=True, help_text='Códigos de respaldo (hasheados).')
    version = models.PositiveIntegerField(default=1, help_text='Cambia al activar o resetear: invalida los '
                                                               'dispositivos recordados.')
    ultimo_uso = models.DateTimeField(null=True, blank=True)

    class Meta:
        verbose_name = 'Verificación en dos pasos'
        verbose_name_plural = 'Verificación en dos pasos'

    def __str__(self):
        return f'{self.user} · {"activa" if self.activo else "inactiva"}'

    @property
    def secreto(self):
        return totp.descifrar(self.secreto_cifrado) if self.secreto_cifrado else ''

    def verificar(self, valor):
        """Acepta un código de la app o uno de respaldo (que se consume). Guarda el uso."""
        paso = totp.verificar(self.secreto, valor, self.ultimo_paso)
        if paso:
            self.ultimo_paso, self.ultimo_uso = paso, timezone.now()
            self.save(update_fields=['ultimo_paso', 'ultimo_uso'])
            return 'app'
        h = totp.hash_respaldo(valor or '')
        if len(''.join(ch for ch in str(valor or '') if ch.isdigit())) == 8 and h in (self.respaldo or []):
            self.respaldo = [x for x in self.respaldo if x != h]
            self.ultimo_uso = timezone.now()
            self.save(update_fields=['respaldo', 'ultimo_uso'])
            return 'respaldo'
        return None

    def generar_respaldo(self):
        codigos = totp.nuevos_codigos_respaldo()
        self.respaldo = [totp.hash_respaldo(c) for c in codigos]
        self.save(update_fields=['respaldo'])
        return codigos

    def desactivar(self):
        self.activo, self.secreto_cifrado, self.respaldo, self.activado = False, '', [], None
        self.version += 1
        self.save()


def tiene_dos_pasos(user):
    return bool(getattr(user, 'is_authenticated', False)) and DosPasos.objects.filter(user=user, activo=True).exists()
