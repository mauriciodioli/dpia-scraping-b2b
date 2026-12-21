# src/utils/db_session.py
"""Gestor autorizado de sesiones de base de datos. Es el único lugar que confirma (commit),
revierte (rollback), cierra la sesión y limpia el scoped_session.

Reglas:
- Fuera de este módulo no puede haber .commit() ni .rollback() (lo verifica tests/test_db_session_rules.py).
- Anidado: si ya hay una transacción abierta en el mismo hilo, el bloque interno participa en ella y no
  confirma ni cierra nada. Solo el bloque externo confirma o revierte. Así, una función auxiliar que
  usa el gestor se confirma sola cuando la llaman sin transacción, y se integra en la del llamador si la hay.
- Un error dentro de cualquier bloque deja la transacción externa en rollback y se propaga.
- Los objetos ORM no deben salir del bloque: devolvé valores simples (ids, dicts) antes de cerrar.
"""
import threading
from contextlib import contextmanager

from utils.db import db

_state = threading.local()


@contextmanager
def get_db_session():
    depth = getattr(_state, 'depth', 0)
    if depth:
        _state.depth = depth + 1
        try:
            yield db.session
        finally:
            _state.depth -= 1
        return

    _state.depth = 1
    try:
        yield db.session
        db.session.commit()
    except BaseException:
        db.session.rollback()
        raise
    finally:
        _state.depth = 0
        try:
            # Devuelve la conexión al pool y limpia el scoped_session. Seguro aunque ya esté cerrada.
            db.session.close()
        except Exception:
            pass
        try:
            db.session.remove()
        except Exception:
            pass
