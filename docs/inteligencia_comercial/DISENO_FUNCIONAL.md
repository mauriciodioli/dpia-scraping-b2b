# DPIA — Diseño de inteligencia comercial

**Versión:** 0.1 · 11/12/2026  
**Estado:** base de análisis funcional y UML; no constituye una especificación aprobada.

## 1. Objetivo y alcance

Gestionar recursos, composición de productos, proveedores, costos, rentabilidad, historial y cotizaciones futuras desde un mismo servicio comercial, accesible por el propietario del negocio y Agents. Mantener el aislamiento por `publicacion_id`, la trazabilidad y el control del propietario sobre los precios publicados.

## 2. Estado actual

Las seis tablas comerciales y sus modelos SQLAlchemy existen. Según las pruebas informadas, se sincronizaron localmente las claves compuestas y el servicio de inserción; se verificaron costos recursivos mediante SQL, aislamiento, restricciones de eliminación, proveedor preferido y detección de ciclos mediante el servicio. La prueba concurrente sigue pendiente. El motor de costos Python y las cotizaciones son diseños pendientes de implementación.

Archivos relevantes:
- `src/models/publicaciones/inteligencia_comercial.py`
- `src/models/publicaciones/micrositio_catalogo.py`
- `src/services/inteligencia_comercial.py`
- `migrations/003_inteligencia_comercial.sql`

Métodos existentes: `agregar_registro_comercial()` y `_validar_componente()`; reutilizarlos. La migración con `CREATE TABLE IF NOT EXISTS` no actualiza tablas existentes y requiere previamente `uq_mce_publicacion_id`.

## 3. UML de clases del modelo existente

```mermaid
classDiagram
class Publicacion {
  id
  user_id
}
class CatalogoElemento {
  id
  publicacion_id
  precio
  precio_promocional
  moneda
}
class RecursoComercial {
  id
  publicacion_id
  tipo
  unidad_medida
  costo_interno
  moneda_costo_interno
  activo
}
class ProductoRecurso {
  publicacion_id
  catalogo_elemento_id
  recurso_id
  cantidad
  porcentaje_merma
  activo
}
class ProductoComponente {
  publicacion_id
  catalogo_elemento_id
  componente_id
  cantidad
  activo
}
class RecursoProveedor {
  recurso_id
  comercio_id
  precio_actual
  moneda
  cantidad_minima
  plazo_entrega_dias
  proveedor_preferido
  activo
}
class RecursoPrecioHistorial {
  precio_anterior
  precio_nuevo
  moneda
  clave_idempotencia
}
class ProductoCostoHistorial {
  costo_anterior
  costo_nuevo
  precio_venta
  precio_venta_sugerido
  detalle_calculo
  clave_idempotencia
}
class Auto_comercios
Publicacion "1" --> "0..*" CatalogoElemento
Publicacion "1" --> "0..*" RecursoComercial
CatalogoElemento "1" --> "0..*" ProductoRecurso
RecursoComercial "1" --> "0..*" ProductoRecurso
CatalogoElemento "1" --> "0..*" ProductoComponente : producto
CatalogoElemento "1" --> "0..*" ProductoComponente : componente
RecursoComercial "1" --> "0..*" RecursoProveedor
Auto_comercios "1" --> "0..*" RecursoProveedor
RecursoProveedor "1" --> "0..*" RecursoPrecioHistorial
CatalogoElemento "1" --> "0..*" ProductoCostoHistorial
```

## 4. Casos de uso

```mermaid
flowchart LR
 U[Propietario] --> R([Gestionar recursos y productos])
 U --> P([Gestionar proveedores])
 U --> C([Calcular costos y márgenes])
 U --> Q([Crear cotización futura])
 U --> E([Simular escenarios])
 U --> V([Programar revisión y recalcular])
 U --> A([Aprobar y emitir cotización])
 U --> H([Consultar historial])
 AG[Agents] --> C
 AG --> Q
 AG --> E
 AG --> V
 AG --> H
 AG --> I([Investigar precios y disponibilidad])
 AG --> S([Sugerir precios de venta])
```

Agents investiga y recomienda; la aprobación y emisión quedan inicialmente a cargo del propietario, salvo autorización expresa. No modificar automáticamente el precio publicado.

## 5. Motor de costos

