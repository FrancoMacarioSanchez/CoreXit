from django.core.management.base import BaseCommand

from novedades.servicio import avisar_pendientes


class Command(BaseCommand):
    help = 'Avisa las novedades programadas que ya se publicaron. También lo hace `publicar_instagram`.'

    def handle(self, *args, **opts):
        self.stdout.write(f'{avisar_pendientes()} novedad(es) avisadas.')
