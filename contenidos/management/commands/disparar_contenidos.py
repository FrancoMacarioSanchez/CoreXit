from django.core.management.base import BaseCommand

from contenidos.servicio import disparar


class Command(BaseCommand):
    help = ('Avisa las piezas del plan de contenidos cuya fecha llegó. '
            'También lo hace `publicar_instagram`, así que alcanza con ese cron.')

    def handle(self, *args, **opts):
        self.stdout.write(f'{disparar()} aviso(s) enviados.')
