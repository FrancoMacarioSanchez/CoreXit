import hashlib
import hmac
from datetime import date, timedelta
from decimal import Decimal
from unittest import mock

from django.contrib.auth.models import User
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from .models import ClienteProfile, Contratacion, FacturaCliente, PagoMercadoPago, PlanServicio, Servicio
from .servicios import mercadopago as mp


class Base(TestCase):
    def setUp(self):
        self.servicio = Servicio.objects.create(nombre='EntrenAR', slug='entrenar', prefijo='ENT')
        self.plan = PlanServicio.objects.create(servicio=self.servicio, nombre='Pro', precio_mensual=Decimal('10000'),
                                                precio_anual=Decimal('100000'), descripcion='- Socios ilimitados\n- App')
        self.gratis = PlanServicio.objects.create(servicio=self.servicio, nombre='Free')

    def registrar(self, plan=None, frecuencia='mensual', **extra):
        datos = {'tipo_accion': 'registro', 'nombre': 'Ana Gómez', 'email': 'ana@ejemplo.com', 'password': 'clave-segura-9',
                 'cuit_cuil': '20123456789', 'condicion_fiscal': 'monotributo', 'aceptar_terminos': 'on', **extra}
        return self.client.post(reverse('registro_plan', args=[(plan or self.plan).id, frecuencia]), datos)


class RegistroTests(Base):
    def test_pagina_muestra_resumen_y_ahorro(self):
        r = self.client.get(reverse('registro_plan', args=[self.plan.id, 'anual']))
        self.assertContains(r, 'Socios ilimitados')
        self.assertContains(r, 'Ahorrás')

    def test_registro_sin_usuario_usa_el_email_y_va_al_checkout(self):
        r = self.registrar()
        c = Contratacion.objects.get()
        self.assertRedirects(r, reverse('portal:checkout', args=[c.id]), fetch_redirect_response=False)
        u = User.objects.get(email='ana@ejemplo.com')
        self.assertEqual(u.username, 'ana')
        self.assertEqual(c.cliente.cuit_cuil, '20-12345678-9')

    def test_email_repetido_y_cuit_invalido(self):
        User.objects.create_user('otra', 'ana@ejemplo.com', 'x')
        r = self.registrar(cuit_cuil='123')
        self.assertContains(r, 'Ya hay una cuenta con ese email')
        self.assertContains(r, '11 números')

    def test_login_con_email_y_reutiliza_la_solicitud(self):
        u = User.objects.create_user('beto', 'beto@ejemplo.com', 'clave-segura-9')
        url = reverse('registro_plan', args=[self.plan.id, 'mensual'])
        self.client.post(url, {'tipo_accion': 'login', 'identificador': 'BETO@ejemplo.com', 'password': 'clave-segura-9'})
        self.assertTrue(Contratacion.objects.filter(cliente__user=u).exists())
        self.client.get(reverse('registro_plan', args=[self.plan.id, 'anual']))
        c = Contratacion.objects.get(cliente__user=u)
        self.assertEqual(c.frecuencia_pago, 'anual')

    def test_plan_gratis_se_activa_sin_pagar(self):
        r = self.registrar(plan=self.gratis)
        c = Contratacion.objects.get()
        self.assertEqual(c.estado, 'activo')
        self.assertRedirects(r, reverse('portal:checkout_resultado', args=[c.id]), fetch_redirect_response=False)
        self.assertContains(self.client.get(r.url), 'Bienvenido')


