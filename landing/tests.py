from io import StringIO

from django.core.management import call_command
from django.test import TestCase
from django.urls import reverse

from dashboard.models import MetricaServicio, PlanServicio, Servicio


class NexoRetailLandingTests(TestCase):
    def test_sin_planes(self):
        r = self.client.get(reverse('nexoretail'))
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, 'Tu corralón,')
        self.assertContains(r, 'se publican muy pronto')

    def test_setup_y_planes_desde_la_base(self):
        call_command('corex_setup', 'nexoretail', '--api-url', 'https://rtlapi.corexit.tech/corex/v1/',
                     '--api-token', 'tok', stdout=StringIO())
        s = Servicio.objects.get(slug='nexoretail')
        self.assertTrue(s.tiene_api)
        self.assertEqual(s.prefijo, 'rtl')
        self.assertTrue(MetricaServicio.objects.filter(servicio=s, clave='solicitudes_web').exists())

        call_command('seed_planes_nexoretail', stdout=StringIO())
        call_command('seed_planes_nexoretail', stdout=StringIO())  # idempotente
        plan = PlanServicio.objects.get(servicio=s, nombre='Corralón')
        r = self.client.get(reverse('nexoretail'))
        self.assertContains(r, 'Previsualizador de obra: paredes')
        self.assertContains(r, 'Disponible pronto')  # sin precio todavía

        plan.precio_mensual, plan.precio_anual = 45000, 450000
        plan.save()
        r = self.client.get(reverse('nexoretail'))
        self.assertContains(r, reverse('registro_plan', args=[plan.id, 'mensual']))
        self.assertContains(r, 'data-mensual="45000"')

    def test_home_enlaza_la_landing(self):
        self.assertContains(self.client.get(reverse('landing-home')), reverse('nexoretail'))
