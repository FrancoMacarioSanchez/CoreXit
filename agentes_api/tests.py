import json
import shutil
import tempfile
from unittest import mock

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from django.urls import reverse

from igportal.models import ConfiguracionInstagram, PublicacionInstagram

from .models import ClaveAgente, Medio

JPG = b'\xff\xd8\xff\xe0' + b'\x00' * 200
MP4 = b'\x00\x00\x00\x18ftypmp42' + b'\x00' * 200
MEDIA_TMP = tempfile.mkdtemp()


@override_settings(MEDIA_ROOT=MEDIA_TMP, AGENTES_PUBLIC_BASE_URL='https://corexit.tech')
class Base(TestCase):
    @classmethod
    def tearDownClass(cls):
        super().tearDownClass()
        shutil.rmtree(MEDIA_TMP, ignore_errors=True)

    def setUp(self):
        self.cuenta = ConfiguracionInstagram.objects.create(pk=2, nombre='@entrenar', ig_user_id='1', access_token='T')
        self.otra = ConfiguracionInstagram.objects.create(pk=3, nombre='@rumbo', ig_user_id='2', access_token='T')
        self.obj = ClaveAgente(nombre='bot')
        self.clave = self.obj.generar()
        self.obj.save()
        self.obj.cuentas.add(self.cuenta)
        self.h = {'HTTP_AUTHORIZATION': f'Bearer {self.clave}'}

    def subir(self, contenido=JPG, nombre='a.jpg'):
        r = self.client.post(reverse('agentes_api:subir_medio'),
                             {'archivo': SimpleUploadedFile(nombre, contenido)}, **self.h)
        self.assertEqual(r.status_code, 201, r.content)
        return r.json()

    def crear(self, **datos):
        cuerpo = {'cuenta': self.cuenta.pk, 'tipo': 'IMAGEN', 'caption': 'Hola #corex', **datos}
        if 'medio' not in datos:
            cuerpo['medio'] = {'medio_id': self.subir()['id']}
        extra = {'HTTP_IDEMPOTENCY_KEY': datos.pop('idem')} if 'idem' in datos else {}
        cuerpo.pop('idem', None)
        return self.client.post(reverse('agentes_api:publicaciones'), json.dumps(cuerpo),
                                content_type='application/json', **self.h, **extra)


class ApiTests(Base):
    def test_sin_clave(self):
        self.assertEqual(self.client.get(reverse('agentes_api:cuentas')).status_code, 401)
        r = self.client.get(reverse('agentes_api:cuentas'), HTTP_AUTHORIZATION='Bearer cxa_x_y')
        self.assertEqual(r.status_code, 401)

    def test_cuentas_solo_las_habilitadas(self):
        r = self.client.get(reverse('agentes_api:cuentas'), **self.h).json()
        self.assertEqual([c['id'] for c in r['cuentas']], [self.cuenta.pk])

    def test_subir_y_servir_archivo_publico(self):
        m = self.subir()
        self.assertTrue(m['url'].startswith('https://corexit.tech/api/agentes/v1/archivos/'))
        r = self.client.get(m['url'].replace('https://corexit.tech', ''))
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r['Content-Type'], 'image/jpeg')

    def test_formato_invalido(self):
        r = self.client.post(reverse('agentes_api:subir_medio'),
                             {'archivo': SimpleUploadedFile('a.txt', b'hola')}, **self.h)
        self.assertEqual(r.status_code, 400)

    def test_con_aprobacion_queda_borrador(self):
        r = self.crear()
        self.assertEqual(r.status_code, 201, r.content)
        self.assertEqual(r.json()['estado'], 'pendiente_aprobacion')
        pub = PublicacionInstagram.objects.get()
        self.assertEqual(pub.estado, 'borrador')
        self.assertEqual(pub.cuenta, self.cuenta)
        self.assertTrue(pub.media_url.startswith('https://corexit.tech/'))

    def test_sin_aprobacion_queda_programada(self):
        self.obj.requiere_aprobacion = False
        self.obj.save()
        r = self.crear()
        self.assertEqual(r.json()['estado'], 'programada')
        self.assertIsNotNone(PublicacionInstagram.objects.get().programada_para)

    def test_reel_necesita_video(self):
        r = self.crear(tipo='REEL')
        self.assertEqual(r.status_code, 400)
        video = self.subir(MP4, 'v.mp4')
        r = self.crear(tipo='REEL', medio={'medio_id': video['id']})
        self.assertEqual(r.status_code, 201, r.content)
        self.assertEqual(PublicacionInstagram.objects.get().tipo, 'REELS')

    def test_cuenta_no_habilitada(self):
        self.assertEqual(self.crear(cuenta=self.otra.pk).status_code, 403)

    def test_idempotencia(self):
        m = {'medio_id': self.subir()['id']}
        a = self.crear(medio=m, idem='abc')
        b = self.crear(medio=m, idem='abc')
        self.assertEqual(a.status_code, 201)
        self.assertEqual(b.status_code, 200)
        self.assertEqual(a.json()['id'], b.json()['id'])
        self.assertEqual(PublicacionInstagram.objects.count(), 1)

    def test_maximo_diario(self):
        self.obj.max_por_dia = 1
        self.obj.save()
        self.assertEqual(self.crear().status_code, 201)
        self.assertEqual(self.crear().status_code, 429)

    def test_cancelar_y_aislamiento_entre_claves(self):
        pub_id = self.crear().json()['id']
        otra = ClaveAgente(nombre='otro')
        clave2 = otra.generar()
        otra.save()
        r = self.client.get(reverse('agentes_api:detalle', args=[pub_id]), HTTP_AUTHORIZATION=f'Bearer {clave2}')
        self.assertEqual(r.status_code, 404)
        r = self.client.post(reverse('agentes_api:cancelar', args=[pub_id]), **self.h)
        self.assertEqual(r.status_code, 200)
        self.assertFalse(PublicacionInstagram.objects.exists())

    def test_no_se_cancela_publicada(self):
        pub_id = self.crear().json()['id']
        PublicacionInstagram.objects.filter(pk=pub_id).update(estado='publicada')
        r = self.client.post(reverse('agentes_api:cancelar', args=[pub_id]), **self.h)
        self.assertEqual(r.status_code, 409)

    def test_url_interna_rechazada(self):
        for url in ('http://ejemplo.com/a.jpg', 'https://127.0.0.1/a.jpg', 'https://localhost/a.jpg'):
            r = self.client.post(reverse('agentes_api:subir_medio'), json.dumps({'url': url}),
                                 content_type='application/json', **self.h)
            self.assertEqual(r.status_code, 400, url)

    def test_descarga_desde_url(self):
        class Resp:
            def __init__(self):
                self.datos = [JPG, b'']

            def read(self, n):
                return self.datos.pop(0)

            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

        with mock.patch('agentes_api.servicio._validar_url_publica'), \
                mock.patch('urllib.request.OpenerDirector.open', return_value=Resp()):
            r = self.client.post(reverse('agentes_api:subir_medio'), json.dumps({'url': 'https://cdn.x/a.jpg'}),
                                 content_type='application/json', **self.h)
        self.assertEqual(r.status_code, 201, r.content)
        self.assertEqual(Medio.objects.get().origen_url, 'https://cdn.x/a.jpg')


