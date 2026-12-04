"""Valores EMAIL_* para settings.py (sin importar Django: se usa al cargar la configuración).

    from <paquete>.correo_config import configuracion
    globals().update(configuracion(env, env_bool, "EntrenAR", "no-responder@corexit.tech", "<paquete>.correo_saliente"))
"""
def configuracion(env, env_bool, nombre_app, remitente_por_defecto, modulo_backend):
    """Valores EMAIL_* para settings.py. Devuelve un dict para hacer globals().update(...)."""
    host = env("EMAIL_HOST", "") or ""
    puerto = int(env("EMAIL_PORT", "587") or 587)
    usuario = env("EMAIL_HOST_USER", "") or ""
    backend = env("EMAIL_BACKEND", "") or ""
    if not backend or backend.endswith("smtp.EmailBackend"):
        backend = modulo_backend + ".EmailBackend" if host else "django.core.mail.backends.console.EmailBackend"
    usar_ssl = env_bool("EMAIL_USE_SSL", puerto == 465)
    remitente = env("DEFAULT_FROM_EMAIL", "") or (
        f"{nombre_app} <{usuario}>" if "@" in usuario else f"{nombre_app} <{remitente_por_defecto}>")
    return {
        "EMAIL_BACKEND": backend,
        "EMAIL_HOST": host,
        "EMAIL_PORT": puerto,
        "EMAIL_HOST_USER": usuario,
        "EMAIL_HOST_PASSWORD": env("EMAIL_HOST_PASSWORD", "") or "",
        "EMAIL_USE_SSL": usar_ssl,
        "EMAIL_USE_TLS": env_bool("EMAIL_USE_TLS", not usar_ssl) and not usar_ssl,
        "EMAIL_TLS_VERIFICAR": env_bool("EMAIL_TLS_VERIFICAR", host not in ("127.0.0.1", "localhost", "::1")),
        "EMAIL_TIMEOUT": int(env("EMAIL_TIMEOUT", "20") or 20),
        "DEFAULT_FROM_EMAIL": remitente,
        "SERVER_EMAIL": remitente,
    }
