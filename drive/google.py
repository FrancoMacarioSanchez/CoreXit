"""
Cliente mínimo de Google OAuth 2.0 + Drive API v3, sin dependencias externas (urllib).

Toda falla se convierte en DriveError con un mensaje que se puede mostrar tal cual en pantalla.
"""
import json
import urllib.error
import urllib.parse
import urllib.request

AUTH_URL = 'https://accounts.google.com/o/oauth2/v2/auth'
TOKEN_URL = 'https://oauth2.googleapis.com/token'
REVOKE_URL = 'https://oauth2.googleapis.com/revoke'
API = 'https://www.googleapis.com/drive/v3'
UPLOAD = 'https://www.googleapis.com/upload/drive/v3'
SCOPE = 'https://www.googleapis.com/auth/drive'
TIMEOUT = 30

CARPETA = 'application/vnd.google-apps.folder'
CAMPOS_ARCHIVO = ('id,name,mimeType,size,modifiedTime,parents,hasThumbnail,thumbnailLink,iconLink,webViewLink,'
                  'trashed,imageMediaMetadata(width,height),videoMediaMetadata(width,height,durationMillis)')


class DriveError(Exception):
    def __init__(self, mensaje, status=None, reconectar=False):
        super().__init__(mensaje)
        self.status = status
        self.reconectar = reconectar


def _leer_error(cuerpo, status):
    try:
        d = json.loads(cuerpo)
    except ValueError:
        d = {}
    err = d.get('error')
    if isinstance(err, str):  # errores del endpoint de tokens: {"error": "invalid_grant", ...}
        if err == 'invalid_grant':
            return DriveError('Google revocó o venció la autorización. Volvé a conectar Google Drive.', status, True)
        return DriveError(f'Google rechazó la autorización ({err}: {d.get("error_description", "")}).', status)
    err = err or {}
    motivo = ((err.get('errors') or [{}])[0]).get('reason', '')
    texto = err.get('message') or f'Respuesta {status} de Google Drive'
    if status == 401:
        return DriveError('La sesión con Google venció. Volvé a conectar Google Drive.', status, True)
    if status == 404:
        return DriveError('No se encontró el archivo o la carpeta en Drive (¿se borró o se movió?).', status)
    if status == 403 and motivo in ('rateLimitExceeded', 'userRateLimitExceeded'):
        return DriveError('Google Drive limitó los pedidos por ahora. Probá de nuevo en un minuto.', status)
    if status == 403 and motivo == 'insufficientPermissions':
        return DriveError('Falta el permiso de Drive en la conexión. Volvé a conectar y aceptá el acceso.', status, True)
    if status == 403 and motivo == 'accessNotConfigured':
        return DriveError('La API de Google Drive no está habilitada en el proyecto de Google Cloud.', status)
    return DriveError(texto, status)


def _pedir(req, *, crudo=False):
    try:
        r = urllib.request.urlopen(req, timeout=TIMEOUT)
    except urllib.error.HTTPError as e:
        raise _leer_error(e.read().decode('utf-8', 'replace'), e.code) from None
    except (urllib.error.URLError, TimeoutError, OSError) as e:
        raise DriveError(f'No se pudo conectar con Google: {getattr(e, "reason", e)}') from None
    if crudo:
        return r
    with r:
        cuerpo = r.read().decode('utf-8')
    return json.loads(cuerpo) if cuerpo else {}


# ------------------------------------------------------------------ OAuth
def url_autorizacion(client_id, redirect_uri, state, email=None):
    params = {
        'client_id': client_id, 'redirect_uri': redirect_uri, 'response_type': 'code', 'scope': SCOPE,
        'access_type': 'offline', 'prompt': 'consent', 'include_granted_scopes': 'true', 'state': state,
    }
    if email:
        params['login_hint'] = email
    return f'{AUTH_URL}?{urllib.parse.urlencode(params)}'


def _token(datos):
    req = urllib.request.Request(TOKEN_URL, data=urllib.parse.urlencode(datos).encode(), method='POST',
                                 headers={'Content-Type': 'application/x-www-form-urlencoded'})
    return _pedir(req)


def canjear_codigo(client_id, client_secret, redirect_uri, code):
    """Devuelve el dict de Google con access_token, expires_in y refresh_token."""
    d = _token({'code': code, 'client_id': client_id, 'client_secret': client_secret,
                'redirect_uri': redirect_uri, 'grant_type': 'authorization_code'})
    if not d.get('refresh_token'):
        raise DriveError('Google no devolvió un refresh token. Quitá el acceso de la app en tu cuenta de Google '
                         '(myaccount.google.com/permissions) y conectá de nuevo.')
    return d


def renovar_acceso(client_id, client_secret, refresh_token):
    """Devuelve (access_token, segundos_de_vida)."""
    d = _token({'refresh_token': refresh_token, 'client_id': client_id, 'client_secret': client_secret,
                'grant_type': 'refresh_token'})
    return d['access_token'], int(d.get('expires_in', 3600))


def revocar(token):
    try:
        _pedir(urllib.request.Request(REVOKE_URL, data=urllib.parse.urlencode({'token': token}).encode(),
                                      method='POST'))
    except DriveError:
        pass  # si ya estaba revocado, da igual


