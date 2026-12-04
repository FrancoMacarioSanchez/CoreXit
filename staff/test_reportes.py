from datetime import timedelta
from decimal import Decimal

from django.contrib.auth.models import User
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from dashboard.models import ClienteProfile, Contratacion, FacturaCliente, PlanServicio, Servicio
from dashboard.servicios.reportes import Reporte, _restar_meses


class ReportesTests(TestCase):
    def setUp(self):
        self.staff = User.objects.create_user('st', password='x', is_staff=True)
        s = Servicio.objects.create(nombre='GestionAR', slug='gestionar', prefijo='GES', color='#6366f1')
        self.plan = PlanServicio.objects.create(servicio=s, nombre='Pro', precio_mensual=Decimal('10000'),
                                                precio_anual=Decimal('120000'))
        u = User.objects.create_user('cli', password='x')
        self.cli = ClienteProfile.objects.create(user=u, nombre='Ana', empresa='Kiosco Ana')
        hoy = timezone.localdate()
        self.c1 = Contratacion.objects.create(cliente=self.cli, plan=self.plan, fecha_inicio=hoy - timedelta(days=40),
                                              fecha_vencimiento=hoy + timedelta(days=20), estado='activo')
        Contratacion.objects.create(cliente=self.cli, plan=self.plan, fecha_inicio=hoy - timedelta(days=200),
                                    fecha_vencimiento=hoy - timedelta(days=10), estado='historico', frecuencia_pago='anual')
        FacturaCliente.objects.create(cliente=self.cli, contratacion=self.c1, periodo_facturado='x', monto=Decimal('10000'),
                                      fecha_vencimiento=hoy, estado='pagado', fecha_pago=timezone.now(), metodo_pago='mercadopago')
        FacturaCliente.objects.create(cliente=self.cli, contratacion=self.c1, periodo_facturado='y', monto=Decimal('5000'),
                                      fecha_vencimiento=hoy - timedelta(days=3), estado='pendiente')

    def test_restar_meses(self):
        from datetime import date
        self.assertEqual(_restar_meses(date(2026, 1, 15), 1), date(2025, 12, 1))
        self.assertEqual(_restar_meses(date(2026, 11, 1), -3), date(2027, 2, 1))

    def test_kpis_y_series(self):
        r = Reporte(12)
        k = r.kpis()
        self.assertEqual(k['mrr']['valor'], Decimal('10000'))
        self.assertEqual(k['cobrado']['valor'], Decimal('10000'))
        self.assertEqual(k['bajas']['valor'], 1)
        self.assertEqual(k['vencido_monto'], Decimal('5000'))
        s = r.series()
        self.assertEqual(len(s['labels']), 12)
        self.assertEqual(sum(s['cobrado']), 10000)
        self.assertEqual(s['mrr'][-1], 10000)
        d = r.distribuciones()
        self.assertEqual(d['mrr_servicio']['labels'], ['GestionAR'])
        self.assertEqual(d['metodos']['labels'], ['Mercado Pago'])
        self.assertEqual(r.top_clientes()[0]['nombre'], 'Kiosco Ana')

    def test_pagina_y_csv(self):
        self.client.force_login(self.staff)
        r = self.client.get(reverse('staff:reportes') + '?periodo=6')
        self.assertContains(r, 'Cobrado en el período')
        self.assertContains(r, 'g-ingresos')
        r = self.client.get(reverse('staff:reportes') + '?periodo=3&formato=csv')
        self.assertEqual(r['Content-Type'], 'text/csv; charset=utf-8')
        self.assertIn('Mes;Facturado;Cobrado', r.content.decode('utf-8-sig'))

    def test_solo_staff(self):
        self.client.force_login(User.objects.get(username='cli'))
        self.assertNotEqual(self.client.get(reverse('staff:reportes')).status_code, 200)
