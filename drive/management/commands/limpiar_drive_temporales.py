from django.core.management.base import BaseCommand

from drive.servicio import limpiar_temporales


class Command(BaseCommand):
    help = ('Borra del servidor las copias temporales de Drive que ya no usa ninguna publicación de Instagram. '
            'También corre dentro de publicar_instagram, así que no hace falta programarlo aparte.')

    def handle(self, *args, **opts):
        self.stdout.write(f'{limpiar_temporales()} copia(s) temporal(es) de Drive borradas del servidor.')
