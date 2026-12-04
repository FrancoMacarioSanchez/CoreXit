"""TOTP (RFC 6238) compatible con Google Authenticator, Microsoft Authenticator, Authy, 1Password, etc.
Sin dependencias: HMAC-SHA1, códigos de 6 dígitos cada 30 segundos."""
import base64
import hashlib
import hmac
import secrets
import struct
import time
from urllib.parse import quote

from cryptography.fernet import Fernet, InvalidToken
from django.conf import settings

PERIODO = 30
DIGITOS = 6
TOLERANCIA = 1          # acepta el código anterior y el siguiente (relojes un poco corridos)
EMISOR = 'CoreX'


def nuevo_secreto():
    return base64.b32encode(secrets.token_bytes(20)).decode().rstrip('=')


def _clave(secreto):
    s = secreto.upper().replace(' ', '')
    return base64.b32decode(s + '=' * (-len(s) % 8))


def paso_actual(ahora=None):
    return int((ahora if ahora is not None else time.time()) // PERIODO)


def codigo(secreto, paso):
    h = hmac.new(_clave(secreto), struct.pack('>Q', paso), hashlib.sha1).digest()
    o = h[-1] & 0x0F
    n = (struct.unpack('>I', h[o:o + 4])[0] & 0x7FFFFFFF) % (10 ** DIGITOS)
    return str(n).zfill(DIGITOS)


def verificar(secreto, valor, ultimo_paso=0, ahora=None):
    """Devuelve el paso usado si el código es válido (y no se usó antes), si no None."""
    valor = ''.join(ch for ch in str(valor or '') if ch.isdigit())
    if len(valor) != DIGITOS:
        return None
    actual = paso_actual(ahora)
    for paso in range(actual - TOLERANCIA, actual + TOLERANCIA + 1):
        if paso > (ultimo_paso or 0) and hmac.compare_digest(codigo(secreto, paso), valor):
            return paso
    return None


def uri(secreto, cuenta):
    etiqueta = quote(f'{EMISOR}:{cuenta}')
    return (f'otpauth://totp/{etiqueta}?secret={secreto}&issuer={quote(EMISOR)}'
            f'&algorithm=SHA1&digits={DIGITOS}&period={PERIODO}')


# ---------------------------------------------------------------- el secreto se guarda cifrado
def _fernet():
    k = hashlib.sha256(('2fa:' + settings.SECRET_KEY).encode()).digest()
    return Fernet(base64.urlsafe_b64encode(k))


def cifrar(secreto):
    return _fernet().encrypt(secreto.encode()).decode()


def descifrar(token):
    try:
        return _fernet().decrypt(token.encode()).decode()
    except (InvalidToken, ValueError):
        return ''


# ---------------------------------------------------------------- códigos de respaldo
def nuevos_codigos_respaldo(cantidad=10):
    return [f'{secrets.randbelow(10 ** 4):04d}-{secrets.randbelow(10 ** 4):04d}' for _ in range(cantidad)]


def hash_respaldo(codigo_respaldo):
    limpio = ''.join(ch for ch in codigo_respaldo if ch.isdigit())
    return hashlib.sha256(('respaldo:' + settings.SECRET_KEY + limpio).encode()).hexdigest()
