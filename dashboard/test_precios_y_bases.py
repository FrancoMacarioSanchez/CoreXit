"""Tests de Staff → Planes (precios, aumentos programados, límites) y del explorador de bases del panel dev."""
import json
from datetime import timedelta
from decimal import Decimal
from unittest import mock

from django.urls import reverse
from django.utils import timezone

from .models import CambioPrecio, EventoIntegracion, LimitePlan, PlanServicio, Tenant
from .servicios import precios
from .servicios.integracion import SaaSClient
from .tests import Base


class PreciosTests(Base):
    def test_cambio_con_fecha_de_hoy_se_aplica_y_queda_en_el_historial(self):
        c = self.contratacion('activo')
        with mock.patch('notificaciones.servicio.notificar') as notificar, self.captureOnCommitCallbacks(execute=True):
            cambio = precios.cambiar(self.plan, Decimal('1500'), Decimal('15000'), motivo='Ajuste', usuario=self.staff)
        self.plan.refresh_from_db()
        self.assertEqual(self.plan.precio_mensual, Decimal('1500'))
        self.assertEqual(cambio.estado, 'aplicado')
        self.assertEqual(cambio.precio_mensual_anterior, Decimal('1000'))
        self.assertEqual(cambio.variacion_mensual, Decimal('50.0'))
        self.assertEqual(c.precio, Decimal('1500'))  # la contratación toma el precio vigente
        notificar.assert_called_once()
        self.assertEqual(notificar.call_args.args[0], [self.cliente.user])

    def test_cambio_futuro_queda_programado_y_se_aplica_en_su_fecha(self):
        manana = timezone.localdate() + timedelta(days=1)
        with mock.patch('notificaciones.servicio.notificar'):
            cambio = precios.cambiar(self.plan, Decimal('2000'), Decimal('20000'), vigencia=manana)
        self.plan.refresh_from_db()
        self.assertEqual(self.plan.precio_mensual, Decimal('1000'))
        self.assertEqual(precios.aplicar_vencidos(), 0)
        CambioPrecio.objects.filter(pk=cambio.pk).update(vigencia=timezone.localdate())
        self.assertEqual(precios.aplicar_vencidos(), 1)
        self.plan.refresh_from_db()
        self.assertEqual(self.plan.precio_mensual, Decimal('2000'))

    def test_un_solo_programado_por_plan(self):
        manana = timezone.localdate() + timedelta(days=1)
        a = precios.cambiar(self.plan, Decimal('2000'), Decimal('20000'), vigencia=manana, avisar=False)
        b = precios.cambiar(self.plan, Decimal('2500'), Decimal('25000'), vigencia=manana, avisar=False)
        a.refresh_from_db()
        self.assertEqual(a.estado, 'cancelado')
        self.assertEqual(list(self.plan.cambios_precio.filter(estado='programado')), [b])

    def test_portal_muestra_el_aumento_programado(self):
        self.contratacion('activo')
        precios.cambiar(self.plan, Decimal('2000'), Decimal('20000'), vigencia=timezone.localdate() + timedelta(days=10),
                        motivo='Ajuste por inflación', avisar=False)
        self.assertEqual(precios.proximos_para_cliente(self.cliente).count(), 0)  # sin aviso no se muestra
        CambioPrecio.objects.update(avisar_clientes=True)
        self.client.login(username='cli', password='x')
        r = self.client.get(reverse('portal:inicio'))
        self.assertContains(r, 'Ajuste por inflación')

    def test_pantallas_de_staff(self):
        self.client.login(username='staff', password='x')
        self.assertEqual(self.client.get(reverse('staff:planes')).status_code, 200)
        self.assertEqual(self.client.get(reverse('staff:plan', args=[self.plan.pk])).status_code, 200)
        self.assertEqual(self.client.get(reverse('staff:plan_nuevo')).status_code, 200)

    def test_staff_cambia_precio_desde_la_pantalla(self):
        self.client.login(username='staff', password='x')
        with mock.patch('notificaciones.servicio.notificar'):
            r = self.client.post(reverse('staff:plan', args=[self.plan.pk]), {
                'accion': 'precio', 'precio_mensual': '1200', 'precio_anual': '12000',
                'vigencia': timezone.localdate().isoformat(), 'motivo': '', 'avisar': 'on'})
        self.assertRedirects(r, reverse('staff:plan', args=[self.plan.pk]))
        self.plan.refresh_from_db()
        self.assertEqual(self.plan.precio_mensual, Decimal('1200'))
        r = self.client.get(reverse('staff:plan', args=[self.plan.pk]))
        self.assertContains(r, 'Aplicado')

    def test_no_acepta_fecha_pasada(self):
        self.client.login(username='staff', password='x')
        r = self.client.post(reverse('staff:plan', args=[self.plan.pk]), {
            'accion': 'precio', 'precio_mensual': '1200', 'precio_anual': '12000',
            'vigencia': (timezone.localdate() - timedelta(days=1)).isoformat()})
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, 'No puede ser una fecha pasada')
        self.assertFalse(CambioPrecio.objects.exists())

    def test_crear_plan(self):
        self.client.login(username='staff', password='x')
        r = self.client.post(reverse('staff:plan_nuevo'), {
            'servicio': self.servicio.pk, 'nombre': 'Pro', 'descripcion': '', 'precio_mensual': '5000',
            'precio_anual': '50000', 'link_mercadopago_mensual': '', 'link_mercadopago_anual': '', 'activo': 'on'})
        plan = PlanServicio.objects.get(nombre='Pro')
        self.assertRedirects(r, reverse('staff:plan', args=[plan.pk]))

    def test_limites_se_guardan_y_se_envian_a_los_tenants(self):
        self.servicio.api_url, self.servicio.api_token = 'https://saas.test/corex/v1', 'tok'
        self.servicio.save()
        with mock.patch('dashboard.servicios.aprovisionamiento.aprovisionar'), self.captureOnCommitCallbacks(execute=True):
            c = self.contratacion('activo')  # la señal le crea el tenant
        Tenant.objects.filter(contratacion=c).update(estado='activo')
        self.client.login(username='staff', password='x')
        with mock.patch.object(SaaSClient, 'actualizar_plan', return_value={'ok': True}) as act, \
                mock.patch('dashboard.servicios.precios.threading.Thread') as hilo, \
                self.captureOnCommitCallbacks(execute=True):
            hilo.side_effect = lambda target, daemon: mock.Mock(start=target)
            self.client.post(reverse('staff:plan', args=[self.plan.pk]), {
                'accion': 'limites', f'limite_{self.m_ventas.pk}': '250', f'limite_{self.m_users.pk}': '3', 'enviar': '1'})
        self.assertEqual(self.plan.limites_dict(), {'ventas': 250.0, 'usuarios': 3.0})
        act.assert_called_once()
        # vacío = sin límite
        self.client.post(reverse('staff:plan', args=[self.plan.pk]), {
            'accion': 'limites', f'limite_{self.m_ventas.pk}': '', f'limite_{self.m_users.pk}': '3'})
        self.assertFalse(LimitePlan.objects.filter(plan=self.plan, metrica=self.m_ventas).exists())

    def test_cliente_no_entra_a_planes(self):
        self.client.login(username='cli', password='x')
        self.assertEqual(self.client.get(reverse('staff:planes')).status_code, 302)


