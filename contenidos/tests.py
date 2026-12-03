from datetime import timedelta
from unittest import mock

from django.contrib.auth.models import User
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from dashboard.models import Servicio
from igportal.models import ConfiguracionInstagram, PublicacionInstagram

from . import servicio as plan
from .models import Pieza


class Base(TestCase):
    def setUp(self):
        self.staff = User.objects.create_user('ana', password='x', is_staff=True, first_name='Ana')
        self.cliente = User.objects.create_user('cli', password='x')
        self.entrenar = Servicio.objects.create(nombre='EntrenAR', slug='entrenar', prefijo='ent', color='#ff5722')
        self.rumbo = Servicio.objects.create(nombre='Rumbo', slug='rumbo', prefijo='rum', color='#0ea5e9')
        self.ig_corex = ConfiguracionInstagram.objects.create(nombre='CoreX', access_token='T1')
        self.ig_ent = ConfiguracionInstagram.objects.create(nombre='EntrenAR IG', access_token='T2', servicio=self.entrenar)
        self.client.force_login(self.staff)
        self.manana = timezone.now() + timedelta(days=1)

    def pieza(self, **kw):
        datos = dict(titulo='Rutina de 20 minutos', servicio=self.entrenar, canal='instagram', formato='post',
                     media_url='https://cdn.example.com/foto.jpg', copy='¡Probala!', creado_por=self.staff)
        datos.update(kw)
        return Pieza.objects.create(**datos)


class AccesoTests(Base):
    def test_solo_staff(self):
        self.client.force_login(self.cliente)
        for nombre in ('contenidos:calendario', 'contenidos:tablero', 'contenidos:nueva'):
            self.assertEqual(self.client.get(reverse(nombre)).status_code, 302)

    def test_en_el_menu(self):
        r = self.client.get(reverse('staff:inicio'))
        self.assertContains(r, 'Plan de contenidos')


class IdeasYCalendarioTests(Base):
    def test_anotar_idea_rapida(self):
        r = self.client.post(reverse('contenidos:tablero'), {'titulo': 'Antes y después de un alumno', 'servicio': self.entrenar.pk,
                                                             'canal': 'tiktok', 'formato': 'reel'})
        self.assertEqual(r.status_code, 302)
        p = Pieza.objects.get()
        self.assertEqual((p.estado, p.servicio, p.canal, p.creado_por), ('idea', self.entrenar, 'tiktok', self.staff))

    def test_cada_sistema_ve_su_contenido(self):
        self.pieza(titulo='De EntrenAR', fecha=self.manana)
        self.pieza(titulo='De Rumbo', servicio=self.rumbo, fecha=self.manana)
        self.pieza(titulo='De CoreX', servicio=None, fecha=self.manana)
        mes = f'?mes={timezone.localdate(self.manana):%Y-%m}'
        r = self.client.get(reverse('contenidos:calendario') + mes)
        for t in ('De EntrenAR', 'De Rumbo', 'De CoreX'):
            self.assertContains(r, t)
        r = self.client.get(reverse('contenidos:calendario') + mes + f'&s={self.rumbo.pk}')
        self.assertContains(r, 'De Rumbo')
        self.assertNotContains(r, 'De EntrenAR')
        r = self.client.get(reverse('contenidos:tablero') + '?s=corex')
        self.assertContains(r, 'De CoreX')
        self.assertNotContains(r, 'De Rumbo')

    def test_mover_en_el_calendario_conserva_la_hora(self):
        p = self.pieza(estado='idea', fecha=None)
        r = self.client.post(reverse('contenidos:mover', args=[p.pk]), {'fecha': '2027-01-15'}, content_type='application/json')
        self.assertEqual(r.json()['ok'], True)
        p.refresh_from_db()
        self.assertEqual(timezone.localtime(p.fecha).strftime('%Y-%m-%d %H:%M'), '2027-01-15 10:00')
        self.assertEqual(p.estado, 'produccion')   # una idea agendada pasa a producción
        p.fecha = timezone.make_aware(timezone.datetime(2027, 1, 15, 18, 30))
        p.save()
        self.client.post(reverse('contenidos:mover', args=[p.pk]), {'fecha': '2027-01-20'}, content_type='application/json')
        p.refresh_from_db()
        self.assertEqual(timezone.localtime(p.fecha).strftime('%d %H:%M'), '20 18:30')
        self.client.post(reverse('contenidos:mover', args=[p.pk]), {'fecha': None}, content_type='application/json')
        p.refresh_from_db()
        self.assertIsNone(p.fecha)

    def test_nueva_desde_un_dia_del_calendario(self):
        r = self.client.get(reverse('contenidos:nueva') + f'?fecha=2027-02-03&s={self.rumbo.pk}')
        self.assertContains(r, '2027-02-03T10:00')
        self.assertContains(r, f'<option value="{self.rumbo.pk}" selected>')


