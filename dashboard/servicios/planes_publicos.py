"""Planes que se muestran en las landings (del Hub y de cada SaaS). Una sola fuente: Hub → Planes."""
from django.db.models import Q
from django.urls import reverse

from ..models import PlanServicio, Servicio


def _clave(texto):
    return ''.join(ch for ch in (texto or '').lower() if ch.isalnum())


def buscar_servicio(clave):
    """Encuentra el servicio por slug o por nombre, sin importar mayúsculas, espacios ni guiones.
    Así «nexoretail», «nexo-retail» y «Nexo Retail» son el mismo."""
    buscada = _clave(clave)
    if not buscada:
        return None
    exacto = Servicio.objects.filter(Q(slug__iexact=clave) | Q(nombre__iexact=clave), activo=True).first()
    if exacto:
        return exacto
    activos = list(Servicio.objects.filter(activo=True))
    for s in activos:
        if buscada in (_clave(s.slug), _clave(s.nombre)):
            return s
    parecidos = [s for s in activos if buscada in _clave(s.nombre) or buscada in _clave(s.slug)]
    return parecidos[0] if len(parecidos) == 1 else None


def planes_de(clave):
    servicio = buscar_servicio(clave)
    if not servicio:
        return PlanServicio.objects.none()
    return PlanServicio.objects.filter(servicio=servicio, activo=True)


def a_json(plan, base_url=''):
    lineas = [ln.strip(' -•*\t') for ln in (plan.descripcion or '').splitlines() if ln.strip(' -•*\t')]
    limites = [{'clave': l.metrica.clave, 'nombre': l.metrica.nombre, 'limite': float(l.limite)}
               for l in plan.limites.all()]
    return {
        'id': plan.pk, 'nombre': plan.nombre, 'lineas': lineas,
        'precio_mensual': float(plan.precio_mensual), 'precio_anual': float(plan.precio_anual),
        'gratis': plan.precio_mensual <= 0 and plan.precio_anual <= 0,
        'limites': limites,
        'url_mensual': base_url + reverse('registro_plan', args=[plan.pk, 'mensual']),
        'url_anual': base_url + reverse('registro_plan', args=[plan.pk, 'anual']) if plan.precio_anual > 0 else None,
    }
