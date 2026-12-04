"""
Actualizaciones de los sistemas desde el Hub.

El Hub nunca ejecuta git/pip/systemctl por su cuenta: le pide cada acción al agente
`corex-deploy` (instalado como root en el VPS, llamado con sudo). El agente solo acepta
sistemas declarados en /etc/corex-deploy/servicios.ini y solo avances fast-forward de la
rama configurada. Cada actualización la autoriza un desarrollador con su código de 2FA.
"""
import json
import logging
import secrets
import shlex
import subprocess

from django.conf import settings
from django.contrib.auth import get_user_model
from django.db.models import Q
from django.urls import reverse
from django.utils import timezone

from .models import Despliegue, Repositorio

log = logging.getLogger(__name__)


class AgenteError(Exception):
    pass


def comando_agente():
    return shlex.split(getattr(settings, 'COREX_DEPLOY_CMD', '') or 'sudo -n /usr/local/sbin/corex-deploy')


def agente(*args, timeout=90):
    """Llama al agente y devuelve su JSON. Lanza AgenteError con un mensaje legible."""
    try:
        r = subprocess.run([*comando_agente(), *[str(a) for a in args]], capture_output=True, text=True,
                           timeout=timeout)
    except FileNotFoundError:
        raise AgenteError('El agente de actualizaciones no está instalado en este servidor.')
    except subprocess.TimeoutExpired:
        raise AgenteError('El agente tardó demasiado en responder.')
    try:
        datos = json.loads(r.stdout or '{}')
    except ValueError:
        err = (r.stderr or r.stdout or '').strip()
        if 'password' in err.lower() or 'sudo' in err.lower():
            raise AgenteError('El Hub no tiene permiso para usar el agente (falta la regla de sudo). '
                              'Corré deploy/actualizaciones/instalar.sh en el servidor.')
        raise AgenteError(err[-400:] or 'Respuesta inválida del agente.')
    if not datos.get('ok'):
        raise AgenteError(datos.get('error') or 'Error del agente.')
    return datos


# ---------------------------------------------------------------- permisos

def puede_autorizar(user):
    return bool(user.is_authenticated and user.is_active and
                (user.is_superuser or user.has_perm('despliegues.autorizar_despliegue')))


def desarrolladores():
    from dashboard.permisos import GRUPO_DESARROLLADORES
    return get_user_model().objects.filter(Q(is_superuser=True) | Q(groups__name=GRUPO_DESARROLLADORES),
                                           is_active=True).distinct()


def _avisar(titulo, cuerpo, url):
    try:
        from notificaciones.servicio import notificar
        notificar(desarrolladores(), titulo, cuerpo, url=url, categoria='sistema', tag='actualizaciones')
    except Exception:  # noqa: BLE001 — un aviso que falla no frena nada
        log.exception('No se pudo avisar de la actualización')


# ---------------------------------------------------------------- repositorios

def guardar_estado(clave, nombre, datos):
    repo, _ = Repositorio.objects.get_or_create(clave=clave, defaults={'nombre': nombre})
    repo.nombre = datos.get('nombre') or nombre
    repo.datos = datos
    repo.pendientes = len(datos.get('pendientes') or [])
    repo.revisado = timezone.now()
    repo.error = datos.get('error_fetch') or ''
    repo.save()
    return repo


def revisar(clave, nombre='', fetch=True):
    """Pregunta al agente el estado de un sistema (con git fetch si fetch=True)."""
    try:
        datos = agente('estado', clave, *(['--revisar'] if fetch else []), timeout=150)
    except AgenteError as e:
        repo, _ = Repositorio.objects.get_or_create(clave=clave, defaults={'nombre': nombre or clave})
        repo.error, repo.revisado = str(e), timezone.now()
        repo.save(update_fields=['error', 'revisado'])
        return repo
    return guardar_estado(clave, nombre, datos)