```mermaid
flowchart TD
 A([Inicio]) --> B[Validar usuario y negocio]
 B --> C[Obtener recursos y componentes]
 C --> D[Resolver costos unitarios efectivos]
 D --> E{Costos completos y monedas compatibles?}
 E -- No --> F[Informar costo incompleto]
 E -- Sí --> G[Aplicar cantidades y mermas]
 G --> H[Calcular componentes recursivamente]
 H --> I[Sumar costo total]
 I --> J[Calcular rentabilidad]
 J --> K[Devolver resultado y detalle]
```

Contrato propuesto: `calcular_costo_producto(session, usuario_id: int, catalogo_elemento_id: int) -> ResultadoCosto`. Operación de consulta, sin persistencia automática. Usar `Decimal`.

Costo de recurso = cantidad × costo unitario / (1 − merma/100). Costo de producto = suma de recursos directos y cantidades de componentes multiplicadas por sus costos recursivos. Margen = (venta − costo)/venta; si venta es cero, margen indefinido. Precio sugerido = costo / (1 − margen objetivo), con margen inferior al 100 %.

Ejemplo validado con datos ficticios: caja de seis empanadas, recursos directos 8 MXN, componentes 85,90 MXN, costo total 93,90 MXN, venta 240 MXN, ganancia bruta 146,10 MXN, margen 60,88 %.

### Reglas propuestas, pendientes de aprobación

- Fuente de costo: proveedor preferido activo con precio válido, alternativamente costo interno. Otras opciones: costo interno exclusivo, proveedor más económico o política configurable por recurso.
- Costo faltante: informar incompletitud, nunca asumir cero.
- Monedas distintas: no sumar sin conversión explícita.
- Recursos y relaciones desactivados: definir exclusión y tratamiento de composiciones incompletas.
- Cambios de proveedor o precio efectivo: recalcular productos afectados y sus ascendientes.
- Conservar historial e idempotencia; no alterar precios publicados automáticamente.
- Definir política de baja lógica y conservación histórica.

## 6. Cambio de precio de proveedor

```mermaid
sequenceDiagram
 participant A as Agents o usuario
 participant S as Servicio comercial
 participant DB as MySQL
 participant M as Motor de costos
 A->>S: Informar nuevo precio
 S->>DB: Validar autorización y bloquear
 S->>DB: Consultar precio vigente
 S->>DB: Registrar variación y actualizar proveedor
 S->>M: Recalcular productos afectados
 M->>DB: Consultar composición
 M-->>S: Costos y sugerencias
 S->>DB: Persistir historial
 S-->>A: Resultado
```

Ejemplo: harina de 25 a 28 MXN/kg, consumo 0,080 kg por empanada. Incremento unitario 0,24 MXN; caja de seis aumenta 1,44 MXN, de 93,90 a 95,34 MXN. Precio publicado permanece en 240 MXN; sugerencia para conservar margen original: 243,68 MXN.

## 7. Cotizaciones futuras

Una cotización representa una operación comercial potencial, no el costo vigente. Usuario y Agents pueden crear, analizar, simular, recalcular y programar revisiones.

| Tipo | Objetivo |
|---|---|
| Venta | Presupuestar productos o servicios para un cliente |
| Compra | Estimar adquisiciones de recursos a proveedores |
| Proyecto | Estimar materiales, componentes, mano de obra, servicios y rentabilidad de un trabajo futuro |

### UML conceptual de clases

```mermaid
classDiagram
class Publicacion
class Cotizacion {
  id
  publicacion_id
  tipo
  origen
  estado
  moneda
  fecha_objetivo
  fecha_vencimiento
  agents_execution_id
}
class CotizacionVersion {
  numero_version
  costo_estimado
  precio_cotizado
  margen_estimado
  fecha_calculo
}
class CotizacionDetalle {
  cantidad
  costo_unitario
  precio_unitario
  subtotal
  origen_del_costo
}
class CotizacionEscenario {
  nombre
  variacion_costos
  margen_objetivo
  costo_proyectado
  precio_proyectado
}
class CatalogoElemento
class RecursoComercial
class RecursoProveedor
Publicacion "1" --> "0..*" Cotizacion
Cotizacion "1" *-- "1..*" CotizacionVersion
CotizacionVersion "1" *-- "0..*" CotizacionDetalle
CotizacionVersion "1" *-- "0..*" CotizacionEscenario
CotizacionDetalle --> "0..1" CatalogoElemento
CotizacionDetalle --> "0..1" RecursoComercial
CotizacionDetalle --> "0..1" RecursoProveedor
```

