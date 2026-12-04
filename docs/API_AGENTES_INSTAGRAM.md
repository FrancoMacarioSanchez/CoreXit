# API de agentes de IA → Instagram (app `agentes_api`)

Permite que agentes de IA (los bots de OpenBot u otros) suban imágenes y videos y programen
publicaciones en las cuentas de Instagram conectadas en `igportal`.

Las publicaciones se guardan como `igportal.PublicacionInstagram`, así que:
- las publica el mismo comando `python manage.py publicar_instagram` (tiene que estar programado cada 5 minutos);
- el equipo las ve y las aprueba en **/instagram/publicaciones/**, como cualquier otra.

## 1. Crear la clave del agente

Admin → **Claves de agentes** → Agregar:
- **Cuentas**: en qué cuentas de Instagram puede publicar.
- **Requiere aprobación** (recomendado): lo que crea el agente queda como *Borrador* en /instagram/.
  Para aprobarlo, editalo y poné fecha (queda *Programada*) o tocá *Publicar*. Para rechazarlo, eliminalo.
- **Máximo por día**: tope por cuenta cada 24 h.

Al guardar aparece la clave `cxa_…` **una sola vez**.

## 2. Conectarlo a OpenBot (MCP)

En OpenBot → `/admin/plugins` → agregar servidor MCP propio:

- URL: `https://corexit.tech/api/agentes/v1/mcp/`
- Header: `Authorization: Bearer cxa_…`
- Si no deja poner headers: `https://corexit.tech/api/agentes/v1/mcp/cxa_…/` (la clave queda en los logs del servidor).

Después darle las herramientas a los Bots que correspondan:

| Herramienta | Qué hace |
|---|---|
| `listar_cuentas_instagram` | Cuentas habilitadas y cupo usado |
| `subir_medio_desde_url` | El Hub descarga y guarda una imagen/video desde una URL https |
| `programar_publicacion_instagram` | Crea la publicación (IMAGEN, REEL o HISTORIA) |
| `consultar_publicacion` | Estado y link del post |
| `listar_publicaciones` | Publicaciones del agente |
| `cancelar_publicacion` | Cancela una pendiente o programada |

`programar_publicacion_instagram` también acepta `medio: {"url": "https://…"}` directo: el Hub baja
el archivo y lo guarda, así no importa si el link que generó la IA vence.

## 3. API REST (alternativa)

Auth: `Authorization: Bearer cxa_…`. Base: `https://corexit.tech/api/agentes/v1/`

| Método y ruta | |
|---|---|
| `GET cuentas/` | Cuentas habilitadas |
| `POST medios/` | multipart con `archivo`, o JSON `{"url": "https://…"}` → `{id, tipo, url}` |
| `POST publicaciones/` | Crea una publicación (header opcional `Idempotency-Key`) |
| `GET publicaciones/?estado=&cuenta=&limite=&desde=` | Lista |
| `GET publicaciones/<id>/` | Detalle |
| `POST publicaciones/<id>/cancelar/` | Cancela (solo pendiente o programada) |

```json
POST /api/agentes/v1/publicaciones/
{
  "cuenta": 2,
  "tipo": "REEL",
  "medio": {"medio_id": "8f0c…"},
  "caption": "Entrená desde el celu 💪 #EntrenAR",
  "programada_para": "2026-12-05T18:30:00-03:00",
  "referencia_externa": "pieza-42"
}
```

Estados: `pendiente_aprobacion` → `programada` → `procesando` → `publicada` (con `permalink`) o `error`.
Si el equipo rechaza (elimina) una pendiente, el detalle devuelve 404.

Errores: `400` validación · `401` clave · `403` cuenta no habilitada · `404` · `409` no cancelable · `429` cupo.

## Límites y formatos

- Imágenes: JPG, PNG o WebP hasta 8 MB (PNG/WebP se convierten a JPG si el Hub tiene Pillow; sin Pillow solo JPG).
  Proporción de feed entre 4:5 y 1.91:1.
- Videos: MP4 o MOV hasta 300 MB. Reels 9:16.
- Texto: 2200 caracteres, 30 hashtags, 20 menciones. Las historias no llevan texto.
- Meta permite 100 publicaciones por API por cuenta cada 24 h.

## Servidor

- Los archivos se guardan en `MEDIA_ROOT/agentes/` y se sirven públicamente solo por
  `/api/agentes/v1/archivos/<uuid>.<ext>` (el resto de `/media/`, como las facturas, sigue privado).
- nginx: subir el límite para las subidas de video:
  ```nginx
  location /api/agentes/v1/ {
      client_max_body_size 300M;
      proxy_read_timeout 300s;
      # ...mismo proxy_pass que el resto del Hub
  }
  ```
- Settings opcionales: `AGENTES_PUBLIC_BASE_URL` (por defecto `https://corexit.tech`),
  `AGENTES_MAX_VIDEO_MB` (300), `AGENTES_MAX_IMAGEN_MB` (8).
