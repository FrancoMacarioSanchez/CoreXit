"""
Estadísticas por publicación (sobre todo reels): vistas, alcance, interacciones y retención.

Las métricas de cada publicación se cachean: 15 min si tiene menos de 2 días (todavía se mueve mucho)
y 2 h si es más vieja. Los pedidos a Instagram se hacen en paralelo.
"""
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta

from django.core.cache import cache
from django.utils import timezone
from django.utils.dateparse import parse_datetime

from .client import InstagramError

HILOS = 6
MAX_PUBLICACIONES = 50

# (clave, nombre, ¿más es mejor?) — en el orden en que se muestran
COLUMNAS = [
    ('views', 'Vistas', True),
    ('reach', 'Alcance', True),
    ('likes', 'Me gusta', True),
    ('comments', 'Comentarios', True),
    ('shares', 'Compartidos', True),
    ('saved', 'Guardados', True),
    ('reposts', 'Reposts', True),
    ('avg_watch', 'Tiempo medio', True),
    ('skip_rate', 'Salteo', False),
    ('engagement', 'Interacción', True),
]


def _fecha(valor):
    if not valor:
        return None
    if len(valor) > 5 and valor[-5] in '+-' and valor[-3] != ':':
        valor = valor[:-2] + ':' + valor[-2:]
    return parse_datetime(valor)


def _metricas(cli, cuenta_pk, medio, refrescar=False):
    producto = 'REELS' if medio.get('media_product_type') == 'REELS' else 'FEED'
    clave = f'ig_ins_{cuenta_pk}_{medio["id"]}'
    datos = None if refrescar else cache.get(clave)
    if datos is None:
        datos = cli.insights_medio(medio['id'], producto)
        reciente = medio['fecha'] and medio['fecha'] > timezone.now() - timedelta(days=2)
        cache.set(clave, datos, 900 if reciente else 7200)
    return datos


def _derivar(m, ins):
    """Agrega las métricas con nombres de pantalla y las calculadas."""
    vistas = ins.get('views')
    alcance = ins.get('reach')
    interacciones = ins.get('total_interactions')
    if interacciones is None:
        partes = [ins.get(k) for k in ('likes', 'comments', 'shares', 'saved')]
        interacciones = sum(p for p in partes if p is not None) if any(p is not None for p in partes) else None
    m.update({
        'views': vistas,
        'reach': alcance,
        'likes': ins.get('likes', m.get('like_count')),
        'comments': ins.get('comments', m.get('comments_count')),
        'shares': ins.get('shares'),
        'saved': ins.get('saved'),
        'reposts': ins.get('reposts'),
        'follows': ins.get('follows'),
        'profile_visits': ins.get('profile_visits'),
        'interacciones': interacciones,
        # Meta informa los tiempos de reels en milisegundos
        'avg_watch': round(ins['ig_reels_avg_watch_time'] / 1000, 1) if ins.get('ig_reels_avg_watch_time') else None,
        'total_watch_min': round(ins['ig_reels_video_view_total_time'] / 60000) if ins.get(
            'ig_reels_video_view_total_time') else None,
        'skip_rate': round(ins['reels_skip_rate'], 1) if ins.get('reels_skip_rate') is not None else None,
        'engagement': round(interacciones * 100 / alcance, 1) if interacciones is not None and alcance else None,
    })
    return m


def cargar(cli, config, solo_videos=True, cantidad=25, refrescar=False):
    """Devuelve {'medios': [...], 'resumen': {...}, 'avisos': [...]}."""
    cantidad = max(1, min(int(cantidad), MAX_PUBLICACIONES))
    medios, avisos, cursor, paginas = [], [], None, 0
    try:
        while len(medios) < cantidad and paginas < 6:   # como mucho ~300 publicaciones recorridas
            paginas += 1
            pagina, cursor = cli.medios_pagina(50, cursor)
            for m in pagina:
                if m.get('media_product_type') == 'STORY':
                    continue
                if solo_videos and m.get('media_type') != 'VIDEO':
                    continue
                m['fecha'] = _fecha(m.get('timestamp'))
                m['imagen'] = m.get('thumbnail_url') or m.get('media_url')
                medios.append(m)
            if not cursor or not pagina:
                break
    except InstagramError as e:
        return {'medios': [], 'resumen': {}, 'avisos': [f'Publicaciones: {e}']}
    medios = medios[:cantidad]

    def una(m):
        try:
            return _derivar(m, _metricas(cli, config.pk, m, refrescar)), None
        except InstagramError as e:
            return _derivar(m, {}), str(e)

    with ThreadPoolExecutor(max_workers=HILOS) as ex:
        resultados = list(ex.map(una, medios))
    medios = [m for m, _ in resultados]
    errores = {e for _, e in resultados if e}
    if errores:
        avisos.append('Algunas métricas no se pudieron leer: ' + '; '.join(sorted(errores)[:3]) +
                      ' (¿la cuenta tiene el permiso de estadísticas «instagram_business_manage_insights»?)')
    return {'medios': medios, 'resumen': resumir(medios), 'avisos': avisos}


def resumir(medios):
    def valores(k):
        return [m[k] for m in medios if m.get(k) is not None]

    vistas = valores('views')
    r = {
        'cantidad': len(medios),
        'vistas_total': sum(vistas) if vistas else None,
        'vistas_promedio': round(sum(vistas) / len(vistas)) if vistas else None,
        'alcance_total': sum(valores('reach')) if valores('reach') else None,
        'compartidos_total': sum(valores('shares')) if valores('shares') else None,
        'guardados_total': sum(valores('saved')) if valores('saved') else None,
        'tiempo_medio': round(sum(valores('avg_watch')) / len(valores('avg_watch')), 1) if valores('avg_watch') else None,
        'engagement_medio': round(sum(valores('engagement')) / len(valores('engagement')), 1) if valores('engagement') else None,
        'mejores': {},
    }
    # La mejor publicación en cada métrica, para resaltarla en la tabla
    for clave, _, mas_es_mejor in COLUMNAS:
        con_valor = [m for m in medios if m.get(clave) is not None]
        if len(con_valor) > 1:
            mejor = (max if mas_es_mejor else min)(con_valor, key=lambda m: m[clave])
            r['mejores'][clave] = mejor['id']
    r['top'] = max((m for m in medios if m.get('views') is not None), key=lambda m: m['views'], default=None)
    return r


def ordenar(medios, orden):
    """Ordena por una métrica (la mejor primero; las vacías al final). Cualquier otro valor: por fecha."""
    for clave, _, mas_es_mejor in COLUMNAS:
        if clave == orden:
            con = [m for m in medios if m.get(clave) is not None]
            sin = [m for m in medios if m.get(clave) is None]
            return sorted(con, key=lambda m: m[clave], reverse=mas_es_mejor) + sin
    return sorted(medios, key=lambda m: m.get('timestamp') or '', reverse=True)


def grafico(medios):
    """Serie cronológica para el gráfico de vistas e interacción."""
    serie = sorted(medios, key=lambda m: m.get('timestamp') or '')
    return [{'dia': m['fecha'].strftime('%d/%m') if m.get('fecha') else '', 'vistas': m.get('views') or 0,
             'engagement': m.get('engagement'), 'texto': (m.get('caption') or 'Sin texto')[:60]} for m in serie]
