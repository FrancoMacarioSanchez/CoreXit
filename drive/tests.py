import io
import shutil
import tempfile
from datetime import timedelta
from unittest import mock
from urllib.parse import parse_qs, urlparse

from django.contrib.auth.models import Group, User
from django.core.cache import cache
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from dashboard.permisos import GRUPO_DESARROLLADORES
from igportal.models import PublicacionInstagram

from . import google, servicio
from .google import CARPETA, DriveError
from .models import ArchivoTemporal, ConexionDrive

JPG = b'\xff\xd8\xff\xe0' + b'x' * 500
MP4 = b'\x00\x00\x00\x18ftypmp42' + b'y' * 500
MEDIA_TMP = tempfile.mkdtemp()

# Árbol falso:  RAIZ ─ sub ─ foto.jpg, video.mp4      FUERA ─ secreto.jpg
ARBOL = {
    'RAIZ': {'id': 'RAIZ', 'name': 'Marketing', 'mimeType': CARPETA, 'parents': ['MIUNIDAD']},
    'sub': {'id': 'sub', 'name': 'Reels', 'mimeType': CARPETA, 'parents': ['RAIZ']},
    'foto': {'id': 'foto', 'name': 'foto.jpg', 'mimeType': 'image/jpeg', 'size': str(len(JPG)), 'parents': ['sub']},
    'video': {'id': 'video', 'name': 'video.mp4', 'mimeType': 'video/mp4', 'size': str(len(MP4)), 'parents': ['sub']},
    'doc': {'id': 'doc', 'name': 'Guion', 'mimeType': 'application/vnd.google-apps.document', 'parents': ['sub'],
            'webViewLink': 'https://docs.google.com/document/d/doc'},
    'FUERA': {'id': 'FUERA', 'name': 'Personal', 'mimeType': CARPETA, 'parents': ['MIUNIDAD']},
    'secreto': {'id': 'secreto', 'name': 'secreto.jpg', 'mimeType': 'image/jpeg', 'size': '10', 'parents': ['FUERA']},
    'MIUNIDAD': {'id': 'MIUNIDAD', 'name': 'Mi unidad', 'mimeType': CARPETA},
}
CONTENIDO = {'foto': JPG, 'video': MP4, 'secreto': JPG}


class Resp(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *a):
        self.close()
        return False


class DriveFalso:
    def __init__(self):
        self.papelera, self.creadas = [], []

    def obtener(self, file_id):
        if file_id not in ARBOL:
            raise DriveError('No se encontró', 404)
        return ARBOL[file_id]

    def listar(self, carpeta_id, buscar='', solo_carpetas=False, page_token=None, por_pagina=100):
        hijos = [f for f in ARBOL.values() if carpeta_id in (f.get('parents') or [])]
        return {'files': [f for f in hijos if buscar.lower() in f['name'].lower()]}

    def descargar(self, file_id):
        return Resp(CONTENIDO[file_id])

    def a_papelera(self, file_id):
        self.papelera.append(file_id)

    def crear_carpeta(self, nombre, padre):
        self.creadas.append((nombre, padre))

    def cuenta(self):
        return {'user': {'emailAddress': 'franco@gmail.com', 'displayName': 'Franco'}}


@override_settings(MEDIA_ROOT=MEDIA_TMP, DRIVE_PUBLIC_BASE_URL='https://corexit.tech', HUB_2FA_OBLIGATORIO='',
                   GOOGLE_DRIVE_CLIENT_ID='cid', GOOGLE_DRIVE_CLIENT_SECRET='sec')
class Base(TestCase):
    @classmethod
    def tearDownClass(cls):
        super().tearDownClass()
        shutil.rmtree(MEDIA_TMP, ignore_errors=True)

    def setUp(self):
        cache.clear()
        self.staff = User.objects.create_user('ana', password='x', is_staff=True)
        self.dev = User.objects.create_user('dev', password='x', is_staff=True)
        self.dev.groups.add(Group.objects.get_or_create(name=GRUPO_DESARROLLADORES)[0])
        c = ConexionDrive.cargar()
        c.refresh_token = 'REFRESH-SECRETO'
        c.email, c.carpeta_raiz_id, c.carpeta_raiz_nombre = 'franco@gmail.com', 'RAIZ', 'Marketing'
        c.save()
        self.falso = DriveFalso()
        p = mock.patch('drive.servicio.cliente', return_value=self.falso)
        p.start()
        self.addCleanup(p.stop)
        self.client.force_login(self.staff)


