import json
from unittest import mock

from cryptography.hazmat.primitives.asymmetric import ec
from django.contrib.auth.models import User
from django.test import TestCase, override_settings
from django.urls import reverse

from correo.models import Casilla
from dashboard.models import ClienteProfile, Ticket, TicketMensaje

from . import webpush
from .models import Preferencias, Suscripcion

CLAVES = webpush.generar_claves()
PUSH = dict(WEBPUSH_VAPID_PUBLIC=CLAVES['publica'], WEBPUSH_VAPID_PRIVATE=CLAVES['privada'], WEBPUSH_SINCRONICO=True)


def navegador():
    """Simula las claves que genera un navegador al suscribirse."""
    privada = ec.generate_private_key(ec.SECP256R1())
    auth = webpush.b64u(b'0123456789abcdef')
    return privada, webpush.b64u(webpush._publica_cruda(privada.public_key())), auth


class WebPushTests(TestCase):
    def test_cifrado_ida_y_vuelta(self):
        privada, p256dh, auth = navegador()
        cuerpo = webpush.cifrar('Hola ñandú 📬'.encode(), p256dh, auth)
        self.assertEqual(cuerpo[16:20], (4096).to_bytes(4, 'big'))
        self.assertEqual(cuerpo[20], 65)
        self.assertEqual(webpush.descifrar(cuerpo, privada, auth).decode(), 'Hola ñandú 📬')

    def test_vector_rfc8291(self):
        """Ejemplo del apéndice A del RFC 8291."""
        ua_priv = webpush.cargar_privada('q1dXpw3UpT5VOmu_cf_v6ih07Aems3njxI-JWgLcM94')
        as_priv = webpush.cargar_privada('yfWPiYE-n46HLnH0KqZOF1fJJU3MYrct3AELtAQ-oRw')
        cuerpo = webpush.cifrar(b'When I grow up, I want to be a watermelon',
                                'BCVxsr7N_eNgVRqvHtD0zTZsEc6-VV-JvLexhqUzORcxaOzi6-AYWXvTBHm4bjyPjs7Vd8pZGH6SRpkNtoIAiw4',
                                'BTBZMqHH6r4Tts7J_aSIgg', sal=webpush.de_b64u('DGv6ra1nlYgDCS1FRnbzlw'), privada_efimera=as_priv)
        self.assertEqual(webpush.b64u(cuerpo),
                         'DGv6ra1nlYgDCS1FRnbzlwAAEABBBP4z9KsN6nGRTbVYI_c7VJSPQTBtkgcy27mlmlMoZIIgDll6e3vCYLocInmYWAmS6TlzAC8wEqKK6PBru3jl7A_yl95bQpu6cVPTpK4Mqgkf1CXztLVBSt2Ks3oZwbuwXPXLWyouBWLVWGNWQexSgSxsj_Qulcy4a-fN')
        self.assertEqual(webpush.descifrar(cuerpo, ua_priv, 'BTBZMqHH6r4Tts7J_aSIgg'), b'When I grow up, I want to be a watermelon')

    def test_jwt_vapid_verificable(self):
        from cryptography.hazmat.primitives import hashes
        from cryptography.hazmat.primitives.asymmetric.utils import encode_dss_signature
        jwt = webpush.jwt_vapid('https://fcm.googleapis.com/fcm/send/abc', CLAVES['privada'], 'mailto:a@b.c', ahora=1000)
        cab, cuerpo, firma = jwt.split('.')
        datos = json.loads(webpush.de_b64u(cuerpo))
        self.assertEqual(datos, {'aud': 'https://fcm.googleapis.com', 'exp': 1000 + 43200, 'sub': 'mailto:a@b.c'})
        crudo = webpush.de_b64u(firma)
        publica = ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), webpush.de_b64u(CLAVES['publica']))
        publica.verify(encode_dss_signature(int.from_bytes(crudo[:32], 'big'), int.from_bytes(crudo[32:], 'big')),
                       f'{cab}.{cuerpo}'.encode(), ec.ECDSA(hashes.SHA256()))


