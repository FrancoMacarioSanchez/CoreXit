"""Novedades: el feed (equipo o cliente) y la gestión (administradores)."""
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db.models import Count
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST

from dashboard.permisos import es_staff

from . import servicio
from .forms import NovedadForm
from .models import Lectura, Novedad, puede_publicar


def _ctx(request, seccion, **extra):
    """Usa el menú del área que corresponde: Staff OS para el equipo, el portal para los clientes."""
    if es_staff(request.user):
        from staff.views import _ctx as ctx_staff
        return {**ctx_staff(seccion), 'base': 'staff/base.html', **extra}
    from portal.views import _ctx as ctx_portal
    return {**ctx_portal(request, seccion), 'base': 'portal/base.html', **extra}


def _puede_ver_feed(user):
    return es_staff(user) or hasattr(user, 'clienteprofile')


@login_required
def feed(request):
    if not _puede_ver_feed(request.user):
        return redirect('/')
    novedades = list(Novedad.visibles_para(request.user).select_related('servicio')[:60])
    leidas = set(Lectura.objects.filter(usuario=request.user, novedad__in=novedades).values_list('novedad_id', flat=True))
    for n in novedades:
        n.leida = n.pk in leidas
    return render(request, 'novedades/feed.html', _ctx(request, 'novedades', novedades=novedades,
                                                       sin_leer=sum(1 for n in novedades if not n.leida)))


@login_required
def detalle(request, pk):
    if not _puede_ver_feed(request.user):
        return redirect('/')
    novedad = Novedad.visibles_para(request.user).filter(pk=pk).first()
    if novedad is None:
        if puede_publicar(request.user):     # el admin puede previsualizar cualquiera
            novedad = get_object_or_404(Novedad, pk=pk)
        else:
            raise Http404
    elif not request.user.is_anonymous:
        servicio.marcar_leida(novedad, request.user)
    return render(request, 'novedades/detalle.html', _ctx(request, 'novedades', n=novedad))


@login_required
@require_POST
def marcar_todas(request):
    for n in servicio.sin_leer(request.user):
        servicio.marcar_leida(n, request.user)
    messages.success(request, 'Listo, quedaron todas como leídas.')
    return redirect('novedades:feed')


# ---------------------------------------------------------------------------- gestión
def _admin(vista):
    def envoltura(request, *args, **kwargs):
        if not request.user.is_authenticated:
            from django.contrib.auth.views import redirect_to_login
            return redirect_to_login(request.get_full_path())
        if not puede_publicar(request.user):
            messages.warning(request, 'Solo los administradores pueden publicar novedades.')
            return redirect('novedades:feed')
        return vista(request, *args, **kwargs)
    envoltura.__name__ = vista.__name__
    return envoltura


@_admin
def gestion(request):
    estado = request.GET.get('estado', '')
    qs = Novedad.objects.select_related('servicio', 'creado_por').annotate(leidas=Count('lecturas', distinct=True))
    ahora = timezone.now()
    if estado == 'borrador':
        qs = qs.filter(estado='borrador')
    elif estado == 'programada':
        qs = qs.filter(estado='publicada', publicar_desde__gt=ahora)
    elif estado == 'en_linea':
        qs = Novedad.en_linea_qs().select_related('servicio', 'creado_por').annotate(leidas=Count('lecturas', distinct=True))
    novedades = list(qs[:100])
    for n in novedades:
        n.alcance_total = n.destinatarios().count()
    return render(request, 'novedades/gestion.html', _ctx(request, 'novedades', novedades=novedades, estado=estado))


@_admin
def editar(request, pk=None):
    novedad = get_object_or_404(Novedad, pk=pk) if pk else None
    form = NovedadForm(request.POST or None, instance=novedad,
                       initial={} if novedad else {'publicar_desde': timezone.localtime().replace(second=0, microsecond=0)})
    if request.method == 'POST' and form.is_valid():
        n = form.save(commit=False)
        if not n.pk:
            n.creado_por = request.user
        accion = request.POST.get('accion', 'borrador')
        if accion == 'publicar':
            n.estado = 'publicada'
        elif accion == 'despublicar':
            n.estado = 'borrador'
        elif accion == 'borrador' and not n.pk:
            n.estado = 'borrador'
        n.save()
        form.save_m2m()
        if n.en_linea:
            avisados = servicio.avisar(n)
            messages.success(request, f'Publicada. Le llega a {n.destinatarios().count()} persona(s)'
                                      + (f'; se avisó con una notificación.' if avisados else '.'))
        elif n.programada:
            messages.success(request, f'Programada para el {timezone.localtime(n.publicar_desde):%d/%m/%Y a las %H:%M}.')
        else:
            messages.success(request, 'Guardada como borrador: todavía no la ve nadie.')
        return redirect('novedades:gestion')
    alcance = None
    if novedad:
        alcance = novedad.destinatarios().count()
    return render(request, 'novedades/editar.html', _ctx(request, 'novedades', form=form, n=novedad, alcance=alcance))


@_admin
@require_POST
def eliminar(request, pk):
    n = get_object_or_404(Novedad, pk=pk)
    titulo = n.titulo
    n.delete()
    messages.success(request, f'«{titulo}» eliminada.')
    return redirect('novedades:gestion')