class ConexionTests(Base):
    def test_token_se_guarda_cifrado(self):
        c = ConexionDrive.cargar()
        self.assertNotIn('REFRESH-SECRETO', c.refresh_token_cifrado)
        self.assertEqual(c.refresh_token, 'REFRESH-SECRETO')

    def test_sin_conexion_muestra_pantalla_de_conectar(self):
        c = ConexionDrive.cargar()
        c.refresh_token = ''
        c.save()
        r = self.client.get(reverse('drive:explorador'))
        self.assertTemplateUsed(r, 'drive/conexion.html')

    def test_staff_comun_no_conecta(self):
        r = self.client.post(reverse('drive:conectar'))
        self.assertRedirects(r, reverse('drive:explorador'), fetch_redirect_response=False)

    def test_dev_va_a_google_con_state(self):
        self.client.force_login(self.dev)
        r = self.client.post(reverse('drive:conectar'))
        self.assertTrue(r['Location'].startswith(google.AUTH_URL))
        q = parse_qs(urlparse(r['Location']).query)
        self.assertEqual(q['access_type'], ['offline'])
        self.assertTrue(q['state'][0])

    def test_state_de_otro_usuario_no_sirve(self):
        self.client.force_login(self.dev)
        r = self.client.post(reverse('drive:conectar'))
        state = parse_qs(urlparse(r['Location']).query)['state'][0]
        otro = User.objects.create_user('otro', password='x', is_staff=True, is_superuser=True)
        self.client.force_login(otro)
        with mock.patch('drive.google.canjear_codigo') as canje:
            self.client.get(reverse('drive:oauth_callback'), {'state': state, 'code': 'x'})
        canje.assert_not_called()

    def test_callback_con_state_invalido(self):
        self.client.force_login(self.dev)
        r = self.client.get(reverse('drive:oauth_callback'), {'state': 'otro', 'code': 'x'})
        self.assertEqual(r.status_code, 302)
        self.assertEqual(ConexionDrive.cargar().refresh_token, 'REFRESH-SECRETO')

    def test_callback_guarda_refresh_token(self):
        self.client.force_login(self.dev)
        r = self.client.post(reverse('drive:conectar'))
        state = parse_qs(urlparse(r['Location']).query)['state'][0]
        with mock.patch('drive.google.canjear_codigo', return_value={'access_token': 'A', 'refresh_token': 'NUEVO'}), \
                mock.patch('drive.google.ClienteDrive', return_value=self.falso):
            self.client.get(reverse('drive:oauth_callback'), {'state': state, 'code': 'abc'})
        self.assertEqual(ConexionDrive.cargar().refresh_token, 'NUEVO')

    def test_id_desde_url(self):
        self.assertEqual(google.id_desde_url('https://drive.google.com/drive/folders/AbC_1-x?usp=sharing'), 'AbC_1-x')
        self.assertEqual(google.id_desde_url('https://drive.google.com/file/d/XYZ/view'), 'XYZ')
        self.assertEqual(google.id_desde_url('https://drive.google.com/open?id=QQ'), 'QQ')
        self.assertEqual(google.id_desde_url('root'), 'root')


