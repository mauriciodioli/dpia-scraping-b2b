"""Reglas de sesiones de base de datos (incidente MySQL 1040 «Too many connections»).

1) Prohibido llamar .commit() o .rollback() fuera de utils/db_session.py (gestor autorizado).
   Se verifica con AST en todo el repositorio: no hay excepciones.
2) Prohibido usar db.session, db.engine o Modelo.query, o abrir conexiones propias, fuera del gestor.
3) El gestor anidado, el rollback ante error y la liberación de conexiones.
"""
import ast
import pathlib
import threading

import pytest
from flask import Flask
from sqlalchemy import text

from utils.db import db
from utils.db_session import get_db_session

ROOT = pathlib.Path(__file__).resolve().parents[2]
MANAGER = ROOT / 'src' / 'utils' / 'db_session.py'
FORBIDDEN = {'commit', 'rollback'}


def _python_files():
    skip = {'.git', 'venv', '.venv', 'node_modules', '__pycache__'}
    for path in ROOT.rglob('*.py'):
        if not skip.intersection(path.parts):
            yield path


def test_no_hay_commit_ni_rollback_fuera_del_gestor_autorizado():
    violations = []
    for path in _python_files():
        if path.resolve() == MANAGER.resolve():
            continue
        tree = ast.parse(path.read_text(encoding='utf-8'), filename=str(path))
        for node in ast.walk(tree):
            if (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
                    and node.func.attr in FORBIDDEN):
                violations.append(f'{path.relative_to(ROOT)}:{node.lineno} .{node.func.attr}()')
    assert not violations, 'Usar get_db_session() en vez de:\n' + '\n'.join(violations)


def test_no_hay_acceso_a_la_base_fuera_del_gestor_autorizado():
    """El código de la aplicación usa la sesión que entrega get_db_session(); nunca db.session, db.engine ni Modelo.query."""
    models, trees = set(), {}
    for path in (ROOT / 'src').rglob('*.py'):
        if 'tests' in path.parts or '__pycache__' in path.parts or path.resolve() == MANAGER.resolve():
            continue
        trees[path] = ast.parse(path.read_text(encoding='utf-8'), filename=str(path))
        models |= {n.name for n in ast.walk(trees[path]) if isinstance(n, ast.ClassDef)
                   and any(isinstance(b, ast.Attribute) and b.attr == 'Model' for b in n.bases)}
    violations = []
    for path, tree in trees.items():
        for node in ast.walk(tree):
            what = None
            if isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name):
                if node.value.id == 'db' and node.attr in {'session', 'engine', 'engines', 'create_all', 'drop_all'}:
                    what = 'db.' + node.attr
                elif node.attr == 'query' and node.value.id in models:
                    what = node.value.id + '.query'
            elif isinstance(node, ast.Call):
                name = getattr(node.func, 'id', getattr(node.func, 'attr', ''))
                if name in {'create_engine', 'sessionmaker', 'scoped_session', 'raw_connection'}:
                    what = name + '()'
            if what:
                violations.append(f'{path.relative_to(ROOT)}:{node.lineno} {what}')
    assert not violations, 'Usar get_db_session() en vez de:\n' + '\n'.join(violations)


def test_el_gestor_es_el_unico_que_confirma_y_revierte():
    tree = ast.parse(MANAGER.read_text(encoding='utf-8'))
    calls = [n.func.attr for n in ast.walk(tree) if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute)]
    assert 'commit' in calls and 'rollback' in calls


@pytest.fixture()
def app(tmp_path):
    app = Flask(__name__)
    app.config.update(TESTING=True, SQLALCHEMY_DATABASE_URI='sqlite:///' + str(tmp_path / 'sessions.sqlite'))
    db.init_app(app)
    with app.app_context():
        with get_db_session() as session:
            session.execute(text('CREATE TABLE IF NOT EXISTS prueba (id INTEGER PRIMARY KEY, valor TEXT)'))
        yield app
        db.session.remove()
        db.engine.dispose()


def _rows(session):
    return session.execute(text('SELECT valor FROM prueba ORDER BY id')).scalars().all()


def test_bloque_exitoso_confirma(app):
    with get_db_session() as session:
        session.execute(text("INSERT INTO prueba (valor) VALUES ('ok')"))
    with get_db_session() as session:
        assert _rows(session) == ['ok']


def test_error_revierte_y_se_propaga(app):
    with pytest.raises(RuntimeError):
        with get_db_session() as session:
            session.execute(text("INSERT INTO prueba (valor) VALUES ('parcial')"))
            raise RuntimeError('falla a mitad de la operación')
    with get_db_session() as session:
        assert _rows(session) == []


def test_bloque_anidado_no_confirma_ni_cierra_la_transaccion_externa(app):
    with get_db_session() as outer:
        outer.execute(text("INSERT INTO prueba (valor) VALUES ('externo')"))
        with get_db_session() as inner:
            inner.execute(text("INSERT INTO prueba (valor) VALUES ('interno')"))
        # El bloque interno no cerró la sesión: el externo sigue viendo sus propias escrituras.
        assert _rows(outer) == ['externo', 'interno']
    with get_db_session() as session:
        assert _rows(session) == ['externo', 'interno']


def test_error_en_bloque_anidado_revierte_todo(app):
    with pytest.raises(RuntimeError):
        with get_db_session() as outer:
            outer.execute(text("INSERT INTO prueba (valor) VALUES ('a')"))
            with get_db_session() as inner:
                inner.execute(text("INSERT INTO prueba (valor) VALUES ('b')"))
                raise RuntimeError('falla interna')
    with get_db_session() as session:
        assert _rows(session) == []


def test_las_conexiones_se_devuelven_al_pool_tras_solicitudes_repetidas(app):
    for _ in range(50):
        with get_db_session() as session:
            _rows(session)
    assert db.engine.pool.checkedout() == 0


def test_las_conexiones_se_devuelven_tras_errores_repetidos(app):
    for _ in range(30):
        with pytest.raises(RuntimeError):
            with get_db_session() as session:
                session.execute(text('SELECT 1'))
                raise RuntimeError('boom')
    assert db.engine.pool.checkedout() == 0


def test_concurrencia_no_deja_conexiones_abiertas(app):
    errors = []

    def worker():
        try:
            with app.app_context():
                for _ in range(20):
                    with get_db_session() as session:
                        _rows(session)
                db.session.remove()
        except Exception as exc:  # pragma: no cover - reported below
            errors.append(exc)

    threads = [threading.Thread(target=worker) for _ in range(6)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert not errors
    assert db.engine.pool.checkedout() == 0
