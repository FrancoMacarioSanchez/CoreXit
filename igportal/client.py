"""
Cliente mínimo de la API de Instagram (Instagram API con inicio de sesión de Instagram).

Sin dependencias externas: usa urllib. Toda falla se convierte en InstagramError con un
mensaje que se puede mostrar tal cual en pantalla.
"""
import json
import urllib.error
import urllib.parse
import urllib.request

TIMEOUT = 25


class InstagramError(Exception):
    def __init__(self, mensaje, codigo=None):
        super().__init__(mensaje)
        self.codigo = codigo


def _mensaje_api(cuerpo, estado):
    try:
        err = json.loads(cuerpo).get('error', {})
    except (ValueError, AttributeError):
        err = {}
    codigo = err.get('code')
    texto = err.get('error_user_msg') or err.get('message') or f'Respuesta {estado} de Instagram'
    if codigo == 190:
        texto = 'El token de Instagram venció o no es válido. Volvé a conectar la cuenta.'
    elif codigo in (4, 17, 32, 613):
        texto = 'Instagram limitó los pedidos por ahora. Probá de nuevo en unos minutos.'
    elif codigo in (10, 200):
        texto = f'Falta un permiso en la app de Meta: {texto}'
    return texto, codigo


class ClienteInstagram:
    def __init__(self, token, ig_user_id='', host='https://graph.instagram.com', version='v21.0'):
        if not token:
            raise InstagramError('Instagram no está conectado todavía.')
        self.token, self.ig_user_id = token, ig_user_id or 'me'
        self.host, self.version = host.rstrip('/'), version.strip('/')

    @classmethod
    def desde_config(cls, config):
        return cls(config.token, config.ig_user_id, config.api_host, config.api_version)

    # -------------------------------------------------------------- bajo nivel
    def _pedir(self, metodo, ruta, params=None, versionado=True):
        url = f'{self.host}/' + (f'{self.version}/' if versionado else '') + ruta.lstrip('/')
        params = {k: v for k, v in (params or {}).items() if v not in (None, '')}
        datos = None
        if metodo == 'GET':
            if params:
                url += '?' + urllib.parse.urlencode(params)
        else:
            datos = urllib.parse.urlencode(params).encode()
        req = urllib.request.Request(url, data=datos, method=metodo, headers={
            'Authorization': f'Bearer {self.token}', 'Accept': 'application/json'})
        try:
            with urllib.request.urlopen(req, timeout=TIMEOUT) as r:
                cuerpo = r.read().decode('utf-8')
        except urllib.error.HTTPError as e:
            texto, codigo = _mensaje_api(e.read().decode('utf-8', 'replace'), e.code)
            raise InstagramError(texto, codigo) from None
        except (urllib.error.URLError, TimeoutError, OSError) as e:
            raise InstagramError(f'No se pudo conectar con Instagram: {getattr(e, "reason", e)}') from None
        try:
            return json.loads(cuerpo) if cuerpo else {}
        except ValueError:
            raise InstagramError('Instagram devolvió una respuesta ilegible.') from None

    # -------------------------------------------------------------- lectura
    CAMPOS_PERFIL = 'username,name,profile_picture_url,followers_count,follows_count,media_count'

    def perfil(self):
        """
        Datos de la cuenta de Instagram. Funciona con los tres tipos de token:
        - Instagram Login (graph.instagram.com): /me es la cuenta de Instagram.
        - Inicio de sesión unificado (graph.facebook.com, apps nuevas): las cuentas compartidas están en
          me/assigned_instagram_accounts.
        - Facebook Login (graph.facebook.com): /me es la persona de Facebook; la cuenta de Instagram
          se busca en las páginas que administra (instagram_business_account).
        Siempre devuelve 'user_id' con el ID de Instagram que se usa para publicar.
        """
        if self.ig_user_id != 'me':
            for campos in ('id,' + self.CAMPOS_PERFIL, 'id,username'):   # si algún campo está bloqueado, el mínimo
                try:
                    d = self._pedir('GET', self.ig_user_id, {'fields': campos})
                    if d.get('username'):
                        return {**d, 'user_id': d.get('id')}
                except InstagramError as e:
                    if e.codigo not in (100, 803, 10, 200):
                        raise
        try:
            return self._pedir('GET', 'me', {'fields': 'user_id,account_type,' + self.CAMPOS_PERFIL})
        except InstagramError as e:
            if e.codigo != 100:
                raise
        # El token no es de Instagram Login: buscar la cuenta de Instagram que comparte.
        campos_ig = 'instagram_business_account{id,' + self.CAMPOS_PERFIL + '}'
        cuentas, errores = [], []
        # 1) Inicio de sesión unificado (apps nuevas de Meta): el token es de un usuario del sistema y las
        #    cuentas compartidas se listan en me/assigned_instagram_accounts (no hace falta página de Facebook).
        try:
            for a in self._pedir('GET', 'me/assigned_instagram_accounts', {'limit': 50}).get('data', []):
                if not a.get('id'):
                    continue
                try:
                    a = {**a, **self._pedir('GET', a['id'], {'fields': 'id,' + self.CAMPOS_PERFIL})}
                except InstagramError:
                    pass
                cuentas.append(a)
        except InstagramError as e:
            if e.codigo not in (100, 200, 10):
                errores.append(f'cuentas asignadas: {e}')
        # 2) Facebook Login: la cuenta de Instagram cuelga de una página.
        if not cuentas:
            try:
                paginas = self._pedir('GET', 'me/accounts', {'fields': 'name,' + campos_ig, 'limit': 100}).get('data', [])
                cuentas = [p['instagram_business_account'] for p in paginas if p.get('instagram_business_account')]
            except InstagramError as e:
                errores.append(f'páginas: {e}')
        if not cuentas:
            # Páginas que son de un portfolio comercial (Business Manager) no siempre aparecen en me/accounts.
            try:
                negocios = self._pedir('GET', 'me/businesses', {
                    'fields': f'name,owned_pages{{name,{campos_ig}}},client_pages{{name,{campos_ig}}}', 'limit': 50}).get('data', [])
                for n in negocios:
                    for grupo in ('owned_pages', 'client_pages'):
                        cuentas += [p['instagram_business_account'] for p in (n.get(grupo) or {}).get('data', [])
                                    if p.get('instagram_business_account')]
            except InstagramError as e:
                errores.append(f'portfolios: {e}')
        if not cuentas:
            raise InstagramError(self._sin_cuenta(errores), 100)
        ig = cuentas[0]
        return {**ig, 'user_id': ig.get('id'), 'account_type': 'BUSINESS', 'otras': [c.get('username') for c in cuentas[1:]]}

    PERMISOS_FACEBOOK = ['pages_show_list', 'instagram_basic', 'instagram_content_publish', 'pages_read_engagement',
                         'instagram_manage_comments', 'instagram_manage_insights', 'business_management']

    def _sin_cuenta(self, errores):
        """Explica por qué un token de Facebook no ve ninguna cuenta de Instagram, con los permisos que le faltan."""
        texto = ('El token es de Facebook pero no ve ninguna cuenta de Instagram profesional. Si lo generaste en '
                 '«API setup with Unified login», al conectar tenés que elegir el portfolio comercial y tildar la cuenta '
                 'de Instagram.')
        try:
            dados = {p['permission'] for p in self._pedir('GET', 'me/permissions').get('data', []) if p.get('status') == 'granted'}
            faltan = [p for p in self.PERMISOS_FACEBOOK if p not in dados]
            if faltan:
                texto += ' Al token le faltan estos permisos: ' + ', '.join(faltan) + '.'
            else:
                texto += (' Tiene los permisos, así que lo más probable es que al generarlo no hayas tildado la página '
                          'y la cuenta de Instagram en la ventana «Elegir a qué querés dar acceso».')
        except InstagramError:
            pass
        if errores:
            texto += ' (Meta respondió: ' + '; '.join(errores) + ')'
        return texto + (' Generalo de nuevo eligiendo la página y la cuenta de Instagram, o usá un token de «API con inicio '
                        'de sesión de Instagram» con el servidor https://graph.instagram.com.')

    def diagnostico(self):
        """Prueba cada parte de la API por separado. Devuelve [(nombre, ok, detalle)]."""
        import time

        ahora = int(time.time())
        pruebas = [
            ('Ver publicaciones', lambda: self.medios(limite=1)),
            ('Estadísticas', lambda: self.metrica_total('reach', ahora - 2 * 86400, ahora)),
            ('Publicar (cupo diario)', self.limite_publicacion),
        ]
        resultado = []
        for nombre, prueba in pruebas:
            try:
                prueba()
                resultado.append((nombre, True, ''))
            except InstagramError as e:
                resultado.append((nombre, False, str(e)))
        return resultado

    def medios(self, limite=12):
        d = self._pedir('GET', f'{self.ig_user_id}/media', {
            'fields': 'id,caption,media_type,media_url,thumbnail_url,permalink,timestamp,like_count,comments_count',
            'limit': limite})
        return d.get('data', [])

    def metrica_total(self, metrica, desde, hasta):
        d = self._pedir('GET', f'{self.ig_user_id}/insights', {
            'metric': metrica, 'period': 'day', 'metric_type': 'total_value', 'since': int(desde), 'until': int(hasta)})
        return (d.get('data') or [{}])[0].get('total_value', {}).get('value')

    def alcance_diario(self, desde, hasta):
        d = self._pedir('GET', f'{self.ig_user_id}/insights', {
            'metric': 'reach', 'period': 'day', 'since': int(desde), 'until': int(hasta)})
        return (d.get('data') or [{}])[0].get('values', [])

    CAMPOS_MEDIO = ('id,caption,media_type,media_product_type,media_url,thumbnail_url,permalink,timestamp,'
                    'like_count,comments_count')

    def medios_pagina(self, limite=25, despues=None):
        """Una página de publicaciones con el tipo de producto (REELS, FEED, STORY). Devuelve (lista, cursor_siguiente)."""
        d = self._pedir('GET', f'{self.ig_user_id}/media', {'fields': self.CAMPOS_MEDIO, 'limit': min(limite, 100),
                                                            'after': despues})
        sig = ((d.get('paging') or {}).get('cursors') or {}).get('after') if (d.get('paging') or {}).get('next') else None
        return d.get('data', []), sig

    # Métricas por publicación (Instagram Media Insights). Las que no aplican a un tipo hacen fallar todo el pedido,
    # por eso hay una lista por tipo y, si igual falla, se piden de a una.
    METRICAS_MEDIO = {
        'REELS': ['views', 'reach', 'likes', 'comments', 'shares', 'saved', 'reposts', 'total_interactions',
                  'ig_reels_avg_watch_time', 'ig_reels_video_view_total_time', 'reels_skip_rate'],
        'FEED': ['views', 'reach', 'likes', 'comments', 'shares', 'saved', 'reposts', 'total_interactions',
                 'profile_visits', 'follows'],
    }

    @staticmethod
    def _valores(d):
        out = {}
        for m in d.get('data', []):
            if 'total_value' in m:
                v = (m.get('total_value') or {}).get('value')
            else:
                v = ((m.get('values') or [{}])[0]).get('value')
            if isinstance(v, (int, float)):
                out[m.get('name')] = v
        return out

    def insights_medio(self, media_id, producto='FEED'):
        """Métricas de una publicación. Devuelve {metrica: valor}; las que Meta no da quedan afuera."""
        metricas = self.METRICAS_MEDIO.get(producto, self.METRICAS_MEDIO['FEED'])
        try:
            return self._valores(self._pedir('GET', f'{media_id}/insights', {'metric': ','.join(metricas)}))
        except InstagramError as e:
            if e.codigo in (190, 4, 17, 32, 613):   # token vencido o límite de pedidos: no insistir
                raise
        out = {}
        for m in metricas:
            try:
                out.update(self._valores(self._pedir('GET', f'{media_id}/insights', {'metric': m})))
            except InstagramError as e:
                if e.codigo in (190, 4, 17, 32, 613):
                    raise
        return out

    def comentarios(self, media_id, limite=50):
        d = self._pedir('GET', f'{media_id}/comments', {
            'fields': 'id,text,username,timestamp,like_count,hidden,replies{id,text,username,timestamp}', 'limit': limite})
        return d.get('data', [])

    def limite_publicacion(self):
        d = self._pedir('GET', f'{self.ig_user_id}/content_publishing_limit', {'fields': 'quota_usage,config'})
        item = (d.get('data') or [{}])[0]
        return item.get('quota_usage'), (item.get('config') or {}).get('quota_total')

    # -------------------------------------------------------------- escritura
    def responder(self, comment_id, texto):
        return self._pedir('POST', f'{comment_id}/replies', {'message': texto})

    def ocultar(self, comment_id, ocultar=True):
        return self._pedir('POST', f'{comment_id}', {'hide': 'true' if ocultar else 'false'})

    def crear_contenedor(self, pub):
        params = {'caption': pub.caption if pub.tipo != 'STORIES' else None}
        if pub.tipo == 'IMAGE':
            params['image_url'] = pub.media_url
        elif pub.tipo == 'REELS':
            params.update(media_type='REELS', video_url=pub.media_url, share_to_feed='true')
        else:
            params['media_type'] = 'STORIES'
            params['video_url' if pub.es_video else 'image_url'] = pub.media_url
        return self._pedir('POST', f'{self.ig_user_id}/media', params)['id']

    def estado_contenedor(self, container_id):
        d = self._pedir('GET', container_id, {'fields': 'status_code,status'})
        return d.get('status_code', ''), d.get('status', '')

    def publicar(self, container_id):
        return self._pedir('POST', f'{self.ig_user_id}/media_publish', {'creation_id': container_id})['id']

    def permalink(self, media_id):
        return self._pedir('GET', media_id, {'fields': 'permalink'}).get('permalink', '')

    def renovar_token(self):
        """Devuelve (nuevo_token, segundos_de_vida). El token debe tener más de 24 h y no estar vencido."""
        if 'graph.facebook.com' in self.host:
            raise InstagramError('Los tokens de Facebook no se renuevan desde acá: generá uno nuevo de larga duración '
                                 'en developers.facebook.com y pegalo en los datos de la cuenta.')
        d = self._pedir('GET', 'refresh_access_token', {'grant_type': 'ig_refresh_token', 'access_token': self.token},
                        versionado=False)
        return d['access_token'], int(d.get('expires_in', 0))
