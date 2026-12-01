"""
Casilla en memoria: misma interfaz que ImapBackend, sin servidor.
Sirve para los tests y para ver la interfaz en desarrollo (CORREO_BACKEND).
Los mensajes se guardan como bytes RFC 5322, así se prueba el mismo parser.
"""
from datetime import datetime, timedelta
from email.utils import format_datetime

from .. import mime
from . import NOMBRES, POR_PAGINA, CorreoError

_BUZONES = {}   # direccion -> {'uid': int, 'carpetas': {tipo: [ {uid, flags, raw} ]}}


def _raw(de, para, asunto, cuerpo, cuando, html=None, adjunto=None):
    nombre_de, email_de = de
    msg = mime.armar(nombre_de, email_de, [para], asunto, cuerpo,
                     archivos=[adjunto] if adjunto else None)
    del msg['Date']
    msg['Date'] = format_datetime(cuando)
    if html:
        for parte in msg.walk():
            if parte.get_content_type() == 'text/html':
                parte.set_content(html, subtype='html')
                break
    return msg.as_bytes()


def _semilla(direccion):
    ahora = datetime.now().astimezone()
    h = lambda **kw: ahora - timedelta(**kw)  # noqa: E731
    recibidos = [
        (('Mercado Pago', 'avisos@mercadopago.com'), 'Recibiste un pago de $ 45.000',
         'Hola:\n\nEl Corralón San Martín te pagó la suscripción de Nexo Retail.\n\nMonto: $ 45.000\nMedio: tarjeta de crédito\n\nEl dinero ya está disponible en tu cuenta.',
         h(minutes=12), False, False, None),
        (('Lucía Fernández', 'lucia@corralonsanmartin.com.ar'), 'Consulta por el previsualizador de obra',
         'Hola, ¿cómo están?\n\nEstamos probando el previsualizador y queríamos saber si se pueden cargar ladrillos de 18 con medidas propias.\n\nTambién nos interesa la carga inicial de datos: tenemos unos 600 productos en un Excel.\n\nSaludos,\nLucía',
         h(hours=1, minutes=5), False, True, None),
        (('ARCA', 'no-reply@arca.gob.ar'), 'Delegación de servicio aceptada',
         'Se registró la delegación del servicio de facturación electrónica a favor de COREX.\n\nEste es un mensaje automático, no lo respondas.',
         h(hours=3), True, False, None),
        (('Martín Ruiz', 'martin@ruizhnos.com'), 'Re: Presupuesto GestionAR para 2 sucursales',
         'Perfecto, avanzamos con el plan Ecommerce.\n\n¿Me pasás el link de pago? Adjunto los datos fiscales.\n\nAbrazo,\nMartín\n\n> El 28 nov 2026 escribiste:\n> Te paso el presupuesto para las dos sucursales.',
         h(hours=20), True, True, ('datos-fiscales.pdf', 'application/pdf', b'%PDF-1.4 ejemplo')),
        (('Hostinger', 'billing@hostinger.com'), 'Tu factura del VPS está lista',
         'Tu factura mensual del servidor KVM 2 ya está disponible en el panel.\n\nGracias por elegirnos.',
         h(days=1, hours=4), True, False, None),
        (('Equipo CoreX', 'equipo@corexit.tech'), 'Reunión semanal: lanzamiento de Nexo Retail',
         'Buenas:\n\nEl jueves a las 10 repasamos la landing nueva, los precios y el plan de Instagram.\n\nTraigan ideas para los reels.',
         h(days=2), True, False, None),
        (('GitHub', 'noreply@github.com'), '[FacturAR] Nuevo issue: error al emitir nota de crédito',
         'Se abrió un issue nuevo en FrancoMacarioSanchez/FacturAR:\n\nAl emitir una nota de crédito B el CAE vuelve vacío.',
         h(days=4), True, False, None),
    ]
    carpetas = {t: [] for t in NOMBRES if t != 'starred'}
    uid = 0
    for de, asunto, cuerpo, cuando, leido, destacado, adj in reversed(recibidos):   # el más nuevo, UID más alto
        uid += 1
        flags = set()
        if leido:
            flags.add('\\Seen')
        if destacado:
            flags.add('\\Flagged')
        carpetas['inbox'].append({'uid': uid, 'flags': flags, 'raw': _raw(de, direccion, asunto, cuerpo, cuando, adjunto=adj)})
    yo = ('', direccion)
    for para, asunto, cuerpo, cuando in [
        ('lucia@corralonsanmartin.com.ar', 'Bienvenidos a Nexo Retail', '¡Bienvenidos! Ya pueden entrar en rtlsanmartin.corexit.tech', h(days=6)),
        ('martin@ruizhnos.com', 'Presupuesto GestionAR para 2 sucursales', 'Hola Martín, te paso el presupuesto para las dos sucursales.', h(days=3)),
    ]:
        uid += 1
        carpetas['sent'].append({'uid': uid, 'flags': {'\\Seen'}, 'raw': _raw(yo, para, asunto, cuerpo, cuando)})
    uid += 1
    carpetas['junk'].append({'uid': uid, 'flags': set(), 'raw': _raw(('Premios', 'ganaste@premios.biz'), direccion,
                             '¡Ganaste un iPhone!', 'Hacé clic acá para reclamarlo.', h(days=1))})
    return {'uid': uid, 'carpetas': carpetas}


