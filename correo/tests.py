import json
import os
import tempfile

from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings

from . import cuentas, mime
from .backends import imap, memoria
from .models import Casilla

User = get_user_model()


class MimeTests(TestCase):
    def test_html_peligroso_se_limpia_y_bloquea_imagenes_remotas(self):
        raw = (b'From: "Ana" <ana@x.com>\r\nTo: yo@corexit.tech\r\nSubject: =?utf-8?q?Hola_se=C3=B1or?=\r\n'
               b'Date: Tue, 01 Dec 2026 10:00:00 -0300\r\nContent-Type: text/html; charset=utf-8\r\n\r\n'
               b'<p onclick="x()">Hola</p><script>alert(1)</script><a href="javascript:alert(1)">x</a>'
               b'<img src="https://tracker.com/p.gif">')
        d = mime.parsear(raw)
        self.assertEqual(d['asunto'], 'Hola señor')
        self.assertEqual(d['de'], {'nombre': 'Ana', 'email': 'ana@x.com'})
        self.assertNotIn('<script', d['html'])
        self.assertNotIn('onclick', d['html'])
        self.assertNotIn('javascript:', d['html'])
        self.assertTrue(d['imagenes_remotas'])
        self.assertIn('data-src="https://tracker.com/p.gif"', d['html'])
        self.assertIn('https://tracker.com', mime.parsear(raw, cargar_remotas=True)['html'])
        self.assertTrue(d['fecha'].startswith('2026-12-01T10:00:00'))

    def test_armar_con_adjunto_respuesta_y_firma(self):
        msg = mime.armar('Franco', 'franco@corexit.tech', ['a@x.com'], 'Re: Hola', 'Te respondo',
                         cc=['b@x.com'], cco=['c@x.com'], archivos=[('plan.pdf', 'application/pdf', b'%PDF')],
                         en_respuesta_a='<1@x.com>', referencias='<0@x.com>', firma='Franco · CoreX')
        self.assertEqual(msg['In-Reply-To'], '<1@x.com>')
        self.assertEqual(msg['References'], '<0@x.com> <1@x.com>')
        self.assertIn('corexit.tech', msg['Message-ID'])
        self.assertEqual(mime.destinatarios(msg), ['a@x.com', 'b@x.com', 'c@x.com'])
        d = mime.parsear(msg.as_bytes())
        self.assertIn('Franco · CoreX', d['texto'])
        self.assertEqual(d['adjuntos'][0]['nombre'], 'plan.pdf')
        nombre, tipo, datos = mime.parte_por_indice(msg.as_bytes(), d['adjuntos'][0]['idx'])
        self.assertEqual((nombre, tipo, datos), ('plan.pdf', 'application/pdf', b'%PDF'))
        self.assertNotIn('Bcc', mime.sin_bcc(msg))

    def test_resumen_y_texto_plano_con_citas(self):
        msg = mime.armar('', 'a@x.com', ['b@x.com'], 'Asunto', 'Primera línea\n> citado\nhttps://corexit.tech')
        r = mime.resumen(msg.as_bytes()[:4000])
        self.assertEqual(r['asunto'], 'Asunto')
        self.assertIn('Primera línea', r['snippet'])
        self.assertNotIn('citado', r['snippet'])
        html = mime.texto_a_html('Hola <b>\n> cita\nhttps://x.com')
        self.assertIn('&lt;b&gt;', html)
        self.assertIn('<span class="q">&gt; cita</span>', html)
        self.assertIn('<a href="https://x.com">', html)


