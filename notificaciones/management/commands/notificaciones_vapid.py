from django.conf import settings
from django.core.management.base import BaseCommand

from notificaciones.webpush import generar_claves


class Command(BaseCommand):
    help = 'Genera las claves VAPID para las notificaciones push (se pegan en el .env del Hub).'

    def add_arguments(self, parser):
        parser.add_argument('--forzar', action='store_true', help='Generar aunque ya haya claves configuradas.')

    def handle(self, *args, forzar=False, **opts):
        if getattr(settings, 'WEBPUSH_VAPID_PRIVATE', '') and not forzar:
            self.stderr.write(self.style.WARNING(
                'Ya hay claves configuradas. Si las cambiás, todos tienen que volver a activar las notificaciones.\n'
                'Usá --forzar si igual querés generar otras.'))
            return
        c = generar_claves()
        self.stdout.write('# Pegá esto en el .env del Hub y reiniciá el servicio:')
        self.stdout.write(f"WEBPUSH_VAPID_PUBLIC={c['publica']}")
        self.stdout.write(f"WEBPUSH_VAPID_PRIVATE={c['privada']}")
        self.stdout.write('WEBPUSH_CONTACTO=mailto:postmaster@corexit.tech')