Las cuatro clases son propuestas, no tablas confirmadas. Auditar previamente presupuestos, pedidos y cotizaciones existentes en bot421. Conservar versiones y condiciones económicas originales al recalcular.

### Estados propuestos

```mermaid
stateDiagram-v2
 [*] --> Borrador
 Borrador --> EnAnalisis
 EnAnalisis --> PendienteAprobacion
 EnAnalisis --> Borrador: Datos insuficientes
 PendienteAprobacion --> EnAnalisis: Recalcular
 PendienteAprobacion --> Aprobada
 Aprobada --> Emitida
 Emitida --> Aceptada
 Emitida --> Rechazada
 Emitida --> Vencida
 Borrador --> Cancelada
 PendienteAprobacion --> Cancelada
 Aceptada --> [*]
 Rechazada --> [*]
 Vencida --> [*]
 Cancelada --> [*]
```

### Secuencia de cotización asistida

```mermaid
sequenceDiagram
 actor U as Usuario
 participant A as Agents
 participant S as Servicio comercial
 participant P as Proveedores externos
 participant DB as MySQL
 U->>A: Solicitar cotización futura
 A->>S: Obtener composición y costos
 S->>DB: Consultar recursos e historial
 DB-->>S: Datos comerciales
 S-->>A: Costos actuales
 A->>P: Investigar precios y disponibilidad
 P-->>A: Información disponible
 A->>S: Solicitar simulación futura
 S->>S: Calcular escenarios y márgenes
 S->>DB: Guardar versión
 S-->>A: Resultado económico
 A-->>U: Presentar cotización
 U->>S: Aprobar cotización
 S->>DB: Registrar aprobación
```

### Ejemplo de simulación

1.000 empanadas para dentro de tres meses, costo actual 17,05 MXN, incremento hipotético del 10 %, margen objetivo del 55 %. Costo proyectado unitario 18,755 MXN; costo total 18.755 MXN; precio unitario teórico 41,677777... MXN; cotización teórica total 41.677,78 MXN antes de definir la política de redondeo por unidad. Ganancia bruta teórica 22.922,78 MXN. La variación es una hipótesis, no una predicción de mercado. Agents puede programar revisiones y advertir cambios antes del vencimiento.

## 8. Arquitectura funcional

```mermaid
flowchart TD
 U[Usuario] --> S[Servicio de inteligencia comercial]
 A[Agents] --> S
 S --> R[Recursos]
 S --> P[Proveedores]
 S --> C[Composición]
 S --> M[Motor de costos]
 S --> H[Historial comercial]
 S --> Q[Cotizaciones futuras]
 R & P & C & M & H & Q --> DB[(MySQL)]
```

## 9. Métodos candidatos y orden de implementación

| Método propuesto | Responsabilidad |
|---|---|
| `obtener_recursos_comerciales()` | Consultar recursos del negocio |
| `actualizar_recurso_comercial()` | Modificar recursos |
| `obtener_composicion_producto()` | Consultar recursos y componentes |
| `obtener_proveedores_recurso()` | Consultar proveedores |
| `cambiar_proveedor_preferido()` | Cambio transaccional |
| `calcular_costo_producto()` | Cálculo directo y recursivo |
| `calcular_rentabilidad_producto()` | Ganancia y margen |
| `actualizar_precio_proveedor()` | Precio e historial |
| `recalcular_productos_afectados()` | Propagación de costos |

Definir posteriormente contratos de creación, versionado, simulación, revisión, aprobación y emisión de cotizaciones, después de auditar los métodos existentes. Los nombres anteriores son candidatos, no métodos confirmados.

## 10. Decisiones y validaciones pendientes

- Aprobar política de costo efectivo, moneda, redondeo, mermas y costos incompletos.
- Definir horizonte temporal, fuentes, supuestos, impuestos, descuentos, condiciones de entrega y vigencia de cotizaciones.
- Definir permisos de Agents y autorización de operaciones comerciales.
- Definir versionado, estados y conservación histórica.
- Auditar modelos y métodos existentes de presupuestos para evitar duplicaciones.
- Completar prueba concurrente y pruebas automatizadas del backend.
- Integrar editor de micrositios y Agents después de validar los servicios.

Trabajar localmente con la base de pruebas; no ejecutar migraciones, commits, push, PR ni despliegues sin autorización. Este documento consolida el diseño discutido; no modifica código ni esquema.