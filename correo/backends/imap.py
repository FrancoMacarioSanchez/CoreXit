"""
Casilla real por IMAP/SMTP (docker-mailserver en el VPS).

El Hub entra a cada casilla con el usuario maestro de Dovecot
(«persona@corexit.tech*hub» + contraseña maestra), así no guarda la contraseña
de nadie. Configuración en settings / .env:

    CORREO_IMAP_HOST=127.0.0.1   CORREO_IMAP_PORT=993
    CORREO_SMTP_HOST=127.0.0.1   CORREO_SMTP_PORT=587
    CORREO_MASTER_USER=hub       CORREO_MASTER_PASSWORD=...
    CORREO_TLS_VERIFICAR=False   (True si el host no es local)
"""
import imaplib
import re
import smtplib
import socket
import ssl
import time

from django.conf import settings

from .. import mime
from . import NOMBRES, POR_PAGINA, CorreoError

PEDIDO_FILA = '(UID FLAGS RFC822.SIZE BODY.PEEK[]<0.12288>)'
_LIST = re.compile(rb'\((?P<f>[^)]*)\) (?P<d>"(?:\\.|[^"])*"|NIL) (?P<n>.+)$')
_NOMBRES_TIPICOS = {
    'sent': ['Sent', 'Sent Items', 'Sent Messages', 'Enviados'],
    'drafts': ['Drafts', 'Borradores'],
    'trash': ['Trash', 'Deleted Items', 'Deleted Messages', 'Papelera'],
    'junk': ['Junk', 'Spam', 'Junk E-mail'],
    'archive': ['Archive', 'Archivo', 'Archives'],
}
_SPECIAL_USE = {'\\sent': 'sent', '\\drafts': 'drafts', '\\trash': 'trash', '\\junk': 'junk', '\\archive': 'archive'}


def _cfg(nombre, defecto=None):
    return getattr(settings, nombre, defecto)


def _contexto_tls():
    ctx = ssl.create_default_context()
    if not _cfg('CORREO_TLS_VERIFICAR', False):
        # Conexión local (127.0.0.1) al contenedor: cifrada, sin validar el nombre del certificado
        ctx.check_hostname = False
        ctx.verify_mode = ssl.CERT_NONE
    return ctx


def _citar(nombre):
    return '"' + nombre.replace('\\', '\\\\').replace('"', '\\"') + '"'


def decodificar_utf7(nombre):
    """Nombres de carpeta en UTF-7 modificado (RFC 3501) -> texto."""
    def reemplazo(m):
        bloque = m.group(1)
        if not bloque:
            return '&'
        b = bloque.replace(',', '/')
        b += '=' * (-len(b) % 4)
        try:
            import base64
            return base64.b64decode(b).decode('utf-16-be')
        except Exception:  # noqa: BLE001
            return m.group(0)
    return re.sub(r'&([^-]*)-', reemplazo, nombre)


def _parsear_fetch(data):
    """Respuesta de imaplib.fetch -> [{'uid', 'flags', 'size', 'body'}]."""
    mensajes, actual = [], None
    for item in data or []:
        if isinstance(item, tuple):
            meta = item[0].decode('latin-1')
            if re.match(r'^\d+ \(', meta) or actual is None:
                actual = {'meta': meta, 'body': item[1]}
                mensajes.append(actual)
            else:
                actual['meta'] += meta
        elif isinstance(item, bytes):
            s = item.decode('latin-1')
            if re.match(r'^\d+ \(', s):
                actual = {'meta': s, 'body': None}
                mensajes.append(actual)
            elif actual is not None:
                actual['meta'] += s
    salida = []
    for m in mensajes:
        uid = re.search(r'UID (\d+)', m['meta'])
        if not uid:
            continue
        flags = re.search(r'FLAGS \(([^)]*)\)', m['meta'])
        size = re.search(r'RFC822\.SIZE (\d+)', m['meta'])
        salida.append({
            'uid': int(uid.group(1)),
            'flags': set((flags.group(1) if flags else '').split()),
            'size': int(size.group(1)) if size else 0,
            'body': m['body'] or b'',
        })
    return salida


