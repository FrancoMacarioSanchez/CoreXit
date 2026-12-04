"""python manage.py probar_email destino@mail.com  →  muestra la configuración de correo y manda un mail de prueba,
explicando el error si falla."""
import smtplib
import socket
import ssl
from email.utils import parseaddr

from django.conf import settings
from django.core.mail import EmailMessage, get_connection
from django.core.management.base import BaseCommand, CommandError

PISTAS = [
    (ConnectionRefusedError, "El servidor rechazó la conexión: revisá EMAIL_HOST/EMAIL_PORT o que el servidor de "
                             "correo esté corriendo (docker ps)."),
    (socket.timeout, "No hubo respuesta: el puerto puede estar bloqueado por el firewall o el proveedor del VPS. "
                     "Probá 587 (STARTTLS) o 465 (SSL)."),
    (TimeoutError, "No hubo respuesta: el puerto puede estar bloqueado. Probá 587 (STARTTLS) o 465 (SSL)."),
    (socket.gaierror, "No se encuentra el servidor: EMAIL_HOST está mal escrito o el DNS no resuelve."),
    (ssl.SSLCertVerificationError, "El certificado no coincide con EMAIL_HOST. Usá el nombre del certificado "
                                   "(p. ej. mail.corexit.tech) o, si es el servidor local, EMAIL_TLS_VERIFICAR=0."),
    (ssl.SSLError, "Falló el cifrado: en 465 va EMAIL_USE_SSL=1 y en 587 EMAIL_USE_TLS=1 (no los dos)."),
    (smtplib.SMTPAuthenticationError, "Usuario o contraseña rechazados: revisá EMAIL_HOST_USER (la casilla completa) "
                                      "y EMAIL_HOST_PASSWORD."),
    (smtplib.SMTPSenderRefused, "El servidor no te deja mandar con ese remitente: DEFAULT_FROM_EMAIL tiene que ser "
                                "la misma casilla de EMAIL_HOST_USER (o un alias suyo)."),
    (smtplib.SMTPRecipientsRefused, "El servidor rechazó el destinatario."),
    (smtplib.SMTPNotSupportedError, "El servidor no acepta STARTTLS en ese puerto: probá EMAIL_PORT=465."),
    (smtplib.SMTPServerDisconnected, "El servidor cortó la conexión. Si EMAIL_HOST está vacío, falta configurarlo."),
]


class Command(BaseCommand):
    help = "Muestra la configuración de correo y manda un mail de prueba."

    def add_arguments(self, parser):
        parser.add_argument("destino")

    def handle(self, destino, **opts):
        s = settings
        ok, mal = self.style.SUCCESS, self.style.ERROR
        self.stdout.write("Configuración de correo:")
        for clave in ("EMAIL_BACKEND", "EMAIL_HOST", "EMAIL_PORT", "EMAIL_USE_SSL", "EMAIL_USE_TLS",
                      "EMAIL_TLS_VERIFICAR", "EMAIL_HOST_USER", "DEFAULT_FROM_EMAIL"):
            self.stdout.write(f"  {clave:20} {getattr(s, clave, '(no definido)')!r}")
        self.stdout.write(f"  {'EMAIL_HOST_PASSWORD':20} {'(cargada)' if getattr(s, 'EMAIL_HOST_PASSWORD', '') else '(vacía)'}")

        if "console" in s.EMAIL_BACKEND or "locmem" in s.EMAIL_BACKEND or "dummy" in s.EMAIL_BACKEND:
            raise CommandError("Los mails NO se envían: el backend es de prueba (se imprimen en el log). "
                               "Cargá EMAIL_HOST, EMAIL_HOST_USER y EMAIL_HOST_PASSWORD en el .env y reiniciá.")
        if not getattr(s, "EMAIL_HOST", ""):
            raise CommandError("Falta EMAIL_HOST en el .env.")
        if "@" in s.EMAIL_HOST:
            raise CommandError(f"EMAIL_HOST tiene un email ({s.EMAIL_HOST}): ahí va el servidor (p. ej. "
                               "mail.corexit.tech). El email de la casilla va en EMAIL_HOST_USER.")
        remitente = parseaddr(s.DEFAULT_FROM_EMAIL)[1]
        usuario = getattr(s, "EMAIL_HOST_USER", "")
        if usuario and "@" in usuario and remitente.split("@")[-1].lower() != usuario.split("@")[-1].lower():
            self.stdout.write(self.style.WARNING(
                f"Ojo: el remitente ({remitente}) es de otro dominio que la casilla ({usuario}). Muchos servidores lo "
                "rechazan o lo mandan a spam."))

        conexion = get_connection(fail_silently=False)
        try:
            conexion.open()
            self.stdout.write(ok("✓ Conectado y autenticado."))
            EmailMessage("Prueba de correo", "Si ves este mail, el envío funciona.\n\nCoreX",
                         s.DEFAULT_FROM_EMAIL, [destino], connection=conexion).send()
        except Exception as e:  # noqa: BLE001
            pista = next((p for tipo, p in PISTAS if isinstance(e, tipo)), "")
            raise CommandError(f"{type(e).__name__}: {e}\n{pista}") from None
        finally:
            try:
                conexion.close()
            except Exception:  # noqa: BLE001
                pass
        self.stdout.write(ok(f"✓ Mail de prueba enviado a {destino}. Si no llega, revisá spam y los registros "
                             "SPF/DKIM/DMARC del dominio del remitente."))