# ------------------------------------------------------------------ Drive
class ClienteDrive:
    def __init__(self, access_token):
        self.token = access_token

    def _req(self, metodo, url, params=None, cuerpo=None, headers=None):
        params = {k: v for k, v in (params or {}).items() if v not in (None, '')}
        if params:
            url += ('&' if '?' in url else '?') + urllib.parse.urlencode(params)
        h = {'Authorization': f'Bearer {self.token}', **(headers or {})}
        datos = None
        if cuerpo is not None:
            datos = json.dumps(cuerpo).encode()
            h['Content-Type'] = 'application/json; charset=UTF-8'
        return urllib.request.Request(url, data=datos, method=metodo, headers=h)

    def _json(self, metodo, ruta, params=None, cuerpo=None):
        params = {'supportsAllDrives': 'true', **(params or {})}
        return _pedir(self._req(metodo, f'{API}/{ruta}', params, cuerpo))

    # lectura
    def cuenta(self):
        return self._json('GET', 'about', {'fields': 'user(displayName,emailAddress,photoLink),storageQuota'})

    def obtener(self, file_id):
        return self._json('GET', f'files/{file_id}', {'fields': CAMPOS_ARCHIVO})

    def listar(self, carpeta_id, buscar='', solo_carpetas=False, page_token=None, por_pagina=100):
        q = [f"'{_escapar(carpeta_id)}' in parents", 'trashed = false']
        if buscar:
            q.append(f"name contains '{_escapar(buscar)}'")
        if solo_carpetas:
            q.append(f"mimeType = '{CARPETA}'")
        return self._json('GET', 'files', {
            'q': ' and '.join(q), 'orderBy': 'folder,name_natural', 'pageSize': por_pagina,
            'pageToken': page_token, 'includeItemsFromAllDrives': 'true',
            'fields': f'nextPageToken,files({CAMPOS_ARCHIVO})',
        })

    def descargar(self, file_id):
        """Devuelve la respuesta HTTP abierta (leerla en bloques y cerrarla)."""
        req = self._req('GET', f'{API}/files/{file_id}', {'alt': 'media', 'supportsAllDrives': 'true'})
        return _pedir(req, crudo=True)

    def miniatura(self, thumbnail_link, tamano=400):
        """Baja la miniatura (thumbnailLink) en el tamaño pedido. Devuelve (bytes, content_type)."""
        base = thumbnail_link.split('=s')[0] if '=s' in thumbnail_link else thumbnail_link
        req = urllib.request.Request(f'{base}=s{int(tamano)}', headers={'Authorization': f'Bearer {self.token}'})
        with _pedir(req, crudo=True) as r:
            return r.read(), r.headers.get('Content-Type', 'image/jpeg')

    # escritura
    def crear_carpeta(self, nombre, padre_id):
        return self._json('POST', 'files', {'fields': CAMPOS_ARCHIVO},
                          {'name': nombre, 'mimeType': CARPETA, 'parents': [padre_id]})

    def renombrar(self, file_id, nombre):
        return self._json('PATCH', f'files/{file_id}', {'fields': CAMPOS_ARCHIVO}, {'name': nombre})

    def a_papelera(self, file_id):
        return self._json('PATCH', f'files/{file_id}', {'fields': 'id,trashed'}, {'trashed': True})

    def subir(self, archivo, nombre, mime, padre_id):
        """Subida reanudable en un solo PUT (sirve para archivos grandes sin cargarlos en memoria)."""
        req = self._req('POST', f'{UPLOAD}/files', {'uploadType': 'resumable', 'supportsAllDrives': 'true'},
                        {'name': nombre, 'parents': [padre_id]},
                        {'X-Upload-Content-Type': mime or 'application/octet-stream',
                         'X-Upload-Content-Length': str(archivo.size)})
        with _pedir(req, crudo=True) as r:
            sesion = r.headers.get('Location')
        if not sesion:
            raise DriveError('Google no abrió la sesión de subida.')
        archivo.seek(0)
        put = urllib.request.Request(f'{sesion}&fields={urllib.parse.quote(CAMPOS_ARCHIVO)}', data=archivo,
                                     method='PUT', headers={'Content-Length': str(archivo.size),
                                                            'Content-Type': mime or 'application/octet-stream'})
        r = _pedir(put, crudo=True)
        with r:
            return json.loads(r.read().decode('utf-8') or '{}')


def _escapar(texto):
    return str(texto).replace('\\', '\\\\').replace("'", "\\'")


def id_desde_url(valor):
    """Acepta un ID o un link de Drive (…/folders/<id>, …/d/<id>/…, ?id=<id>) y devuelve el ID."""
    valor = (valor or '').strip()
    if '/' not in valor and '?' not in valor:
        return valor
    p = urllib.parse.urlparse(valor)
    partes = [x for x in p.path.split('/') if x]
    for marca in ('folders', 'd'):
        if marca in partes and partes.index(marca) + 1 < len(partes):
            return partes[partes.index(marca) + 1]
    return (urllib.parse.parse_qs(p.query).get('id') or [''])[0]
