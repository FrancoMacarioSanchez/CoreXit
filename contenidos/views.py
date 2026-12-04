"""Marketing → Plan de contenidos: calendario, tablero de ideas y ficha de cada pieza."""
import calendar
import json
from datetime import date, datetime, time, timedelta

from django.contrib import messages
from django.db.models import Count, Q
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_POST

from dashboard.models import Servicio
from dashboard.permisos import staff_required
from staff.views import _ctx as _ctx_staff

from . import servicio as plan
from .forms import IdeaRapidaForm, PiezaForm
from .models import Pieza

MESES = ['enero', 'febrero', 'marzo', 'abril', 'mayo', 'junio', 'julio', 'agosto', 'septiembre', 'octubre',
         'noviembre', 'diciembre']
DIAS = ['Lun', 'Mar', 'Mié', 'Jue', 'Vie', 'Sáb', 'Dom']
DIAS_LARGOS = ['lunes', 'martes', 'miércoles', 'jueves', 'viernes', 'sábado', 'domingo']
HORA_POR_DEFECTO = time(10, 0)


def _ctx(request, **extra):
    """Contexto común: sistemas para el filtro y el filtro actual (?s= vacío, 'corex' o id)."""
    sistemas = list(Servicio.objects.filter(activo=True).order_by('nombre'))
    filtro = request.GET.get('s', '')
    actual = next((x for x in sistemas if str(x.pk) == filtro), None)
    return _ctx_staff('contenidos', sistemas=sistemas, filtro=filtro if (actual or filtro == 'corex') else '',
                      sistema_actual=actual, **extra)


def _filtrar(qs, filtro):
    if filtro == 'corex':
        return qs.filter(servicio__isnull=True)
    if filtro.isdigit():
        return qs.filter(servicio_id=int(filtro))
    return qs


def _base():
    return Pieza.objects.select_related('servicio', 'cuenta', 'publicacion', 'responsable')


def _servicio_del_filtro(filtro):
    return Servicio.objects.filter(pk=int(filtro)).first() if filtro.isdigit() else None


# ---------------------------------------------------------------------------- calendario
@staff_required
def calendario(request):
    plan.sincronizar()
    hoy = timezone.localdate()
    try:
        anio, mes = (int(x) for x in request.GET.get('mes', '').split('-'))
        primero = date(anio, mes, 1)
    except ValueError:
        primero = hoy.replace(day=1)
    semanas = calendar.Calendar(firstweekday=0).monthdatescalendar(primero.year, primero.month)
    desde, hasta = semanas[0][0], semanas[-1][-1]
    tz = timezone.get_current_timezone()
    ctx = _ctx(request)
    filtro = ctx['filtro']
    piezas = _filtrar(_base(), filtro).exclude(estado='descartada').filter(
        fecha__gte=datetime.combine(desde, time.min, tz), fecha__lt=datetime.combine(hasta + timedelta(days=1), time.min, tz)
    ).order_by('fecha')
    por_dia = {}
    for p in piezas:
        por_dia.setdefault(timezone.localdate(p.fecha), []).append(p)
    sin_fecha = _filtrar(_base(), filtro).filter(fecha__isnull=True, estado__in=['idea', 'produccion', 'lista'])
    anterior = (primero - timedelta(days=1)).replace(day=1)
    siguiente = (primero + timedelta(days=32)).replace(day=1)
    mes_piezas = [p for p in piezas if p.fecha and timezone.localdate(p.fecha).month == primero.month]
    vista = 'agenda' if request.GET.get('vista') == 'agenda' else 'mes'
    agenda = [{'fecha': d, 'hoy': d == hoy, 'pasado': d < hoy, 'piezas': por_dia[d]}
              for d in sorted(por_dia) if d.month == primero.month]
    return render(request, 'contenidos/calendario.html', {
        **ctx, 'vista': vista, 'agenda': agenda, 'dias_largos': DIAS_LARGOS,
        'semanas': [[{'fecha': d, 'piezas': por_dia.get(d, []), 'otro_mes': d.month != primero.month, 'hoy': d == hoy,
                      'pasado': d < hoy} for d in semana] for semana in semanas],
        'dias': DIAS, 'titulo_mes': f'{MESES[primero.month - 1].capitalize()} {primero.year}',
        'mes_actual': primero.strftime('%Y-%m'), 'anterior': anterior.strftime('%Y-%m'),
        'siguiente': siguiente.strftime('%Y-%m'), 'es_mes_hoy': primero == hoy.replace(day=1),
        'sin_fecha': sin_fecha[:40], 'total_sin_fecha': sin_fecha.count(),
        'resumen': {
            'total': len(mes_piezas),
            'automaticas': sum(1 for p in mes_piezas if p.automatica),
            'publicadas': sum(1 for p in mes_piezas if p.estado == 'publicada'),
            'atrasadas': sum(1 for p in mes_piezas if p.atrasada and not p.automatica),
        },
        'idea_form': IdeaRapidaForm(initial={'servicio': ctx['sistema_actual']}),
    })