class InstagramTests(Base):
    def test_programar_usa_la_cuenta_del_sistema(self):
        p = self.pieza(fecha=self.manana)
        pub = plan.programar_en_instagram(p, self.staff)
        self.assertEqual((pub.cuenta, pub.estado, pub.tipo, pub.caption), (self.ig_ent, 'programada', 'IMAGE', '¡Probala!'))
        self.assertEqual(pub.programada_para, self.manana)
        p.refresh_from_db()
        self.assertEqual(p.estado, 'programada')
        self.assertTrue(p.automatica)

    def test_corex_usa_la_cuenta_de_corex_y_la_cuenta_elegida_gana(self):
        p = self.pieza(servicio=None, fecha=self.manana)
        self.assertEqual(plan.programar_en_instagram(p).cuenta, self.ig_corex)
        otra = self.pieza(fecha=self.manana, cuenta=self.ig_corex)
        self.assertEqual(plan.programar_en_instagram(otra).cuenta, self.ig_corex)

    def test_falta_lo_necesario(self):
        p = self.pieza(fecha=timezone.now() - timedelta(hours=1), media_url='', formato='carrusel')
        with self.assertRaises(plan.ErrorPlan) as e:
            plan.programar_en_instagram(p)
        texto = str(e.exception)
        self.assertIn('formato', texto)
        self.assertIn('URL', texto)
        self.assertIn('fecha futura', texto)
        self.assertFalse(PublicacionInstagram.objects.exists())

    def test_mover_una_programada_mueve_la_publicacion(self):
        p = self.pieza(fecha=self.manana)
        pub = plan.programar_en_instagram(p)
        r = self.client.post(reverse('contenidos:mover', args=[p.pk]), {'fecha': (self.manana + timedelta(days=3)).date().isoformat()},
                             content_type='application/json')
        self.assertTrue(r.json()['ok'])
        pub.refresh_from_db()
        self.assertEqual(timezone.localdate(pub.programada_para), (timezone.localtime(self.manana) + timedelta(days=3)).date())
        r = self.client.post(reverse('contenidos:mover', args=[p.pk]), {'fecha': '2020-01-01'}, content_type='application/json')
        self.assertEqual(r.status_code, 409)
        r = self.client.post(reverse('contenidos:mover', args=[p.pk]), {'fecha': None}, content_type='application/json')
        self.assertEqual(r.status_code, 409)

    def test_tablero_arrastrar_a_programada_y_volver(self):
        p = self.pieza(fecha=self.manana, estado='lista')
        url = reverse('contenidos:estado', args=[p.pk])
        r = self.client.post(url, {'estado': 'programada'}, content_type='application/json')
        self.assertTrue(r.json()['ok'])
        self.assertEqual(PublicacionInstagram.objects.get().estado, 'programada')
        self.client.post(url, {'estado': 'lista'}, content_type='application/json')
        self.assertEqual(PublicacionInstagram.objects.get().estado, 'borrador')
        p.refresh_from_db()
        self.assertEqual(p.estado, 'lista')
        sin_archivo = self.pieza(media_url='', fecha=self.manana)
        r = self.client.post(reverse('contenidos:estado', args=[sin_archivo.pk]), {'estado': 'programada'}, content_type='application/json')
        self.assertEqual(r.status_code, 409)
        r = self.client.post(url, {'estado': 'publicada'}, content_type='application/json')
        self.assertEqual(r.status_code, 400)

    def test_formulario_guardar_y_programar(self):
        datos = {'servicio': self.entrenar.pk, 'titulo': 'Reel de la semana', 'estado': 'lista', 'canal': 'instagram',
                 'formato': 'reel', 'cuenta': '', 'fecha': timezone.localtime(self.manana).strftime('%Y-%m-%dT%H:%M'),
                 'pilar': 'Educativo', 'responsable': self.staff.pk, 'idea': '', 'copy': 'Mirá esto',
                 'media_url': 'https://cdn.example.com/video.mp4', 'accion': 'programar'}
        r = self.client.post(reverse('contenidos:nueva'), datos)
        p = Pieza.objects.get()
        self.assertRedirects(r, reverse('contenidos:editar', args=[p.pk]))
        self.assertEqual(p.publicacion.tipo, 'REELS')
        self.assertEqual(p.publicacion.cuenta, self.ig_ent)
        # Cambiar el texto actualiza la publicación programada
        self.client.post(reverse('contenidos:editar', args=[p.pk]), {**datos, 'copy': 'Texto nuevo', 'estado': 'programada',
                                                                     'accion': 'guardar'})
        self.assertEqual(PublicacionInstagram.objects.get().caption, 'Texto nuevo')
        # Una cuenta de otro sistema no se acepta
        r = self.client.post(reverse('contenidos:editar', args=[p.pk]), {**datos, 'cuenta': self.ig_ent.pk, 'servicio': self.rumbo.pk})
        self.assertContains(r, 'Esa cuenta es de EntrenAR')

    def test_publicada_se_refleja_y_no_se_edita(self):
        p = self.pieza(fecha=self.manana)
        pub = plan.programar_en_instagram(p)
        pub.estado, pub.publicada_en = 'publicada', timezone.now()
        pub.save()
        plan.sincronizar()
        p.refresh_from_db()
        self.assertEqual(p.estado, 'publicada')
        self.assertFalse(p.editable)
        r = self.client.post(reverse('contenidos:mover', args=[p.pk]), {'fecha': '2027-05-01'}, content_type='application/json')
        self.assertEqual(r.status_code, 409)


