from django.contrib import messages
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST

from dashboard.permisos import dev_required
from devpanel.views import _ctx
from seguridad.models import DosPasos

from . import servicio
from .models import Despliegue, Repositorio
from .servicio import AgenteError


def _tarjeta(repo, en_curso):
    d = repo.datos or {}
    ultimo = d.get('ultimo') or {}
    actual = (d.get('actual') or {}).get('sha', '')
    avisos = []
    if d.get('cambios_locales'):
        avisos.append(f'Hay {len(d["cambios_locales"])} archivo(s) modificados a mano en el servidor.')
    if d.get('adelante'):
        avisos.append(f'El servidor tiene {d["adelante"]} commit(s) que no están en el repositorio.')
    if d.get('rama_actual') and d.get('rama') and d['rama_actual'] != d['rama']:
        avisos.append(f'El servidor está en la rama {d["rama_actual"]} (se esperaba {d["rama"]}).')
    if repo.error:
        avisos.append(repo.error)
    servicios = d.get('servicios') or {}
    return {
        'repo': repo, 'd': d, 'avisos': avisos, 'en_curso': en_curso,
        'servicios': servicios.items(),
        'todo_activo': bool(servicios) and all(v == 'active' for v in servicios.values()),
        'puede_actualizar': bool(d.get('puede_actualizar')) and not en_curso and not repo.error,
        'puede_deshacer': (ultimo.get('tipo') == 'actualizar' and ultimo.get('hasta') == actual and not en_curso),
        'ultimo': ultimo,
    }


@dev_required
def lista(request):
    error_agente = ''
    repos = list(Repositorio.objects.all())
    if not repos:
        try:
            repos = servicio.revisar_todos()
        except AgenteError as e:
            error_agente = str(e)
    curso = {d.clave: d for d in Despliegue.objects.filter(estado='en_curso')}
    tarjetas = [_tarjeta(r, curso.get(r.clave)) for r in repos]
    tarjetas.sort(key=lambda t: (-t['repo'].pendientes, t['repo'].nombre))
    revisado = min((r.revisado for r in repos if r.revisado), default=None)
    return render(request, 'despliegues/lista.html', _ctx(
        'actualizaciones', sin_graficos=True, tarjetas=tarjetas, error_agente=error_agente, revisado=revisado,
        historial=Despliegue.objects.select_related('autorizado_por')[:15],
        puede_autorizar=servicio.puede_autorizar(request.user),
        tiene_2fa=DosPasos.objects.filter(user=request.user, activo=True).exists(),
        total_pendientes=sum(r.pendientes for r in repos),
    ))


@dev_required
@require_POST
def revisar(request):
    try:
        clave = request.POST.get('clave', '')
        if clave:
            repo = get_object_or_404(Repositorio, clave=clave)
            servicio.revisar(repo.clave, repo.nombre)
        else:
            servicio.revisar_todos()
        messages.success(request, 'Listo: revisé los repositorios.')
    except AgenteError as e:
        messages.error(request, str(e))
    return redirect('despliegues:lista')


@dev_required
@require_POST
def autorizar(request, clave, tipo):
    repo = get_object_or_404(Repositorio, clave=clave)
    if not servicio.puede_autorizar(request.user):
        messages.error(request, 'No tenés permiso para autorizar actualizaciones.')
        return redirect('despliegues:lista')
    config = DosPasos.objects.filter(user=request.user, activo=True).first()
    if not config:
        messages.error(request, 'Para autorizar actualizaciones tenés que activar la verificación en dos pasos.')
        return redirect('seguridad:panel')
    if tipo == 'actualizar':
        # lo que se aprueba es exactamente la versión que se veía en pantalla
        visto = request.POST.get('sha', '')
        if visto != (repo.datos.get('remoto') or {}).get('sha'):
            messages.warning(request, 'El repositorio cambió mientras mirabas. Revisá la lista nueva y volvé a autorizar.')
            return redirect('despliegues:lista')
    if not config.verificar(request.POST.get('codigo', '')):
        messages.error(request, 'El código de verificación no es correcto.')
        return redirect('despliegues:lista')
    try:
        dep = servicio.iniciar(repo, request.user, tipo=tipo)
    except AgenteError as e:
        messages.error(request, f'{repo.nombre}: {e}')
        servicio.revisar(repo.clave, repo.nombre, fetch=False)
        return redirect('despliegues:lista')
    return redirect('despliegues:detalle', pk=dep.pk)


@dev_required
def detalle(request, pk):
    dep = servicio.sincronizar(get_object_or_404(Despliegue, pk=pk))
    return render(request, 'despliegues/detalle.html', _ctx('actualizaciones', dep=dep, sin_graficos=True))


@dev_required
def detalle_estado(request, pk):
    dep = servicio.sincronizar(get_object_or_404(Despliegue, pk=pk))
    try:
        desde = max(0, int(request.GET.get('desde', 0)))
    except ValueError:
        desde = 0
    return JsonResponse({
        'estado': dep.estado, 'estado_texto': dep.get_estado_display(), 'pasos': dep.pasos,
        'log': dep.log[desde:], 'largo': len(dep.log), 'error': dep.error,
        'terminado': dep.terminado_bool, 'duracion': dep.duracion,
        'conexion': getattr(dep, '_error_conexion', ''),
    })
