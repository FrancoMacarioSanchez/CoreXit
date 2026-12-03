from unittest import mock

from django.contrib.auth.models import Group, User
from django.test import TestCase
from django.urls import reverse

from dashboard.models import Servicio
from dashboard.servicios.integracion import SaaSClient

FOTO = {'id': 7, 'ean': '7790895000997', 'nombre': 'Coca', 'foto': 'https://ges/media/x.png', 'estado': 'pendiente',
        'comercio': {'slug': 'alfa', 'nombre': 'Alfa'}, 'subida_por': 'ana', 'creada': '2026-12-03T10:00:00',
        'hay_aprobada': False, 'motivo_rechazo': '', 'revisada_por': ''}


class BancoFotosHubTests(TestCase):
    def setUp(self):
        self.s = Servicio.objects.create(nombre='GestionAR', slug='gestionar', prefijo='GES',
                                         api_url='https://ges/corex/v1', api_token='t')
        self.admin = User.objects.create_user('franco', password='x', is_staff=True, is_superuser=True)
        self.emp = User.objects.create_user('emp', password='x', is_staff=True)

    def test_solo_administradores(self):
        self.client.force_login(self.emp)
        self.assertEqual(self.client.get(reverse('staff:banco_fotos')).status_code, 403)
        Group.objects.get_or_create(name='Administradores')[0].user_set.add(self.emp)
        with mock.patch.object(SaaSClient, 'fotos_banco', return_value={'fotos': [], 'conteo': {}}):
            self.assertEqual(self.client.get(reverse('staff:banco_fotos')).status_code, 200)

    def test_lista_y_aprueba(self):
        self.client.force_login(self.admin)
        with mock.patch.object(SaaSClient, 'fotos_banco', return_value={'fotos': [FOTO], 'conteo': {'pendiente': 1}}):
            r = self.client.get(reverse('staff:banco_fotos'))
        self.assertContains(r, 'https://ges/media/x.png')
        with mock.patch.object(SaaSClient, 'moderar_foto', return_value={**FOTO, 'estado': 'aprobada'}) as mod:
            self.client.post(reverse('staff:banco_fotos'), {'servicio': self.s.pk, 'foto': 7, 'accion': 'aprobar',
                                                            'nombre': 'Coca-Cola 2,25 L', 'ean': FOTO['ean']})
        mod.assert_called_once_with('7', 'aprobar', revisor='franco', nombre='Coca-Cola 2,25 L', ean=FOTO['ean'])
        with mock.patch.object(SaaSClient, 'moderar_foto', return_value=FOTO) as mod:
            self.client.post(reverse('staff:banco_fotos'), {'servicio': self.s.pk, 'foto': 7, 'accion': 'rechazar', 'motivo': ''})
        self.assertEqual(mod.call_args.kwargs['motivo'], 'No cumple las pautas del banco de fotos')