@override_settings(**PUSH)
class EventosTests(TestCase):
    def setUp(self):
        self.staff = User.objects.create_user('franco', password='x', is_staff=True)
        self.otro_staff = User.objects.create_user('ana', password='x', is_staff=True)
        self.cli_user = User.objects.create_user('cliente', password='x')
        self.cliente = ClienteProfile.objects.create(user=self.cli_user, nombre='Lucía')
        self.enviados = []
        for u in (self.staff, self.otro_staff, self.cli_user):
            _, p, a = navegador()
            Suscripcion.objects.create(usuario=u, endpoint=f'https://push.example/{u.username}', p256dh=p, auth=a)
        parche = mock.patch('notificaciones.webpush.enviar', side_effect=self._registrar)
        parche.start()
        self.addCleanup(parche.stop)

    def _registrar(self, endpoint, p256dh, auth, datos, *a, **kw):
        self.enviados.append((endpoint.rsplit('/', 1)[1], datos))
        return 201

    def quienes(self):
        return sorted(n for n, _ in self.enviados)

    def test_ticket_nuevo_avisa_al_staff(self):
        with self.captureOnCommitCallbacks(execute=True):
            t = Ticket.objects.create(cliente=self.cliente, asunto='No anda el POS', descripcion='x', tipo='soporte')
        self.assertEqual(self.quienes(), ['ana', 'franco'])
        self.assertEqual(self.enviados[0][1]['url'], reverse('staff:ticket', args=[t.pk]))
        self.assertIn('Lucía', self.enviados[0][1]['titulo'])

    def test_respuesta_del_cliente_va_al_asignado(self):
        t = Ticket.objects.create(cliente=self.cliente, asunto='Consulta', descripcion='x', tipo='soporte', asignado_a=self.staff)
        self.enviados.clear()
        with self.captureOnCommitCallbacks(execute=True):
            TicketMensaje.objects.create(ticket=t, autor=self.cli_user, mensaje='¿Novedades?')
        self.assertEqual(self.quienes(), ['franco'])

    def test_respuesta_del_staff_va_al_cliente_y_la_interna_no(self):
        t = Ticket.objects.create(cliente=self.cliente, asunto='Consulta', descripcion='x', tipo='soporte')
        self.enviados.clear()
        with self.captureOnCommitCallbacks(execute=True):
            TicketMensaje.objects.create(ticket=t, autor=self.staff, mensaje='Nota interna', interno=True)
        self.assertEqual(self.enviados, [])
        with self.captureOnCommitCallbacks(execute=True):
            TicketMensaje.objects.create(ticket=t, autor=self.staff, mensaje='Ya lo resolvimos')
        self.assertEqual(self.quienes(), ['cliente'])
        self.assertEqual(self.enviados[0][1]['url'], reverse('portal:ticket', args=[t.pk]))

    def test_preferencias_apagan_una_categoria(self):
        Preferencias.objects.create(usuario=self.otro_staff, soporte=False)
        with self.captureOnCommitCallbacks(execute=True):
            Ticket.objects.create(cliente=self.cliente, asunto='Algo', descripcion='x', tipo='soporte')
        self.assertEqual(self.quienes(), ['franco'])

    def test_suscripcion_vencida_se_borra(self):
        with mock.patch('notificaciones.webpush.enviar', side_effect=webpush.SuscripcionVencida('410')):
            with self.captureOnCommitCallbacks(execute=True):
                Ticket.objects.create(cliente=self.cliente, asunto='Algo', descripcion='x', tipo='soporte')
        self.assertFalse(Suscripcion.objects.filter(usuario__is_staff=True).exists())

    @override_settings(CORREO_BACKEND='correo.backends.memoria.MemoriaBackend')
    def test_mail_nuevo(self):
        from correo.backends import memoria
        from correo.management.commands.correo_notificar import revisar
        memoria._BUZONES.clear()
        casilla = Casilla.objects.create(usuario=self.staff, direccion='franco@corexit.tech')
        with self.captureOnCommitCallbacks(execute=True):
            self.assertEqual(revisar(casilla), 0)      # primera vez: solo anota
        casilla.refresh_from_db()
        self.assertIsNotNone(casilla.ultimo_uid_notificado)
        self.assertEqual(self.enviados, [])
        # llega un mail
        b = memoria._BUZONES['franco@corexit.tech']
        b['uid'] += 1
        b['carpetas']['inbox'].append({'uid': b['uid'], 'flags': set(), 'raw': memoria._raw(
            ('Lucía', 'lucia@x.com'), 'franco@corexit.tech', 'Pedido de presupuesto', 'Hola!', memoria.datetime.now().astimezone())})
        with self.captureOnCommitCallbacks(execute=True):
            self.assertEqual(revisar(casilla), 1)
        self.assertEqual(self.quienes(), ['franco'])
        datos = self.enviados[0][1]
        self.assertEqual(datos['titulo'], 'Lucía')
        self.assertIn('Pedido de presupuesto', datos['cuerpo'])
        self.assertEqual(datos['categoria'], 'correo')
        self.enviados.clear()
        casilla.refresh_from_db()
        with self.captureOnCommitCallbacks(execute=True):
            self.assertEqual(revisar(casilla), 0)       # no repite
        self.assertEqual(self.enviados, [])


