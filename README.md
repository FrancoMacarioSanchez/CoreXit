# CoreX Hub

Portal de CoreX con tres áreas separadas por rol:

| Área | URL | Quién | Qué hace |
|---|---|---|---|
| **Portal cliente** | `/portal/` | clientes | servicios, **consumo vs. plan y estadísticas de uso**, facturas (PDF protegido), soporte con conversación, datos fiscales, contratar |
| **Backoffice staff** | `/staff/` | `is_staff` | KPIs reales (MRR/ARR, cobranza), clientes y legajo, activar/suspender servicios, **planes y precios**, facturación, soporte, tablero de tareas |
| **Panel desarrolladores** | `/dev/` | superusuario o grupo **Desarrolladores** | estado de cada SaaS, tenants y sus métricas, aprovisionar/suspender vía API, **explorador de bases (solo lectura)**, log de integración |

Login y registro: `/cuenta/login/` (cada rol aterriza en su área). API para los SaaS: `/api/v1/`.

## Puesta en marcha

```bash
docker compose up -d              # PostgreSQL en el 5433
python -m venv venv && venv\Scripts\activate      # (Windows)
pip install -r requirements.txt
copy .env.example .env            # y completar
python manage.py migrate
python manage.py createsuperuser
python manage.py runserver
```

Para recorrerlo con datos de ejemplo (solo desarrollo):
```bash
python manage.py corex_demo       # usuarios dev / staff / ferreteria / kinesio ... clave corex1234
```

## Cómo se conecta todo

```
Servicio (SaaS) ─┬─ PlanServicio ─── LimitePlan ── MetricaServicio
                 └─ Tenant ─── MetricaTenant (snapshot diario)
ClienteProfile ── Contratacion ──(1:1)── Tenant
       ├── FacturaCliente (→ contratación)
       └── Ticket (→ contratación / tenant) ── TicketMensaje (con notas internas)
EventoIntegracion: log de cada llamada Hub ⇄ SaaS
```

- Al **activar** una contratación se crea el `Tenant` y, si el SaaS tiene API, se aprovisiona solo; si no, queda una tarea interna urgente.
- Al **suspender** o dar de **baja**, se suspende el tenant en el SaaS.
- Las métricas llegan por pull (`python manage.py sync_metricas`, programarlo cada hora) o por push desde el SaaS.

## Planes y precios (Staff → Planes)

- Precios con **historial** (`CambioPrecio`): quién cambió qué, cuándo y cuánto varió.
- **Aumentos programados**: con fecha futura quedan pendientes y se aplican solos ese día. Programar
  `python manage.py aplicar_precios` una vez por día (también se aplican al abrir Staff → Planes).
- **Aviso a clientes**: notificación push a quienes tienen el plan y un cartel en su portal hasta que rija.
- **Límites** por métrica, con opción de mandarlos en el momento a los tenants que ya tienen el plan.
- **Mercado Pago no se actualiza solo**: los links de suscripción tienen el monto fijo. Al cambiar un precio, actualizá
  el plan de suscripción en MP (o pegá links nuevos) y revisá que las suscripciones existentes tomen el monto nuevo.
- En el admin el precio de un plan existente queda de solo lectura, para que todo cambio pase por el historial.

## Explorador de bases (Panel dev → Explorar bases)

El Hub **no** se conecta a las bases de los SaaS: usa la API CoreX de cada uno (`/corex/v1/db/…`, ver
[`docs/API_SAAS.md`](docs/API_SAAS.md)). Es de solo lectura, enmascara secretos y cada consulta queda en el log de
integración con el usuario. Cada SaaS tiene que estar actualizado con el módulo `db.py` (ya está en FacturAR, GestionAR,
EntrenAR, Rumbo y en `sdk/` para StockeAR y Turnos).

Contrato completo: [`docs/API_SAAS.md`](docs/API_SAAS.md). Kit para cada SaaS: [`sdk/`](sdk/README.md).

## Marketing: plan de contenidos e Instagram (Staff → Marketing)
- **Plan de contenidos** (`/marketing/contenidos/`): banco de ideas, tablero (Idea → En producción → Lista →
  Programada → Publicada) y calendario mensual. Cada pieza es de un sistema (o de CoreX) y se filtra por sistema.
  Se arrastran piezas entre días y entre columnas.
- **Cuándo sale cada pieza**: las de Instagram (post, reel o historia) se programan en una cuenta conectada y salen
  solas. Las demás (TikTok, LinkedIn, email, carruseles…) mandan una notificación al responsable el día que tocan.
- **Varias cuentas de Instagram** (Instagram → Cuentas, solo devs): cada una con su token y asociada a un sistema.
  Una pieza usa la cuenta de su sistema salvo que se elija otra.
- Todo lo programado lo dispara un único cron cada 5 minutos: `python manage.py publicar_instagram`
  (publica en todas las cuentas y manda los avisos del plan).

## Novedades (Staff → Equipo → Novedades / Portal → Novedades)
- Los administradores (superusuarios o grupo **Administradores**) publican novedades para el equipo, para los
  clientes o para ambos. A los clientes se les puede llegar a todos, a los de un sistema (los que lo tienen
  contratado) o a clientes puntuales.
- Se pueden programar, fijar arriba, poner fecha de fin y avisar con una notificación. Se ve quién la leyó.
- Las programadas se avisan con el mismo cron cada 5 minutos (`publicar_instagram`), o con `avisar_novedades`.

## SaaS conectados

| SaaS | Multi-tenant | Cómo se conecta | Configurar en el Hub |
|---|---|---|---|
| **FacturAR** | django-tenants (schemas) | `corex_agent` + ganchos en `tenant/corex.py` (ver `COREX_HUB.md` en FacturAR) | `python manage.py corex_setup facturar --api-url ... --api-token ...` |
| **GestionAR** | por filas (`Tenant` FK) | app propia `apps/corex_hub` con el mismo contrato (ver `COREX_HUB.md` en GestionAR) | `python manage.py corex_setup gestionar --api-url ... --api-token ...` |
| StockeAR, Turnos | django-tenants | `sdk/corex_agent` + un `recolectar(fecha)` | agregarlos a `CATALOGO` en `corex_setup.py` |

Los dos SaaS y el Hub deben usar **bases de datos distintas**.

## Pasar un usuario a desarrollador
Admin → Usuarios → marcar *Es staff* y agregarlo al grupo **Desarrolladores** (la migración lo crea).
