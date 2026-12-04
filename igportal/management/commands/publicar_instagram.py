from django.core.management.base import BaseCommand

from igportal.publicador import procesar_pendientes


class Command(BaseCommand):
    help = ('Publica en Instagram lo programado que ya venció (en todas las cuentas) y avisa las piezas del '
            'plan de contenidos que llegaron a su fecha. Programarlo cada 5 minutos (cron / tarea programada).')

    def handle(self, *args, **opts):
        n = procesar_pendientes()
        self.stdout.write(f'{n} publicación(es) procesadas.')
        from django.apps import apps
        if apps.is_installed('contenidos'):
            from contenidos.servicio import disparar
            self.stdout.write(f'{disparar()} aviso(s) del plan de contenidos.')
        if apps.is_installed('drive'):
            from drive.servicio import limpiar_temporales
            self.stdout.write(f'{limpiar_temporales()} copia(s) temporal(es) de Drive borradas del servidor.')
        if apps.is_installed('novedades'):
            from novedades.servicio import avisar_pendientes
            self.stdout.write(f'{avisar_pendientes()} novedad(es) programadas avisadas.')
