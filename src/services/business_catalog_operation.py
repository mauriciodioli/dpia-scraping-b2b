"""Expose catalog prerequisites without inventing products or publishing partial data."""
def project_business_catalog(business):
    operations = business.setdefault('operations', {})
    dependencies = [8, 10, 15, 16, 34]
    waiting = [key for key in dependencies if
               (operations.get(str(key)) or {}).get('state') not in ('COMPLETED', 'DELIVERED')]
    entry = {'dependencies': dependencies, 'waiting_for': waiting}
    operations['11'] = entry
    if waiting:
        entry.update(state='WAITING_DEPENDENCY', error='business_dependencies_pending',
                     text='Faltan resultados de las operaciones: ' + ', '.join(map(str, waiting)))
        return
    content = operations['34'].get('content') or {}
    publication = operations['10'].get('publication') or {}
    offers = content.get('offers')
    entry.update(state='PENDING_INTEGRATION', error='business_catalog_contract_pending',
                 text='Los resultados anteriores están disponibles. Falta confirmar el contrato de elementos del catálogo.',
                 catalog_source={'publication_id': publication.get('publication_id'),
                                 'offers': offers if isinstance(offers, list) else [],
                                 'currency': content.get('currency')})
