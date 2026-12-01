"""Carga (o actualiza) el plan de Nexo Retail que se vende desde la landing (/nexoretail/).

    python manage.py seed_planes_nexoretail

- Idempotente. NO pisa precios ni links de Mercado Pago cargados en el admin: un plan nuevo queda en $0
  y la landing lo muestra como «Próximamente» hasta que le pongas precio (Admin → Planes).
- Nexo Retail hoy no aplica límites por plan: el plan describe lo que incluye. Si después sumás planes
  en el admin (p. ej. «Mayorista»), la landing los muestra solos, ordenados por precio.
"""
from django.core.management.base import BaseCommand
from django.db import transaction

from dashboard.models import PlanServicio, Servicio

PLANES = [
    {
        'nombre': 'Corralón',
        'descripcion': (
            "Presupuestos, ventas y clientes con cuenta corriente\n"
            "Stock, proveedores e ingreso de mercadería\n"
            "Previsualizador de obra: paredes, losas, pisos y revoques con aberturas\n"
            "Informe de obra en PDF con cada elemento en detalle\n"
            "Calculadora pública para tus clientes (sin precios)\n"
            "Envíos con vehículos y choferes\n"
            "Informes de gestión con exportación a CSV\n"
            "Usuarios y roles para tu equipo"
        ),
    },
]


class Command(BaseCommand):
    help = 'Carga el plan Corralón de Nexo Retail (idempotente)'

    @transaction.atomic
    def handle(self, *args, **opts):
        servicio = Servicio.objects.filter(slug='nexoretail').first()
        if servicio is None:
            self.stderr.write(self.style.ERROR(
                'Primero corré: python manage.py corex_setup nexoretail --api-url ... --api-token ...'))
            return
        for cfg in PLANES:
            plan, creado = PlanServicio.objects.get_or_create(
                servicio=servicio, nombre=cfg['nombre'], defaults={'activo': True})
            plan.descripcion = cfg['descripcion']
            plan.activo = True
            plan.save()
            precio = f'${plan.precio_mensual:.0f}/mes' if plan.precio_mensual else 'SIN PRECIO (cargalo en el admin)'
            self.stdout.write(self.style.SUCCESS(f"{'Creado' if creado else 'Actualizado'}: {plan.nombre} ({precio})"))