class ExploradorBasesTests(Base):
    def setUp(self):
        super().setUp()
        self.servicio.api_url, self.servicio.api_token = 'https://saas.test/corex/v1', 'tok'
        self.servicio.save()

    def _respuesta(self, datos):
        resp = mock.MagicMock()
        resp.__enter__.return_value.status = 200
        resp.__enter__.return_value.read.return_value = __import__('json').dumps(datos).encode()
        return resp

    def test_solo_desarrolladores(self):
        self.client.login(username='staff', password='x')
        self.assertEqual(self.client.get(reverse('devpanel:bases')).status_code, 302)

    def test_lista_tablas_y_filas_sin_guardar_el_contenido_en_el_log(self):
        self.client.login(username='dev', password='x')
        tablas = {'alcance': 'general', 'tablas': [{'tabla': 'core.tenant', 'nombre': 'tenants', 'app': 'core',
                                                    'db_table': 'core_tenant', 'filas': 3}]}
        with mock.patch('urllib.request.urlopen', return_value=self._respuesta(tablas)):
            r = self.client.get(reverse('devpanel:bases'), {'servicio': self.servicio.pk})
        self.assertContains(r, 'core_tenant')

        filas = {'tabla': 'core.tenant', 'nombre': 'tenants', 'db_table': 'core_tenant', 'total': 1, 'pagina': 1,
                 'paginas': 1, 'por_pagina': 25, 'orden': '-id', 'q': '',
                 'columnas': [{'nombre': 'id', 'etiqueta': 'ID', 'tipo': 'BigAutoField', 'oculto': False, 'relacion': None, 'pk': True},
                              {'nombre': 'name', 'etiqueta': 'Nombre', 'tipo': 'CharField', 'oculto': False, 'relacion': None, 'pk': False},
                              {'nombre': 'api_key', 'etiqueta': 'Key', 'tipo': 'CharField', 'oculto': True, 'relacion': None, 'pk': False}],
                 'filas': [{'id': 1, 'name': 'Ferretería Secreta SA', 'api_key': '••••••'}]}
        with mock.patch('urllib.request.urlopen', return_value=self._respuesta(filas)) as abrir:
            r = self.client.get(reverse('devpanel:bases'), {'servicio': self.servicio.pk, 'tabla': 'core.tenant'})
        self.assertContains(r, 'Ferretería Secreta SA')
        self.assertContains(r, 'oculto')
        self.assertIn('/db/core.tenant/', abrir.call_args.args[0].full_url)
        ev = EventoIntegracion.objects.filter(accion='db_consulta').get()
        self.assertEqual(ev.usuario, self.dev)
        self.assertNotIn('Ferretería', ev.detalle)

    def test_alcance_de_un_tenant(self):
        t = Tenant.objects.create(servicio=self.servicio, nombre='T', schema_name='gestt', estado='activo')
        self.client.login(username='dev', password='x')
        with mock.patch('urllib.request.urlopen', return_value=self._respuesta({'tablas': []})) as abrir:
            self.client.get(reverse('devpanel:bases'), {'servicio': self.servicio.pk, 'tenant': t.pk})
        self.assertIn('/tenants/gestt/db/', abrir.call_args.args[0].full_url)


