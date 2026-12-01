"""
Crea (o le cambia la contraseña a) la casilla de un usuario del Hub.

    python manage.py correo_casilla franco franco@corexit.tech --nombre "Franco Sánchez"
    python manage.py correo_casilla franco franco@corexit.tech --password   # solo nueva contraseña
"""
from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand, CommandError

from correo import cuentas
from correo.models import Casilla


class Command(BaseCommand):
    help = 'Crea la casilla de correo de un usuario del equipo'

    def add_arguments(self, parser):
        parser.add_argument('usuario')
        parser.add_argument('direccion')
        parser.add_argument('--nombre', default='')
        parser.add_argument('--password', action='store_true', help='Solo genera una contraseña nueva')

    def handle(self, *args, usuario, direccion, nombre, password, **o):
        User = get_user_model()
        user = User.objects.filter(username=usuario).first()
        if not user:
            raise CommandError(f'No existe el usuario {usuario}.')
        if not user.is_staff:
            raise CommandError(f'{usuario} no es staff: el correo es solo para el equipo.')
        try:
            direccion = cuentas.validar_direccion(direccion)
            clave = cuentas.generar_password()
            cuentas.guardar(direccion, clave)
        except cuentas.CuentaError as e:
            raise CommandError(str(e)) from e
        casilla, creada = Casilla.objects.update_or_create(usuario=user, defaults={
            'direccion': direccion, 'activa': True, **({'nombre_visible': nombre} if nombre else {})})
        self.stdout.write(self.style.SUCCESS(f'{"Creada" if creada else "Actualizada"}: {direccion}'))
        self.stdout.write(f'Contraseña para usarla en el celular: {clave}  (anotala, no se guarda en el Hub)')