def revisar_todos(avisar=False):
    """Actualiza el estado de todos los sistemas del agente. Devuelve la lista de Repositorio."""
    sistemas = agente('lista')['sistemas']
    claves = [s['clave'] for s in sistemas]
    Repositorio.objects.exclude(clave__in=claves).delete()
    repos = [revisar(s['clave'], s['nombre']) for s in sistemas]
    if avisar:
        for repo in repos:
            remoto = (repo.datos.get('remoto') or {}).get('sha', '')
            if repo.pendientes and remoto and remoto != repo.avisado_hasta:
                n = repo.pendientes
                _avisar(f'{repo.nombre}: {n} cambio{"s" if n != 1 else ""} para publicar',
                        (repo.datos['pendientes'][0].get('mensaje') or '')[:120],
                        reverse('despliegues:lista'))
                repo.avisado_hasta = remoto
                repo.save(update_fields=['avisado_hasta'])
    return repos


# ---------------------------------------------------------------- despliegues

def en_curso(clave):
    return Despliegue.objects.filter(clave=clave, estado='en_curso').first()


def iniciar(repo, user, tipo='actualizar'):
    """Crea el Despliegue y le pide al agente que lo ejecute. Lanza AgenteError si no se puede."""
    if en_curso(repo.clave):
        raise AgenteError('Ya hay una actualización en curso para este sistema.')
    datos = repo.datos or {}
    tarea = f'h{timezone.now():%Y%m%d%H%M%S}-{secrets.token_hex(3)}'
    if tipo == 'actualizar':
        sha = (datos.get('remoto') or {}).get('sha', '')
        respuesta = agente('desplegar', repo.clave, sha, tarea, user.get_username(), timeout=150)
        commits = datos.get('pendientes') or []
    else:
        respuesta = agente('revertir', repo.clave, tarea, user.get_username(), timeout=60)
        commits = []
    return Despliegue.objects.create(
        clave=repo.clave, nombre=repo.nombre, tipo=tipo, tarea=tarea,
        desde=respuesta.get('desde', ''), hasta=respuesta.get('hasta', ''),
        commits=commits, plan=respuesta.get('plan') or {}, autorizado_por=user,
        usuario_nombre=user.get_full_name() or user.get_username())


def sincronizar(dep):
    """Trae del agente los pasos y el log nuevo de un despliegue en curso."""
    if dep.terminado_bool:
        return dep
    try:
        datos = agente('log', dep.clave, dep.tarea, dep.log_bytes, timeout=30)
    except AgenteError as e:
        dep._error_conexion = str(e)
        return dep
    info = datos.get('info') or {}
    dep.pasos = info.get('pasos') or []
    dep.plan = info.get('plan') or dep.plan
    if datos.get('log'):
        dep.log = (dep.log + datos['log'])[-300_000:]
    dep.log_bytes = datos.get('hasta_byte') or dep.log_bytes
    campos = ['pasos', 'plan', 'log', 'log_bytes']
    if info.get('estado') in ('ok', 'error'):
        dep.estado, dep.error, dep.terminado = info['estado'], info.get('error', ''), timezone.now()
        campos += ['estado', 'error', 'terminado']
        # solo el primero que ve el final avisa
        if Despliegue.objects.filter(pk=dep.pk, estado='en_curso').update(estado=dep.estado):
            dep.save(update_fields=campos)
            revisar(dep.clave, dep.nombre, fetch=False)
            hecho = 'actualizado' if dep.tipo == 'actualizar' else 'vuelto a la versión anterior'
            _avisar(f'{dep.nombre} {hecho} ✔' if dep.estado == 'ok' else f'{dep.nombre}: la actualización falló',
                    dep.error[:160] if dep.estado == 'error' else f'Autorizado por {dep.usuario_nombre}',
                    reverse('despliegues:detalle', args=[dep.pk]))
            return dep
    dep.save(update_fields=campos)
    return dep


def sincronizar_pendientes():
    for dep in Despliegue.objects.filter(estado='en_curso'):
        sincronizar(dep)
