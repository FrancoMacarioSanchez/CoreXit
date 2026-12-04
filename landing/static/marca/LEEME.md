# Referencias gráficas de CoreX para los agentes

Imágenes para armar Reels, Historias y placas de CoreX y sus sistemas. Se complementan con el documento de contexto
(«Videos publicitarios de CoreX: contexto para los Bots»), que dice qué hace cada sistema y cómo hablar.

Todas las imágenes están publicadas en el Hub. Para usar una, armá la URL así:

```
https://corexit.tech/static/marca/<carpeta>/<archivo>
```

Ejemplo: `https://corexit.tech/static/marca/plantillas/reel-entrenar-cierre.png`

`hoja-de-referencia.png` muestra todo junto de un vistazo.

## Sistemas, colores y links

| Clave | Sistema | Color principal | Secundarios | Link para el cierre |
|---|---|---|---|---|
| `corex` | CoreX (marca) | #8B5CF6 | #6366F1, #06B6D4 | corexit.tech |
| `facturar` | FacturAR | #06B6D4 | #6366F1, #0EA5E9 | corexit.tech/facturar |
| `gestionar` | GestionAR | #6366F1 | #A855F7, #EC4899 | corexit.tech/gestionar |
| `nexoretail` | Nexo Retail | #F59E0B | #EA580C, #D97706 | corexit.tech/nexoretail |
| `entrenar` | EntrenAR | #FF5A1F | #FB923C, #84CC16 | corexit.tech/entrenar |
| `rumbo` | Rumbo | #3563FF | #0F1F4B, #FFC233, #14B88F, #FF5A67 | enrumbo.com.ar |

## Carpetas

### logos/ (PNG con fondo transparente)

- `isotipo-<clave>.png`: el isotipo de CoreX en el color de cada sistema. Plano, para fondos claros u oscuros.
- `isotipo-<clave>-relieve.png`: la misma versión con relieve plano (luz arriba, sombra abajo). Es la versión
  preferida para cierres y placas sobre fondo oscuro. No le agregues efectos 3D.
- `isotipo-blanco.png` e `isotipo-negro.png`: versiones de un solo color.
- `logotipo-corex-blanco.png`, `-negro.png` y `-violeta.png`: la palabra COREX.
- `rumbo-icono.svg` y `rumbo-icono-512.png`: el ícono propio de Rumbo (pin amarillo sobre azul). Para Rumbo usá
  este ícono, no el isotipo de CoreX.

No deformes, no rotes ni recolorees los logos con colores que no sean los de la tabla.

### paletas/

`paleta-<clave>.png`: colores con su código, tipografía, lema y link de cada sistema.

### pantallas/ (capturas reales de las landings, JPG)

Nombre: `<clave>-<compu|celu>-<oscuro|claro>-<n>-<sección>.jpg`.

- `compu`: 1440×900. `celu`: 780×1688 (celular a 2x).
- Cada landing tiene modo oscuro y claro. En Reels quedan mejor las oscuras; las claras sirven para contraste.
- Secciones por sistema:
  - CoreX: portada, ecosistema (los sistemas), portal (el portal del cliente), a medida.
  - FacturAR: portada, funciones, monotributo (control del tope), pasos.
  - GestionAR: portada, funciones, tu comercio (dirección propia), pasos.
  - Nexo Retail: portada (pared con ladrillos), obra (previsualizador), funciones, ecosistema.
  - EntrenAR: portada (app con la rutina), funciones, app (la app del alumno), pasos.
  - Rumbo: portada, el chat (el problema), un día de viaje, probalo (tarjeta de embarque, votación y gastos),
    funciones. Rumbo solo tiene modo claro.
- Los números que aparecen en las pantallas son de ejemplo: no los presentes como datos reales.
- Podés recortar, hacer zoom o meter las capturas dentro de un celular o una laptop. No cambies los textos de las pantallas.

### plantillas/ (1080×1920, para Reels e Historias)

- `reel-<clave>-fondo.png`: fondo de marca vacío, oscuro con brillos del color del sistema. Para poner texto o pantallas encima.
- `reel-<clave>-guia-zonas-seguras.png`: **solo de referencia, no se publica.** Marca en rojo los 250 px de arriba y
  los 400 px de abajo que tapa Instagram, y en naranja la columna de botones de la derecha.
- `reel-<clave>-cierre.png`: placa final lista (logo, nombre, lema, link y «un producto de CoreX»). Usala en los
  últimos 2 a 3 segundos.

## Reglas rápidas

1. Un sistema por pieza: logo, colores y capturas del mismo sistema. No mezcles colores de dos sistemas.
2. Texto siempre dentro de la zona segura, grande y con contraste alto.
3. Tipografía: Space Grotesk o Inter Bold en títulos e Inter en texto. En Rumbo, Bricolage Grotesque e Instrument Sans.
4. Nada de precios dibujados en las imágenes: si hacen falta, se consultan en la API de planes (ver el documento de contexto).
5. No están en estas carpetas, y no hay que inventarlos: fotos de clientes, testimonios ni logos de otras empresas
   (salvo ARCA y Mercado Pago cuando se habla de la integración).
