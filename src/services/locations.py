"""Read cities and postal IDs from the existing codigo_postal table."""
from sqlalchemy import text
from utils.db import db
from utils.db_session import get_db_session
import unicodedata


def city_key(value):
    """Match saved UI names such as Poznań against legacy 'poznan' rows."""
    decomposed = unicodedata.normalize('NFKD', value)
    return ' '.join(''.join(c for c in decomposed if not unicodedata.combining(c)).casefold().split())


def cities_for_country(country, *, session=None):
    if session is None:
        with get_db_session() as managed:
            return cities_for_country(country, session=managed)
    rows = session.execute(text("""
            SELECT DISTINCT cp.id, c.nombre AS ciudad
            FROM codigo_postal cp
            JOIN geo_pais p ON p.id = cp.pais_id
            JOIN geo_ciudad_codigo_postal loc
              ON loc.codigo_postal_id = cp.id AND loc.pais_id = p.id
            JOIN geo_ciudad c ON c.id = loc.ciudad_id AND c.pais_id = p.id
            WHERE LOWER(TRIM(p.nombre)) = :country AND c.nombre IS NOT NULL
            ORDER BY ciudad, cp.id
        """), {'country': country.strip().lower()}).all()
    cities = {}
    for row in rows:
        name = row.ciudad.strip()
        if not name:
            continue
        item = cities.setdefault(city_key(name), {'nombre': name, 'codigo_postal_ids': []})
        item['codigo_postal_ids'].append(row.id)
    for item in cities.values():
        item['codigo_postal_ids'] = sorted(set(item['codigo_postal_ids']))
    return sorted(cities.values(), key=lambda item: item['nombre'].casefold())


def postal_ids_for_city(country, city, *, session=None):
    return next((item['codigo_postal_ids'] for item in cities_for_country(country, session=session)
                 if city_key(item['nombre']) == city_key(city)), [])
