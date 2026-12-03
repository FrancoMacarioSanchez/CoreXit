"""
Novedades: anuncios que los administradores publican para el equipo y/o los clientes.

A los clientes se les puede llegar a todos, a los de un sistema (los que lo tienen contratado)
o a clientes puntuales. Se pueden programar, fijar arriba y avisar con una notificación.
"""
from django.conf import settings
from django.contrib.auth import get_user_model
from django.db import models
from django.db.models import Q
from django.utils import timezone

from dashboard.permisos import es_staff

GRUPO_ADMINISTRADORES = 'Administradores'


def puede_publicar(user):
    return user.is_authenticated and user.is_active and user.is_staff and (
        user.is_superuser or user.groups.filter(name=GRUPO_ADMINISTRADORES).exists())


class Novedad(models.Model):
    TIPOS = [
        ('novedad', 'Novedad'),
        ('mejora', 'Función nueva'),
        ('mantenimiento', 'Mantenimiento'),
        ('importante', 'Aviso importante'),
        ('promo', 'Promoción'),
        ('equipo', 'Interno del equipo'),
    ]
    AUDIENCIAS = [
        ('equipo', 'Solo el equipo de CoreX'),
        ('clientes', 'Solo clientes'),
        ('todos', 'Equipo y clientes'),
    ]
    ALCANCES = [
        ('todos', 'Todos los clientes'),
        ('servicio', 'Clientes de un sistema'),
        ('clientes', 'Clientes puntuales'),
    ]
    ESTADOS = [('borrador', 'Borrador'), ('publicada', 'Publicada')]

    titulo = models.CharField('Título', max_length=140)
    cuerpo = models.TextField('Texto', help_text='Los saltos de línea y los links se respetan.')
    tipo = models.CharField(max_length=14, choices=TIPOS, default='novedad')
    audiencia = models.CharField('Para quién', max_length=10, choices=AUDIENCIAS, default='clientes')
    alcance = models.CharField('Qué clientes', max_length=10, choices=ALCANCES, default='todos')
    servicio = models.ForeignKey('dashboard.Servicio', null=True, blank=True, on_delete=models.CASCADE,
                                 related_name='novedades', verbose_name='Sistema')
    clientes = models.ManyToManyField('dashboard.ClienteProfile', blank=True, related_name='novedades')
    link_url = models.URLField('Link (opcional)', blank=True)
    link_texto = models.CharField('Texto del botón', max_length=40, blank=True)
    fijada = models.BooleanField('Fijar arriba', default=False)
    estado = models.CharField(max_length=10, choices=ESTADOS, default='borrador')
    publicar_desde = models.DateTimeField('Se publica el', default=timezone.now,
                                          help_text='Podés programarla para más adelante.')
    visible_hasta = models.DateTimeField('Deja de verse el', null=True, blank=True,
                                         help_text='Vacío = queda siempre visible.')
    notificar = models.BooleanField('Mandar notificación', default=True,
                                    help_text='Avisa con una notificación cuando se publica.')
    notificada = models.BooleanField(default=False)
    creado_por = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL,
                                   related_name='novedades_creadas')
    creado = models.DateTimeField(auto_now_add=True)
    actualizado = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['-fijada', '-publicar_desde']
        verbose_name = 'novedad'
        verbose_name_plural = 'novedades'

    def __str__(self):
        return self.titulo

    # ------------------------------------------------------------------ estado
    @property
    def en_linea(self):
        ahora = timezone.now()
        return (self.estado == 'publicada' and self.publicar_desde <= ahora
                and (self.visible_hasta is None or self.visible_hasta > ahora))

    @property
    def programada(self):
        return self.estado == 'publicada' and self.publicar_desde > timezone.now()

    @property
    def vencida(self):
        return self.estado == 'publicada' and self.visible_hasta is not None and self.visible_hasta <= timezone.now()

    @property
    def para_equipo(self):
        return self.audiencia in ('equipo', 'todos')

    @property
    def para_clientes(self):
        return self.audiencia in ('clientes', 'todos')

    @property
    def descripcion_alcance(self):
        partes = []
        if self.para_equipo:
            partes.append('Equipo')
        if self.para_clientes:
            if self.alcance == 'servicio' and self.servicio_id:
                partes.append(f'Clientes de {self.servicio.nombre}')
            elif self.alcance == 'clientes':
                n = self.clientes.count()
                partes.append(f'{n} cliente{"s" if n != 1 else ""}')
            else:
                partes.append('Todos los clientes')
        return ' + '.join(partes)

    # ------------------------------------------------------------------ a quién le llega
    def destinatarios(self):
        """Usuarios activos que ven esta novedad."""
        User = get_user_model()
        q = Q(pk__in=[])
        if self.para_equipo:
            q |= Q(is_staff=True)
        if self.para_clientes:
            clientes = Q(is_staff=False, clienteprofile__isnull=False)
            if self.alcance == 'servicio':
                clientes &= Q(clienteprofile__contrataciones__plan__servicio=self.servicio_id,
                              clienteprofile__contrataciones__estado__in=['activo', 'pendiente', 'suspendido'])
            elif self.alcance == 'clientes':
                clientes &= Q(clienteprofile__in=self.clientes.all())
            q |= clientes
        return User.objects.filter(q, is_active=True).distinct()

    @classmethod
    def en_linea_qs(cls):
        ahora = timezone.now()
        return cls.objects.filter(estado='publicada', publicar_desde__lte=ahora).filter(
            Q(visible_hasta__isnull=True) | Q(visible_hasta__gt=ahora))

    @classmethod
    def visibles_para(cls, user):
        qs = cls.en_linea_qs()
        if es_staff(user):
            return qs.filter(audiencia__in=['equipo', 'todos'])
        perfil = getattr(user, 'clienteprofile', None)
        if perfil is None:
            return qs.none()
        servicios = perfil.contrataciones.filter(estado__in=['activo', 'pendiente', 'suspendido']) \
            .values_list('plan__servicio', flat=True)
        return qs.filter(audiencia__in=['clientes', 'todos']).filter(
            Q(alcance='todos') | Q(alcance='servicio', servicio__in=list(servicios)) | Q(alcance='clientes', clientes=perfil)
        ).distinct()


class Lectura(models.Model):
    novedad = models.ForeignKey(Novedad, on_delete=models.CASCADE, related_name='lecturas')
    usuario = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='novedades_leidas')
    leida = models.DateTimeField(auto_now_add=True)

    class Meta:
        unique_together = [('novedad', 'usuario')]
