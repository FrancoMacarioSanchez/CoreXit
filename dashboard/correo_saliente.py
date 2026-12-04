"""
Envío de mails con SMTP, pensado para el servidor de correo propio de CoreX (docker-mailserver en el VPS)
o cualquier proveedor (Hostinger, Gmail, etc.).

Arregla lo que hacía que los mails no salieran sin avisar:
- Puerto 465 → usa SSL directo (no STARTTLS) aunque no se configure EMAIL_USE_SSL.
- Servidor local (127.0.0.1 / localhost): el certificado es de mail.<dominio> y no coincide con «127.0.0.1»;
  con EMAIL_TLS_VERIFICAR=0 (automático para localhost) se cifra igual pero sin comparar el nombre.
- fail_silently=True ya no esconde el error: se registra en el log con el motivo exacto.

Para probarlo: python manage.py probar_email tu@mail.com
"""
import logging
import ssl

from django.conf import settings
from django.core.mail.backends import smtp
from django.utils.functional import cached_property

log = logging.getLogger("correo")


class EmailBackend(smtp.EmailBackend):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if self.port == 465 and not self.use_ssl:
            self.use_ssl, self.use_tls = True, False
        if self.use_ssl and self.use_tls:
            self.use_tls = False
        if self.timeout is None:
            self.timeout = 20

    @cached_property
    def ssl_context(self):
        if getattr(settings, "EMAIL_TLS_VERIFICAR", True):
            return super().ssl_context
        ctx = ssl.create_default_context()
        ctx.check_hostname = False
        ctx.verify_mode = ssl.CERT_NONE
        return ctx

    def send_messages(self, email_messages):
        silencioso = self.fail_silently
        self.fail_silently = False
        try:
            return super().send_messages(email_messages)
        except Exception as e:  # noqa: BLE001
            asuntos = ", ".join((m.subject or "")[:60] for m in email_messages or [])
            destinos = ", ".join(d for m in email_messages or [] for d in m.recipients())
            log.error("No se pudo enviar «%s» a %s por %s:%s: %s: %s", asuntos, destinos, self.host, self.port,
                      type(e).__name__, e)
            if not silencioso:
                raise
            return 0
        finally:
            self.fail_silently = silencioso