@override_settings(MP_ACCESS_TOKEN='TEST-123', MP_WEBHOOK_SECRET='secreto')
class CheckoutTests(Base):
    def setUp(self):
        super().setUp()
        self.registrar()
        self.c = Contratacion.objects.get()

    def test_checkout_crea_suscripcion_y_redirige(self):
        resp = {'id': 'pre-1', 'init_point': 'https://www.mercadopago.com.ar/subscriptions/checkout?x=1', 'status': 'pending'}
        with mock.patch.object(mp, '_pedir', return_value=resp) as pedir:
            r = self.client.post(reverse('portal:checkout', args=[self.c.id]), {'accion': 'pagar', 'email_mp': 'mp@ejemplo.com'})
        self.assertRedirects(r, resp['init_point'], fetch_redirect_response=False)
        metodo, ruta, cuerpo = pedir.call_args.args
        self.assertEqual((metodo, ruta), ('POST', '/preapproval'))
        self.assertEqual(cuerpo['external_reference'], f'contratacion-{self.c.id}')
        self.assertEqual(cuerpo['payer_email'], 'mp@ejemplo.com')
        self.assertEqual(cuerpo['auto_recurring']['frequency'], 1)
        self.assertEqual(cuerpo['auto_recurring']['transaction_amount'], 10000.0)
        self.assertTrue(cuerpo['back_url'].endswith(reverse('portal:checkout_resultado', args=[self.c.id])))
        self.c.refresh_from_db()
        self.assertEqual(self.c.mp_preapproval_id, 'pre-1')

    def test_cambiar_a_anual(self):
        self.client.post(reverse('portal:checkout', args=[self.c.id]), {'accion': 'anual'})
        self.c.refresh_from_db()
        self.assertEqual(self.c.frecuencia_pago, 'anual')
        with mock.patch.object(mp, '_pedir', return_value={'id': 'p', 'init_point': 'https://mp/x'}) as pedir:
            self.client.post(reverse('portal:checkout', args=[self.c.id]), {'accion': 'pagar', 'email_mp': 'a@b.com'})
        self.assertEqual(pedir.call_args.args[2]['auto_recurring']['frequency'], 12)

    def test_error_de_mp_vuelve_al_checkout(self):
        with mock.patch.object(mp, '_pedir', side_effect=mp.ErrorMP('payer_email inválido')):
            r = self.client.post(reverse('portal:checkout', args=[self.c.id]), {'accion': 'pagar', 'email_mp': 'a@b.com'}, follow=True)
        self.assertContains(r, 'payer_email inválido')

    # ------------------------------------------------------------ webhook
    def firmar(self, data_id, ts='1700000000', req='req-1'):
        man = f'id:{data_id};request-id:{req};ts:{ts};'
        v1 = hmac.new(b'secreto', man.encode(), hashlib.sha256).hexdigest()
        return {'HTTP_X_SIGNATURE': f'ts={ts},v1={v1}', 'HTTP_X_REQUEST_ID': req}

    def webhook(self, tipo, data_id, firmado=True):
        url = reverse('webhook_mercadopago') + f'?data.id={data_id}&type={tipo}'
        return self.client.post(url, {'type': tipo, 'data': {'id': data_id}}, content_type='application/json',
                                **(self.firmar(data_id) if firmado else {}))

    def test_firma_invalida(self):
        self.assertEqual(self.webhook('payment', '1', firmado=False).status_code, 401)

    def test_suscripcion_autorizada_activa(self):
        self.c.mp_preapproval_id = 'pre-1'
        self.c.save()
        r = {'id': 'pre-1', 'status': 'authorized', 'external_reference': f'contratacion-{self.c.id}',
             'auto_recurring': {'transaction_amount': 10000}}
        with mock.patch.object(mp, '_pedir', return_value=r), mock.patch('dashboard.servicios.aprovisionamiento.al_activar') as alta:
            self.assertEqual(self.webhook('subscription_preapproval', 'pre-1').status_code, 200)
        self.c.refresh_from_db()
        self.assertEqual(self.c.estado, 'activo')
        self.assertEqual(self.c.mp_estado, 'authorized')
        alta.assert_called_once()
        # cancelada desde Mercado Pago -> se suspende
        with mock.patch.object(mp, '_pedir', return_value={**r, 'status': 'cancelled'}), \
                mock.patch('dashboard.servicios.aprovisionamiento.al_suspender'):
            self.webhook('subscription_preapproval', 'pre-1')
        self.c.refresh_from_db()
        self.assertEqual(self.c.estado, 'suspendido')

    def test_cobro_marca_factura_pagada_una_sola_vez(self):
        self.c.mp_preapproval_id = 'pre-1'
        self.c.estado = 'activo'
        self.c.save()
        f = FacturaCliente.objects.create(cliente=self.c.cliente, contratacion=self.c, periodo_facturado='Dic',
                                          fecha_vencimiento=date.today(), monto=Decimal('10000'), estado='pendiente')
        vence = self.c.fecha_vencimiento
        cuota = {'id': 777, 'preapproval_id': 'pre-1', 'status': 'processed', 'transaction_amount': 10000,
                 'payment': {'id': 555, 'status': 'approved'}}
        pago = {'id': 555, 'status': 'approved', 'transaction_amount': 10000,
                'external_reference': f'contratacion-{self.c.id}'}
        with mock.patch.object(mp, '_pedir', return_value=cuota):
            self.webhook('subscription_authorized_payment', '777')
            self.webhook('subscription_authorized_payment', '777')   # reintento de MP
        with mock.patch.object(mp, '_pedir', return_value=pago):
            self.webhook('payment', '555')                            # el mismo cobro como payment
        f.refresh_from_db()
        self.c.refresh_from_db()
        self.assertEqual((f.estado, f.metodo_pago, f.referencia_pago), ('pagado', 'mercadopago', '555'))
        self.assertEqual(self.c.fecha_vencimiento, max(vence, timezone.localdate()) + timedelta(days=30))
        self.assertEqual(PagoMercadoPago.objects.filter(aplicado=True).count(), 2)

    def test_error_al_consultar_pide_reintento(self):
        with mock.patch.object(mp, '_pedir', side_effect=mp.ErrorMP('caído')):
            self.assertEqual(self.webhook('payment', '9').status_code, 502)

    def test_resultado_sincroniza(self):
        self.c.mp_preapproval_id = 'pre-1'
        self.c.save()
        r = {'id': 'pre-1', 'status': 'authorized', 'external_reference': f'contratacion-{self.c.id}'}
        with mock.patch.object(mp, '_pedir', return_value=r), mock.patch('dashboard.servicios.aprovisionamiento.al_activar'):
            resp = self.client.get(reverse('portal:checkout_resultado', args=[self.c.id]))
        self.assertContains(resp, 'Bienvenido')


class PlanesPublicosTests(Base):
    def test_api_por_slug_o_nombre(self):
        for clave in ('entrenar', 'EntrenAR', 'entren-ar'):
            r = self.client.get(reverse('api:planes_publicos', args=[clave]))
            self.assertEqual(r.status_code, 200, clave)
            j = r.json()
            self.assertEqual([p['nombre'] for p in j['planes']], ['Free', 'Pro'])
            self.assertEqual(r['Access-Control-Allow-Origin'], '*')
        pro = j['planes'][1]
        self.assertEqual(pro['lineas'], ['Socios ilimitados', 'App'])
        self.assertTrue(pro['url_mensual'].startswith('http'))
        self.assertTrue(j['planes'][0]['gratis'])

    def test_servicio_inexistente(self):
        self.assertEqual(self.client.get(reverse('api:planes_publicos', args=['nada'])).status_code, 404)
