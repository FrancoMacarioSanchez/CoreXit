"""
Lectura y armado de mails (sin dependencias externas).

- parsear(): bytes RFC 5322 -> dict listo para la interfaz (HTML seguro incluido).
- resumen(): cabeceras + comienzo del cuerpo -> fila de la bandeja.
- armar(): datos del formulario de redacción -> EmailMessage listo para enviar.
"""
import base64
import html
import re
from datetime import datetime, timezone as dt_tz
from email import policy
from email.header import decode_header, make_header
from email.message import EmailMessage
from email.parser import BytesParser
from email.utils import formataddr, getaddresses, make_msgid, parsedate_to_datetime, formatdate

MAX_CID_INLINE = 2 * 1024 * 1024   # imágenes embebidas (cid:) que se muestran dentro del mail

_parser = BytesParser(policy=policy.default)


# ----------------------------------------------------------------- cabeceras
def _texto_cabecera(valor):
    if valor is None:
        return ''
    try:
        return str(make_header(decode_header(str(valor)))).strip()
    except Exception:  # noqa: BLE001 - cabeceras mal formadas
        return str(valor).strip()


def direcciones(valor):
    """'Ana <ana@x.com>, b@y.com' -> [{'nombre': 'Ana', 'email': 'ana@x.com'}, ...]"""
    if not valor:
        return []
    salida = []
    for nombre, email in getaddresses([_texto_cabecera(valor)]):
        if email or nombre:
            salida.append({'nombre': _texto_cabecera(nombre) or '', 'email': (email or '').strip()})
    return salida


def fecha(valor):
    if not valor:
        return None
    try:
        d = parsedate_to_datetime(str(valor))
    except (TypeError, ValueError, IndexError):
        return None
    if d is None:
        return None
    if d.tzinfo is None:
        d = d.replace(tzinfo=dt_tz.utc)
    return d.isoformat()


# ----------------------------------------------------------------- cuerpo
def _contenido(parte):
    try:
        return parte.get_content()
    except Exception:  # noqa: BLE001 - charset desconocido o codificación rota
        datos = parte.get_payload(decode=True) or b''
        return datos.decode('utf-8', 'replace') if parte.get_content_maintype() == 'text' else datos


def _es_adjunto(parte):
    if parte.is_multipart():
        return False
    disp = parte.get_content_disposition()
    if disp == 'attachment':
        return True
    if parte.get_filename() and parte.get_content_maintype() != 'text':
        return disp != 'inline' or not parte.get('Content-ID')
    return False


def _recorrer(msg):
    """Devuelve (texto, html, adjuntos, cids) del mensaje."""
    texto = html_ = None
    adjuntos, cids = [], {}
    idx = 0
    for parte in msg.walk():
        if parte.is_multipart():
            continue
        tipo = parte.get_content_type()
        cid = (parte.get('Content-ID') or '').strip().strip('<>')
        if _es_adjunto(parte):
            datos = parte.get_payload(decode=True) or b''
            adjuntos.append({'idx': idx, 'nombre': _texto_cabecera(parte.get_filename()) or f'adjunto-{idx}',
                             'tipo': tipo, 'tamano': len(datos)})
        elif cid and parte.get_content_maintype() == 'image':
            datos = parte.get_payload(decode=True) or b''
            if len(datos) <= MAX_CID_INLINE:
                cids[cid] = f'data:{tipo};base64,{base64.b64encode(datos).decode()}'
        elif tipo == 'text/plain' and texto is None:
            texto = _contenido(parte)
        elif tipo == 'text/html' and html_ is None:
            html_ = _contenido(parte)
        idx += 1
    return texto, html_, adjuntos, cids


def parte_por_indice(raw, idx):
    """(nombre, tipo, bytes) de la parte número idx (misma numeración que _recorrer)."""
    msg = _parser.parsebytes(raw)
    n = 0
    for parte in msg.walk():
        if parte.is_multipart():
            continue
        if n == idx:
            nombre = _texto_cabecera(parte.get_filename()) or f'adjunto-{idx}'
            return nombre, parte.get_content_type(), parte.get_payload(decode=True) or b''
        n += 1
    return None