# ---------------------------------------------------------------------------- tablero de ideas
@staff_required
def tablero(request):
    ctx = _ctx(request)
    filtro = ctx['filtro']
    plan.sincronizar()
    if request.method == 'POST':
        form = IdeaRapidaForm(request.POST)
        if form.is_valid():
            pieza = form.save(commit=False)
            pieza.creado_por = request.user
            pieza.orden = 0
            pieza.save()
            messages.success(request, f'Idea «{pieza.titulo}» anotada en {pieza.sistema}.')
        else:
            messages.error(request, 'Escribí al menos el título de la idea.')
        volver = request.POST.get('volver') or reverse('contenidos:tablero')
        return redirect(volver if volver.startswith('/') else reverse('contenidos:tablero'))
    qs = _filtrar(_base(), filtro)
    q = request.GET.get('q', '').strip()
    if q:
        qs = qs.filter(Q(titulo__icontains=q) | Q(idea__icontains=q) | Q(copy__icontains=q) | Q(pilar__icontains=q))
    hace_un_mes = timezone.now() - timedelta(days=30)
    columnas = []
    for estado, nombre in Pieza.ESTADOS:
        if estado == 'descartada':
            continue
        col = qs.filter(estado=estado)
        if estado == 'publicada':
            col = col.filter(actualizado__gte=hace_un_mes)   # el tablero muestra solo lo reciente
        columnas.append({'estado': estado, 'nombre': nombre, 'piezas': col.order_by('orden', 'fecha', '-creado')[:60]})
    return render(request, 'contenidos/tablero.html', {
        **ctx, 'columnas': columnas, 'q': q,
        'descartadas': qs.filter(estado='descartada').count(),
        'idea_form': IdeaRapidaForm(initial={'servicio': ctx['sistema_actual']}),
    })


# ---------------------------------------------------------------------------- ficha
@staff_required
def editar(request, pieza_id=None):
    pieza = get_object_or_404(_base(), pk=pieza_id) if pieza_id else None
    inicial = {}
    if not pieza:
        filtro = request.GET.get('s', '')
        inicial = {'servicio': _servicio_del_filtro(filtro), 'responsable': request.user}
        if request.GET.get('fecha'):
            try:
                d = date.fromisoformat(request.GET['fecha'])
                inicial['fecha'] = timezone.make_aware(datetime.combine(d, HORA_POR_DEFECTO))
                inicial['estado'] = 'produccion'
            except ValueError:
                pass
    programada_antes = bool(pieza and pieza.automatica)
    form = PiezaForm(request.POST or None, instance=pieza, initial=inicial)
    if request.method == 'POST':
        accion = request.POST.get('accion', 'guardar')
        if accion in ('guardar', 'programar') and form.is_valid():
            if pieza and not pieza.editable:
                messages.warning(request, 'Esa pieza ya salió o se está publicando: no se puede cambiar.')
                return redirect('contenidos:editar', pieza_id=pieza.pk)
            obj = form.save(commit=False)
            if not obj.pk:
                obj.creado_por = request.user
            if programada_antes and obj.estado != 'programada':
                obj.save()
                plan.quitar_programacion(obj)
                messages.info(request, 'Se quitó la programación de Instagram.')
            else:
                obj.avisada = obj.avisada and 'fecha' not in form.changed_data
                obj.save()
            if accion == 'programar' or (programada_antes and obj.estado == 'programada'):
                try:
                    pub = plan.programar_en_instagram(obj, request.user)
                    messages.success(request, f'Programada en {pub.cuenta.etiqueta} para el '
                                              f'{timezone.localtime(pub.programada_para):%d/%m/%Y a las %H:%M}. Sale sola.')
                except plan.ErrorPlan as e:
                    if programada_antes:
                        plan.quitar_programacion(obj)
                        messages.warning(request, f'Se guardó, pero se quitó la programación: {e}')
                    else:
                        messages.warning(request, f'Se guardó, pero no se programó. {e}')
            else:
                messages.success(request, 'Guardado.')
            return redirect('contenidos:editar', pieza_id=obj.pk)
        if pieza and accion == 'desprogramar':
            try:
                plan.quitar_programacion(pieza)
                messages.success(request, 'Ya no sale sola: quedó como «Lista».')
            except plan.ErrorPlan as e:
                messages.error(request, str(e))
            return redirect('contenidos:editar', pieza_id=pieza.pk)
        if pieza and accion == 'descartar':
            try:
                if pieza.automatica:
                    plan.quitar_programacion(pieza)
                if not pieza.editable:
                    raise plan.ErrorPlan('Ya salió: no se puede descartar.')
                pieza.estado = 'descartada'
                pieza.save(update_fields=['estado', 'actualizado'])
                messages.success(request, 'Descartada. Sigue guardada por si la querés retomar.')
            except plan.ErrorPlan as e:
                messages.error(request, str(e))
            return redirect('contenidos:editar', pieza_id=pieza.pk)
        if pieza and accion == 'duplicar':
            copia = Pieza.objects.get(pk=pieza.pk)
            copia.pk, copia.publicacion, copia.fecha, copia.avisada = None, None, None, False
            copia.estado = 'idea' if pieza.estado == 'descartada' else ('lista' if pieza.estado in ('programada', 'publicada') else pieza.estado)
            copia.titulo = f'{pieza.titulo} (copia)'[:140]
            copia.creado_por = request.user
            copia.save()
            messages.success(request, 'Duplicada sin fecha. Elegí cuándo sale.')
            return redirect('contenidos:editar', pieza_id=copia.pk)
        if pieza and accion == 'eliminar':
            if pieza.publicacion_id and pieza.publicacion.estado == 'procesando':
                messages.error(request, 'Se está publicando en este momento: esperá a que termine.')
                return redirect('contenidos:editar', pieza_id=pieza.pk)
            if pieza.automatica:
                plan.quitar_programacion(pieza)
            titulo = pieza.titulo
            pieza.delete()
            messages.success(request, f'«{titulo}» eliminada del plan.')
            return redirect('contenidos:calendario')
    faltan = plan.faltantes_para_instagram(form.instance) if pieza else []
    pilares = Pieza.objects.exclude(pilar='').values_list('pilar', flat=True).annotate(n=Count('id')).order_by('-n')[:20]
    return render(request, 'contenidos/pieza.html', {
        **_ctx(request), 'form': form, 'pieza': pieza, 'faltan': faltan, 'pilares': list(dict.fromkeys(pilares)),
        'cuenta_sugerida': plan.cuenta_sugerida(pieza) if pieza else None,
    })


