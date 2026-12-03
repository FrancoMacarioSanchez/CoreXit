from django.conf import settings
from django.shortcuts import render

from dashboard.servicios.planes_publicos import planes_de

# Orden de los planes de GestionAR en la landing (después, por precio)
ORDEN_GESTIONAR = ['starter', 'ecommerce', 'empresa']

# Qué función incluye cada plan (la hace cumplir GestionAR: gestionar_corex/apps/corex_hub/planes.py)
FUNCIONES_GESTIONAR = [
    ('Caja táctil (POS), stock, clientes y proveedores', {'starter', 'ecommerce', 'empresa'}),
    ('Facturación electrónica ARCA', {'starter', 'ecommerce', 'empresa'}),
    ('Reportes de ventas y exportación de datos', {'starter', 'ecommerce', 'empresa'}),
    ('Tienda web con envíos coordinados', {'ecommerce', 'empresa'}),
    ('Motor de promociones (local y online)', {'ecommerce', 'empresa'}),
    ('Chat interno del equipo', {'ecommerce', 'empresa'}),
    ('Gerencia: métricas y gráficos', {'empresa'}),
    ('Registro de actividad', {'empresa'}),
]
LIMITES_GESTIONAR = [
    ('Puntos de venta', 'puntos_venta'),
    ('Usuarios', 'usuarios'),
    ('Productos', 'productos'),
    ('Comprobantes ARCA por mes', 'comprobantes_arca'),
]


def _lineas(plan):
    return [ln.strip(' -•*\t') for ln in (plan.descripcion or '').splitlines() if ln.strip(' -•*\t')]


