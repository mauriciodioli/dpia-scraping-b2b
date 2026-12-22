# Oficina: operación diaria por negocio

El navegador solo habla con B2B. B2B consulta a cada servicio desde el servidor, con el `owner_id` de la sesión.

| Sala | DPIA Business | Bot421 |
|---|---|---|
| Gerencia | Rentabilidad vigente, alertas, proyección, actividad | Pedidos y cobros |
| Compras | Recursos, proveedores, precios, composición, alertas | |
| Ventas | Catálogo | Pedidos, entregas y cobros |
| Presupuestos | Presupuestos guardados (proyecciones) | |
| Diseño | | Diseño, imágenes y videos |
| Marketing | | Publicación, promociones y contenidos |
| Recepción | | Consultas, conversaciones, contactos y canales |

`GET /api/oficina/negocios/<publicacion_id>/salas/<sala>` (o `resumen`) devuelve `fuentes`, con `estado` `disponible`, `vacio` o `error` por servicio. Si uno no responde, el otro se muestra igual. Si fallan todos responde 503.

La autorización no es parcial. En cada sala se pregunta a los dos servicios, aunque uno no aporte datos. Si cualquiera contesta 403 o 404, la respuesta es ese código, sin datos ni nombres de fuentes, y el navegador borra lo que mostraba de ese negocio.

| Business | Bot421 | Resultado |
|---|---|---|
| 200 | 200 | Datos de ambos |
| 200 | caído | Datos de Business y «No disponible» para Bot421 |
| 200 | 403 o 404 | 403 o 404, sin datos |
| caído | 403 o 404 | 403 o 404, sin datos |
| caído | caído | 503 |

El orden inverso se comporta igual. Un servicio caído no autoriza ni rechaza.

## Contratos

- Business: sección «Contrato interno Business → B2B» de `BUSINESS.md` en `dpia-business`. Versión `b2b.v1`.
- Bot421: `GET /api/internal/b2b/v1/negocios/<publicacion_id>/<area>?owner_id=`, con áreas `acceso` (solo autorización), `resumen`, `ventas`, `diseno`, `marketing` y `recepcion`. Versión `bot421-b2b.v1`. Firma HMAC-SHA256 de `GET`, ruta con consulta, `X-DPIA-Timestamp`, `X-DPIA-Request-ID` y cuerpo vacío, separados por saltos de línea.

B2B descarta toda respuesta cuyo contrato, `owner_id` o `publicacion_id` no sea el pedido.

## Configuración de B2B

- `BUSINESS_INTERNAL_URL=https://business.dpia.site`. Business corre en otro servidor y su puerto solo escucha en `127.0.0.1`, así que no sirve una dirección `http://` interna.
- `DPIA_BUSINESS_HMAC_SECRET`: mínimo 32 bytes, idéntico al de Business.
- `DPIA_BOT421_B2B_HMAC_SECRET`: el que ya comparten B2B y Bot421.
- `BOT421_INTERNAL_URL`: opcional, por defecto `https://dpia.site`.

Business necesita además `REDIS_HOST` accesible: lo usa para rechazar solicitudes repetidas y, sin él, responde 503.

## Diagnóstico

```
docker exec ms202611sb2b python diagnostico_canales.py ID_USUARIO PUBLICACION_ID
```

| Código | Causa |
|---|---|
| `url_sin_configurar`, `url_no_permitida` | Falta la dirección, o no es `https` |
| `secreto_sin_configurar` | Falta el secreto o tiene menos de 32 bytes |
| `http_401` | Los secretos no coinciden o el reloj está desfasado más de 5 minutos (1 minuto en Bot421) |
| `http_503` | El otro servicio no tiene su secreto o Redis: ver su log |
| `tiempo_agotado`, `sin_conexion` | El otro servicio no responde |

## Oficina de cada negocio

Un negocio sin oficina guardada recibe una propuesta de siete salas (`saved: false`) que solo se guarda si el usuario lo pide. Las oficinas con `publicacion_id = 0` se conservan y nunca se usan como reemplazo.
