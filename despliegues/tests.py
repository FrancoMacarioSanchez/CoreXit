import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from unittest import mock, skipUnless

from django.contrib.auth.models import Group, Permission, User
from django.test import TestCase, override_settings
from django.urls import reverse

from seguridad import totp
from seguridad.models import DosPasos

from . import servicio
from .models import Despliegue, Repositorio

AGENTE = Path(__file__).resolve().parent.parent / 'deploy' / 'actualizaciones' / 'corex-deploy'
SHA_A, SHA_B = 'a' * 40, 'b' * 40

ESTADO = {
    'ok': True, 'clave': 'gestionar', 'nombre': 'GestionAR', 'rama': 'main', 'rama_actual': 'main',
    'actual': {'sha': SHA_A, 'autor': 'F', 'fecha': '', 'mensaje': 'base'},
    'remoto': {'sha': SHA_B, 'autor': 'F', 'fecha': '', 'mensaje': 'nuevo'},
    'pendientes': [{'sha': SHA_B, 'autor': 'F', 'fecha': '', 'mensaje': 'nuevo'}], 'adelante': 0,
    'plan': {'dependencias': False, 'migraciones': True, 'build': False, 'estaticos': False, 'archivos': 2},
    'cambios_locales': [], 'servicios': {'gestionar': 'active'}, 'migrar': 'migrate', 'build': False,
    'en_curso': False, 'ultimo': None, 'error_fetch': '', 'puede_actualizar': True,
}


def falso_agente(*args, timeout=None):
    if args[0] == 'lista':
        return {'ok': True, 'sistemas': [{'clave': 'gestionar', 'nombre': 'GestionAR', 'servicios': ['gestionar']}]}
    if args[0] == 'estado':
        return dict(ESTADO)
    if args[0] == 'desplegar':
        return {'ok': True, 'tarea': args[3], 'desde': SHA_A, 'hasta': args[2], 'plan': ESTADO['plan']}
    if args[0] == 'log':
        return {'ok': True, 'hasta_byte': 10, 'log': '▶ Listo\n',
                'info': {'estado': 'ok', 'error': '', 'pasos': [{'nombre': 'Aplicar', 'estado': 'ok'}], 'plan': {}}}
    raise AssertionError(args)


@mock.patch('despliegues.servicio.agente', side_effect=falso_agente)
class VistasTests(TestCase):
    def setUp(self):
        self.dev = User.objects.create_user('dev', password='x', is_superuser=True, is_staff=True)
        self.cfg = DosPasos.objects.create(user=self.dev, secreto_cifrado=totp.cifrar(totp.nuevo_secreto()), activo=True)
        self.client.force_login(self.dev)
        s = self.client.session
        s['dos_pasos_ok'] = self.dev.pk
        s.save()

    def codigo(self):
        return totp.codigo(self.cfg.secreto, totp.paso_actual())

    def test_lista_revisa_y_muestra_pendientes(self, _):
        r = self.client.get(reverse('despliegues:lista'))
        self.assertContains(r, 'GestionAR')
        self.assertContains(r, 'Actualizar a bbbbbbb')
        self.assertEqual(Repositorio.objects.get().pendientes, 1)

    def test_autorizar_con_codigo_lanza_y_termina(self, ag):
        servicio.revisar_todos()
        r = self.client.post(reverse('despliegues:actualizar', args=['gestionar']), {'sha': SHA_B, 'codigo': self.codigo()})
        dep = Despliegue.objects.get()
        self.assertRedirects(r, reverse('despliegues:detalle', args=[dep.pk]), fetch_redirect_response=False)
        self.assertEqual((dep.desde, dep.hasta, dep.autorizado_por), (SHA_A, SHA_B, self.dev))
        llamada = [c for c in ag.call_args_list if c.args[0] == 'desplegar'][0]
        self.assertEqual(llamada.args[1:3], ('gestionar', SHA_B))
        d = self.client.get(reverse('despliegues:detalle_estado', args=[dep.pk])).json()
        self.assertEqual(d['estado'], 'ok')
        self.assertTrue(d['terminado'])
        self.assertIn('Listo', d['log'])

    def test_codigo_incorrecto_no_despliega(self, ag):
        servicio.revisar_todos()
        self.client.post(reverse('despliegues:actualizar', args=['gestionar']), {'sha': SHA_B, 'codigo': '000000'})
        self.assertFalse(Despliegue.objects.exists())

    def test_sha_distinto_al_visto_no_despliega(self, ag):
        servicio.revisar_todos()
        self.client.post(reverse('despliegues:actualizar', args=['gestionar']), {'sha': 'c' * 40, 'codigo': self.codigo()})
        self.assertFalse(Despliegue.objects.exists())

    def test_sin_2fa_no_puede(self, ag):
        servicio.revisar_todos()
        self.cfg.desactivar()
        r = self.client.post(reverse('despliegues:actualizar', args=['gestionar']), {'sha': SHA_B, 'codigo': '123456'})
        self.assertRedirects(r, reverse('seguridad:panel'), fetch_redirect_response=False)
        self.assertFalse(Despliegue.objects.exists())

    def test_desarrollador_sin_permiso_solo_mira(self, ag):
        servicio.revisar_todos()
        u = User.objects.create_user('lector', password='x', is_staff=True)
        u.groups.add(Group.objects.get_or_create(name='Desarrolladores')[0])
        self.client.force_login(u)
        self.assertContains(self.client.get(reverse('despliegues:lista')), 'Solo lectura')
        self.client.post(reverse('despliegues:actualizar', args=['gestionar']), {'sha': SHA_B, 'codigo': '1'})
        self.assertFalse(Despliegue.objects.exists())
        u.user_permissions.add(Permission.objects.get(codename='autorizar_despliegue'))
        self.assertTrue(servicio.puede_autorizar(User.objects.get(pk=u.pk)))

    def test_clientes_y_staff_no_entran(self, ag):
        self.client.force_login(User.objects.create_user('cli', password='x'))
        self.assertEqual(self.client.get(reverse('despliegues:lista')).status_code, 302)

    def test_aviso_una_sola_vez_por_version(self, ag):
        with mock.patch('despliegues.servicio._avisar') as avisar:
            servicio.revisar_todos(avisar=True)
            servicio.revisar_todos(avisar=True)
        self.assertEqual(avisar.call_count, 1)


