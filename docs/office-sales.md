# Ventas por vendedor

En Operación diaria, abrí Ventas y elegí **Resumen de ventas de hoy**.
Registrá cada combinación de punto de venta y vendedor una vez. Al abrir el
detalle, copiá la clave del box para el sistema que envía los eventos.

El emisor debe usar el endpoint firmado existente
`POST /api/oficina/interno/eventos` con el dueño correspondiente en
`owner_id` y la clave del box en `room_key`. Enviá un evento `venta`
por cierre, con `summary` e importe entero en `amount`. Usá la misma unidad
monetaria en todos los puntos. El tablero suma los valores tal como llegan.
Una venta sin importe cuenta como cierre y se indica en el resumen.

El total incluye todas las ventas del dueño desde medianoche en la zona
horaria del navegador. Las que no coinciden con un box figuran sin vendedor.
La auditoría individual muestra todos los eventos recibidos para esa clave
durante el día, incluidos pedidos y cobros. El modo demostración usa datos
locales de ejemplo.
