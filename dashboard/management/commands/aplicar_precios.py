"""Aplica los aumentos de precio programados que ya están vigentes. Programarlo una vez por día (00:05)."""
from django.core.management.base import BaseCommand

from dashboard.servicios import precios


class Command(BaseCommand):
    help = 'Aplica los cambios de precio programados cuya fecha ya llegó'

    def handle(self, *args, **options):
        n = precios.aplicar_vencidos()
        self.stdout.write(self.style.SUCCESS(f'{n} cambio(s) de precio aplicados'))
