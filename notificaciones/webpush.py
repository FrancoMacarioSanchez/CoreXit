"""
Web Push sin dependencias extra (solo `cryptography`).

- Cifrado del mensaje: RFC 8291 (aes128gcm).
- Identificación del servidor: VAPID (RFC 8292), JWT firmado con ES256.

Claves en settings / .env (se generan con `python manage.py notificaciones_vapid`):
    WEBPUSH_VAPID_PUBLIC   clave pública (base64url, 65 bytes sin comprimir)
    WEBPUSH_VAPID_PRIVATE  clave privada (base64url, 32 bytes)
    WEBPUSH_CONTACTO       mailto:postmaster@corexit.tech
"""
import base64
import hashlib
import hmac
import json
import os
import struct
import time
import urllib.error
import urllib.request
from urllib.parse import urlsplit

from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.asymmetric.utils import decode_dss_signature
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

RS = 4096


class SuscripcionVencida(Exception):
    """El navegador dio de baja la suscripción (404/410): hay que borrarla."""


class PushError(Exception):
    pass


def b64u(datos):
    return base64.urlsafe_b64encode(datos).rstrip(b'=').decode()


def de_b64u(texto):
    texto = texto.strip()
    return base64.urlsafe_b64decode(texto + '=' * (-len(texto) % 4))


def _hkdf_extract(sal, ikm):
    return hmac.new(sal, ikm, hashlib.sha256).digest()


def _hkdf_expand(prk, info, largo):
    salida, t, i = b'', b'', 1
    while len(salida) < largo:
        t = hmac.new(prk, t + info + bytes([i]), hashlib.sha256).digest()
        salida += t
        i += 1
    return salida[:largo]


def _publica_cruda(clave_publica):
    return clave_publica.public_bytes(serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint)


# ----------------------------------------------------------------- claves VAPID
def generar_claves():
    privada = ec.generate_private_key(ec.SECP256R1())
    numero = privada.private_numbers().private_value.to_bytes(32, 'big')
    return {'publica': b64u(_publica_cruda(privada.public_key())), 'privada': b64u(numero)}


def cargar_privada(texto):
    return ec.derive_private_key(int.from_bytes(de_b64u(texto), 'big'), ec.SECP256R1())


def jwt_vapid(endpoint, privada_b64, contacto, ahora=None):
    partes = urlsplit(endpoint)
    audiencia = f'{partes.scheme}://{partes.netloc}'
    ahora = int(ahora or time.time())
    cabecera = b64u(json.dumps({'typ': 'JWT', 'alg': 'ES256'}, separators=(',', ':')).encode())
    cuerpo = b64u(json.dumps({'aud': audiencia, 'exp': ahora + 12 * 3600, 'sub': contacto}, separators=(',', ':')).encode())
    firmable = f'{cabecera}.{cuerpo}'.encode()
    der = cargar_privada(privada_b64).sign(firmable, ec.ECDSA(hashes.SHA256()))
    r, s = decode_dss_signature(der)
    return f'{cabecera}.{cuerpo}.{b64u(r.to_bytes(32, "big") + s.to_bytes(32, "big"))}'


# ----------------------------------------------------------------- cifrado
def cifrar(payload, p256dh, auth, sal=None, privada_efimera=None):
    """Cifra `payload` (bytes) para la suscripción. Devuelve el cuerpo aes128gcm."""
    ua_publica = de_b64u(p256dh)
    secreto_auth = de_b64u(auth)
    if len(ua_publica) != 65 or len(secreto_auth) != 16:
        raise PushError('Suscripción inválida (claves del navegador).')
    privada = privada_efimera or ec.generate_private_key(ec.SECP256R1())
    as_publica = _publica_cruda(privada.public_key())
    compartido = privada.exchange(ec.ECDH(), ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), ua_publica))
    prk_clave = _hkdf_extract(secreto_auth, compartido)
    ikm = _hkdf_expand(prk_clave, b'WebPush: info\x00' + ua_publica + as_publica, 32)
    sal = sal or os.urandom(16)
    prk = _hkdf_extract(sal, ikm)
    cek = _hkdf_expand(prk, b'Content-Encoding: aes128gcm\x00', 16)
    nonce = _hkdf_expand(prk, b'Content-Encoding: nonce\x00', 12)
    cifrado = AESGCM(cek).encrypt(nonce, payload + b'\x02', None)
    return sal + struct.pack('!IB', RS, len(as_publica)) + as_publica + cifrado


def descifrar(cuerpo, privada_ua, auth):
    """Lado del navegador; solo para tests."""
    sal, rs, idlen = cuerpo[:16], struct.unpack('!I', cuerpo[16:20])[0], cuerpo[20]
    as_publica = cuerpo[21:21 + idlen]
    cifrado = cuerpo[21 + idlen:]
    ua_publica = _publica_cruda(privada_ua.public_key())
    compartido = privada_ua.exchange(ec.ECDH(), ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), as_publica))
    ikm = _hkdf_expand(_hkdf_extract(de_b64u(auth), compartido), b'WebPush: info\x00' + ua_publica + as_publica, 32)
    prk = _hkdf_extract(sal, ikm)
    cek = _hkdf_expand(prk, b'Content-Encoding: aes128gcm\x00', 16)
    nonce = _hkdf_expand(prk, b'Content-Encoding: nonce\x00', 12)
    claro = AESGCM(cek).decrypt(nonce, cifrado, None)
    assert rs == RS
    return claro.rstrip(b'\x00')[:-1]


# ----------------------------------------------------------------- envío
def enviar(endpoint, p256dh, auth, datos, publica, privada, contacto, ttl=86400, urgencia='high', tema=None, timeout=10):
    """
    Manda una notificación. `datos` es un dict (se manda como JSON).
    Lanza SuscripcionVencida si el navegador ya no la acepta.
    """
    payload = json.dumps(datos, ensure_ascii=False, separators=(',', ':')).encode()
    if len(payload) > 3800:
        raise PushError('La notificación es demasiado grande.')
    cuerpo = cifrar(payload, p256dh, auth)
    cabeceras = {
        'Content-Type': 'application/octet-stream',
        'Content-Encoding': 'aes128gcm',
        'TTL': str(int(ttl)),
        'Urgency': urgencia,
        'Authorization': f'vapid t={jwt_vapid(endpoint, privada, contacto)}, k={publica}',
    }
    if tema:
        cabeceras['Topic'] = ''.join(c for c in tema if c.isalnum() or c in '-_')[:32]
    pedido = urllib.request.Request(endpoint, data=cuerpo, headers=cabeceras, method='POST')
    try:
        with urllib.request.urlopen(pedido, timeout=timeout) as r:
            return r.status
    except urllib.error.HTTPError as e:
        if e.code in (404, 410):
            raise SuscripcionVencida(str(e.code)) from e
        raise PushError(f'El servicio de push respondió {e.code}: {e.read()[:200]!r}') from e
    except (urllib.error.URLError, OSError) as e:
        raise PushError(f'No se pudo contactar al servicio de push: {e}') from e