class ImapBackend:
    def __init__(self, casilla):
        self.casilla = casilla
        self._conn = None
        self._lista = None
        self._seleccionada = None

    # ------------------------------------------------------------ conexión
    def _usuario(self):
        maestro = _cfg('CORREO_MASTER_USER', '')
        return f'{self.casilla.direccion}*{maestro}' if maestro else self.casilla.direccion

    def _c(self):
        if self._conn is None:
            try:
                conn = imaplib.IMAP4_SSL(_cfg('CORREO_IMAP_HOST', '127.0.0.1'), int(_cfg('CORREO_IMAP_PORT', 993)),
                                         ssl_context=_contexto_tls(), timeout=20)
            except (OSError, socket.timeout) as e:
                raise CorreoError('El servidor de correo no responde. Probá de nuevo en un momento.') from e
            try:
                conn.login(self._usuario(), _cfg('CORREO_MASTER_PASSWORD', ''))
            except imaplib.IMAP4.error as e:
                raise CorreoError('No se pudo entrar a la casilla. Revisá que exista en el servidor.') from e
            # Dovecot anuncia MOVE y UIDPLUS recién después del login
            try:
                tipo, data = conn.capability()
                if tipo == 'OK' and data and data[-1]:
                    conn.capabilities = tuple(data[-1].decode().upper().split())
            except imaplib.IMAP4.error:
                pass
            self._conn = conn
        return self._conn

    def cerrar(self):
        if self._conn is not None:
            try:
                self._conn.logout()
            except Exception:  # noqa: BLE001
                pass
            self._conn = None

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.cerrar()

    def _ok(self, respuesta, que='la operación'):
        tipo, data = respuesta
        if tipo != 'OK':
            raise CorreoError(f'El servidor rechazó {que}.')
        return data

    # ------------------------------------------------------------ carpetas
    def _carpetas_servidor(self):
        if self._lista is None:
            data = self._ok(self._c().list(), 'la lista de carpetas')
            lista = []
            for linea in data:
                if not isinstance(linea, bytes):
                    continue
                m = _LIST.match(linea)
                if not m:
                    continue
                nombre = m.group('n').decode('utf-8', 'replace').strip()
                if nombre.startswith('"') and nombre.endswith('"'):
                    nombre = nombre[1:-1].replace('\\"', '"').replace('\\\\', '\\')
                flags = {f.lower() for f in m.group('f').decode().split()}
                if '\\noselect' in flags or '\\nonexistent' in flags:
                    continue
                lista.append((nombre, flags))
            self._lista = lista
        return self._lista

    def _mapa(self):
        mapa = {'inbox': 'INBOX'}
        nombres = {n.lower(): n for n, _ in self._carpetas_servidor()}
        for nombre, flags in self._carpetas_servidor():
            for f in flags:
                if f in _SPECIAL_USE:
                    mapa.setdefault(_SPECIAL_USE[f], nombre)
        for tipo, candidatos in _NOMBRES_TIPICOS.items():
            if tipo not in mapa:
                for c in candidatos:
                    if c.lower() in nombres:
                        mapa[tipo] = nombres[c.lower()]
                        break
        return mapa

    def _nombre(self, tipo, crear=True):
        mapa = self._mapa()
        if tipo in mapa:
            return mapa[tipo]
        if not crear:
            return None
        nombre = _NOMBRES_TIPICOS[tipo][0]
        self._c().create(_citar(nombre))
        self._c().subscribe(_citar(nombre))
        self._lista = None
        return nombre

    def _resolver(self, carpeta):
        """id de la interfaz -> (nombre IMAP, criterio de búsqueda)."""
        if carpeta == 'starred':
            return 'INBOX', 'FLAGGED'
        if carpeta.startswith('f:'):
            return carpeta[2:], 'ALL'
        if carpeta not in NOMBRES:
            raise CorreoError('Carpeta desconocida.')
        return self._nombre(carpeta), 'ALL'

    def _seleccionar(self, nombre, solo_lectura=False):
        clave = (nombre, solo_lectura)
        if self._seleccionada != clave:
            self._ok(self._c().select(_citar(nombre), readonly=solo_lectura), 'abrir la carpeta')
            self._seleccionada = clave

    def _status(self, nombre):
        tipo, data = self._c().status(_citar(nombre), '(MESSAGES UNSEEN)')
        if tipo != 'OK' or not data or not data[0]:
            return 0, 0
        s = data[0].decode('latin-1')
        total = re.search(r'MESSAGES (\d+)', s)
        no_leidos = re.search(r'UNSEEN (\d+)', s)
        return int(total.group(1)) if total else 0, int(no_leidos.group(1)) if no_leidos else 0

    def carpetas(self):
        mapa = self._mapa()
        salida = []
        for tipo in ['inbox', 'starred', 'sent', 'drafts', 'archive', 'junk', 'trash']:
            if tipo == 'starred':
                self._seleccionar('INBOX', True)
                data = self._ok(self._c().uid('SEARCH', None, 'FLAGGED'))
                salida.append({'id': 'starred', 'tipo': 'starred', 'nombre': NOMBRES['starred'],
                               'total': len((data[0] or b'').split()), 'no_leidos': 0})
                continue
            nombre = mapa.get(tipo) or (self._nombre(tipo) if tipo == 'archive' else None)
            if not nombre:
                continue
            total, no_leidos = self._status(nombre)
            salida.append({'id': tipo, 'tipo': tipo, 'nombre': NOMBRES[tipo], 'total': total,
                           'no_leidos': no_leidos if tipo in ('inbox', 'junk') else 0})
        especiales = set(mapa.values())
        for nombre, _ in self._carpetas_servidor():
            if nombre not in especiales and nombre.upper() != 'INBOX':
                total, no_leidos = self._status(nombre)
                salida.append({'id': 'f:' + nombre, 'tipo': 'otra', 'nombre': decodificar_utf7(nombre),
                               'total': total, 'no_leidos': no_leidos})
        return salida

    def no_leidos(self):
        return self._status('INBOX')[1]

    def nuevos(self, desde_uid, maximo=10):
        """
        Mensajes sin leer de Recibidos con UID mayor a `desde_uid` (para avisar por push).
        Devuelve (ultimo_uid, [resumen, ...]) con los más nuevos primero.
        """
        self._seleccionar('INBOX', True)
        c = self._c()
        todos = sorted(int(u) for u in (self._ok(c.uid('SEARCH', None, 'ALL'))[0] or b'').split())
        ultimo = todos[-1] if todos else 0
        nuevos = [u for u in todos if u > int(desde_uid or 0)]
        if not nuevos:
            return max(ultimo, int(desde_uid or 0)), []
        no_vistos = {int(u) for u in (self._ok(c.uid('SEARCH', None, 'UNSEEN'))[0] or b'').split()}
        tramo = [u for u in nuevos if u in no_vistos][-maximo:]
        filas = []
        if tramo:
            data = self._ok(c.uid('FETCH', ','.join(map(str, tramo)), PEDIDO_FILA), 'los mensajes nuevos')
            for m in _parsear_fetch(data):
                r = mime.resumen(m['body'])
                r['uid'] = m['uid']
                filas.append(r)
        filas.sort(key=lambda r: r['uid'], reverse=True)
        return ultimo, filas

    # ------------------------------------------------------------ mensajes
    def listar(self, carpeta, pagina=1, q=''):
        nombre, criterio = self._resolver(carpeta)
        self._seleccionar(nombre, True)
        c = self._c()
        if q:
            c.literal = q.encode('utf-8')
            tipo, data = c.uid('SEARCH', 'CHARSET', 'UTF-8', criterio, 'TEXT')
            c.literal = None
        else:
            tipo, data = c.uid('SEARCH', None, criterio)
        if tipo != 'OK':
            raise CorreoError('No se pudo buscar en la carpeta.')
        uids = sorted((int(u) for u in (data[0] or b'').split()), reverse=True)
        total = len(uids)
        pagina = max(1, int(pagina or 1))
        tramo = uids[(pagina - 1) * POR_PAGINA: pagina * POR_PAGINA]
        filas = []
        if tramo:
            data = self._ok(c.uid('FETCH', ','.join(map(str, tramo)), PEDIDO_FILA), 'la lista de mensajes')
            for m in _parsear_fetch(data):
                r = mime.resumen(m['body'])
                r.update({'uid': m['uid'], 'leido': '\\Seen' in m['flags'], 'destacado': '\\Flagged' in m['flags'],
                          'respondido': '\\Answered' in m['flags'], 'tamano': m['size']})
                filas.append(r)
            filas.sort(key=lambda r: r['uid'], reverse=True)
        return {'mensajes': filas, 'total': total, 'pagina': pagina, 'hay_mas': pagina * POR_PAGINA < total}

    def _raw(self, nombre, uid):
        data = self._ok(self._c().uid('FETCH', str(int(uid)), '(UID FLAGS BODY.PEEK[])'), 'el mensaje')
        msgs = _parsear_fetch(data)
        if not msgs:
            raise CorreoError('El mensaje ya no existe.')
        return msgs[0]

    def leer(self, carpeta, uid, cargar_remotas=False):
        nombre, _ = self._resolver(carpeta)
        self._seleccionar(nombre, False)
        m = self._raw(nombre, uid)
        datos = mime.parsear(m['body'], cargar_remotas=cargar_remotas)
        if '\\Seen' not in m['flags']:
            self._c().uid('STORE', str(int(uid)), '+FLAGS', '(\\Seen)')
        datos.update({'uid': int(uid), 'leido': True, 'destacado': '\\Flagged' in m['flags'],
                      'respondido': '\\Answered' in m['flags'], 'borrador': '\\Draft' in m['flags']})
        return datos

    def adjunto(self, carpeta, uid, idx):
        nombre, _ = self._resolver(carpeta)
        self._seleccionar(nombre, True)
        return mime.parte_por_indice(self._raw(nombre, uid)['body'], int(idx))

    def marcar(self, carpeta, uids, que, valor):
        flag = {'leido': '\\Seen', 'destacado': '\\Flagged', 'respondido': '\\Answered'}[que]
        nombre, _ = self._resolver(carpeta)
        self._seleccionar(nombre, False)
        self._ok(self._c().uid('STORE', ','.join(map(str, uids)), '+FLAGS' if valor else '-FLAGS', f'({flag})'),
                 'el cambio')

    def mover(self, carpeta, uids, destino):
        origen, _ = self._resolver(carpeta)
        destino_nombre = self._nombre(destino) if destino in NOMBRES else destino[2:]
        if origen == destino_nombre:
            return
        self._seleccionar(origen, False)
        c, lista = self._c(), ','.join(map(str, uids))
        if 'MOVE' in c.capabilities:
            self._ok(c.uid('MOVE', lista, _citar(destino_nombre)), 'mover los mensajes')
        else:
            self._ok(c.uid('COPY', lista, _citar(destino_nombre)), 'mover los mensajes')
            c.uid('STORE', lista, '+FLAGS', '(\\Deleted)')
            c.expunge()

    def eliminar(self, carpeta, uids):
        """En Papelera, Spam o Borradores borra del todo; en el resto, manda a la Papelera."""
        if carpeta in ('trash', 'junk', 'drafts'):
            nombre, _ = self._resolver(carpeta)
            self._seleccionar(nombre, False)
            c, lista = self._c(), ','.join(map(str, uids))
            self._ok(c.uid('STORE', lista, '+FLAGS', '(\\Deleted)'), 'borrar')
            if 'UIDPLUS' in c.capabilities:
                c.uid('EXPUNGE', lista)
            else:
                c.expunge()
        else:
            self.mover(carpeta, uids, 'trash')

    # ------------------------------------------------------------ enviar
    def _append(self, tipo, msg, flags):
        nombre = self._nombre(tipo)
        tipo_r, data = self._c().append(_citar(nombre), flags, imaplib.Time2Internaldate(time.time()),
                                        msg.as_bytes())
        if tipo_r != 'OK':
            raise CorreoError('No se pudo guardar el mensaje.')
        m = re.search(rb'APPENDUID \d+ (\d+)', (data or [b''])[0] or b'')
        self._seleccionada = None
        return int(m.group(1)) if m else None

    def enviar(self, msg, responde_a=None):
        destinos = mime.destinatarios(msg)
        if not destinos:
            raise CorreoError('Agregá al menos un destinatario.')
        try:
            with smtplib.SMTP(_cfg('CORREO_SMTP_HOST', '127.0.0.1'), int(_cfg('CORREO_SMTP_PORT', 587)), timeout=30) as s:
                s.ehlo()
                s.starttls(context=_contexto_tls())
                s.ehlo()
                s.login(self._usuario(), _cfg('CORREO_MASTER_PASSWORD', ''))
                rechazados = s.send_message(msg, from_addr=self.casilla.direccion, to_addrs=destinos)
        except smtplib.SMTPRecipientsRefused as e:
            raise CorreoError('El servidor rechazó los destinatarios: ' + ', '.join(e.recipients)) from e
        except smtplib.SMTPAuthenticationError as e:
            raise CorreoError('El servidor de correo no aceptó al Hub para enviar.') from e
        except (smtplib.SMTPException, OSError) as e:
            raise CorreoError('No se pudo enviar el mensaje. Probá de nuevo en un momento.') from e
        self._append('sent', msg, '(\\Seen)')
        if responde_a:
            try:
                self.marcar(responde_a['carpeta'], [int(responde_a['uid'])], 'respondido', True)
            except Exception:  # noqa: BLE001 - el original pudo haberse movido
                pass
        return {'rechazados': sorted(rechazados or {})}

    def guardar_borrador(self, msg, reemplaza_uid=None):
        uid = self._append('drafts', msg, '(\\Draft \\Seen)')
        if reemplaza_uid:
            try:
                self.eliminar('drafts', [int(reemplaza_uid)])
            except CorreoError:
                pass
        return uid
