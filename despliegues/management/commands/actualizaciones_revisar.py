from django.core.management.base import BaseCommand

from despliegues import servicio


class Command(BaseCommand):
    help = 'Revisa si hay commits nuevos en los repositorios de cada sistema y avisa a los desarrolladores.'

    def add_arguments(self, parser):
        parser.add_argument('--sin-avisos', action='store_true', help='No mandar notificaciones push.')

    def handle(self, *args, **opts):
        servicio.sincronizar_pendientes()
        try:
            repos = servicio.revisar_todos(avisar=not opts['sin_avisos'])
        except servicio.AgenteError as e:
            self.stderr.write(f'Agente: {e}')
            return
        for r in repos:
            estado = f'{r.pendientes} pendiente(s)' if r.pendientes else 'al día'
            self.stdout.write(f'{r.nombre}: {estado}{" · " + r.error if r.error else ""}')
