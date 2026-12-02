# API CoreX — contrato Hub ⇄ SaaS

El **Hub** (este proyecto) administra clientes, cobros y soporte. Cada **SaaS**
(GestionAR, StockeAR, Turnos, …) es un proyecto django-tenants independiente.
Se comunican por HTTP + JSON en dos sentidos:

| Sentido | Quién implementa | Autenticación | Para qué |
|---|---|---|---|
| Hub → SaaS | cada SaaS (`sdk/corex_agent`) | `Authorization: Bearer <Servicio.api_token>` | crear/suspender tenants, leer métricas |
| SaaS → Hub | el Hub (`dashboard/api.py`) | `Authorization: Bearer <Servicio.ingest_token>` | empujar métricas y cambios de estado |

Los dos tokens se configuran en **Panel dev → SaaS → Integración**. El token
de ingesta identifica al SaaS: un SaaS nunca puede escribir datos de tenants de otro.

Errores: siempre `{"error": "mensaje"}` con status 4xx/5xx.

---

## 1. Hub → SaaS

Base: `Servicio.api_url`, por ejemplo `https://gestionar.corexit.tech/corex/v1/`
(montado en el urlconf **público** del SaaS). Timeout: `COREX_SAAS_TIMEOUT` (10 s).

### `GET health/`
```json
{"ok": true, "servicio": "gestionar", "version": "1.4.0", "tenants": 12}
```

### `GET tenants/`
```json
{"tenants": [{"id": 3, "schema_name": "gestmitienda", "nombre": "Mi Tienda",
              "dominio": "mitienda.gestionar.corexit.tech", "estado": "activo"}]}
```
Se usa en **Importar del SaaS** para registrar en el Hub los tenants que ya existían.

### `POST tenants/` — crear (idempotente)
```json
{
  "referencia_hub": 41,
  "schema_name": "gestmitienda",
  "dominio": "mitienda.gestionar.corexit.tech",
  "nombre": "Mi Tienda",
  "plan": {"id": 2, "nombre": "Profesional"},
  "limites": {"comprobantes_arca": 1500, "usuarios": 5},
  "admin": {"username": "juanperez", "email": "juan@mitienda.com", "nombre": "Juan Pérez"},
  "cliente": {"nombre": "...", "empresa": "...", "email": "...", "cuit": "...", "condicion_fiscal": "monotributo"},
  "hub_url": "https://hub.corexit.tech"
}
```
Respuestas:
- `201` creado · `200` ya existía (mismo `schema_name`) → mismo cuerpo que `GET tenants/<schema>/`.
- Si el alta es lenta, puede responder `{"estado": "aprovisionando", ...}` y avisar al terminar con `POST /api/v1/tenants/estado/` del Hub.
- **No** devolver contraseñas: el SaaS debe invitar al admin por email para que defina la suya.
  Si no pudo mandar el email puede devolver `link_invitacion` (link de un solo uso) para que el staff lo reenvíe.
- `409` con `{"error": "..."}` si los datos no sirven (p. ej. CUIT duplicado o inválido).
- Campo opcional `advertencias: [..]`: el Hub las muestra en el tenant (panel dev).
- `plan.frecuencia` es `mensual` o `anual`. El Hub envía también `cliente.domicilio`.

### `GET tenants/<schema>/`
Detalle del tenant + `plan` y `limites` vigentes.

### `GET tenants/<schema>/metricas/?desde=YYYY-MM-DD&hasta=YYYY-MM-DD`
Máximo 92 días.
```json
{"tenant": "gestmitienda", "estado": "activo",
 "series": [{"fecha": "2026-11-10", "metricas": {"ventas_cantidad": 37, "ventas_monto": 412500.0,
                                                  "comprobantes_arca": 35, "usuarios": 4}}]}
```

### `POST tenants/<schema>/suspender/` · `POST tenants/<schema>/reactivar/`
Body opcional `{"motivo": "..."}` → `{"ok": true, "estado": "suspendido"}`.
El SaaS debe bloquear el acceso (el agente trae `TenantSuspendidoMiddleware`).

### `POST tenants/<schema>/plan/`
`{"plan": {...}, "limites": {...}}` → `{"ok": true}` (opcional `advertencias`). Se envía al cambiar de plan:
cuando el cliente activa un plan nuevo del mismo SaaS, el Hub **reutiliza su tenant** y la contratación anterior pasa a histórico.
También se envía cuando el staff cambia los **límites** de un plan (Staff → Planes) a todos los tenants que lo tienen.

### Inspección y edición de la base — panel dev → Explorar bases

| Endpoint | Devuelve |
|---|---|
| `GET db/` | tablas compartidas (schema public; en SaaS sin schemas, todas) |
| `GET db/<app.modelo>/` | filas de esa tabla |
| `GET tenants/<schema>/db/` | tablas del tenant (su schema; en SaaS sin schemas, cada tabla filtrada por su vínculo con el tenant) |
| `GET tenants/<schema>/db/<app.modelo>/` | filas de esa tabla del tenant |

