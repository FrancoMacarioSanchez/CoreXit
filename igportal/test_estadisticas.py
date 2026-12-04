from unittest import mock

from django.contrib.auth.models import User
from django.core.cache import cache
from django.test import TestCase, override_settings
from django.urls import reverse

from . import estadisticas as est
from .client import ClienteInstagram, InstagramError
from .models import ConfiguracionInstagram, PublicacionInstagram

MEDIOS = [
    {'id': 'R1', 'media_type': 'VIDEO', 'media_product_type': 'REELS', 'caption': 'Reel Rumbo',
     'timestamp': '2026-12-01T18:00:00+0000', 'thumbnail_url': 'https://x/1.jpg', 'permalink': 'https://ig/1'},
    {'id': 'F1', 'media_type': 'IMAGE', 'media_product_type': 'FEED', 'caption': 'Imagen feed QWZ',
     'timestamp': '2026-12-02T18:00:00+0000', 'media_url': 'https://x/2.jpg', 'permalink': 'https://ig/2'},
    {'id': 'R2', 'media_type': 'VIDEO', 'media_product_type': 'REELS', 'caption': 'Otro reel',
     'timestamp': '2026-12-03T18:00:00+0000', 'thumbnail_url': 'https://x/3.jpg', 'permalink': 'https://ig/3'},
    {'id': 'S1', 'media_type': 'VIDEO', 'media_product_type': 'STORY', 'timestamp': '2026-12-03T19:00:00+0000'},
]
INSIGHTS = {
    'R1': {'views': 1000, 'reach': 800, 'likes': 50, 'comments': 5, 'shares': 20, 'saved': 5, 'total_interactions': 80,
           'ig_reels_avg_watch_time': 7400, 'reels_skip_rate': 40.0},
    'R2': {'views': 3000, 'reach': 2000, 'likes': 90, 'comments': 10, 'shares': 60, 'saved': 40,
           'total_interactions': 200, 'ig_reels_avg_watch_time': 11200, 'reels_skip_rate': 25.5},
    'F1': {'views': 400, 'reach': 300, 'likes': 30, 'comments': 2, 'shares': 1, 'saved': 2},
}


class Falso:
    def __init__(self):
        self.pedidos = 0

    def medios_pagina(self, limite=25, despues=None):
        return [dict(m) for m in MEDIOS], None

    def insights_medio(self, media_id, producto='FEED'):
        self.pedidos += 1
        return dict(INSIGHTS[media_id])


class EstadisticasTests(TestCase):
    def setUp(self):
        cache.clear()
        self.cuenta = ConfiguracionInstagram.objects.create(nombre='Rumbo', username='enrumbo.app', access_token='T')

    def test_solo_videos_sin_historias(self):
        d = est.cargar(Falso(), self.cuenta, solo_videos=True)
        self.assertEqual([m['id'] for m in d['medios']], ['R1', 'R2'])

    def test_derivadas_y_resumen(self):
        d = est.cargar(Falso(), self.cuenta, solo_videos=False)
        r1 = next(m for m in d['medios'] if m['id'] == 'R1')
        self.assertEqual(r1['avg_watch'], 7.4)          # ms -> s
        self.assertEqual(r1['engagement'], 10.0)        # 80 / 800
        f1 = next(m for m in d['medios'] if m['id'] == 'F1')
        self.assertEqual(f1['engagement'], 11.7)        # sin total_interactions: suma 35 / 300
        r = d['resumen']
        self.assertEqual(r['vistas_total'], 4400)
        self.assertEqual(r['top']['id'], 'R2')
        self.assertEqual(r['mejores']['skip_rate'], 'R2')  # menos salteo es mejor

    def test_cache_por_publicacion(self):
        f = Falso()
        est.cargar(f, self.cuenta)
        est.cargar(f, self.cuenta)
        self.assertEqual(f.pedidos, 2)
        est.cargar(f, self.cuenta, refrescar=True)
        self.assertEqual(f.pedidos, 4)

    def test_ordenar(self):
        d = est.cargar(Falso(), self.cuenta, solo_videos=False)
        self.assertEqual([m['id'] for m in est.ordenar(d['medios'], 'views')], ['R2', 'R1', 'F1'])
        self.assertEqual([m['id'] for m in est.ordenar(d['medios'], 'fecha')], ['R2', 'F1', 'R1'])

    def test_insights_si_falla_el_pedido_conjunto_pide_de_a_una(self):
        cli = ClienteInstagram('T', '1')
        llamadas = []

        def pedir(metodo, ruta, params=None, versionado=True):
            llamadas.append(params['metric'])
            if ',' in params['metric'] or params['metric'] == 'reposts':
                raise InstagramError('metric no soportada', 100)
            return {'data': [{'name': params['metric'], 'values': [{'value': 5}]}]}

        with mock.patch.object(cli, '_pedir', side_effect=pedir):
            d = cli.insights_medio('M', 'REELS')
        self.assertEqual(d['views'], 5)
        self.assertNotIn('reposts', d)
        self.assertEqual(len(llamadas), 1 + len(ClienteInstagram.METRICAS_MEDIO['REELS']))

    def test_insights_lee_total_value(self):
        self.assertEqual(ClienteInstagram._valores({'data': [{'name': 'views', 'total_value': {'value': 9}}]}),
                         {'views': 9})

    def test_token_vencido_no_reintenta(self):
        cli = ClienteInstagram('T', '1')
        with mock.patch.object(cli, '_pedir', side_effect=InstagramError('vencido', 190)) as p:
            with self.assertRaises(InstagramError):
                cli.insights_medio('M', 'REELS')
        self.assertEqual(p.call_count, 1)


@override_settings(HUB_2FA_OBLIGATORIO='')
class VistaEstadisticasTests(TestCase):
    def setUp(self):
        cache.clear()
        self.staff = User.objects.create_user('ana', password='x', is_staff=True)
        self.client.force_login(self.staff)
        self.cuenta = ConfiguracionInstagram.objects.create(nombre='Rumbo', username='enrumbo.app', access_token='T')
        p = mock.patch('igportal.views.ClienteInstagram.desde_config', return_value=Falso())
        p.start()
        self.addCleanup(p.stop)

    def test_pagina(self):
        PublicacionInstagram.objects.create(cuenta=self.cuenta, media_url='https://x/v.mp4', tipo='REELS',
                                            estado='publicada', ig_media_id='R2')
        r = self.client.get(reverse('igportal:estadisticas'), {'cuenta': self.cuenta.pk, 'orden': 'views'})
        self.assertContains(r, 'data-diferido=')     # primero sale el skeleton
        self.assertNotContains(r, 'Otro reel')
        r = self.client.get(reverse('igportal:estadisticas'), {'cuenta': self.cuenta.pk, 'orden': 'views', 'parcial': '1'})
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, 'Otro reel')
        self.assertContains(r, 'Desde el Hub')
        self.assertContains(r, '11,2 s')            # tiempo medio del mejor reel
        self.assertNotContains(r, 'Imagen feed QWZ')           # por defecto solo videos

    def test_cliente_no_entra(self):
        self.client.force_login(User.objects.create_user('cli', password='x'))
        self.assertEqual(self.client.get(reverse('igportal:estadisticas')).status_code, 302)
