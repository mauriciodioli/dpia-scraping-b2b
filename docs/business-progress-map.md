# Preparando tu negocio — mapa de operaciones

B2B recibe y confirma el objetivo de la conversación. Envía el texto completo por el canal PWA firmado y recupera la proyección desde Agents. La confirmación del caso «Crear un negocio de elaboración y venta de empanadas en Córdoba, Argentina» conserva el rubro y la ubicación. Los resultados de la prueba usan proveedores simulados.

**Estados de conexión.** «Resultado» requiere una sección respaldada por una tarea completada y un resultado persistido en Agents. Las estimaciones y borradores se identifican en el menú. «Condicional» requiere evidencia previa, agente activo, presupuesto disponible y una recurrencia autorizada. «Pendiente» significa que existe un proceso relacionado o una capacidad parcial, pero todavía no hay ejecución vinculada.

### Archivos y endpoints

| Clave | Archivo y proceso | Endpoint |
|---|---|---|
| A | Agents `agent_engine/dispatcher.py`, `planner.py`, `execution_manager.py`, `business_progress.py` | `POST /api/agents/v1/internal/pwa-activations` con `start_business` o `business_progress` |
| M | Agents `agent_engine/mcp_runtime.py`, `mcp_catalog.py` y Planner | Canal A. MCP autorizado mediante el catálogo existente |
| S | Agents `agent_engine/provider_handlers.py` y Worker | Canal A. `dpia.amazon.search` usa DPIA Scraper |
| R | Agents `agent_engine/business_progress.py`, `dispatcher.py` y `scheduling.py` | Canal A. Reutiliza `Dispatcher.create_schedule` de `POST /api/agents/v1/agents/<id>/schedules` |
| P | Bot421 `social/media/creaPublicacionesPartes.py`, `social/media/publicaciones.py` | `GET /api/micrositios/mios`, `PATCH /api/publicaciones/<pid>/perfil-micrositio`, editor existente |
| C | Bot421 `social/media/micrositio_catalogo.py` | `GET/POST /api/micrositios/<pid>/catalogo` y `/categorias-catalogo` |
| K | Bot421 `productosComerciales/pedidos/pedidos.py` | `POST /productosComerciales_pedidos_alta_carrito/` |
| H | Agents `agent_engine/video_worker.py` y Bot421 `social/media/micrositio_video_auth.py` | `POST /api/publicaciones/<pid>/video/auth/generate` |
| N | Bot421 `comunicacion/newsLetter.py` y `comunicacion/scheduled_tasks.py` | `/admin/newsletter/create/` y `/admin/newsletter/planificacion/` |
| T | Bot421 `social/media/publicaciones.py` | `/api/publicaciones/<pid>/consultas` |
| B | B2B `routes/intent_routes.py`, `services/business_progress.py`, `static/intent-chat-gate.js` | `GET/POST /api/consultas/negocio/progreso` |

### Las 33 operaciones