class MemoriaBackend:
    def __init__(self, casilla):
        self.casilla = casilla
        self.b = _BUZONES.setdefault(casilla.direccion, _semilla(casilla.direccion))

    def cerrar(self):
        pass

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        pass

    def _lista(self, carpeta):
        if carpeta == 'starred':
            return [m for m in self.b['carpetas']['inbox'] if '\\Flagged' in m['flags']]
        if carpeta not in self.b['carpetas']:
            raise CorreoError('Carpeta desconocida.')
        return self.b['carpetas'][carpeta]

    def _buscar(self, carpeta, uid):
        for m in self._lista(carpeta):
            if m['uid'] == int(uid):
                return m
        raise CorreoError('El mensaje ya no existe.')

    def carpetas(self):
        salida = []
        for tipo in ['inbox', 'starred', 'sent', 'drafts', 'archive', 'junk', 'trash']:
            lista = self._lista(tipo)
            salida.append({'id': tipo, 'tipo': tipo, 'nombre': NOMBRES[tipo], 'total': len(lista),
                           'no_leidos': sum('\\Seen' not in m['flags'] for m in lista) if tipo in ('inbox', 'junk') else 0})
        return salida

    def no_leidos(self):
        return sum('\\Seen' not in m['flags'] for m in self.b['carpetas']['inbox'])

    def nuevos(self, desde_uid, maximo=10):
        inbox = self.b['carpetas']['inbox']
        ultimo = max([m['uid'] for m in inbox] + [int(desde_uid or 0)])
        filas = []
        for m in sorted(inbox, key=lambda m: m['uid'], reverse=True):
            if m['uid'] > int(desde_uid or 0) and '\\Seen' not in m['flags']:
                r = mime.resumen(m['raw'][:12288])
                r['uid'] = m['uid']
                filas.append(r)
        return ultimo, filas[:maximo]

    def listar(self, carpeta, pagina=1, q=''):
        lista = sorted(self._lista(carpeta), key=lambda m: m['uid'], reverse=True)
        if q:
            lista = [m for m in lista if q.lower() in m['raw'].decode('utf-8', 'replace').lower()
                     or q.lower() in mime.parsear(m['raw'])['texto'].lower()]
        pagina = max(1, int(pagina or 1))
        filas = []
        for m in lista[(pagina - 1) * POR_PAGINA: pagina * POR_PAGINA]:
            r = mime.resumen(m['raw'][:12288])
            r.update({'uid': m['uid'], 'leido': '\\Seen' in m['flags'], 'destacado': '\\Flagged' in m['flags'],
                      'respondido': '\\Answered' in m['flags'], 'tamano': len(m['raw'])})
            filas.append(r)
        return {'mensajes': filas, 'total': len(lista), 'pagina': pagina, 'hay_mas': pagina * POR_PAGINA < len(lista)}

    def leer(self, carpeta, uid, cargar_remotas=False):
        m = self._buscar(carpeta, uid)
        datos = mime.parsear(m['raw'], cargar_remotas=cargar_remotas)
        m['flags'].add('\\Seen')
        datos.update({'uid': m['uid'], 'leido': True, 'destacado': '\\Flagged' in m['flags'],
                      'respondido': '\\Answered' in m['flags'], 'borrador': '\\Draft' in m['flags']})
        return datos

    def adjunto(self, carpeta, uid, idx):
        return mime.parte_por_indice(self._buscar(carpeta, uid)['raw'], int(idx))

    def marcar(self, carpeta, uids, que, valor):
        flag = {'leido': '\\Seen', 'destacado': '\\Flagged', 'respondido': '\\Answered'}[que]
        for uid in uids:
            m = self._buscar(carpeta, uid)
            (m['flags'].add if valor else m['flags'].discard)(flag)

    def _sacar(self, carpeta, uid):
        m = self._buscar(carpeta, uid)
        for lista in self.b['carpetas'].values():
            if m in lista:
                lista.remove(m)
        return m

    def mover(self, carpeta, uids, destino):
        if destino not in self.b['carpetas']:
            raise CorreoError('Carpeta desconocida.')
        for uid in uids:
            self.b['carpetas'][destino].append(self._sacar(carpeta, uid))

    def eliminar(self, carpeta, uids):
        if carpeta in ('trash', 'junk', 'drafts'):
            for uid in uids:
                self._sacar(carpeta, uid)
        else:
            self.mover(carpeta, uids, 'trash')

    def _guardar(self, tipo, msg, flags):
        self.b['uid'] += 1
        self.b['carpetas'][tipo].append({'uid': self.b['uid'], 'flags': set(flags), 'raw': msg.as_bytes()})
        return self.b['uid']

    def enviar(self, msg, responde_a=None):
        destinos = mime.destinatarios(msg)
        if not destinos:
            raise CorreoError('Agregá al menos un destinatario.')
        self._guardar('sent', msg, {'\\Seen'})
        for d in destinos:   # entrega interna entre casillas de prueba
            if d in _BUZONES and d != self.casilla.direccion:
                otro = _BUZONES[d]
                otro['uid'] += 1
                otro['carpetas']['inbox'].append({'uid': otro['uid'], 'flags': set(), 'raw': mime.sin_bcc(msg).as_bytes()})
        if responde_a:
            try:
                self.marcar(responde_a['carpeta'], [int(responde_a['uid'])], 'respondido', True)
            except CorreoError:
                pass
        return {'rechazados': []}

    def guardar_borrador(self, msg, reemplaza_uid=None):
        uid = self._guardar('drafts', msg, {'\\Draft', '\\Seen'})
        if reemplaza_uid:
            try:
                self._sacar('drafts', reemplaza_uid)
            except CorreoError:
                pass
        return uid
