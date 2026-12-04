from datetime import date, timedelta
from unittest import mock

from django.contrib.auth.models import Group, User
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from dashboard.models import ClienteProfile, Contratacion, PlanServicio, Servicio

from . import servicio
from .models import Lectura, Novedad


class Base(TestCase):
    def setUp(self):
        self.admin = User.objects.create_user('admin', password='x', is_staff=True, is_superuser=True)
        self.empleado = User.objects.create_user('emp', password='x', is_staff=True)
        self.entrenar = Servicio.objects.create(nombre='EntrenAR', slug='entrenar', prefijo='ent', color='#ff5722')
        self.rumbo = Servicio.objects.create(nombre='Rumbo', slug='rumbo', prefijo='rum')
        plan = PlanServicio.objects.create(servicio=self.entrenar, nombre='Pro', precio_mensual=1000)
        self.gym = self._cliente('gym', 'Iron Gym')
        self.otro = self._cliente('otro', 'Kiosco')
        Contratacion.objects.create(cliente=self.gym, plan=plan, fecha_inicio=date.today(),
                                    fecha_vencimiento=date.today() + timedelta(days=30), estado='activo')

    def _cliente(self, username, empresa):
        u = User.objects.create_user(username, password='x')
        return ClienteProfile.objects.create(user=u, nombre=empresa, empresa=empresa)

    def nov(self, **kw):
        datos = dict(titulo='Hola', cuerpo='Texto', estado='publicada', audiencia='clientes', creado_por=self.admin)
        datos.update(kw)
        clientes = datos.pop('clientes', None)
        n = Novedad.objects.create(**datos)
        if clientes:
            n.clientes.set(clientes)
        return n


class AlcanceTests(Base):
    def test_cada_uno_ve_lo_suyo(self):
        general = self.nov(titulo='Para todos los clientes')
        de_entrenar = self.nov(titulo='Solo EntrenAR', alcance='servicio', servicio=self.entrenar)
        de_rumbo = self.nov(titulo='Solo Rumbo', alcance='servicio', servicio=self.rumbo)
        puntual = self.nov(titulo='Para el kiosco', alcance='clientes', clientes=[self.otro])
        interna = self.nov(titulo='Interna', audiencia='equipo')
        ambos = self.nov(titulo='Para todos', audiencia='todos')
        borrador = self.nov(titulo='Borrador', estado='borrador')
        futura = self.nov(titulo='Futura', publicar_desde=timezone.now() + timedelta(days=1))
        vencida = self.nov(titulo='Vencida', visible_hasta=timezone.now() - timedelta(minutes=1))

        def ve(user):
            return set(Novedad.visibles_para(user))
        self.assertEqual(ve(self.gym.user), {general, de_entrenar, ambos})
        self.assertEqual(ve(self.otro.user), {general, puntual, ambos})
        self.assertEqual(ve(self.empleado), {interna, ambos})
        for n in (de_rumbo, borrador, futura, vencida):
            self.assertNotIn(n, ve(self.gym.user))
        self.assertEqual(set(de_entrenar.destinatarios()), {self.gym.user})
        self.assertEqual(set(ambos.destinatarios()), {self.admin, self.empleado, self.gym.user, self.otro.user})


class VistasTests(Base):
    def test_cliente_lee_en_el_portal_y_se_marca_leida(self):
        n = self.nov(titulo='Nueva facturación', cuerpo='Mirá https://corex.com.ar')
        self.client.force_login(self.gym.user)
        r = self.client.get(reverse('portal:inicio'))
        self.assertContains(r, 'Nueva facturación')          # destacada en el inicio
        r = self.client.get(reverse('novedades:feed'))
        self.assertContains(r, 'Nueva facturación')
        self.assertContains(r, 'Portal de clientes')                  # usa el menú del portal
        r = self.client.get(reverse('novedades:detalle', args=[n.pk]))
        self.assertContains(r, 'href="https://corex.com.ar"')
        self.assertTrue(Lectura.objects.filter(novedad=n, usuario=self.gym.user).exists())
        self.assertEqual(servicio.sin_leer(self.gym.user).count(), 0)

    def test_no_ve_lo_ajeno(self):
        n = self.nov(alcance='clientes', clientes=[self.otro])
        self.client.force_login(self.gym.user)
        self.assertEqual(self.client.get(reverse('novedades:detalle', args=[n.pk])).status_code, 404)
        self.assertEqual(self.client.get(reverse('novedades:gestion')).status_code, 302)

    def test_empleado_ve_las_internas_pero_no_publica(self):
        self.nov(titulo='Reunión el lunes', audiencia='equipo')
        self.client.force_login(self.empleado)
        r = self.client.get(reverse('novedades:feed'))
        self.assertContains(r, 'Reunión el lunes')
        self.assertContains(r, 'Backoffice')
        self.assertNotContains(r, 'Nueva novedad')
        self.assertRedirects(self.client.get(reverse('novedades:nueva')), reverse('novedades:feed'))
        Group.objects.get(name='Administradores').user_set.add(self.empleado)
        self.assertEqual(self.client.get(reverse('novedades:nueva')).status_code, 200)

    def test_marcar_todas(self):
        self.nov(); self.nov(audiencia='todos')
        self.client.force_login(self.gym.user)
        self.client.post(reverse('novedades:marcar_todas'))
        self.assertEqual(servicio.sin_leer(self.gym.user).count(), 0)