# ---------------------------------------------------------------------------- acciones desde el calendario y el tablero
def _json(request):
    try:
        return json.loads(request.body or b'{}')
    except ValueError:
        return {}


@staff_required
@require_POST
def mover(request, pieza_id):
    """Arrastrar en el calendario: {"fecha": "2026-12-20"} conserva la hora; {"fecha": null} la deja sin fecha."""
    pieza = get_object_or_404(Pieza, pk=pieza_id)
    dia = _json(request).get('fecha')
    try:
        if dia:
            hora = timezone.localtime(pieza.fecha).time() if pieza.fecha else HORA_POR_DEFECTO
            nueva = timezone.make_aware(datetime.combine(date.fromisoformat(dia), hora))
        else:
            nueva = None
        plan.mover(pieza, nueva)
    except ValueError:
        return JsonResponse({'ok': False, 'error': 'Fecha inválida.'}, status=400)
    except plan.ErrorPlan as e:
        return JsonResponse({'ok': False, 'error': str(e)}, status=409)
    if nueva and pieza.estado == 'idea':
        pieza.estado = 'produccion'
        pieza.save(update_fields=['estado'])
    return JsonResponse({'ok': True, 'estado': pieza.get_estado_display()})


@staff_required
@require_POST
def cambiar_estado(request, pieza_id):
    """Arrastrar en el tablero: {"estado": "lista", "orden": [ids de la columna en orden]}."""
    pieza = get_object_or_404(_base(), pk=pieza_id)
    datos = _json(request)
    estado = datos.get('estado')
    if estado not in dict(Pieza.ESTADOS) or estado == 'publicada':
        return JsonResponse({'ok': False, 'error': 'Las piezas pasan a «Publicada» solas, cuando salen.'}, status=400)
    try:
        if estado != pieza.estado:
            if not pieza.editable:
                raise plan.ErrorPlan('Esa pieza ya salió: no se puede mover.')
            if estado == 'programada':
                plan.programar_en_instagram(pieza, request.user)
            else:
                if pieza.automatica:
                    plan.quitar_programacion(pieza)
                pieza.estado = estado
                pieza.save(update_fields=['estado', 'actualizado'])
    except plan.ErrorPlan as e:
        return JsonResponse({'ok': False, 'error': str(e)}, status=409)
    orden = [int(x) for x in datos.get('orden', []) if str(x).isdigit()]
    for i, pk in enumerate(orden):
        Pieza.objects.filter(pk=pk, estado=estado).update(orden=i)
    return JsonResponse({'ok': True})