```json
{"alcance": "tenant", "tenant": "gestmitienda",
 "tablas": [{"tabla": "ventas.venta", "nombre": "ventas", "app": "ventas", "db_table": "ventas_venta", "filas": 1234}]}
```
Filas: parámetros `q` (busca en textos, o por id si es un número), `orden` (`campo` o `-campo`), `pagina`, `por_pagina` (máx. 100).
```json
{"tabla": "ventas.venta", "columnas": [{"nombre": "id", "tipo": "BigAutoField", "oculto": false, "relacion": null, "pk": true}],
 "filas": [{"id": 1}], "total": 1234, "pagina": 1, "paginas": 50, "por_pagina": 25, "orden": "-id", "q": ""}
```
- Lo implementa el módulo común `db.py` (el mismo archivo en todos los SaaS: `sdk/corex_agent/db.py`). Solo hace `count` y `select` con el ORM.
- Campos con nombre de secreto (password, token, clave, key, cert, firma, cbu, tarjeta…) salen como `••••••`; textos recortados a 200 caracteres; archivos solo con su nombre. Nunca lista sesiones ni tokens de terceros.
- El Hub registra cada consulta en el log de integración (usuario, tabla, filtros) **sin** el contenido.
- `COREX_DB_INSPECTOR = False` en el settings del SaaS la apaga (responde 404).

**Edición** (apagada salvo `COREX_DB_EDITABLE=1` en el entorno del SaaS; en el Hub, solo superusuarios):

| Endpoint | Cuerpo | Hace |
|---|---|---|
| `GET db/<app.modelo>/<pk>/` | — | una fila completa (textos sin recortar) + columnas |
| `POST db/<app.modelo>/` | `{"valores": {"campo": valor}}` | crea → `201 {"ok", "pk", "despues"}` |
| `POST db/<app.modelo>/<pk>/` | `{"valores": {...}}` | edita → `{"ok", "pk", "cambios": {campo: {antes, despues}}}` |
| `POST db/<app.modelo>/<pk>/` | `{"accion": "borrar"}` | vista previa → `{"vista_previa": true, "afectados": {tabla: n}, "antes"}` |
| `POST db/<app.modelo>/<pk>/` | `{"accion": "borrar", "confirmar": true}` | borra (con cascada) |

Igual con el prefijo `tenants/<schema>/`. Claves de `valores` = nombre de columna (`attname`: `cliente_id` para una FK).
- Pasa por el ORM: `full_clean()` + `save()` / `delete()` con sus señales, en una transacción.
- No se pueden tocar la clave primaria, los campos sensibles, archivos ni fechas automáticas.
- En los SaaS por filas, una fila creada o editada tiene que seguir perteneciendo al tenant (si no, se revierte); al
  crear, la FK directa al tenant se completa sola.
- Errores de validación: `400 {"error": "Datos inválidos", "campos": {campo: mensaje}}`. Borrado bloqueado por
  `PROTECT`: `409`. Edición apagada: `403`.
- El Hub guarda cada cambio en `CambioBase` (quién, qué fila, valores anteriores) y pide confirmación en dos pasos;
  para borrar hay que escribir el id.

---

## 2. SaaS → Hub

Base: `https://<hub>/api/v1/`

### `GET ping/`
Verifica el token → `{"ok": true, "servicio": "gestionar"}`

### `POST metricas/`
Uno o hasta 500 snapshots por llamada:
```json
{"items": [
  {"tenant": "gestmitienda", "fecha": "2026-11-10", "metricas": {"ventas_cantidad": 37, "usuarios": 4}}
]}
```
También acepta un solo item sin `items`. Respuesta:
```json
{"ok": true, "guardados": 1, "rechazados": [{"indice": 1, "tenant": "x", "error": "tenant desconocido para este servicio"}]}
```
- Si ya hay datos para ese día se **fusionan** (clave por clave).
- Solo se guardan valores numéricos.
- Si falta `fecha`, se usa hoy.

### `POST tenants/estado/`
```json
{"tenant": "gestmitienda", "estado": "activo", "dominio": "mitienda.gestionar.corexit.tech", "id": "3"}
```
Estados: `pendiente`, `aprovisionando`, `activo`, `suspendido`, `error` (con `"error": "detalle"`), `baja`.

**Alta desde el SaaS** (apps de consumo donde la gente se registra sola, como Rumbo): si el tenant no existe en el Hub y
el cuerpo trae `"alta": true` (más `nombre` y `dominio`), el Hub lo registra en ese momento. Sin `alta` responde 404 como siempre.

