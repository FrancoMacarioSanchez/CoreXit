"""Vistas compartidas: login/registro, redirección por rol, registro desde la landing y T&C."""
from datetime import timedelta

from django.contrib import messages
from django.contrib.auth import authenticate, login
from django.contrib.auth.decorators import login_required
from django.contrib.auth.forms import AuthenticationForm
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.utils.http import url_has_allowed_host_and_scheme

from .forms import RegistroClienteForm
from .models import ClienteProfile, Contratacion, PlanServicio
from .permisos import inicio_para


@login_required
def redirect_post_login(request):
    """Cada rol aterriza en su propia área."""
    return redirect(inicio_para(request.user))


def auth_view(request):
    """Login y registro general desde la misma pantalla."""
    if request.user.is_authenticated and request.method == 'GET':
        return redirect(inicio_para(request.user))

    login_form = AuthenticationForm(request)
    registro_form = RegistroClienteForm()
    tab = 'login'
    siguiente = request.POST.get('next') or request.GET.get('next') or ''

    if request.method == 'POST':
        if 'action_login' in request.POST:
            login_form = AuthenticationForm(request, data=request.POST)
            if login_form.is_valid():
                login(request, login_form.get_user())
                if siguiente and url_has_allowed_host_and_scheme(siguiente, {request.get_host()}, request.is_secure()):
                    return redirect(siguiente)
                return redirect('redirect_post_login')
        elif 'action_register' in request.POST:
            tab = 'register'
            registro_form = RegistroClienteForm(request.POST)
            if registro_form.is_valid():
                perfil = registro_form.save()
                login(request, perfil.user, backend='django.contrib.auth.backends.ModelBackend')
                messages.success(request, '¡Bienvenido a CoreX! Tu cuenta está lista.')
                return redirect('portal:inicio')

    return render(request, 'registration/login.html', {
        'login_form': login_form, 'registro_form': registro_form, 'tab': tab, 'next': siguiente,
    })


def _crear_contratacion(perfil, plan, frecuencia):
    return Contratacion.objects.create(
        cliente=perfil, plan=plan,
        fecha_inicio=timezone.localdate(),
        fecha_vencimiento=timezone.localdate() + timedelta(days=30 if frecuencia == 'mensual' else 365),
        estado='pendiente', frecuencia_pago=frecuencia,
    )


def registro_plan_view(request, plan_id, frecuencia):
    """Un visitante elige un plan en la landing: se registra (o ingresa) y va a pagar."""
    plan = get_object_or_404(PlanServicio, id=plan_id, activo=True)
    if frecuencia not in ('mensual', 'anual'):
        frecuencia = 'mensual'
    error_login = None

    # Ya logueado como cliente: directo al checkout
    if request.user.is_authenticated and not request.user.is_staff:
        perfil, _ = ClienteProfile.objects.get_or_create(
            user=request.user, defaults={'nombre': request.user.get_full_name() or request.user.username,
                                         'email': request.user.email})
        c = _crear_contratacion(perfil, plan, frecuencia)
        return redirect('portal:checkout', contratacion_id=c.id)

    form = RegistroClienteForm()
    if request.method == 'POST':
        perfil = None
        if request.POST.get('tipo_accion') == 'login':
            user = authenticate(request, username=request.POST.get('username'), password=request.POST.get('password'))
            if user is None:
                error_login = 'Usuario o contraseña incorrectos.'
            elif user.is_staff:
                error_login = 'Las cuentas del equipo CoreX no pueden contratar planes.'
            else:
                login(request, user)
                perfil, _ = ClienteProfile.objects.get_or_create(
                    user=user, defaults={'nombre': user.get_full_name() or user.username, 'email': user.email})
        else:
            form = RegistroClienteForm(request.POST)
            if form.is_valid():
                perfil = form.save()
                login(request, perfil.user, backend='django.contrib.auth.backends.ModelBackend')

        if perfil:
            c = _crear_contratacion(perfil, plan, frecuencia)
            return redirect('portal:checkout', contratacion_id=c.id)

    return render(request, 'registro_plan.html', {
        'form': form, 'plan': plan, 'frecuencia': frecuencia, 'error_login': error_login,
    })


def contratar_servicio_view(request, servicio_slug):
    """
    Entrada fija para que cada SaaS mande a contratar al Hub (y así se factura):
        /contratar/<servicio>/?plan=<nombre o id>&frecuencia=mensual|anual
    Resuelve el plan por nombre (sin distinguir mayúsculas) y sigue al registro + checkout.
    """
    from django.db.models import Q
    from django.urls import NoReverseMatch, reverse

    from .models import Servicio

    servicio = get_object_or_404(Servicio, Q(slug=servicio_slug) | Q(nombre__iexact=servicio_slug), activo=True)
    planes = servicio.planes.filter(activo=True)
    frecuencia = request.GET.get('frecuencia') if request.GET.get('frecuencia') in ('mensual', 'anual') else 'mensual'
    pedido = (request.GET.get('plan') or '').strip()
    plan = None
    if pedido:
        plan = planes.filter(nombre__iexact=pedido).first()
        if not plan and pedido.isdigit():
            plan = planes.filter(pk=int(pedido)).first()
    if not plan and planes.count() == 1:
        plan = planes.first()
    if plan:
        return redirect('registro_plan', plan_id=plan.id, frecuencia=frecuencia)
    # Sin plan elegido: la página del producto en la landing o el listado de planes del portal
    try:
        return redirect(reverse(servicio.slug))
    except NoReverseMatch:
        pass
    if request.user.is_authenticated:
        return redirect('portal:contratar')
    return render(request, 'contratar_servicio.html', {'servicio': servicio, 'planes': planes,
                                                       'frecuencia': frecuencia})


def terminos_condiciones_view(request):
    return render(request, 'registration/tyc.html')