class AgenteSinInstalarTests(TestCase):
    @override_settings(COREX_DEPLOY_CMD='/no/existe/corex-deploy')
    def test_mensaje_claro(self):
        with self.assertRaisesMessage(servicio.AgenteError, 'no está instalado'):
            servicio.agente('lista')


@skipUnless(shutil.which('git') and os.geteuid() != 0, 'necesita git y un usuario sin root (modo prueba del agente)')
class AgenteRealTests(TestCase):
    """Corre el agente de verdad (modo prueba, sin root) contra repos git temporales."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, True)
        g = lambda *a, cwd=None: subprocess.run(['git', '-c', 'commit.gpgsign=false', '-c', 'user.name=T',  # noqa: E731
                                                 '-c', 'user.email=t@t', *a], cwd=cwd, check=True, capture_output=True)
        self.g = g
        g('init', '-q', '--bare', '-b', 'main', str(self.tmp / 'origen.git'))
        g('clone', '-q', str(self.tmp / 'origen.git'), str(self.tmp / 'dev'))
        (self.tmp / 'dev' / 'manage.py').write_text('import sys; print(*sys.argv[1:])\n')
        (self.tmp / 'dev' / 'requirements.txt').write_text('')
        g('add', '-A', cwd=self.tmp / 'dev'); g('commit', '-qm', 'base', cwd=self.tmp / 'dev')
        g('push', '-q', 'origin', 'main', cwd=self.tmp / 'dev')
        g('clone', '-q', str(self.tmp / 'origen.git'), str(self.tmp / 'srv'))
        (self.tmp / 'conf.ini').write_text(f'[demo]\nnombre = Demo\nmanage = {self.tmp / "srv"}\npython = {sys.executable}\n'
                                           'migrar = migrate\ncollectstatic = no\nservicios = demo\n')
        self.env = {**os.environ, 'COREX_DEPLOY_CONF': str(self.tmp / 'conf.ini'), 'COREX_DEPLOY_ESTADO': str(self.tmp / 'estado')}

    def ag(self, *args):
        r = subprocess.run([sys.executable, str(AGENTE), *args], env=self.env, capture_output=True, text=True)
        return json.loads(r.stdout)

    def nuevo_commit(self, msg='cambio'):
        (self.tmp / 'dev' / 'x.txt').write_text(msg)
        self.g('add', '-A', cwd=self.tmp / 'dev'); self.g('commit', '-qm', msg, cwd=self.tmp / 'dev')
        self.g('push', '-q', 'origin', 'main', cwd=self.tmp / 'dev')
        return subprocess.run(['git', 'rev-parse', 'HEAD'], cwd=self.tmp / 'dev', capture_output=True, text=True).stdout.strip()

    def esperar(self, tarea):
        for _ in range(50):
            d = self.ag('log', 'demo', tarea)
            if d['info']['estado'] in ('ok', 'error'):
                return d
            time.sleep(0.2)
        self.fail('no terminó')

    def test_actualiza_y_deshace(self):
        sha = self.nuevo_commit()
        est = self.ag('estado', 'demo', '--revisar')
        self.assertTrue(est['puede_actualizar'])
        self.assertEqual(est['remoto']['sha'], sha)
        self.assertTrue(self.ag('desplegar', 'demo', sha, 't1', 'franco')['ok'])
        d = self.esperar('t1')
        self.assertEqual(d['info']['estado'], 'ok', d['log'])
        self.assertIn('migrate --noinput', d['log'])
        self.assertEqual(self.ag('estado', 'demo')['actual']['sha'], sha)
        self.assertTrue(self.ag('revertir', 'demo', 't2', 'franco')['ok'])
        self.assertEqual(self.esperar('t2')['info']['estado'], 'ok')
        self.assertNotEqual(self.ag('estado', 'demo')['actual']['sha'], sha)

    def test_rechazos(self):
        sha = self.nuevo_commit()
        self.assertIn('no existe', self.ag('desplegar', 'demo', 'f' * 40, 't1', 'x')['error'])
        self.assertIn('inválido', self.ag('estado', '../demo')['error'])
        self.assertIn('no está declarado', self.ag('estado', 'otro')['error'])
        (self.tmp / 'srv' / 'manage.py').write_text('# tocado a mano\n')
        self.assertIn('modificados a mano', self.ag('desplegar', 'demo', sha, 't2', 'x')['error'])
        subprocess.run(['git', 'checkout', '--', 'manage.py'], cwd=self.tmp / 'srv', check=True)
        self.assertIn('No hay una actualización', self.ag('revertir', 'demo', 't3', 'x')['error'])
