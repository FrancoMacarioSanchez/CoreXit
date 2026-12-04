"""
Alta, baja y contraseña de casillas en el servidor de correo (docker-mailserver).

docker-mailserver lee las cuentas de config/postfix-accounts.cf («direccion|{ESQUEMA}hash»)
y aplica los cambios solo, en segundos. El Hub escribe ese archivo:

    CORREO_CUENTAS_ARCHIVO=/opt/mail/docker-data/dms/config/postfix-accounts.cf
"""
import base64
import hashlib
import os
import re
import secrets
import warnings

from django.conf import settings

try:
    import fcntl   # solo Linux/macOS: en el servidor bloquea el archivo mientras se escribe
except ImportError:  # Windows (desarrollo local): sin bloqueo
    fcntl = None

DIRECCION_RE = re.compile(r'^[a-z0-9][a-z0-9._-]{0,62}@[a-z0-9.-]+\.[a-z]{2,}$')


class CuentaError(Exception):
    pass


def archivo():
    return getattr(settings, 'CORREO_CUENTAS_ARCHIVO', '') or ''


def dominios():
    return [d.strip().lower() for d in getattr(settings, 'CORREO_DOMINIOS', ['corexit.tech']) if d.strip()]


def validar_direccion(direccion):
    direccion = (direccion or '').strip().lower()
    if not DIRECCION_RE.match(direccion):
        raise CuentaError('La dirección no es válida. Usá letras, números, puntos o guiones.')
    if direccion.split('@')[1] not in dominios():
        raise CuentaError(f'El dominio tiene que ser uno de: {", ".join(dominios())}.')
    return direccion


def generar_password():
    # Fácil de dictar: tres bloques de 4 caracteres sin letras confusas
    alfabeto = 'abcdefghjkmnpqrstuvwxyzACDEFGHJKLMNPQRTUVWXY23456789'
    return '-'.join(''.join(secrets.choice(alfabeto) for _ in range(4)) for _ in range(3))


def validar_password(password):
    if len(password or '') < 10:
        raise CuentaError('La contraseña tiene que tener al menos 10 caracteres.')
    if '|' in password or '\n' in password:
        raise CuentaError('La contraseña no puede tener «|» ni saltos de línea.')


def hashear(password):
    """SHA512-CRYPT (lo que usa docker-mailserver); si Python no trae crypt, SSHA512 (Dovecot lo acepta igual)."""
    try:
        with warnings.catch_warnings():
            warnings.simplefilter('ignore', DeprecationWarning)
            import crypt  # noqa: PLC0415 - quitado en Python 3.13
        return '{SHA512-CRYPT}' + crypt.crypt(password, crypt.mksalt(crypt.METHOD_SHA512))
    except ImportError:
        sal = os.urandom(16)
        return '{SSHA512}' + base64.b64encode(hashlib.sha512(password.encode() + sal).digest() + sal).decode()


def verificar(password, hash_guardado):
    """Para tests: comprueba una contraseña contra un hash SSHA512 o SHA512-CRYPT."""
    if hash_guardado.startswith('{SSHA512}'):
        crudo = base64.b64decode(hash_guardado[9:])
        digest, sal = crudo[:64], crudo[64:]
        return hashlib.sha512(password.encode() + sal).digest() == digest
    if hash_guardado.startswith('{SHA512-CRYPT}'):
        import crypt  # noqa: PLC0415
        h = hash_guardado[14:]
        return crypt.crypt(password, h) == h
    return False


def _editar(funcion):
    ruta = archivo()
    if not ruta:
        raise CuentaError('Falta CORREO_CUENTAS_ARCHIVO: el Hub no sabe dónde están las cuentas del servidor de correo.')
    if not os.path.exists(ruta):
        raise CuentaError(f'No existe {ruta}. ¿Está instalado el servidor de correo?')
    try:
        with open(ruta, 'r+', encoding='utf-8') as f:
            if fcntl:
                fcntl.flock(f, fcntl.LOCK_EX)
            lineas = [ln.rstrip('\n') for ln in f if ln.strip()]
            nuevas = funcion(lineas)
            f.seek(0)
            f.write(''.join(ln + '\n' for ln in nuevas))
            f.truncate()
    except PermissionError as e:
        raise CuentaError(f'El Hub no tiene permiso para escribir {ruta}.') from e


def guardar(direccion, password):
    """Crea la cuenta o le cambia la contraseña."""
    direccion = validar_direccion(direccion)
    validar_password(password)
    linea = f'{direccion}|{hashear(password)}'

    def cambiar(lineas):
        otras = [ln for ln in lineas if ln.split('|', 1)[0].lower() != direccion]
        return otras + [linea]
    _editar(cambiar)


def quitar(direccion):
    """Saca la cuenta del servidor (los mails quedan guardados en disco)."""
    direccion = (direccion or '').strip().lower()
    _editar(lambda lineas: [ln for ln in lineas if ln.split('|', 1)[0].lower() != direccion])


def existe(direccion):
    ruta = archivo()
    if not ruta or not os.path.exists(ruta):
        return False
    with open(ruta, encoding='utf-8') as f:
        return any(ln.split('|', 1)[0].lower() == direccion.lower() for ln in f if ln.strip())