class ImapParseoTests(TestCase):
    def test_parsear_fetch_con_flags_despues_del_literal(self):
        data = [(b'1 (UID 15 RFC822.SIZE 300 BODY[]<0> {5}', b'Hola!'), b' FLAGS (\\Seen \\Flagged))',
                (b'2 (UID 16 FLAGS () RFC822.SIZE 10 BODY[]<0> {3}', b'abc'), b')']
        m = imap._parsear_fetch(data)
        self.assertEqual([x['uid'] for x in m], [15, 16])
        self.assertEqual(m[0]['flags'], {'\\Seen', '\\Flagged'})
        self.assertEqual(m[0]['body'], b'Hola!')
        self.assertEqual(m[1]['flags'], set())

    def test_carpetas_por_special_use_y_utf7(self):
        class Conn:
            def list(self):
                return 'OK', [b'(\\HasNoChildren) "." INBOX', b'(\\HasNoChildren \\Sent) "." "Sent Messages"',
                              b'(\\HasNoChildren \\Trash) "." Trash', b'(\\HasNoChildren) "." Drafts',
                              b'(\\Noselect \\HasChildren) "." Old', b'(\\HasNoChildren) "." "Proyectos &AOk-xito"']
        b = imap.ImapBackend(Casilla(direccion='yo@corexit.tech'))
        b._conn = Conn()
        mapa = b._mapa()
        self.assertEqual(mapa['sent'], 'Sent Messages')
        self.assertEqual(mapa['trash'], 'Trash')
        self.assertEqual(mapa['drafts'], 'Drafts')
        self.assertNotIn('Old', [n for n, _ in b._carpetas_servidor()])
        self.assertEqual(imap.decodificar_utf7('Proyectos &AOk-xito'), 'Proyectos éxito')
        self.assertEqual(b._usuario(), 'yo@corexit.tech*hub')


class CuentasTests(TestCase):
    def setUp(self):
        fd, self.ruta = tempfile.mkstemp()
        os.close(fd)
        with open(self.ruta, 'w') as f:
            f.write('otro@corexit.tech|{SHA512-CRYPT}$6$x$y\n')

    def tearDown(self):
        os.remove(self.ruta)

    def test_guardar_cambiar_y_quitar(self):
        with override_settings(CORREO_CUENTAS_ARCHIVO=self.ruta, CORREO_DOMINIOS=['corexit.tech']):
            cuentas.guardar('Franco@corexit.tech', 'clave-larga-123')
            cuentas.guardar('franco@corexit.tech', 'otra-clave-456')
            lineas = open(self.ruta).read().splitlines()
            self.assertEqual(len(lineas), 2)
            direccion, hash_ = lineas[1].split('|')
            self.assertEqual(direccion, 'franco@corexit.tech')
            self.assertTrue(cuentas.verificar('otra-clave-456', hash_))
            self.assertFalse(cuentas.verificar('clave-larga-123', hash_))
            self.assertTrue(cuentas.existe('franco@corexit.tech'))
            cuentas.quitar('franco@corexit.tech')
            self.assertFalse(cuentas.existe('franco@corexit.tech'))
            self.assertTrue(cuentas.existe('otro@corexit.tech'))
            with self.assertRaises(cuentas.CuentaError):
                cuentas.guardar('x@gmail.com', 'clave-larga-123')
            with self.assertRaises(cuentas.CuentaError):
                cuentas.guardar('x@corexit.tech', 'corta')
            self.assertRegex(cuentas.generar_password(), r'^\w{4}-\w{4}-\w{4}$')