class PublicarTests(Base):
    def datos(self, **kw):
        d = {'titulo': 'Mantenimiento', 'tipo': 'mantenimiento', 'cuerpo': 'El sábado de 2 a 4.', 'audiencia': 'clientes',
             'alcance': 'servicio', 'servicio': self.entrenar.pk, 'link_url': '', 'link_texto': '', 'notificar': 'on',
             'publicar_desde': timezone.localtime().strftime('%Y-%m-%dT%H:%M'), 'visible_hasta': '', 'accion': 'publicar'}
        d.update(kw)
        return d

    def test_publicar_avisa_a_los_destinatarios(self):
        self.client.force_login(self.admin)
        with mock.patch('notificaciones.servicio.notificar') as notificar:
            r = self.client.post(reverse('novedades:nueva'), self.datos())
        self.assertRedirects(r, reverse('novedades:gestion'))
        n = Novedad.objects.get()
        self.assertEqual((n.estado, n.notificada), ('publicada', True))
        self.assertEqual(notificar.call_args[0][0], [self.gym.user])
        self.assertContains(self.client.get(reverse('novedades:gestion')), 'Clientes de EntrenAR')

    def test_borrador_y_validaciones(self):
        self.client.force_login(self.admin)
        r = self.client.post(reverse('novedades:nueva'), self.datos(servicio=''))
        self.assertContains(r, 'Elegí el sistema')
        r = self.client.post(reverse('novedades:nueva'), self.datos(alcance='clientes'))
        self.assertContains(r, 'Elegí al menos un cliente')
        with mock.patch('notificaciones.servicio.notificar') as notificar:
            self.client.post(reverse('novedades:nueva'), self.datos(accion='borrador'))
        self.assertEqual(Novedad.objects.get().estado, 'borrador')
        notificar.assert_not_called()

    def test_programada_avisa_cuando_llega_la_hora(self):
        n = self.nov(notificar=True, publicar_desde=timezone.now() + timedelta(hours=2))
        with mock.patch('notificaciones.servicio.notificar') as notificar:
            self.assertEqual(servicio.avisar_pendientes(), 0)
            Novedad.objects.filter(pk=n.pk).update(publicar_desde=timezone.now() - timedelta(minutes=1))
            self.assertEqual(servicio.avisar_pendientes(), 1)
            self.assertEqual(servicio.avisar_pendientes(), 0)
        self.assertEqual(notificar.call_count, 1)

    def test_el_cron_de_instagram_tambien_avisa(self):
        from io import StringIO

        from django.core.management import call_command
        self.nov(notificar=True)
        salida = StringIO()
        with mock.patch('notificaciones.servicio.notificar'):
            call_command('publicar_instagram', stdout=salida)
        self.assertIn('1 novedad(es) programadas avisadas', salida.getvalue())


class PanelEjecutivoTests(Base):
    def test_el_inicio_de_staff_muestra_las_novedades(self):
        self.nov(titulo='Reunión el lunes', audiencia='equipo')
        self.nov(titulo='Solo para clientes')
        self.client.force_login(self.admin)
        r = self.client.get(reverse('staff:inicio'))
        self.assertContains(r, 'Reunión el lunes')
        self.assertNotContains(r, 'Solo para clientes')
        self.assertContains(r, '1 sin leer')
        self.assertContains(r, reverse('novedades:nueva'))
