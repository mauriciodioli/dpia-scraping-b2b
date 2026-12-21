"""PR D: aislar la oficina por publicacion_id. Previsualiza por defecto; no escribe sin --apply.

    OFFICE_DATABASE_URL=... python scripts/office_publicacion_migration.py                 # preview (solo lectura)
    OFFICE_DATABASE_URL=... python scripts/office_publicacion_migration.py --apply --backup /ruta/nueva.json
    OFFICE_DATABASE_URL=... python scripts/office_publicacion_migration.py --revert --apply --backup /ruta/nueva.json

La URL se toma del entorno; el script no carga la configuración de la app ni credenciales del repo.
"""
import argparse
import json
import os
import sys
from pathlib import Path

from flask import Flask
from sqlalchemy import inspect

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
from services import office_publicacion_migration as mig  # noqa: E402
from utils.db import db  # noqa: E402
from utils.db_session import get_db_session  # noqa: E402


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--url-env', default='OFFICE_DATABASE_URL')
    parser.add_argument('--apply', action='store_true')
    parser.add_argument('--revert', action='store_true')
    parser.add_argument('--backup', help='Ruta de un archivo JSON nuevo; obligatoria con --apply')
    args = parser.parse_args()

    url = os.environ.get(args.url_env)
    if not url:
        parser.error(f'Definí {args.url_env} explícitamente; no se intenta ninguna conexión.')
    if args.apply and not args.backup:
        parser.error('--apply requiere --backup (archivo nuevo).')
    app = Flask(__name__)
    app.config.update(SQLALCHEMY_DATABASE_URI=url)
    db.init_app(app)
    with app.app_context():
        with get_db_session() as session:
            conn = session.connection()
            if conn.dialect.name != 'mysql':
                parser.error('Esta migración está escrita para MySQL.')
            if args.revert:
                mig.revert_preflight(conn)
                plan = mig.revert_statements()
                state = {'mode': 'revert', 'preflight': 'ok'}
            else:
                state = {'mode': 'apply', 'preflight': mig.preflight(conn)}
                plan = mig.apply_statements(state['preflight']['old_unique'])
            print(json.dumps({**state, 'statements': plan}, ensure_ascii=False, indent=2, default=str))
            if not args.apply:
                print('Preview: no se modificó nada.')
                return
            counts = mig.backup(conn, args.backup)
            print(json.dumps({'backup': args.backup, 'rows': counts}, ensure_ascii=False))
        # Cada sentencia DDL de MySQL confirma implícitamente; el gestor cierra la sesión al salir.
        with get_db_session() as session:
            conn = session.connection()
            for statement in plan:
                conn.exec_driver_sql(statement)
            insp = inspect(conn)
            print('Post-check:', {t: sorted(c['name'] for c in insp.get_columns(t) if c['name'] == 'publicacion_id')
                                  for t in mig.TABLES})


if __name__ == '__main__':
    main()
