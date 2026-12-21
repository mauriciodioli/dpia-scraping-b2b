"""Preview v1 missing names; --apply is an explicit manual opt-in after review.

Uses a supplied SQLAlchemy URL. Never imports app/config or loads credentials.
Default mode rolls back. All writes change nombre only, inside one transaction.
"""
import argparse
import json
import sys
from pathlib import Path
from sqlalchemy import MetaData, Table
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
from services.task_name_backfill import migrate_v1_names


class _PreviewRollback(Exception):
    """Vista previa: se lanza dentro de get_db_session(); el gestor revierte y no escribe nada."""


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--url-env', default='TASK_NAMES_DATABASE_URL', help='Environment variable holding SQLAlchemy URL')
    parser.add_argument('--apply', action='store_true', help='Commit name-only changes after review')
    args = parser.parse_args()
    import os
    url = os.environ.get(args.url_env)
    if not url:
        parser.error('Set the database URL environment variable explicitly; no connection attempted.')
    from flask import Flask
    from utils.db import db
    from utils.db_session import get_db_session
    # Una app mínima ligada solo a la URL indicada: el gestor autorizado administra la transacción.
    app = Flask(__name__)
    app.config.update(SQLALCHEMY_DATABASE_URI=url, SQLALCHEMY_TRACK_MODIFICATIONS=False)
    db.init_app(app)
    try:
        with app.app_context():
            changes = None
            try:
                with get_db_session() as session:
                    conn = session.connection()
                    metadata = MetaData()
                    tasks = Table('agente_tareas', metadata, autoload_with=conn, resolve_fks=False)
                    agents = Table('agentes', metadata, autoload_with=conn, resolve_fks=False)
                    changes = migrate_v1_names(conn, tasks, agents)
                    if not args.apply:
                        raise _PreviewRollback()
            except _PreviewRollback:
                pass
            print(json.dumps({'mode': 'apply' if args.apply else 'preview', 'changes': changes},
                             ensure_ascii=False, indent=2))
    finally:
        db.engine.dispose()

if __name__ == '__main__':
    main()