### `POST tickets/` — abrir un ticket de soporte
```json
{"referencia": "RB-7K2Q9X", "asunto": "Baja de suscripción", "descripcion": "Texto de la persona",
 "prioridad": "alta", "categoria": "baja", "nombre": "Lucía", "email": "lucia@mail.com", "tenant": "<schema opcional>"}
```
Crea un ticket de tipo soporte en el Hub (le llega una notificación push al staff). El asunto queda como
`[Servicio · referencia] asunto`. Es idempotente por `referencia`: si el SaaS reintenta, responde el mismo ticket
(`{"ok": true, "ticket": 12, "nuevo": false}`). Prioridad: `baja`, `media` (por defecto), `alta`, `urgente`.

- **Rumbo**: cada cuenta de usuario es un tenant (`schema_name` = `User.hub_ref`). Planes Gratis y Plus. Métricas: `viajes_activos`, `viajes_total`, `integrantes`, `almacenamiento_mb` (niveles); `viajes_creados`, `eventos_creados`, `gastos_cargados`, `vuelos_seguidos`, `consultas_vuelos` (contadores). `python manage.py corex_setup rumbo`.

---

## 3. Métricas

Cada SaaS define sus claves en **Panel dev → SaaS → Métricas**:

| Tipo | Significado | Consumo mostrado | Límite de plan |
|---|---|---|---|
| `contador` | lo que pasó ese día (ventas, turnos, comprobantes) | suma desde el 1° del mes | por mes |
| `nivel` | valor en ese momento (usuarios, productos, MB) | último valor | máximo |

Flags: `visible_cliente` (aparece en el portal del cliente) y `destacada` (columna en la tabla de tenants).
Los límites se cargan en el admin → Planes → Límites del plan.

Claves sugeridas:

- **GestionAR**: `ventas_cantidad`, `ventas_monto`, `ventas_web`, `comprobantes_arca` (contadores); `pedidos_web_pendientes`, `usuarios`, `productos`, `puntos_venta`, `clientes` (niveles). Se cargan con `python manage.py corex_setup gestionar`.
- **Turnos**: `turnos_reservados`, `turnos_cancelados`, `recordatorios_enviados`; `profesionales`, `clientes`.
- **FacturAR**: `comprobantes_emitidos`, `monto_facturado`, `notas_credito`, `comprobantes_rechazados`, `consultas_aidy` (contadores); `facturado_12m`, `tope_monotributo_pct` (%), `clientes`, `puntos_venta`, `usuarios`, `arca_delegacion_activa` (niveles). Se cargan con `python manage.py corex_setup facturar`.
- **StockeAR**: `pedidos`, `visitas_catalogo`; `productos_catalogo`, `compradores`.
- **EntrenAR**: `ingresos`, `cobros_cantidad`, `cobros_monto`, `membresias_vendidas`, `entrenamientos`, `leads_nuevos` (contadores);
  `socios_activos`, `socios_total`, `usuarios_staff`, `app_usuarios`, `db_mb` (niveles). Se cargan con `python manage.py corex_setup entrenar`.

### Métricas de consumo facturable (tokens de IA)

Cualquier SaaS que cobre consumo de IA manda estas claves **por día** (contadores):

| Clave | Qué es |
|---|---|
| `ia_analisis` | cantidad de pedidos a la IA |
| `ia_tokens` (+ `ia_tokens_entrada`, `ia_tokens_salida`) | tokens consumidos |
| `ia_importe` | lo que CoreX le factura al cliente por esos tokens (ARS, ya con el precio del cliente) |
| `ia_costo_google` | lo que le cuesta a CoreX (estimado, ARS). Solo lo ve el staff |

El Hub las suma por período en **Staff → Consumo de IA** y en el editor de facturas, y las convierte en la línea
«Consumo de IA» de los borradores mensuales (**Staff → Facturación → Facturación del mes**: abono del mes + IA del mes
anterior). Si el SaaS reenvía días ya enviados (p. ej. al cerrar el mes con el precio congelado), el Hub los fusiona.

---

## 4. Ciclo de vida

```
Cliente contrata ─► Contratación "pendiente" ─► paga (MP) ─► staff "Activar"
                                                           │
                         señal post_save ◄─────────────────┘
                               │
               ┌───────────────┴────────────────┐
         SaaS con API                       SaaS sin API / falla
   POST tenants/ → Tenant "activo"     Tenant "pendiente"/"error"
   URL copiada a la contratación       + tarea interna urgente
               │
   métricas: pull (sync_metricas) y/o push (corex_push_metricas)
               │
   Portal cliente: consumo vs. plan · Panel dev: estado por tenant

Suspender/Baja contratación ─► POST suspender/ ─► el SaaS bloquea (402)
Reactivar ─► POST reactivar/
```

**Gestión global**: Panel dev → **Tenants y bases** (todos los SaaS, filtros, tamaño de la base, acciones masivas) y
**Conciliar Hub ⇄ SaaS** (compara en vivo `GET tenants/` con el Hub: solo en el SaaS, solo en el Hub, estados distintos).