@override_settings(CORREO_BACKEND='correo.backends.memoria.MemoriaBackend')
class VistasTests(TestCase):
    def setUp(self):
        memoria._BUZONES.clear()
        self.franco = User.objects.create_user('franco', password='x', is_staff=True, first_name='Franco')
        self.casilla = Casilla.objects.create(usuario=self.franco, direccion='franco@corexit.tech', firma='Franco')
        self.client.force_login(self.franco)

    def api(self, ruta, **kw):
        return self.client.get('/correo/api/' + ruta, **kw)

    def accion(self, **datos):
        return self.client.post('/correo/api/accion/', json.dumps(datos), content_type='application/json')

    def test_app_y_sin_casilla(self):
        r = self.client.get('/correo/')
        self.assertContains(r, 'correo-config')
        self.assertContains(r, 'franco@corexit.tech')
        otro = User.objects.create_user('ana', password='x', is_staff=True)
        self.client.force_login(otro)
        self.assertContains(self.client.get('/correo/'), 'Todavía no tenés casilla')
        self.assertEqual(self.api('carpetas/').status_code, 403)
        cliente = User.objects.create_user('cliente', password='x')
        self.client.force_login(cliente)
        self.assertEqual(self.api('carpetas/').status_code, 403)
        self.client.logout()
        self.assertEqual(self.api('carpetas/').status_code, 401)

    def test_leer_marcar_mover_y_eliminar(self):
        carpetas = {c['id']: c for c in self.api('carpetas/').json()['carpetas']}
        self.assertEqual(carpetas['inbox']['no_leidos'], 2)
        self.assertEqual(carpetas['starred']['total'], 2)
        lista = self.api('mensajes/?carpeta=inbox').json()
        self.assertEqual(lista['total'], 7)
        primero = lista['mensajes'][0]
        self.assertFalse(primero['leido'])
        m = self.api(f'mensaje/inbox/{primero["uid"]}/').json()
        self.assertIn('Corralón San Martín', m['texto'])
        self.assertEqual(self.api('contador/').json()['no_leidos'], 1)
        self.assertEqual(self.accion(carpeta='inbox', uids=[primero['uid']], accion='archivar').status_code, 200)
        self.assertEqual(self.api('mensajes/?carpeta=archive').json()['total'], 1)
        self.accion(carpeta='archive', uids=[primero['uid']], accion='papelera')
        self.accion(carpeta='trash', uids=[primero['uid']], accion='eliminar')
        self.assertEqual(self.api('mensajes/?carpeta=trash').json()['total'], 0)
        self.assertEqual(self.accion(carpeta='inbox', uids=[], accion='leido').status_code, 502)
        self.assertEqual(self.api('mensajes/?carpeta=../etc').status_code, 502)

    def test_buscar_y_adjunto(self):
        r = self.api('mensajes/?carpeta=inbox&q=fiscales').json()
        self.assertEqual(r['total'], 1)
        m = r['mensajes'][0]
        self.assertTrue(m['adjuntos'])
        detalle = self.api(f'mensaje/inbox/{m["uid"]}/').json()
        a = detalle['adjuntos'][0]
        resp = self.api(f'adjunto/inbox/{m["uid"]}/{a["idx"]}/')
        self.assertEqual(resp['Content-Type'], 'application/octet-stream')
        self.assertIn('attachment', resp['Content-Disposition'])
        self.assertIn('datos-fiscales.pdf', resp['Content-Disposition'])
        ver = self.api(f'adjunto/inbox/{m["uid"]}/{a["idx"]}/?ver=1')
        self.assertEqual(ver['Content-Type'], 'application/pdf')

    def test_enviar_responder_y_borrador(self):
        ana = User.objects.create_user('ana', password='x', is_staff=True)
        Casilla.objects.create(usuario=ana, direccion='ana@corexit.tech')
        memoria.MemoriaBackend(Casilla.objects.get(direccion='ana@corexit.tech'))  # crea su buzón de prueba
        inbox = self.api('mensajes/?carpeta=inbox').json()['mensajes']
        original = inbox[1]
        r = self.client.post('/correo/api/enviar/', {
            'para': 'Ana <ana@corexit.tech>; otro@x.com', 'asunto': 'Hola equipo', 'cuerpo': 'Probando',
            'responde_carpeta': 'inbox', 'responde_uid': original['uid'], 'en_respuesta_a': '<1@x.com>',
            'adjuntos': SimpleUploadedFile('nota.txt', b'hola', content_type='text/plain'),
        })
        self.assertEqual(r.status_code, 200, r.content)
        enviados = self.api('mensajes/?carpeta=sent').json()
        self.assertEqual(enviados['mensajes'][0]['asunto'], 'Hola equipo')
        self.assertTrue(enviados['mensajes'][0]['adjuntos'])
        self.assertTrue(self.api('mensajes/?carpeta=inbox').json()['mensajes'][1]['respondido'])
        self.client.force_login(ana)
        recibidos = self.api('mensajes/?carpeta=inbox').json()['mensajes']
        self.assertEqual(recibidos[0]['asunto'], 'Hola equipo')
        self.client.force_login(self.franco)
        self.assertEqual(self.client.post('/correo/api/enviar/', {'para': '', 'asunto': 'x'}).status_code, 400)
        self.assertEqual(self.client.post('/correo/api/enviar/', {'para': 'malo@', 'asunto': 'x'}).status_code, 502)
        b = self.client.post('/correo/api/borrador/', {'para': 'x@y.com', 'asunto': 'Borrador', 'cuerpo': 'a medias'}).json()
        b2 = self.client.post('/correo/api/borrador/', {'para': 'x@y.com', 'asunto': 'Borrador 2', 'borrador_uid': b['uid']}).json()
        borradores = self.api('mensajes/?carpeta=drafts').json()
        self.assertEqual([m['uid'] for m in borradores['mensajes']], [b2['uid']])

    def test_ajustes_y_password(self):
        fd, ruta = tempfile.mkstemp()
        os.close(fd)
        try:
            with override_settings(CORREO_CUENTAS_ARCHIVO=ruta):
                r = self.client.post('/correo/api/ajustes/', json.dumps({'nombre': 'Franco S.', 'firma': 'CoreX', 'password': 'nueva-clave-123'}),
                                     content_type='application/json')
                self.assertEqual(r.json()['nombre'], 'Franco S.')
                self.assertTrue(cuentas.existe('franco@corexit.tech'))
                r = self.client.post('/correo/api/ajustes/', json.dumps({'password': 'corta'}), content_type='application/json')
                self.assertEqual(r.status_code, 400)
        finally:
            os.remove(ruta)

    def test_administrar(self):
        fd, ruta = tempfile.mkstemp()
        os.close(fd)
        admin = User.objects.create_superuser('admin', 'a@x.com', 'x')
        ana = User.objects.create_user('ana', password='x', is_staff=True, first_name='Ana', last_name='López')
        self.assertEqual(self.client.get('/correo/administrar/').status_code, 302)  # staff sin ser superusuario
        self.client.force_login(admin)
        with override_settings(CORREO_CUENTAS_ARCHIVO=''):
            r = self.client.post('/correo/administrar/', {'op': 'crear', 'usuario': ana.pk, 'local': 'ana'}, follow=True)
            self.assertContains(r, 'Falta CORREO_CUENTAS_ARCHIVO')
            self.assertFalse(Casilla.objects.filter(direccion='ana@corexit.tech').exists())
        with override_settings(CORREO_CUENTAS_ARCHIVO=ruta):
            r = self.client.post('/correo/administrar/', {'op': 'crear', 'usuario': ana.pk, 'local': 'ana', 'dominio': 'corexit.tech'}, follow=True)
            self.assertContains(r, 'Casilla ana@corexit.tech creada')
            casilla = Casilla.objects.get(direccion='ana@corexit.tech')
            self.assertEqual(casilla.nombre, 'Ana López')
            self.assertTrue(cuentas.existe('ana@corexit.tech'))
            r = self.client.post('/correo/administrar/', {'op': 'crear', 'usuario': ana.pk, 'local': 'ana2'}, follow=True)
            self.assertContains(r, 'ya tiene una casilla')
            self.client.post('/correo/administrar/', {'op': 'desactivar', 'casilla': casilla.pk})
            casilla.refresh_from_db()
            self.assertFalse(casilla.activa)
            self.assertFalse(cuentas.existe('ana@corexit.tech'))
        os.remove(ruta)