class AvisosTests(Base):
    def test_avisa_lo_que_no_sale_solo_una_sola_vez(self):
        hace_un_rato = timezone.now() - timedelta(minutes=2)
        tiktok = self.pieza(titulo='Video TikTok', canal='tiktok', formato='reel', fecha=hace_un_rato, estado='lista',
                            responsable=self.staff)
        auto = self.pieza(fecha=self.manana)
        plan.programar_en_instagram(auto)
        Pieza.objects.filter(pk=auto.pk).update(fecha=hace_un_rato)
        PublicacionInstagram.objects.update(programada_para=hace_un_rato)
        futura = self.pieza(canal='linkedin', fecha=self.manana)
        with mock.patch('notificaciones.servicio.notificar') as notificar:
            self.assertEqual(plan.disparar(), 1)
            self.assertEqual(plan.disparar(), 0)
        destino, titulo = notificar.call_args[0][:2]
        self.assertEqual(destino, self.staff)
        self.assertEqual(titulo, 'Hoy sale: Video TikTok')
        tiktok.refresh_from_db()
        futura.refresh_from_db()
        self.assertTrue(tiktok.avisada)
        self.assertFalse(futura.avisada)

    def test_mover_vuelve_a_avisar(self):
        p = self.pieza(canal='email', fecha=timezone.now() - timedelta(minutes=1))
        with mock.patch('notificaciones.servicio.notificar'):
            plan.disparar()
        plan.mover(Pieza.objects.get(pk=p.pk), self.manana)
        self.assertFalse(Pieza.objects.get(pk=p.pk).avisada)

    def test_el_cron_de_instagram_tambien_avisa(self):
        from io import StringIO

        from django.core.management import call_command
        self.pieza(canal='blog', fecha=timezone.now() - timedelta(minutes=1))
        salida = StringIO()
        with mock.patch('notificaciones.servicio.notificar'):
            call_command('publicar_instagram', stdout=salida)
        self.assertIn('1 aviso(s) del plan de contenidos', salida.getvalue())


class SincronizarTests(Base):
    def test_cambios_hechos_desde_instagram(self):
        p = self.pieza(fecha=self.manana)
        pub = plan.programar_en_instagram(p)
        otra = self.manana + timedelta(days=2)
        PublicacionInstagram.objects.filter(pk=pub.pk).update(programada_para=otra)
        plan.sincronizar()
        p.refresh_from_db()
        self.assertEqual(p.fecha, otra)
        pub.delete()
        plan.sincronizar()
        p.refresh_from_db()
        self.assertEqual((p.estado, p.publicacion), ('lista', None))
