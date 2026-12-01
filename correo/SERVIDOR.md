# Correo propio @corexit.tech

El correo del equipo tiene dos partes:

1. **El servidor de correo** (docker-mailserver) en el VPS: recibe, guarda y envía los mails. Archivos: `deploy/mail/`.
2. **La casilla en el Hub** (`/correo/`): la app estilo iOS/Gmail. Entra a cada casilla con un usuario maestro del servidor, así que el Hub no guarda contraseñas de nadie.

Cada persona también puede usar su correo en el celular (Mail del iPhone, Gmail, Outlook) con la contraseña que le da el Hub.

> Si `corexit.tech` ya recibe mails en otro lado (correo de Hostinger, Google, etc.), al cambiar el registro MX esos mails empiezan a llegar acá. Revisalo antes del paso 4.

---

## 1. Revisar que Hostinger deje mandar mails (puerto 25)

```bash
nc -vz -w 5 gmail-smtp-in.l.google.com 25
```

- `succeeded` / `open`: todo bien.
- `timed out`: Hostinger bloquea el envío directo. Pediles por soporte que habiliten el puerto 25, o usá un relay (descomentá `DEFAULT_RELAY_HOST` en `mailserver.env`).

## 2. Instalar el servidor

Primero subí los cambios del Hub (desde tu PC: commit + push) y bajalos en el VPS, así están los archivos de `deploy/mail/`:

```bash
cd /opt/corexit/web/app && git pull
```

```bash
sudo apt install -y acl
sudo mkdir -p /opt/mail/docker-data/dms/config
sudo cp /opt/corexit/web/app/deploy/mail/compose.yaml /opt/corexit/web/app/deploy/mail/mailserver.env /opt/mail/
sudo touch /opt/mail/docker-data/dms/config/postfix-accounts.cf
# El Hub (usuario deploy) tiene que poder escribir las cuentas
sudo chown deploy:deploy /opt/mail/docker-data/dms/config/postfix-accounts.cf
sudo setfacl -m u:deploy:rwx /opt/mail/docker-data/dms/config
sudo setfacl -d -m u:deploy:rw /opt/mail/docker-data/dms/config
```

Abrí los puertos del correo:

```bash
sudo ufw allow 25,465,587,993/tcp
```

Creá la primera casilla (postmaster) y levantá el servidor:

```bash
cd /opt/mail
sudo docker compose up -d
sudo docker exec -it mailserver setup email add postmaster@corexit.tech
sudo chown deploy:deploy /opt/mail/docker-data/dms/config/postfix-accounts.cf
```

Usuario maestro para el Hub. Inventá una contraseña larga y anotala para el paso 5:

```bash
sudo docker exec -it mailserver setup dovecot-master add hub
```

Firma DKIM (para que los mails no caigan en spam):

```bash
sudo docker exec mailserver setup config dkim keysize 2048 domain corexit.tech
sudo cat /opt/mail/docker-data/dms/config/rspamd/dkim/rsa-2048-mail-corexit.tech.public.dns.txt
```

Copiá ese texto: va en el DNS del paso 4.

## 3. Reverse DNS (PTR)

En hPanel de Hostinger → VPS → Configuración → **PTR / Reverse DNS**: poné `mail.corexit.tech` para la IP `177.7.60.4`. Sin esto, Gmail y Outlook desconfían de tus mails.

## 4. Registros DNS de corexit.tech

En el panel donde administrás el DNS de `corexit.tech`:

| Tipo | Nombre | Valor | Para qué |
|---|---|---|---|
| A | `mail` | `177.7.60.4` | El servidor de correo |
| MX | `@` | `mail.corexit.tech` (prioridad 10) | Dónde se entregan los mails |
| TXT | `@` | `v=spf1 mx ~all` | Autoriza al servidor a mandar por el dominio |
| TXT | `mail._domainkey` | (el texto del DKIM del paso 2) | Firma de los mails |
| TXT | `_dmarc` | `v=DMARC1; p=none; rua=mailto:postmaster@corexit.tech` | Política anti suplantación |

Si el Hub o algún sistema manda mails por otro servicio (`EMAIL_HOST` en sus `.env`), agregá ese servicio al SPF (por ejemplo `v=spf1 mx include:_spf.google.com ~all`). Cuando todo funcione unas semanas, podés endurecer DMARC a `p=quarantine`.

## 5. Conectar el Hub

En `/opt/corexit/web/.env`:

```
CORREO_MASTER_USER=hub
CORREO_MASTER_PASSWORD=<la contraseña del usuario maestro>
CORREO_CUENTAS_ARCHIVO=/opt/mail/docker-data/dms/config/postfix-accounts.cf
CORREO_HOST_PUBLICO=mail.corexit.tech
```

En Nginx (`server_name corexit.tech`, bloque 443), para poder mandar adjuntos de hasta 20 MB:

```
client_max_body_size 25M;
```

Actualizá el Hub (desde `/opt/corexit/web/app`, con su venv):

```bash
git pull
python manage.py migrate
python manage.py collectstatic --noinput
sudo nginx -t && sudo systemctl reload nginx
sudo systemctl restart corexit-web
```

## 6. Crear las casillas

Entrá al Hub como superusuario → **Correo → Casillas del equipo**, elegí la persona y la dirección. El Hub crea la cuenta en el servidor y muestra una contraseña para el celular (una sola vez). También por consola:

```bash
python manage.py correo_casilla franco franco@corexit.tech --nombre "Franco Sánchez"
```

## Comprobar

```bash
sudo docker logs -f mailserver          # que arranque sin errores
sudo docker exec mailserver setup email list
```

Mandate un mail desde Gmail a tu casilla nueva y respondé desde el Hub. Para revisar la reputación: https://www.mail-tester.com (mandá un mail a la dirección que te da y te pone una nota).

## Mantenimiento

- **Certificado**: el servidor usa el comodín `*.corexit.tech`, que vence el 27/12/2026. Cuando lo renueves, reiniciá el correo: `sudo docker restart mailserver`.
- **Backups**: todo está en `/opt/mail/docker-data/` (mails, cuentas y DKIM). Incluilo en los backups del VPS.
- **Actualizar**: `cd /opt/mail && sudo docker compose pull && sudo docker compose up -d`.
- **Desactivar a alguien**: desde «Casillas del equipo». Sus mails quedan guardados en el servidor.