def armar_planes(qs, destacado=None, url_gratis=None):
    """Datos comunes de cada plan para _planes.html: precio, ahorro anual, plan gratis y destacado.

    destacado: función(plan) -> bool; si no se pasa, se destaca el del medio.
    url_gratis: a dónde lleva el botón de un plan gratis (por defecto, el registro del Hub)."""
    planes = []
    for p in qs:
        mensual, anual = p.precio_mensual or 0, p.precio_anual or 0
        ahorro = None
        if mensual > 0 and 0 < anual < mensual * 12:
            ahorro = round((mensual * 12 - anual) * 100 / (mensual * 12))
        planes.append({
            'plan': p, 'lineas': _lineas(p),
            'gratis': mensual <= 0 and anual <= 0 and _es_gratis(p),
            'con_precio': mensual > 0,
            'con_anual': anual > 0,
            'ahorro': ahorro,
            'url_gratis': url_gratis,
            'destacado': bool(destacado(p)) if destacado else False,
        })
    pagos = [d for d in planes if d['con_precio']]
    if not destacado and pagos:
        pagos[len(pagos) // 2 if len(pagos) > 2 else 0]['destacado'] = True
    return planes


def _es_gratis(plan):
    """Un plan sin precio es «gratis» si así se llama; si no, es un plan con precio a confirmar."""
    nombre = (plan.nombre or '').lower()
    return any(p in nombre for p in ('gratis', 'free', 'prueba', 'inicial gratuito'))


def contexto_planes(planes, **extra):
    ahorros = [d['ahorro'] for d in planes if d['ahorro']]
    return {
        'planes': planes,
        'hay_anual': any(d['con_anual'] for d in planes),
        'etiqueta_anual': f'-{max(ahorros)}%' if ahorros else '',
        **extra,
    }


def index_view(request):
    return render(request, 'landing/index.html')


def facturar_view(request):
    """Landing de FacturAR: planes activos ordenados por precio (Admin → Planes)."""
    planes = armar_planes(planes_de('facturar').order_by('precio_mensual'),
                          destacado=lambda p: p.nombre == 'Profesional')
    return render(request, 'landing/facturar.html', contexto_planes(planes))


def _clave(nombre):
    return ''.join(ch for ch in (nombre or '').lower() if ch.isalnum())


def _numero(valor):
    return f'{int(valor):,}'.replace(',', '.')


def gestionar_view(request):
    """Landing de GestionAR: los planes salen de la base (Admin → Planes), igual que FacturAR."""
    qs = planes_de('gestionar').prefetch_related('limites__metrica')
    planes = armar_planes(qs, destacado=lambda p: _clave(p.nombre) == 'ecommerce')
    for d in planes:
        d['clave'] = _clave(d['plan'].nombre)
        d['limites'] = {l.metrica.clave: l.limite for l in d['plan'].limites.all()}
    planes.sort(key=lambda d: (ORDEN_GESTIONAR.index(d['clave']) if d['clave'] in ORDEN_GESTIONAR else 99,
                               d['plan'].precio_mensual))
    filas_limites = [
        {'nombre': nombre,
         'celdas': [(_numero(d['limites'][clave]) if clave in d['limites'] else 'Sin límite') for d in planes]}
        for nombre, clave in LIMITES_GESTIONAR
    ]
    filas_funciones = [
        {'nombre': nombre, 'celdas': [d['clave'] in planes_con for d in planes]}
        for nombre, planes_con in FUNCIONES_GESTIONAR
    ]
    return render(request, 'landing/gestionar.html', contexto_planes(
        planes, filas_limites=filas_limites, filas_funciones=filas_funciones))


def nexoretail_view(request):
    """Landing de Nexo Retail (corralones). Planes desde la base: Admin → Planes del servicio «nexoretail»."""
    qs = planes_de('nexoretail').prefetch_related('limites__metrica').order_by('precio_mensual', 'nombre')
    planes = armar_planes(qs)
    for d in planes:
        d['limites'] = {l.metrica.clave: (l.metrica.nombre, l.limite) for l in d['plan'].limites.all()}
    claves = []
    for d in planes:
        for clave, (nombre, _) in d['limites'].items():
            if (clave, nombre) not in claves:
                claves.append((clave, nombre))
    filas_limites = [
        {'nombre': nombre,
         'celdas': [(_numero(d['limites'][clave][1]) if clave in d['limites'] else 'Sin límite') for d in planes]}
        for clave, nombre in claves
    ]
    return render(request, 'landing/nexoretail.html', contexto_planes(planes, filas_limites=filas_limites))


def entrenar_view(request):
    """Landing de EntrenAR en corexit.tech. Al pagar, el Hub crea el gimnasio por la API de EntrenAR."""
    planes = armar_planes(planes_de('entrenar').prefetch_related('limites__metrica')
                          .order_by('precio_mensual', 'nombre'))
    return render(request, 'landing/entrenar.html', contexto_planes(planes))


def rumbo_view(request):
    """Landing de Rumbo en corexit.tech. El plan gratis se usa directo en la app; Plus se paga por el Hub."""
    app = getattr(settings, 'RUMBO_URL', 'https://enrumbo.com.ar').rstrip('/')
    planes = armar_planes(planes_de('rumbo').order_by('precio_mensual', 'nombre'),
                          url_gratis=f'{app}/app/login')
    return render(request, 'landing/rumbo.html', contexto_planes(planes, rumbo_url=app))


def contacto_view(request):
    """Formulario «Sistemas a medida» de la home: queda como tarea interna en el Hub (Staff → Tareas)."""
    from django.core.cache import cache
    from django.shortcuts import redirect

    from dashboard.models import Ticket

    if request.method != 'POST':
        return redirect('/#a-medida')
    nombre = (request.POST.get('nombre') or '').strip()[:120]
    email = (request.POST.get('email') or '').strip()[:200]
    mensaje = (request.POST.get('mensaje') or '').strip()[:4000]
    if request.POST.get('sitio'):          # campo trampa: lo completan solo los bots
        return redirect('/?enviado=1#a-medida')
    ip = (request.META.get('HTTP_X_FORWARDED_FOR') or request.META.get('REMOTE_ADDR') or '').split(',')[0].strip()
    clave = f'contacto-landing:{ip}'
    if cache.get(clave, 0) >= 5:
        return redirect('/?enviado=limite#a-medida')
    if not (nombre and '@' in email and len(mensaje) >= 10):
        return redirect('/?enviado=error#a-medida')
    cache.set(clave, cache.get(clave, 0) + 1, 3600)
    Ticket.objects.create(tipo='desarrollo', prioridad='alta', asunto=f'Consulta «a medida» de {nombre}'[:200],
                          descripcion=f'Nombre o empresa: {nombre}\nEmail: {email}\n\n{mensaje}')
    return redirect('/?enviado=1#a-medida')