class EdicionBasesTests(Base):
    COLUMNAS = [
        {'nombre': 'id', 'etiqueta': 'ID', 'tipo': 'BigAutoField', 'oculto': False, 'relacion': None, 'pk': True,
         'editable': False, 'nulo': False, 'requerido': False, 'opciones': None, 'max_length': None},
        {'nombre': 'name', 'etiqueta': 'nombre', 'tipo': 'CharField', 'oculto': False, 'relacion': None, 'pk': False,
         'editable': True, 'nulo': False, 'requerido': True, 'opciones': None, 'max_length': 80},
        {'nombre': 'active', 'etiqueta': 'activo', 'tipo': 'BooleanField', 'oculto': False, 'relacion': None, 'pk': False,
         'editable': True, 'nulo': False, 'requerido': False, 'opciones': None, 'max_length': None},
        {'nombre': 'notes', 'etiqueta': 'notas', 'tipo': 'TextField', 'oculto': False, 'relacion': None, 'pk': False,
         'editable': True, 'nulo': True, 'requerido': False, 'opciones': None, 'max_length': None},
        {'nombre': 'api_key', 'etiqueta': 'key', 'tipo': 'CharField', 'oculto': True, 'relacion': None, 'pk': False,
         'editable': False, 'nulo': False, 'requerido': False, 'opciones': None, 'max_length': 40},
    ]

    def setUp(self):
        super().setUp()
        self.servicio.api_url, self.servicio.api_token = 'https://saas.test/corex/v1', 'tok'
        self.servicio.save()
        from django.contrib.auth.models import User
        self.root = User.objects.create_superuser('root', password='x')
        self.fila = {'tabla': 'core.store', 'pk': 7, 'editable': True, 'columnas': self.COLUMNAS,
                     'valores': {'id': 7, 'name': 'Viejo', 'active': True, 'notes': None, 'api_key': '••••••'}}
        self.base = {'servicio': self.servicio.pk, 'tabla': 'core.store', 'pk': '7'}

    def test_dev_que_no_es_superusuario_ve_pero_no_edita(self):
        self.client.login(username='dev', password='x')
        with mock.patch.object(SaaSClient, 'db_fila', return_value=self.fila), \
                mock.patch.object(SaaSClient, 'db_escribir') as escribir:
            r = self.client.get(reverse('devpanel:bases_fila'), self.base)
            self.assertContains(r, 'Solo los superusuarios')
            self.assertNotContains(r, 'name="campo_name"')
            self.client.post(reverse('devpanel:bases_fila'), {**self.base, 'paso': 'confirmar', 'cambios': '{"name": "x"}'})
        escribir.assert_not_called()

    def test_editar_manda_solo_lo_que_cambio_y_audita(self):
        from .models import CambioBase
        self.client.login(username='root', password='x')
        with mock.patch.object(SaaSClient, 'db_fila', return_value=self.fila):
            r = self.client.post(reverse('devpanel:bases_fila'), {
                **self.base, 'paso': 'revisar', 'campo_name': 'Nuevo', 'campo_active': 'true', 'campo_notes': ''})
        self.assertContains(r, 'Revisá antes de confirmar')
        cambios = r.context['revisar']['cambios_json']
        self.assertEqual(json.loads(cambios), {'name': 'Nuevo'})  # active y notes no cambiaron

        resp = {'ok': True, 'pk': 7, 'cambios': {'name': {'antes': 'Viejo', 'despues': 'Nuevo'}}}
        with mock.patch.object(SaaSClient, 'db_fila', return_value=self.fila), \
                mock.patch.object(SaaSClient, 'db_escribir', return_value=resp) as escribir:
            r = self.client.post(reverse('devpanel:bases_fila'), {**self.base, 'paso': 'confirmar', 'cambios': cambios})
        self.assertEqual(r.status_code, 302)
        escribir.assert_called_once_with('core.store', {'valores': {'name': 'Nuevo'}}, tenant=None, pk='7')
        audit = CambioBase.objects.get()
        self.assertEqual((audit.usuario, audit.accion, audit.pk_fila), (self.root, 'editar', '7'))
        self.assertEqual(audit.cambios['name']['antes'], 'Viejo')

    def test_error_de_validacion_del_saas_se_muestra_en_el_campo(self):
        from .servicios.integracion import IntegracionError
        self.client.login(username='root', password='x')
        err = IntegracionError('Datos inválidos', 400, {'error': 'Datos inválidos', 'campos': {'name': 'Muy largo'}})
        with mock.patch.object(SaaSClient, 'db_fila', return_value=self.fila), \
                mock.patch.object(SaaSClient, 'db_escribir', side_effect=err):
            r = self.client.post(reverse('devpanel:bases_fila'), {**self.base, 'paso': 'confirmar', 'cambios': '{"name": "x"}'})
        self.assertContains(r, 'Muy largo')

    def test_crear(self):
        from .models import CambioBase
        self.client.login(username='root', password='x')
        meta = {'columnas': self.COLUMNAS, 'editable': True, 'filas': [], 'total': 0}
        with mock.patch.object(SaaSClient, 'db_filas', return_value=meta):
            r = self.client.post(reverse('devpanel:bases_nueva'), {
                'servicio': self.servicio.pk, 'tabla': 'core.store', 'paso': 'revisar',
                'campo_name': 'Sucursal 2', 'campo_active': 'false', 'campo_notes': ''})
        valores = json.loads(r.context['revisar']['cambios_json'])
        self.assertEqual(valores, {'name': 'Sucursal 2', 'active': False})
        with mock.patch.object(SaaSClient, 'db_filas', return_value=meta), \
                mock.patch.object(SaaSClient, 'db_escribir', return_value={'ok': True, 'pk': 8, 'despues': {'id': 8}}) as escribir:
            r = self.client.post(reverse('devpanel:bases_nueva'), {
                'servicio': self.servicio.pk, 'tabla': 'core.store', 'paso': 'confirmar', 'cambios': json.dumps(valores)})
        self.assertEqual(r.status_code, 302)
        escribir.assert_called_once_with('core.store', {'valores': valores}, tenant=None)
        self.assertEqual(CambioBase.objects.get().accion, 'crear')

    def test_crear_en_saas_sin_edicion(self):
        self.client.login(username='root', password='x')
        with mock.patch.object(SaaSClient, 'db_filas', return_value={'columnas': self.COLUMNAS, 'editable': False}):
            r = self.client.get(reverse('devpanel:bases_nueva'), {'servicio': self.servicio.pk, 'tabla': 'core.store'})
        self.assertEqual(r.status_code, 302)

    def test_borrar_pide_escribir_el_id(self):
        from .models import CambioBase
        self.client.login(username='root', password='x')
        previa = {'ok': True, 'vista_previa': True, 'pk': 7, 'afectados': {'core.store': 1, 'sales.sale': 12},
                  'antes': {'id': 7, 'name': 'Viejo'}}
        with mock.patch.object(SaaSClient, 'db_escribir', return_value=previa):
            r = self.client.get(reverse('devpanel:bases_borrar'), self.base)
        self.assertContains(r, 'sales.sale')
        self.assertEqual(r.context['total'], 13)
        with mock.patch.object(SaaSClient, 'db_escribir', return_value=previa) as escribir:
            self.client.post(reverse('devpanel:bases_borrar'), {**self.base, 'confirmacion': '8'})
        self.assertNotIn({'accion': 'borrar', 'confirmar': True}, [c.args[1] for c in escribir.call_args_list])
        with mock.patch.object(SaaSClient, 'db_escribir', return_value={**previa, 'vista_previa': False, 'borrado': True}) as escribir:
            r = self.client.post(reverse('devpanel:bases_borrar'), {**self.base, 'confirmacion': '7'})
        escribir.assert_called_once_with('core.store', {'accion': 'borrar', 'confirmar': True}, tenant=None, pk='7')
        audit = CambioBase.objects.get()
        self.assertEqual((audit.accion, audit.afectados), ('borrar', {'core.store': 1, 'sales.sale': 12}))

    def test_cliente_arma_las_rutas(self):
        t = Tenant.objects.create(servicio=self.servicio, nombre='T', schema_name='gestt', estado='activo')
        c = SaaSClient(self.servicio)
        self.assertEqual(c._ruta_db('core.store', None, 7), 'db/core.store/7/')
        self.assertEqual(c._ruta_db('core.store', t), 'tenants/gestt/db/core.store/')
