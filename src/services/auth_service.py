"""Lógica de negocio para la autenticación con Google."""
from google.auth.transport import requests as google_requests
from google.oauth2 import id_token
from google.auth.exceptions import GoogleAuthError
from functools import partial
import requests
import logging

from typing import NamedTuple

from sqlalchemy.exc import DBAPIError, IntegrityError, SQLAlchemyError

from model.usuario import Usuario
from utils.db_session import get_db_session
from utils.db_diagnostics import db_failure_details

logger = logging.getLogger(__name__)


class AuthError(Exception):
    """Error de autenticación con un mensaje y código HTTP asociados."""

    def __init__(self, message, status_code=401):
        super().__init__(message)
        self.message = message
        self.status_code = status_code


def verify_google_credential(credential, client_id):
    """Verifica un credential de Google Sign-In y devuelve la información del usuario."""
    if not client_id:
        raise AuthError("Google OAuth no está configurado", 503)
    if not isinstance(credential, str) or not credential.strip() or len(credential) > 16384:
        raise AuthError("Credencial Google inválida", 400)
    try:
        transport = partial(google_requests.Request(), timeout=10)
        info = id_token.verify_oauth2_token(credential, transport, client_id)
    except ValueError:
        raise AuthError("Credencial Google inválida", 401) from None
    except (GoogleAuthError, requests.RequestException):
        raise AuthError("No se pudo verificar la identidad con Google. Reintentá.", 503) from None
    if info.get("email_verified") is not True:
        raise AuthError("Email sin verificar", 401)
    email, subject = info.get("email"), info.get("sub")
    if (not isinstance(email, str) or len(email) > 120 or '@' not in email
            or not isinstance(subject, str) or not subject.strip() or len(subject) > 255):
        raise AuthError("Perfil Google inválido", 401)
    return info


def _google_user(session, info):
    """Find by Google's stable subject; link email only when Google owns it."""
    email, subject = info['email'].strip().lower(), info['sub']
    user = session.query(Usuario).filter_by(google_id=subject).one_or_none()
    if user is None:
        user = session.query(Usuario).filter_by(correo_electronico=email).one_or_none()
        if user is not None:
            # Legacy email registrations stored the literal text '(NULL)'.
            # It is not a Google binding; never replace a genuine different ID.
            legacy_unlinked = user.google_id == '(NULL)' and user.auth_provider == 'email'
            has_google_binding = bool(user.google_id) and not legacy_unlinked
            if has_google_binding and user.google_id != subject:
                raise AuthError("La cuenta ya está vinculada a otra identidad Google.", 409)
            if not has_google_binding and not (email.endswith('@gmail.com') or info.get('hd')):
                raise AuthError("Esta cuenta requiere verificar el acceso antes de vincular Google.", 409)
        else:
            user = Usuario(correo_electronico=email, auth_provider='google', google_id=subject)
            session.add(user)
    if not user.activo:
        raise AuthError("La cuenta está deshabilitada.", 403)
    user.google_id = subject
    user.google_email = email
    picture = info.get('picture')
    user.google_picture = picture if isinstance(picture, str) and picture.startswith('https://') and len(picture) <= 500 else None
    user.auth_provider = 'google'
    return user


class GoogleUser(NamedTuple):
    """Copia de los datos del usuario que el login necesita. No es un objeto ORM: no depende de la sesión."""
    id: int
    correo_electronico: str
    auth_provider: str
    google_id: str


def persist_google_user(info):
    """Guarda el usuario de Google en usuarios y devuelve una copia simple de sus datos.

    Cada intento corre dentro de get_db_session(): commit y rollback son del gestor.
    Un error de conexión se reintenta una vez con una conexión nueva.
    """
    for attempt in range(2):
        try:
            with get_db_session() as session:
                user = _google_user(session, info)
                session.flush()
                snapshot = GoogleUser(id=user.id, correo_electronico=user.correo_electronico,
                                      auth_provider=user.auth_provider, google_id=user.google_id)
            return snapshot
        except IntegrityError as exc:
            if attempt:
                logger.warning("Google login: no se pudo guardar el usuario (%s)", db_failure_details(exc))
                raise AuthError("No se pudo guardar el usuario. Reintentá.", 503) from None
        except DBAPIError as exc:
            # Conexión caída (MySQL la cerró por inactividad): se reintenta una vez con una conexión nueva.
            if exc.connection_invalidated and not attempt:
                continue
            logger.warning("Google login: no se pudo guardar el usuario (%s)", db_failure_details(exc))
            raise AuthError("No se pudo guardar el usuario. Reintentá.", 503) from None
        except SQLAlchemyError as exc:
            logger.warning("Google login: no se pudo guardar el usuario (%s)", db_failure_details(exc))
            raise AuthError("No se pudo guardar el usuario. Reintentá.", 503) from None
        except AuthError:
            raise