| # | Etapa y operación | Proceso / endpoint | Conexión | Funcionalidad faltante |
|---:|---|---|---|---|
| 1 | Investigación · Interpretar objetivo | A · Dispatcher y Planner | Plan real | — |
| 2 | Investigación · Mercado, demanda y tendencias | M + A | Resultado | Depende de fuentes autorizadas |
| 3 | Investigación · Competidores, precios y promociones | M + A | Resultado | Depende de evidencia local |
| 4 | Investigación · Reputación y necesidades insatisfechas | M + A | Resultado | Sin publicación de reseñas |
| 5 | Investigación · Inversión, viabilidad y riesgos | A · Análisis | Resultado estimado | Validación comercial del propietario |
| 6 | Investigación · Legal y habilitaciones | M + A | Resultado documental | Trámite y verificación oficial |
| 7 | Creación · Proveedores, productos e insumos | M/S + A | Resultado | Alta de proveedores pendiente |
| 8 | Creación · Productos y categorías | A; C para aplicar | Resultado preliminar | Alta automática en catálogo |
| 9 | Creación · Identidad y posicionamiento | A; P para aplicar | Borrador | Publicación de identidad |
| 10 | Creación · Micrositio | P | Pendiente | Confirmar y vincular publicación del propietario |
| 11 | Creación · Catálogo, imágenes y descripciones | A; C para aplicar | B2B recibe y persiste | Agents envía el catálogo validado con `dpia.business.catalog` (`application/vnd.dpia.business-catalog+json`); B2B verifica propietario-micrositio, valida cada elemento contra el contrato de Bot421, deduplica por `idempotency_key` y `(publicacion_id, sku)`, persiste todo o nada en `micrositio_catalogo_elemento` y devuelve `{publication_id, elementos}` con los ids de Bot421. Agents confirma con `catalog_persisted: {publication_id, elementos: [{id, nombre, precio, moneda, imagenes}]}`; sin ese bloque B2B muestra «Sin confirmar» y no cuenta la operación como completada. La operación 11 es automática: el modal encadena solo análisis → imágenes → persistencia sin clic en «Continuar» (una vez por etapa, solo con el pedido completo). |
| 12 | Creación · Carrito | K + C | Pendiente | Habilitación verificada tras publicar catálogo |
| 13 | Inteligencia · Relación producto/insumo/proveedor | M/S como fuentes | Pendiente | Registro operativo de relaciones |
| 14 | Inteligencia · Inversión inicial y capital de trabajo | A | Resultado estimado | Contabilidad real |
| 15 | Inteligencia · Costos unitarios, recetas y stock | A | Estimación; integración pendiente | Stock y recetas operativas |
| 16 | Inteligencia · Precios, márgenes y equilibrio | A | Resultado estimado | Aplicar precios al catálogo |
| 17 | Inteligencia · Flujo de caja | A | Proyección | Datos contables reales |
| 18 | Inteligencia · Presupuestos comerciales y ganancias | A como insumo | Pendiente | Cotización operativa y registro asociado |
| 19 | Inteligencia · Entregas y medios de pago | A; P/K relacionados | Borrador; integración pendiente | Configurar y verificar logística y cobros |
| 20 | Marketing · SEO y posicionamiento local | M + A; P para aplicar | Diagnóstico | Guardar cambios SEO en el micrositio |
| 21 | Marketing · Imágenes para redes | Diseños de Bot421 relacionados | Pendiente | Generación y publicación vinculadas |
| 22 | Marketing · Video promocional HeyGen | H | Pendiente | Publicación, tarea de video y resultado fuente autorizados |
| 23 | Marketing · Campaña publicitaria | A; N como canal relacionado | Borrador; integración pendiente | Activación de campaña, audiencia y permisos |
| 24 | Marketing · Calendario | A; R/N relacionados | Borrador; integración pendiente | Vincular acciones operativas al calendario |
| 25 | Marketing · Clientes potenciales y oportunidades | M + A | Resultado de segmentos | Alta de contactos con consentimiento |
| 26 | Automatización · Actualizar proveedores | R; depende de 7 | Condicional | Recurrencia autorizada y puntos vigentes |
| 27 | Automatización · Costos, precios y disponibilidad | R; depende de 16 | Condicional | Recurrencia autorizada y puntos vigentes |
| 28 | Automatización · Reposición y desperdicios | R como programador | Pendiente | Fuente autorizada de inventario y reglas |
| 29 | Automatización · Campañas y oportunidades | R/N | Pendiente | Campaña activa, métricas y autorización |
| 30 | Crecimiento · Benchmark periódico | R; depende de 3 | Condicional | Recurrencia autorizada y puntos vigentes |
| 31 | Crecimiento · Seguimiento y fidelización | T + N | Pendiente | Flujo de clientes, consentimiento y seguimiento |
| 32 | Crecimiento · Informes de ventas, caja y rentabilidad | R/K relacionados | Pendiente | Fuente contable de ventas/caja enlazada |
| 33 | Crecimiento · Expansión y optimización | M + A | Resultado de recomendaciones | Aplicación operativa fuera del plan |

Las operaciones de investigación comparten un solo trabajo. Agents verifica el propietario para recuperar la programación y excluye operaciones sin evidencia o sin resultado. Las recurrencias reutilizan un horario existente y respetan el bloqueo de ejecución automática si la activación del agente lo impone. Los procesos operativos que necesitan registros y autorizaciones adicionales permanecen pendientes.

