# Google Drive en el Hub (app `drive`)

Gestor de archivos de una carpeta de Google Drive dentro del backoffice (**/drive/**) y puente con Instagram:
cualquier foto o video de Drive se copia al servidor con una URL pública, Instagram la descarga y, cuando la
publicación sale, la copia se borra del servidor. **Drive nunca se toca** (salvo que uses Subir, Renombrar o Borrar
en el gestor).

## Configuración (una vez)

1. **Google Cloud Console** → proyecto nuevo (o el de CoreX) → *APIs y servicios* → habilitar **Google Drive API**.
2. **Google Auth Platform**
   - Tipo de usuario: **Externo**. Nombre: «CoreX Hub», mail de soporte.
   - Permisos (Data access): agregar `https://www.googleapis.com/auth/drive`.
   - Público: pasar la app a **En producción**. En «Prueba» la autorización vence a los 7 días y hay que reconectar.
     No hace falta pedir la verificación de Google para uso interno: al conectar aparece el aviso
     «app no verificada» → *Configuración avanzada* → *Ir a CoreX Hub*.
3. **Clientes** → *Crear cliente* → tipo **Aplicación web** →
   URI de redirección autorizado: `https://corexit.tech/drive/oauth/callback/`
4. En `/opt/corexit/web/.env`:
   ```
   GOOGLE_DRIVE_CLIENT_ID=xxxx.apps.googleusercontent.com
   GOOGLE_DRIVE_CLIENT_SECRET=xxxx
   DRIVE_PUBLIC_BASE_URL=https://corexit.tech
   ```
5. En el servidor: `python manage.py migrate` y reiniciar `corexit-web`.
6. En el Hub (como superusuario o desarrollador): **Google Drive → Conectar con Google**, y después
   **Configuración → Carpeta que muestra el Hub**: pegar el link de la carpeta (por ejemplo «Marketing»).
   El equipo solo ve lo que está adentro de esa carpeta.

## Uso

- **Gestor** (`/drive/`): navegar carpetas, buscar, vista grilla o lista con miniaturas, subir (botón o
  arrastrar y soltar), crear carpetas, renombrar, descargar y mandar a la papelera de Drive.
- **Usar en Instagram**: copia el archivo al servidor y abre *Nueva publicación de Instagram* con la URL y el tipo
  (Imagen o Reel) ya completados. También se llega desde el formulario de Instagram con **Elegir de Google Drive**.
- **URL pública**: copia el archivo y muestra la URL para usarla en otro lado (por ejemplo un agente de OpenBot).
- **En el servidor** (`/drive/temporales/`): copias vigentes, qué publicaciones las usan y botón para borrarlas.

## Cuándo se borra la copia del servidor

La limpieza corre sola dentro de `python manage.py publicar_instagram` (cada 5 minutos):

| Situación | Qué pasa |
|---|---|
| Hay una publicación en borrador, programada o procesando que la usa | Se conserva |
| Ya salió en Instagram y no queda ninguna pendiente | Se borra en el siguiente ciclo |
| Nadie la usó | Se borra a las 48 h (`DRIVE_TEMP_HORAS`) |
| Solo la usan publicaciones con error | Se borra a los 7 días |

Las URLs son `https://corexit.tech/drive/publico/<uuid>.jpg|mp4|mov`, imposibles de adivinar, y dan 404 apenas
se borra la copia. El resto de `/media/` (facturas, etc.) sigue privado.

## Formatos

- Fotos: Instagram solo acepta JPG. PNG, WebP o HEIC se convierten si el servidor tiene `Pillow`
  (y `pillow-heif` para HEIC); si no, el Hub avisa.
- Videos: MP4 o MOV, hasta `DRIVE_TEMP_MAX_MB` (500 MB por defecto).
- nginx: para subir videos grandes desde el gestor, `client_max_body_size 500M;` en `location /drive/`.

## Seguridad

- El refresh token de Google se guarda cifrado (Fernet derivado de `SECRET_KEY`) y nunca se muestra.
- Conectar, desconectar y cambiar la carpeta: solo superusuarios y desarrolladores. Usar el gestor: staff.
- El gestor no deja salir de la carpeta configurada (se verifica la cadena de carpetas padre en cada acción).
- Archivos HTML/SVG de Drive siempre se descargan, nunca se abren en el navegador desde el dominio del Hub.
