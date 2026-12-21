"""Sesiones del panel y del admin registradas en la base.

La cookie firmada sola no se puede anular: una copia seguía sirviendo hasta 30
días después de "Salir". Ahora la cookie lleva además un identificador al azar
y solo vale mientras exista su fila en `web_sessions`; al salir se borra.
"""
import datetime as dt
import hashlib
import logging
import secrets
import threading
import time

logger = logging.getLogger(__name__)

SESSION_DAYS = 30
_CACHE_SECONDS = 30                    # evita una consulta por cada pedido de la misma página
_cache: dict = {}
_lock = threading.Lock()


def _h(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def _now() -> dt.datetime:
    return dt.datetime.utcnow()


def open_session(kind: str, subject) -> str:
    from finmate.db.models import WebSession, get_session

    token = secrets.token_urlsafe(32)
    s = get_session()
    try:
        s.query(WebSession).filter(WebSession.expires_at < _now()).delete(synchronize_session=False)
        s.add(WebSession(id=_h(token), kind=kind, subject=str(subject), created_at=_now(),
                         expires_at=_now() + dt.timedelta(days=SESSION_DAYS)))
        s.commit()
    finally:
        s.close()
    return token


def is_active(token, kind: str, subject) -> bool:
    if not token:
        return False
    key = (_h(token), kind, str(subject))
    with _lock:
        if _cache.get(key, 0) > time.time():
            return True
    from finmate.db.models import WebSession, get_session

    try:
        s = get_session()
        try:
            row = s.get(WebSession, key[0])
            ok = row is not None and row.kind == kind and row.subject == key[2] and row.expires_at > _now()
            if ok and row.expires_at < _now() + dt.timedelta(days=SESSION_DAYS - 1):
                row.expires_at = _now() + dt.timedelta(days=SESSION_DAYS)   # se renueva con el uso
                s.commit()
        finally:
            s.close()
    except Exception as e:  # noqa: BLE001
        logger.error(f"No pude revisar la sesión: {type(e).__name__}")
        return False
    if ok:
        with _lock:
            if len(_cache) > 5000:
                _cache.clear()
            _cache[key] = time.time() + _CACHE_SECONDS
    return ok


def _delete(match, cache_match) -> None:
    from finmate.db.models import WebSession, get_session

    s = get_session()
    try:
        s.query(WebSession).filter(*match(WebSession)).delete(synchronize_session=False)
        s.commit()
    finally:
        s.close()
    with _lock:
        for k in [k for k in _cache if cache_match(k)]:
            _cache.pop(k, None)


def close_session(token) -> None:
    if token:
        h = _h(token)
        _delete(lambda W: (W.id == h,), lambda k: k[0] == h)


def close_all(kind: str, subject) -> None:
    """Cierra todas las sesiones de alguien (p. ej. al quitarle el acceso)."""
    sub = str(subject)
    _delete(lambda W: (W.kind == kind, W.subject == sub), lambda k: k[1:] == (kind, sub))
