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


class LandingsNuevasTests(TestCase):
    def setUp(self):
        self.ent = Servicio.objects.create(nombre='EntrenAR', slug='entrenar', prefijo='ENT')
        self.rum = Servicio.objects.create(nombre='Rumbo', slug='rumbo', prefijo='RUM')

    def test_entrenar_con_planes_del_hub(self):
        PlanServicio.objects.create(servicio=self.ent, nombre='Gratis')
        pro = PlanServicio.objects.create(servicio=self.ent, nombre='Pro', precio_mensual=30000, precio_anual=300000,
                                          descripcion='- Socios ilimitados')
        r = self.client.get(reverse('entrenar'))
        self.assertContains(r, 'Tu gimnasio,')
        self.assertContains(r, 'Socios ilimitados')
        self.assertContains(r, reverse('registro_plan', args=[pro.id, 'mensual']))
        self.assertContains(r, 'ahorrás 17%')
        self.assertContains(r, '-17%')            # etiqueta del botón «Anual»
        self.assertContains(r, 'Empezar gratis')

    def test_rumbo_gratis_va_a_la_app(self):
        PlanServicio.objects.create(servicio=self.rum, nombre='Gratis')
        plus = PlanServicio.objects.create(servicio=self.rum, nombre='Plus', precio_mensual=3000)
        r = self.client.get(reverse('rumbo'))
        self.assertContains(r, 'href="https://enrumbo.com.ar/app/login"')
        self.assertContains(r, reverse('registro_plan', args=[plus.id, 'mensual']))
        self.assertNotContains(r, 'data-billing="anual"')   # ningún plan tiene precio anual
        self.assertNotContains(r, 'data-anual-ok')

    def test_home_y_menu_enlazan_todos_los_productos(self):
        r = self.client.get(reverse('landing-home'))
        for nombre in ('facturar', 'gestionar', 'nexoretail', 'entrenar', 'rumbo'):
            self.assertContains(r, reverse(nombre))
        r = self.client.get(reverse('facturar'))
        self.assertContains(r, reverse('rumbo'))            # menú «Productos» y pie en todas las landings
        self.assertContains(r, 'rel="canonical"')


class ContactoTests(TestCase):
    def test_consulta_a_medida_crea_tarea(self):
        from dashboard.models import Ticket
        r = self.client.post(reverse('landing-contacto'), {'nombre': 'Acme', 'email': 'a@acme.com',
                                                            'mensaje': 'Necesito un sistema de turnos'})
        self.assertEqual(r.url, '/?enviado=1#a-medida')
        t = Ticket.objects.get()
        self.assertEqual((t.tipo, t.cliente), ('desarrollo', None))
        self.assertIn('a@acme.com', t.descripcion)
        self.assertContains(self.client.get('/?enviado=1'), 'Recibimos tu consulta')
        self.client.post(reverse('landing-contacto'), {'nombre': 'Bot', 'email': 'b@b.com', 'mensaje': 'x' * 20,
                                                       'sitio': 'spam'})
        self.assertEqual(Ticket.objects.count(), 1)