class McpTests(Base):
    def rpc(self, metodo, params=None, id_=1, **extra):
        cuerpo = {'jsonrpc': '2.0', 'method': metodo, 'params': params or {}}
        if id_ is not None:
            cuerpo['id'] = id_
        return self.client.post(reverse('agentes_api:mcp'), json.dumps(cuerpo), content_type='application/json',
                                **{**self.h, **extra})

    def test_sin_clave(self):
        r = self.client.post(reverse('agentes_api:mcp'), '{}', content_type='application/json')
        self.assertEqual(r.status_code, 401)

    def test_clave_en_url(self):
        r = self.client.post(reverse('agentes_api:mcp_con_clave', args=[self.clave]),
                             json.dumps({'jsonrpc': '2.0', 'id': 1, 'method': 'ping'}), content_type='application/json')
        self.assertEqual(r.json()['result'], {})

    def test_initialize_y_listar(self):
        r = self.rpc('initialize', {'protocolVersion': '2025-06-18', 'capabilities': {},
                                    'clientInfo': {'name': 'openbot', 'version': '1'}}).json()
        self.assertEqual(r['result']['protocolVersion'], '2025-06-18')
        self.assertIn('tools', r['result']['capabilities'])
        self.assertEqual(self.rpc('notifications/initialized', id_=None).status_code, 202)
        nombres = [t['name'] for t in self.rpc('tools/list').json()['result']['tools']]
        self.assertIn('programar_publicacion_instagram', nombres)

    def test_programar_por_mcp(self):
        medio = self.subir()
        r = self.rpc('tools/call', {'name': 'programar_publicacion_instagram', 'arguments': {
            'cuenta': self.cuenta.pk, 'tipo': 'IMAGEN', 'medio': {'medio_id': medio['id']}, 'caption': 'hola'}}).json()
        self.assertFalse(r['result']['isError'], r)
        self.assertEqual(r['result']['structuredContent']['estado'], 'pendiente_aprobacion')

    def test_error_de_uso_vuelve_al_modelo(self):
        r = self.rpc('tools/call', {'name': 'programar_publicacion_instagram',
                                    'arguments': {'cuenta': 999, 'tipo': 'IMAGEN', 'medio': {}}}).json()
        self.assertTrue(r['result']['isError'])

    def test_herramienta_desconocida(self):
        r = self.rpc('tools/call', {'name': 'borrar_todo', 'arguments': {}}).json()
        self.assertEqual(r['error']['code'], -32602)
