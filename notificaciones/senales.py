"""Eventos del Hub que disparan notificaciones push."""
from django.contrib.auth import get_user_model
from django.db.models import Q
from django.db.models.signals import post_save, pre_save
from django.dispatch import receiver
from django.urls import reverse

from dashboard.models import Contratacion, Tenant, Ticket, TicketMensaje

from .servicio import notificar, notificar_staff


def _cliente(ticket):
    if ticket.cliente_id:
        return ticket.cliente.nombre_visible
    if ticket.tenant_id:
        return ticket.tenant.servicio.nombre
    return 'Interno'


@receiver(post_save, sender=Ticket)
def ticket_nuevo(sender, instance, created, **kwargs):
    if not created:
        return
    if instance.tipo == 'soporte':
        notificar_staff(f'Nuevo ticket · {_cliente(instance)}', instance.asunto,
                        url=reverse('staff:ticket', args=[instance.pk]), categoria='soporte', tag=f'ticket-{instance.pk}')
    elif instance.asignado_a_id:
        notificar(instance.asignado_a, 'Te asignaron una tarea', instance.asunto,
                  url=reverse('staff:ticket', args=[instance.pk]), categoria='soporte', tag=f'ticket-{instance.pk}')


@receiver(post_save, sender=TicketMensaje)
def ticket_mensaje(sender, instance, created, **kwargs):
    if not created:
        return
    ticket = instance.ticket
    texto = instance.mensaje.strip().replace('\n', ' ')
    if instance.autor.is_staff:
        if instance.interno or not ticket.cliente_id:
            return
        notificar(ticket.cliente.user, f'Respuesta de CoreX · {ticket.asunto}', texto,
                  url=reverse('portal:ticket', args=[ticket.pk]), categoria='soporte', tag=f'ticket-{ticket.pk}')
    else:
        titulo = f'{_cliente(ticket)} respondió · {ticket.asunto}'
        url = reverse('staff:ticket', args=[ticket.pk])
        if ticket.asignado_a_id and ticket.asignado_a.is_active:
            notificar(ticket.asignado_a, titulo, texto, url=url, categoria='soporte', tag=f'ticket-{ticket.pk}')
        else:
            notificar_staff(titulo, texto, url=url, categoria='soporte', tag=f'ticket-{ticket.pk}')


@receiver(post_save, sender=Contratacion)
def contratacion_nueva(sender, instance, created, **kwargs):
    if not created:
        return
    plan = f'{instance.plan.servicio.nombre} · {instance.plan.nombre}' if instance.plan_id else 'Sin plan'
    notificar_staff(f'Nueva contratación · {instance.cliente.nombre_visible}', plan,
                    url=reverse('staff:cliente', args=[instance.cliente_id]), categoria='ventas', tag=f'contratacion-{instance.pk}')


@receiver(pre_save, sender=Tenant)
def _tenant_estado_previo(sender, instance, **kwargs):
    instance._estado_previo = (Tenant.objects.filter(pk=instance.pk).values_list('estado', flat=True).first()
                               if instance.pk else None)


@receiver(post_save, sender=Tenant)
def tenant_con_error(sender, instance, **kwargs):
    if instance.estado != 'error' or getattr(instance, '_estado_previo', None) == 'error':
        return
    devs = get_user_model().objects.filter(Q(is_superuser=True) | Q(groups__name='Desarrolladores'), is_active=True).distinct()
    notificar(devs, f'Error al crear {instance.nombre}', (instance.ultimo_error or '')[:200],
              url=reverse('devpanel:tenant', args=[instance.pk]), categoria='sistema', tag=f'tenant-{instance.pk}')