class ExploradorTests(Base):
    def test_lista_la_raiz(self):
        r = self.client.get(reverse('drive:explorador'))
        self.assertContains(r, 'Reels')
        self.assertNotContains(r, 'Personal')

    def test_no_sale_de_la_raiz(self):
        r = self.client.get(reverse('drive:explorador'), {'carpeta': 'FUERA'})
        self.assertRedirects(r, reverse('drive:explorador'), fetch_redirect_response=False)
        r = self.client.get(reverse('drive:descargar', args=['secreto']))
        self.assertEqual(r.status_code, 404)

    def test_cliente_no_entra(self):
        cli = User.objects.create_user('cli', password='x')
        self.client.force_login(cli)
        self.assertEqual(self.client.get(reverse('drive:explorador')).status_code, 302)

    def test_papelera_no_borra_la_raiz(self):
        self.client.post(reverse('drive:papelera', args=['RAIZ']))
        self.client.post(reverse('drive:papelera', args=['foto']))
        self.assertEqual(self.falso.papelera, ['foto'])

    def test_descarga_html_nunca_inline(self):
        ARBOL['pagina'] = {'id': 'pagina', 'name': 'x.html', 'mimeType': 'text/html', 'parents': ['sub']}
        CONTENIDO['pagina'] = b'<script>alert(1)</script>'
        self.addCleanup(ARBOL.pop, 'pagina')
        r = self.client.get(reverse('drive:descargar', args=['pagina']), {'ver': '1'})
        self.assertTrue(r['Content-Disposition'].startswith('attachment'))
        r = self.client.get(reverse('drive:descargar', args=['foto']), {'ver': '1'})
        self.assertTrue(r['Content-Disposition'].startswith('inline'))


class InstagramTests(Base):
    def test_usar_en_instagram_copia_y_abre_el_formulario(self):
        r = self.client.post(reverse('drive:usar_en_instagram', args=['video']))
        t = ArchivoTemporal.objects.get()
        self.assertEqual((t.tipo, t.extension, t.drive_id), ('video', 'mp4', 'video'))
        destino = urlparse(r['Location'])
        self.assertEqual(destino.path, reverse('igportal:nueva'))
        q = parse_qs(destino.query)
        self.assertEqual(q['media_url'], [t.url_publica()])
        self.assertEqual(q['tipo'], ['REELS'])
        # El formulario de Instagram viene completado
        r = self.client.get(r['Location'])
        self.assertContains(r, t.url_publica())

    def test_reusa_la_copia_vigente(self):
        self.client.post(reverse('drive:usar_en_instagram', args=['foto']))
        self.client.post(reverse('drive:usar_en_instagram', args=['foto']))
        self.assertEqual(ArchivoTemporal.objects.count(), 1)

    def test_archivo_fuera_de_la_raiz(self):
        self.client.post(reverse('drive:usar_en_instagram', args=['secreto']))
        self.assertFalse(ArchivoTemporal.objects.exists())

    def test_url_publica_sin_login_y_404_despues_de_borrar(self):
        t = servicio.preparar_temporal('foto')
        ruta = urlparse(t.url_publica()).path
        self.client.logout()
        r = self.client.get(ruta)
        self.assertEqual(r.status_code, 200)
        self.assertEqual(b''.join(r.streaming_content), JPG)
        t.quitar_del_servidor('prueba')
        self.assertEqual(self.client.get(ruta).status_code, 404)


class LimpiezaTests(Base):
    def pub(self, t, estado):
        return PublicacionInstagram.objects.create(media_url=t.url_publica(), estado=estado, tipo='IMAGE')

    def test_se_borra_cuando_se_publico(self):
        t = servicio.preparar_temporal('foto')
        ruta = t.archivo.path
        self.pub(t, 'publicada')
        self.assertEqual(servicio.limpiar_temporales(), 1)
        t.refresh_from_db()
        self.assertIsNotNone(t.borrado)
        import os
        self.assertFalse(os.path.exists(ruta))

    def test_se_conserva_si_hay_pendientes(self):
        t = servicio.preparar_temporal('foto')
        self.pub(t, 'publicada')
        self.pub(t, 'programada')
        self.assertEqual(servicio.limpiar_temporales(), 0)

    def test_sin_uso_se_borra_a_las_48h(self):
        t = servicio.preparar_temporal('foto')
        self.assertEqual(servicio.limpiar_temporales(), 0)
        self.assertEqual(servicio.limpiar_temporales(timezone.now() + timedelta(hours=49)), 1)
        t.refresh_from_db()
        self.assertEqual(t.motivo_borrado, 'No se usó en ninguna publicación')

    def test_comando_publicar_instagram_tambien_limpia(self):
        from django.core.management import call_command
        t = servicio.preparar_temporal('foto')
        self.pub(t, 'publicada')
        with mock.patch('igportal.management.commands.publicar_instagram.procesar_pendientes', return_value=0):
            call_command('publicar_instagram', stdout=io.StringIO())
        t.refresh_from_db()
        self.assertIsNotNone(t.borrado)