# ----------------------------------------------------------------- HTML seguro
_PELIGROSOS = re.compile(r'<\s*(script|iframe|frame|frameset|object|embed|applet|form|meta|link|base)\b[^>]*>(.*?<\s*/\s*\1\s*>)?',
                         re.I | re.S)
_EVENTOS = re.compile(r'\s+on[a-z]+\s*=\s*("[^"]*"|\'[^\']*\'|[^\s>]+)', re.I)
_JS_URL = re.compile(r'(href|src|action|xlink:href)\s*=\s*(["\']?)\s*(javascript|vbscript|data:text/html)[^"\'>\s]*\2', re.I)
_IMG_REMOTA = re.compile(r'(<img\b[^>]*?\s)src\s*=\s*(["\'])(https?://[^"\']+)\2', re.I)
_URL_TEXTO = re.compile(r'(https?://[^\s<>"\']+)')


def limpiar_html(fuente, cids=None, cargar_remotas=False):
    """
    Saca lo ejecutable. Igual se muestra dentro de un iframe con sandbox (sin scripts ni
    mismo origen): esto es una segunda barrera. Devuelve (html, tenia_imagenes_remotas).
    """
    h = _PELIGROSOS.sub('', fuente or '')
    h = _EVENTOS.sub('', h)
    h = _JS_URL.sub(r'\1="#"', h)
    for cid, data in (cids or {}).items():
        h = h.replace(f'cid:{cid}', data)
    remotas = bool(_IMG_REMOTA.search(h))
    if remotas and not cargar_remotas:
        # Bloquea imágenes remotas (rastreadores) hasta que la persona decida cargarlas
        h = _IMG_REMOTA.sub(r'\1data-src=\2\3\2 src="data:image/gif;base64,R0lGODlhAQABAAAAACw="', h)
    return h, remotas


def texto_a_html(texto):
    t = html.escape(texto or '')
    t = _URL_TEXTO.sub(r'<a href="\1">\1</a>', t)
    # Citas ("> ...") en gris, como en Mail
    lineas = []
    for ln in t.split('\n'):
        lineas.append(f'<span class="q">{ln}</span>' if ln.startswith('&gt;') else ln)
    return '<div class="plano">' + '<br>'.join(lineas) + '</div>'


def _snippet(texto, html_):
    if texto:
        base = texto
    elif html_:
        base = re.sub(r'<(style|script)[^>]*>.*?</\1>', ' ', html_, flags=re.I | re.S)
        base = html.unescape(re.sub(r'<[^>]+>', ' ', base))
    else:
        base = ''
    lineas = [ln for ln in base.splitlines() if not ln.strip().startswith('>')]
    return re.sub(r'\s+', ' ', ' '.join(lineas)).strip()[:220]


# ----------------------------------------------------------------- API
def parsear(raw, cargar_remotas=False):
    msg = _parser.parsebytes(raw)
    texto, html_, adjuntos, cids = _recorrer(msg)
    if html_:
        cuerpo, remotas = limpiar_html(html_, cids, cargar_remotas)
    else:
        cuerpo, remotas = texto_a_html(texto or ''), False
    de = direcciones(msg.get('From'))
    return {
        'de': de[0] if de else {'nombre': '', 'email': ''},
        'para': direcciones(msg.get('To')),
        'cc': direcciones(msg.get('Cc')),
        'responder_a': direcciones(msg.get('Reply-To')),
        'asunto': _texto_cabecera(msg.get('Subject')),
        'fecha': fecha(msg.get('Date')),
        'message_id': (msg.get('Message-ID') or '').strip(),
        'references': (msg.get('References') or '').strip(),
        'html': cuerpo,
        'texto': texto or _snippet(None, html_ or ''),
        'adjuntos': adjuntos,
        'imagenes_remotas': remotas,
        'snippet': _snippet(texto, html_),
    }


