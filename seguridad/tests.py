from unittest import mock

from django.contrib.auth.models import User
from django.test import TestCase, override_settings
from django.urls import reverse

from . import servicio, totp
from .models import DosPasos

RFC = 'GEZDGNBVGY3TQOJQGEZDGNBVGY3TQOJQ'   # "12345678901234567890" del RFC 6238


class TotpTests(TestCase):
    def test_vectores_rfc6238(self):
        self.assertEqual(totp.codigo(RFC, totp.paso_actual(59)), '287082')
        self.assertEqual(totp.codigo(RFC, totp.paso_actual(1111111109)), '081804')

    def test_tolerancia_y_no_reutilizar(self):
        paso = totp.paso_actual(1000000)
        self.assertEqual(totp.verificar(RFC, totp.codigo(RFC, paso - 1), ahora=1000000), paso - 1)
        self.assertIsNone(totp.verificar(RFC, totp.codigo(RFC, paso - 3), ahora=1000000))
        self.assertIsNone(totp.verificar(RFC, totp.codigo(RFC, paso), ultimo_paso=paso, ahora=1000000))

    def test_secreto_cifrado(self):
        s = totp.nuevo_secreto()
        self.assertEqual(totp.descifrar(totp.cifrar(s)), s)
        self.assertNotIn(s, totp.cifrar(s))


class FlujoTests(TestCase):
    def setUp(self):
        from django.core.cache import cache
        cache.clear()
        self.u = User.objects.create_user('franco', 'f@corexit.tech', 'clave-segura-9', is_staff=True)

    def entrar(self):
        return self.client.post(reverse('login'), {'action_login': '1', 'username': 'franco',
                                                   'password': 'clave-segura-9'})

    def activar(self):
        self.client.force_login(self.u)
        self.client.get(reverse('seguridad:panel'))
        secreto = totp.descifrar(self.client.session['dos_pasos_nuevo'])
        r = self.client.post(reverse('seguridad:panel'),
                             {'accion': 'activar', 'codigo': totp.codigo(secreto, totp.paso_actual())})
        return secreto, r

    def test_activar_muestra_codigos_de_respaldo(self):
        secreto, r = self.activar()
        self.assertContains(r, 'Guardá tus códigos de respaldo')
        c = DosPasos.objects.get(user=self.u)
        self.assertTrue(c.activo)
        self.assertEqual(len(c.respaldo), 10)
        self.assertEqual(c.secreto, secreto)
        self.assertNotIn(secreto, c.secreto_cifrado)

    def test_login_pide_el_codigo_en_cualquier_pagina(self):
        secreto, _ = self.activar()
        self.client.logout()
        self.entrar()
        for url in ('/staff/', '/admin/', '/portal/'):
            r = self.client.get(url)
            self.assertEqual(r.status_code, 302, url)
            self.assertTrue(r.url.startswith('/cuenta/2fa/'), url)
        r = self.client.post('/cuenta/2fa/?next=/staff/', {'codigo': '000000', 'next': '/staff/'})
        self.assertContains(r, 'Código incorrecto')
        c = DosPasos.objects.get(user=self.u)
        with mock.patch('seguridad.totp.time.time', return_value=(c.ultimo_paso + 1) * 30 + 1):
            r = self.client.post('/cuenta/2fa/', {'codigo': totp.codigo(secreto, c.ultimo_paso + 1), 'next': '/staff/'})
        self.assertEqual(r.url, '/staff/')
        self.assertNotEqual(self.client.get('/staff/').status_code, 302)

    def test_codigo_de_respaldo_sirve_una_vez_y_recordar_dispositivo(self):
        self.client.force_login(self.u)
        self.client.get(reverse('seguridad:panel'))
        secreto = totp.descifrar(self.client.session['dos_pasos_nuevo'])
        r = self.client.post(reverse('seguridad:panel'), {'accion': 'activar', 'codigo': totp.codigo(secreto, totp.paso_actual())})
        respaldo = r.context['codigos'][0]
        self.client.logout()
        self.entrar()
        r = self.client.post('/cuenta/2fa/', {'codigo': respaldo, 'recordar': 'on'})
        self.assertEqual(r.status_code, 302)
        self.assertIn(servicio.COOKIE, r.cookies)
        self.assertEqual(len(DosPasos.objects.get(user=self.u).respaldo), 9)
        # con el dispositivo recordado, el próximo ingreso no pide código
        self.client.logout()
        self.client.cookies[servicio.COOKIE] = r.cookies[servicio.COOKIE].value
        self.entrar()
        self.assertNotEqual(self.client.get('/staff/').status_code, 302)
        # el mismo código de respaldo no sirve dos veces
        self.assertIsNone(DosPasos.objects.get(user=self.u).verificar(respaldo))

    def test_bloqueo_por_intentos(self):
        self.activar()
        self.client.logout()
        self.entrar()
        for _ in range(5):
            self.client.post('/cuenta/2fa/', {'codigo': '111111'})
        r = self.client.post('/cuenta/2fa/', {'codigo': '111111'})
        self.assertContains(r, 'Demasiados intentos')

    @override_settings(HUB_2FA_OBLIGATORIO='staff')
    def test_obligatorio_para_staff(self):
        self.client.force_login(self.u)
        r = self.client.get('/staff/')
        self.assertEqual(r.url, '/cuenta/seguridad/?obligatorio=1')
        self.assertContains(self.client.get(r.url), 'tenés que activar')
        cliente = User.objects.create_user('cli', 'c@x.com', 'clave-segura-9')
        self.client.force_login(cliente)
        self.assertNotEqual(self.client.get('/portal/').url if self.client.get('/portal/').status_code == 302 else '',
                            '/cuenta/seguridad/?obligatorio=1')

    def test_sin_dos_pasos_no_cambia_nada(self):
        self.entrar()
        self.assertNotEqual(self.client.get('/staff/').status_code, 302)
