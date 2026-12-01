"""
Backends de correo. Cada uno abre la casilla de UNA persona.

- imap.ImapBackend: el servidor real (docker-mailserver en el VPS) por IMAP/SMTP.
- memoria.MemoriaBackend: casilla de prueba en memoria (tests y vista previa sin servidor).

Carpetas: se identifican por su nombre IMAP; el tipo dice para qué sirven.
"""
from django.conf import settings
from django.utils.module_loading import import_string

TIPOS = ['inbox', 'starred', 'sent', 'drafts', 'archive', 'junk', 'trash']
NOMBRES = {
    'inbox': 'Recibidos', 'starred': 'Destacados', 'sent': 'Enviados', 'drafts': 'Borradores',
    'archive': 'Archivo', 'junk': 'Spam', 'trash': 'Papelera',
}
POR_PAGINA = 40


class CorreoError(Exception):
    """Error mostrable a la persona (servidor caído, credenciales, etc.)."""


def backend_para(casilla):
    ruta = getattr(settings, 'CORREO_BACKEND', 'correo.backends.imap.ImapBackend')
    return import_string(ruta)(casilla)