def resumen(raw_parcial):
    """Fila de bandeja a partir del comienzo del mensaje (cabeceras + algunos KB)."""
    try:
        msg = _parser.parsebytes(raw_parcial)
    except Exception:  # noqa: BLE001
        return {'de': {'nombre': '', 'email': ''}, 'para': [], 'asunto': '', 'fecha': None, 'snippet': '', 'adjuntos': False}
    texto = html_ = None
    adjuntos = False
    try:
        for parte in msg.walk():
            if parte.is_multipart():
                continue
            if _es_adjunto(parte):
                adjuntos = True
            elif parte.get_content_type() == 'text/plain' and texto is None:
                texto = _contenido(parte) if isinstance(_contenido(parte), str) else None
            elif parte.get_content_type() == 'text/html' and html_ is None:
                c = _contenido(parte)
                html_ = c if isinstance(c, str) else None
    except Exception:  # noqa: BLE001 - mensaje cortado a la mitad
        pass
    tipo = (msg.get_content_type() or '')
    if tipo == 'multipart/mixed' and not adjuntos:
        adjuntos = True  # casi siempre lleva adjuntos aunque el corte no los alcance
    de = direcciones(msg.get('From'))
    return {
        'de': de[0] if de else {'nombre': '', 'email': ''},
        'para': direcciones(msg.get('To')),
        'asunto': _texto_cabecera(msg.get('Subject')),
        'fecha': fecha(msg.get('Date')),
        'snippet': _snippet(texto, html_),
        'adjuntos': adjuntos,
    }


def _html_desde_texto(texto):
    return ('<div style="font-family:-apple-system,Helvetica,Arial,sans-serif;font-size:15px;line-height:1.45">'
            + html.escape(texto).replace('\n', '<br>') + '</div>')


def armar(remitente_nombre, remitente_email, para, asunto, cuerpo, cc=None, cco=None,
          archivos=None, en_respuesta_a='', referencias='', firma=''):
    """
    para/cc/cco: listas de direcciones. archivos: [(nombre, tipo, bytes)].
    Devuelve EmailMessage con texto + HTML y adjuntos.
    """
    msg = EmailMessage()
    msg['From'] = formataddr((remitente_nombre or '', remitente_email))
    msg['To'] = ', '.join(para)
    if cc:
        msg['Cc'] = ', '.join(cc)
    if cco:
        msg['Bcc'] = ', '.join(cco)
    msg['Subject'] = asunto or '(sin asunto)'
    msg['Date'] = formatdate(localtime=True)
    msg['Message-ID'] = make_msgid(domain=remitente_email.split('@')[-1])
    if en_respuesta_a:
        msg['In-Reply-To'] = en_respuesta_a
        msg['References'] = (referencias + ' ' + en_respuesta_a).strip()
    texto = cuerpo or ''
    if firma:
        texto = texto.rstrip() + '\n\n-- \n' + firma
    msg.set_content(texto)
    msg.add_alternative(_html_desde_texto(texto), subtype='html')
    for nombre, tipo, datos in archivos or []:
        principal, _, sub = (tipo or 'application/octet-stream').partition('/')
        msg.add_attachment(datos, maintype=principal or 'application', subtype=sub or 'octet-stream', filename=nombre)
    return msg


def destinatarios(msg):
    return [e for _, e in getaddresses(msg.get_all('To', []) + msg.get_all('Cc', []) + msg.get_all('Bcc', [])) if e]


def sin_bcc(msg):
    """Copia para guardar en Enviados/transmitir: la cabecera Bcc no viaja."""
    copia = _parser.parsebytes(msg.as_bytes())
    del copia['Bcc']
    return copia


def ahora_iso():
    return datetime.now(dt_tz.utc).isoformat()
