# Hub como app (PWA) + notificaciones push

El Hub se puede instalar como app en el celular o la compu y manda notificaciones de:

| Aviso | Quién lo recibe |
|---|---|
| Mail nuevo en la casilla @corexit.tech | El dueño de la casilla |
| Ticket de soporte nuevo | Todo el staff |
| Mensaje de un cliente en un ticket | El asignado (si no hay, todo el staff) |
| Respuesta del staff (no interna) | El cliente, en su portal |
| Tarea interna asignada | La persona asignada |
| Contratación nueva | Todo el staff |
| Error al crear un tenant | Desarrolladores |

Cada persona elige qué recibir y activa cada dispositivo en **/notificaciones/** (la campana del encabezado).
La campana muestra un punto rojo mientras el dispositivo no tenga las notificaciones activas.

## Cómo funciona

- `/manifest.webmanifest`, `/sw.js` (service worker con alcance `/`) y `/offline/` (pantalla sin conexión).
- `webpush.py` implementa Web Push sin librerías extra: cifrado aes128gcm (RFC 8291) y VAPID (RFC 8292). Solo usa `cryptography`.
- Los avisos de soporte y ventas salen de señales de Django (`senales.py`), en un hilo aparte después del commit.
- Los mails nuevos los revisa el servicio `corexit-correo-push` cada 30 s (`manage.py correo_notificar --loop 30`).
  La primera vez que ve una casilla solo anota el último mail: no avisa de lo viejo.
- Si un navegador da de baja la suscripción (404/410), se borra sola.

## Poner en producción (VPS)

Todo desde `/opt/corexit/web/app`, con el venv del Hub activado y el `.env` cargado
(`set -a; . /opt/corexit/web/.env; set +a`).

1. Actualizar el código y las dependencias:

```bash
git pull && pip install -r requirements.txt
```

2. Generar las claves VAPID (una sola vez; si se cambian, todos tienen que volver a activar):

```bash
python manage.py notificaciones_vapid
```

3. Pegar las tres líneas que imprime en `/opt/corexit/web/.env`:

```
WEBPUSH_VAPID_PUBLIC=...
WEBPUSH_VAPID_PRIVATE=...
WEBPUSH_CONTACTO=mailto:postmaster@corexit.tech
```

4. Migrar, juntar estáticos y reiniciar:

```bash
set -a; . /opt/corexit/web/.env; set +a
python manage.py migrate && python manage.py collectstatic --noinput
sudo systemctl restart corexit-web
```

5. Instalar el servicio de avisos de correo, copiando el usuario y el venv que usa `corexit-web`:

```bash
U=$(systemctl show corexit-web -p User --value); U=${U:-root}
PY=$(dirname "$(systemctl show corexit-web -p ExecStart --value | grep -o 'path=[^ ;]*' | cut -d= -f2)")/python
echo "Usuario: $U  ·  Python: $PY"
sed -e "s#^User=.*#User=$U#" -e "s#/opt/corexit/web/venv/bin/python#$PY#" deploy/systemd/corexit-correo-push.service | sudo tee /etc/systemd/system/corexit-correo-push.service > /dev/null
sudo systemctl daemon-reload && sudo systemctl enable --now corexit-correo-push
```

6. Revisar que ande:

```bash
sudo systemctl status corexit-correo-push --no-pager
curl -sI https://corexit.tech/sw.js | grep -i service-worker-allowed
```

Nginx no necesita cambios: `/sw.js` y `/manifest.webmanifest` los sirve Django.

## Activar en cada dispositivo

- **Android / Windows / Mac (Chrome, Edge, Firefox):** entrar a corexit.tech → campana → **Activar notificaciones**. Chrome ofrece también **Instalar la app**.
- **iPhone / iPad (iOS 16.4+):** abrir corexit.tech en Safari → Compartir → **Agregar a inicio** → abrir CoreX desde el ícono → campana → **Activar**. Apple no deja recibir notificaciones desde Safari sin instalar la app.

## Probar

- Botón **Mandar una de prueba** en /notificaciones/.
- Una pasada manual del correo: `python manage.py correo_notificar`.
- Tests: `python manage.py test notificaciones` (incluye el vector de prueba del RFC 8291).
