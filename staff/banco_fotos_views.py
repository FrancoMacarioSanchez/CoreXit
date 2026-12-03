"""Hub → Banco de fotos: moderación del banco global de fotos por EAN de GestionAR."""
from django.conf import settings
from django.contrib import messages
from django.core.exceptions import PermissionDenied
from django.shortcuts import redirect, render

from dashboard.permisos import staff_required
from dashboard.servicios.integracion import IntegracionError, SaaSClient
from dashboard.servicios.planes_publicos import buscar_servicio
from novedades.models import puede_publicar

from .views import _ctx


def servicios_con_banco():
    claves = getattr(settings, 'BANCO_FOTOS_SERVICIOS', ['gestionar'])
    return [s for s in (buscar_servicio(c) for c in claves) if s and s.tiene_api]


@staff_required
def banco_fotos(request):
    if not puede_publicar(request.user):
        raise PermissionDenied('Solo los administradores moderan el banco de fotos.')
    servicios = servicios_con_banco()
    if request.method == 'POST':
        accion = request.POST.get('accion')
        s = next((x for x in servicios if str(x.pk) == request.POST.get('servicio')), None)
        if s and accion in ('aprobar', 'rechazar'):
            datos = {'revisor': request.user.get_full_name() or request.user.username}
            if accion == 'rechazar':
                datos['motivo'] = request.POST.get('motivo', '').strip() or 'No cumple las pautas del banco de fotos'
            else:
                if request.POST.get('nombre'):
                    datos['nombre'] = request.POST['nombre'].strip()
                if request.POST.get('ean'):
                    datos['ean'] = request.POST['ean'].strip()
            try:
                f = SaaSClient(s, usuario=request.user).moderar_foto(request.POST.get('foto'), accion, **datos)
                messages.success(request, f'«{f.get("nombre")}» {"aprobada" if accion == "aprobar" else "rechazada"}.')
            except IntegracionError as e:
                messages.error(request, f'{s.nombre}: {e}')
        return redirect(request.get_full_path())

    estado = request.GET.get('estado', 'pendiente')
    q = request.GET.get('q', '').strip()
    bloques, errores = [], []
    for s in servicios:
        try:
            d = SaaSClient(s).fotos_banco(estado=estado, q=q)
            bloques.append({'servicio': s, 'fotos': d.get('fotos', []), 'conteo': d.get('conteo', {})})
        except IntegracionError as e:
            errores.append(f'{s.nombre}: {e}')
    pendientes = sum((b['conteo'] or {}).get('pendiente', 0) for b in bloques)
    return render(request, 'staff/banco_fotos.html', _ctx(
        'banco_fotos', bloques=bloques, errores=errores, estado=estado, q=q, pendientes=pendientes,
        sin_servicios=not servicios))