@override_settings(**PUSH)
class VistasTests(TestCase):
    def setUp(self):
        self.u = User.objects.create_user('franco', password='x', is_staff=True)
        self.client.force_login(self.u)

    def test_manifest_y_sw(self):
        r = self.client.get('/manifest.webmanifest')
        self.assertEqual(r['Content-Type'], 'application/manifest+json')
        m = json.loads(r.content)
        self.assertEqual(m['display'], 'standalone')
        self.assertTrue(any(i['purpose'] == 'maskable' for i in m['icons']))
        r = self.client.get('/sw.js')
        self.assertEqual(r['Service-Worker-Allowed'], '/')
        self.assertIn(CLAVES['publica'], r.content.decode())
        self.assertIn("addEventListener('push'", r.content.decode())
        self.assertEqual(self.client.get('/offline/').status_code, 200)

    def test_suscribir_y_desuscribir(self):
        _, p, a = navegador()
        sub = {'endpoint': 'https://fcm.googleapis.com/fcm/send/xyz', 'keys': {'p256dh': p, 'auth': a}}
        r = self.client.post('/notificaciones/suscribir/', json.dumps({'suscripcion': sub, 'dispositivo': 'Android · Chrome'}),
                             content_type='application/json')
        self.assertEqual(r.status_code, 200)
        self.assertEqual(Suscripcion.objects.get().dispositivo, 'Android · Chrome')
        malo = {'endpoint': 'http://inseguro', 'keys': {'p256dh': p, 'auth': a}}
        self.assertEqual(self.client.post('/notificaciones/suscribir/', json.dumps({'suscripcion': malo}),
                                          content_type='application/json').status_code, 400)
        self.client.post('/notificaciones/desuscribir/', json.dumps({'endpoint': sub['endpoint']}), content_type='application/json')
        self.assertFalse(Suscripcion.objects.exists())

    def test_preferencias(self):
        r = self.client.get('/notificaciones/')
        self.assertContains(r, 'Qué querés que te avisemos')
        self.assertContains(r, 'Soporte')
        self.assertNotContains(r, 'Cada mail nuevo')   # sin casilla no ofrece correo
        self.client.post('/notificaciones/', {'ventas': '1'})
        p = Preferencias.objects.get(usuario=self.u)
        self.assertFalse(p.soporte)
        self.assertTrue(p.ventas)

    def test_campana_en_el_panel(self):
        r = self.client.get(reverse('staff:inicio'))
        self.assertContains(r, 'data-push-campana')
        self.assertContains(r, 'rel="manifest"')

    def test_cliente_no_puede_tocar_suscripciones_ajenas(self):
        otro = User.objects.create_user('otro', password='x')
        s = Suscripcion.objects.create(usuario=otro, endpoint='https://push.example/otro', p256dh='a', auth='b')
        self.client.post('/notificaciones/desuscribir/', json.dumps({'id': s.pk}), content_type='application/json')
        self.assertTrue(Suscripcion.objects.filter(pk=s.pk).exists())
