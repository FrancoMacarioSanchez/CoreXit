"""
Precios de los planes: historial, aumentos programados y aviso a clientes.

    from dashboard.servicios import precios
    precios.cambiar(plan, Decimal('25000'), Decimal('250000'), vigencia=date(2027, 1, 1), motivo='Ajuste', usuario=u)

- Vigencia hoy o antes: se aplica en el momento.
- Vigencia futura: queda programado (uno solo por plan: uno nuevo reemplaza al anterior) y se aplica en su fecha
  con `python manage.py aplicar_precios` (cron diario) o al abrir Staff → Planes.
- Las contrataciones toman el precio vigente del plan: la facturación y el MRR cambian solos desde ese día.
- Mercado Pago NO se actualiza solo: los links de suscripción del plan apuntan a un monto fijo en MP.
"""
import logging
import threading
from decimal import Decimal

from django.db import close_old_connections, transaction
from django.utils import timezone

from ..models import CambioPrecio, Contratacion, LimitePlan, Tenant
from .integracion import IntegracionError, SaaSClient

log = logging.getLogger('corex.precios')


def _pesos(v):
    return '$ ' + f'{Decimal(v):,.0f}'.replace(',', '.')


def contrataciones_del_plan(plan):
    return Contratacion.objects.filter(plan=plan, estado__in=['activo', 'pendiente']).select_related('cliente__user')


def cambiar(plan, precio_mensual, precio_anual, vigencia=None, motivo='', avisar=True, usuario=None):
    """Registra un cambio de precio y lo aplica ya o lo programa. Devuelve el CambioPrecio."""
    hoy = timezone.localdate()
    vigencia = vigencia or hoy
    with transaction.atomic():
        # Un solo aumento programado por plan: el nuevo reemplaza al anterior
        plan.cambios_precio.filter(estado='programado').update(estado='cancelado')
        cambio = CambioPrecio.objects.create(
            plan=plan, precio_mensual_anterior=plan.precio_mensual, precio_anual_anterior=plan.precio_anual,
            precio_mensual=precio_mensual, precio_anual=precio_anual, vigencia=vigencia,
            motivo=(motivo or '')[:200], avisar_clientes=avisar, creado_por=usuario,
        )
        if vigencia <= hoy:
            aplicar(cambio)
    if avisar:
        transaction.on_commit(lambda: avisar_clientes(cambio))
    return cambio


def aplicar(cambio):
    """Pasa los precios del cambio al plan."""
    with transaction.atomic():
        plan = type(cambio.plan).objects.select_for_update().get(pk=cambio.plan_id)
        plan.precio_mensual = cambio.precio_mensual
        plan.precio_anual = cambio.precio_anual
        plan.save(update_fields=['precio_mensual', 'precio_anual'])
        cambio.estado = 'aplicado'
        cambio.aplicado = timezone.now()
        cambio.save(update_fields=['estado', 'aplicado'])
    log.info('Precio aplicado: %s', cambio)
    return cambio


def aplicar_vencidos():
    """Aplica los cambios programados cuya fecha ya llegó. Devuelve cuántos aplicó."""
    n = 0
    for cambio in CambioPrecio.objects.filter(estado='programado', vigencia__lte=timezone.localdate()).select_related('plan'):
        aplicar(cambio)
        n += 1
    return n


def cancelar(cambio):
    if cambio.estado == 'programado':
        cambio.estado = 'cancelado'
        cambio.save(update_fields=['estado'])
    return cambio


def avisar_clientes(cambio):
    """Notificación push a los clientes con el plan contratado (quien no tenga push lo ve en el portal)."""
    from notificaciones.servicio import notificar  # import tardío: la app de notificaciones es opcional

    usuarios = [c.cliente.user for c in contrataciones_del_plan(cambio.plan) if c.cliente and c.cliente.user_id]
    if usuarios:
        hoy = timezone.localdate()
        cuando = 'Desde hoy' if cambio.vigencia <= hoy else f'Desde el {cambio.vigencia:%d/%m/%Y}'
        cuerpo = (f'{cuando}, {cambio.plan.servicio.nombre} · {cambio.plan.nombre} pasa a {_pesos(cambio.precio_mensual)} '
                  f'por mes.' + (f' {cambio.motivo}.' if cambio.motivo else ''))
        try:
            notificar(usuarios, 'Actualización de precio', cuerpo, url='/portal/', categoria='ventas',
                      tag=f'precio-{cambio.plan_id}')
        except Exception:  # noqa: BLE001 - un aviso que falla no deshace el cambio de precio
            log.exception('No se pudo avisar el cambio de precio %s', cambio.pk)
            return 0
    CambioPrecio.objects.filter(pk=cambio.pk).update(avisado=timezone.now())
    return len(usuarios)


def proximos_para_cliente(perfil):
    """Aumentos programados (con aviso) de los planes que el cliente tiene contratados."""
    planes = perfil.contrataciones.filter(estado__in=['activo', 'pendiente']).values_list('plan_id', flat=True)
    return (CambioPrecio.objects.filter(plan_id__in=list(planes), estado='programado', avisar_clientes=True,
                                        vigencia__gt=timezone.localdate())
            .select_related('plan__servicio').order_by('vigencia'))


def guardar_limites(plan, valores):
    """valores: {metrica_id: Decimal o None}. None borra el límite. Devuelve True si algo cambió."""
    cambio = False
    actuales = {l.metrica_id: l for l in plan.limites.all()}
    for metrica_id, valor in valores.items():
        actual = actuales.get(metrica_id)
        if valor is None:
            if actual:
                actual.delete()
                cambio = True
        elif not actual:
            LimitePlan.objects.create(plan=plan, metrica_id=metrica_id, limite=valor)
            cambio = True
        elif actual.limite != valor:
            actual.limite = valor
            actual.save(update_fields=['limite'])
            cambio = True
    return cambio


def enviar_limites_a_tenants(plan, usuario=None):
    """Manda el plan y sus límites a cada tenant activo que lo tiene (en segundo plano). Devuelve cuántos son."""
    tenants = list(Tenant.objects.filter(contratacion__plan=plan, estado__in=['activo', 'suspendido'],
                                         servicio__api_url__gt='', servicio__api_token__gt='')
                   .select_related('servicio', 'contratacion__plan'))

    def tarea():
        try:
            for t in tenants:
                try:
                    resp = SaaSClient(t.servicio, usuario=usuario).actualizar_plan(t)
                    adv = resp.get('advertencias') or []
                    t.ultimo_error = ('Advertencias del SaaS: ' + ' | '.join(map(str, adv))) if adv else ''
                except IntegracionError as e:
                    t.ultimo_error = str(e)
                t.save(update_fields=['ultimo_error', 'actualizado'])
        finally:
            close_old_connections()

    if tenants:
        transaction.on_commit(lambda: threading.Thread(target=tarea, daemon=True).start())
    return len(tenants)
