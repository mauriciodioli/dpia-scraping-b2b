"""Log database failure metadata without SQL, parameters or driver messages."""
from sqlalchemy.exc import DBAPIError


def db_failure_details(exc):
    original = exc.orig if isinstance(exc, DBAPIError) else exc
    args = getattr(original, "args", ())
    errno = args[0] if args and type(args[0]) is int else None
    return "type=%s mysql_errno=%s connection_invalidated=%s" % (
        type(exc).__name__, errno if errno is not None else "unknown",
        bool(getattr(exc, "connection_invalidated", False)),
    )
