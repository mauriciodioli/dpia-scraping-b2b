"""Read-only catalog request preview. No generation or persistence on GET."""
def project_business_catalog(business):
    operations = business.setdefault('operations', {})
    dependencies = [8, 10, 15, 16, 34]
    sources = {str(key): operations.get(str(key)) or {} for key in dependencies}
    waiting = [key for key in dependencies if sources[str(key)].get('state') not in ('COMPLETED', 'DELIVERED')]
    entry = {'dependencies': dependencies, 'waiting_for': waiting, 'can_continue': False}
    operations['11'] = entry
    if waiting:
        entry.update(state='WAITING_DEPENDENCY', error='business_dependencies_pending')
        return
    entry.update(state='PENDING_INTEGRATION', error='business_catalog_contract_pending',
                 request_preview={
                     'operation_id': 11,
                     'sources': {key: {field: value for field, value in source.items()
                                       if field in ('text', 'content', 'publication', 'result_id')}
                                 for key, source in sources.items()},
                     'instructions': 'Crear un listado de los productos y servicios existentes, con nombre, categoría, descripción breve, precio de venta y moneda respaldados por los resultados anteriores. Generar una imagen específica y correcta por producto. No inventar productos ni precios. Identificar datos faltantes y devolver JSON estructurado.',
                 })
