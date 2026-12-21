"""
Ingreso al panel sin contraseña (etapa 4).

Dos caminos, ambos atados al número de WhatsApp del usuario:
1. Código: la web pide el número, el bot le manda un código de 6 dígitos por
   WhatsApp y el usuario lo escribe en la web (vale 10 min, 5 intentos).
2. Link: el usuario le escribe "panel" al bot y recibe un link de un solo uso
   que abre la sesión directo (vale 15 min).

Los códigos se guardan con hash (HMAC con FLASK_SECRET_KEY), nunca en claro,
en la base (códigos en login_codes, links en kv_state).
"""
import datetime as dt
import hashlib
import hmac
import secrets
from typing import Optional

from config import settings
from finmate.db.state_store import load_json, save_json

CODE_TTL_MIN = 10
LINK_TTL_MIN = 15
MAX_ATTEMPTS = 5
RESEND_SECONDS = 60
MAX_CODES_PER_DAY = 10
_FALLBACK_KEY = secrets.token_hex(32)     # sin FLASK_SECRET_KEY: clave al azar, nunca una conocida


def _now() -> dt.datetime:
    return dt.datetime.utcnow()


def _hash(value: str) -> str:
    key = (settings.FLASK_SECRET_KEY or _FALLBACK_KEY).encode()
    return hmac.new(key, value.encode(), hashlib.sha256).hexdigest()


def _today() -> str:
    return _now().date().isoformat()


def create_code(phone: str) -> Optional[str]:
    """Nuevo código para ese teléfono, o None si pidió otro hace menos de 60 s o
    ya pidió MAX_CODES_PER_DAY hoy. Con 5 intentos por código, eso deja como
    máximo 50 intentos por número al día, vengan de donde vengan."""
    from sqlalchemy import case, or_
    from sqlalchemy.exc import IntegrityError

    from finmate.db.models import LoginCode, get_session

    code = f"{secrets.randbelow(1_000_000):06d}"
    now, today = _now(), _today()
    fresh = {"code_hash": _hash(f"{phone}:{code}"), "created_at": now,
             "expires_at": now + dt.timedelta(minutes=CODE_TTL_MIN), "attempts": 0, "day": today}
    s = get_session()
    try:
        if s.get(LoginCode, phone) is None:
            try:
                s.add(LoginCode(phone=phone, sent_today=1, **fresh))
                s.commit()
                return code
            except IntegrityError:          # otra solicitud lo creó en este instante
                s.rollback()
                return None
        # Una sola sentencia: dos solicitudes simultáneas no pueden pasar ambas.
        n = (s.query(LoginCode)
             .filter(LoginCode.phone == phone,
                     LoginCode.created_at <= now - dt.timedelta(seconds=RESEND_SECONDS),
                     or_(LoginCode.day != today, LoginCode.sent_today < MAX_CODES_PER_DAY))
             .update({**fresh, "sent_today": case((LoginCode.day == today, LoginCode.sent_today + 1), else_=1)},
                     synchronize_session=False))
        s.commit()
        return code if n == 1 else None
    finally:
        s.close()


def cancel_code(phone: str) -> None:
    """Anula el código vigente (p. ej. si WhatsApp no lo pudo entregar)."""
    from finmate.db.models import LoginCode, get_session

    s = get_session()
    try:
        s.query(LoginCode).filter(LoginCode.phone == phone).update({"code_hash": None}, synchronize_session=False)
        s.commit()
    finally:
        s.close()


def verify_code(phone: str, code: str) -> bool:
    from finmate.db.models import LoginCode, get_session

    s = get_session()
    try:
        # El intento se descuenta ANTES de comparar y en una sola sentencia: aunque
        # lleguen muchas solicitudes a la vez, solo MAX_ATTEMPTS llegan a comparar.
        n = (s.query(LoginCode)
             .filter(LoginCode.phone == phone, LoginCode.code_hash.isnot(None),
                     LoginCode.attempts < MAX_ATTEMPTS, LoginCode.expires_at > _now())
             .update({"attempts": LoginCode.attempts + 1}, synchronize_session=False))
        s.commit()
        if n != 1:
            return False
        given = _hash(f"{phone}:{(code or '').strip()}")
        saved = s.query(LoginCode.code_hash).filter(LoginCode.phone == phone).scalar()
        if not saved or not hmac.compare_digest(saved, given):
            return False
        used = (s.query(LoginCode).filter(LoginCode.phone == phone, LoginCode.code_hash == given)
                .update({"code_hash": None}, synchronize_session=False))       # un solo uso
        s.commit()
        return used == 1
    finally:
        s.close()


def create_link_token(user_id: int) -> str:
    token = secrets.token_urlsafe(24)
    save_json(f"login_link:{_hash(token)}", {
        "uid": user_id,
        "expires": (_now() + dt.timedelta(minutes=LINK_TTL_MIN)).isoformat(),
    })
    return token


def consume_link_token(token: str) -> Optional[int]:
    if not token:
        return None
    key = f"login_link:{_hash(token)}"
    data = load_json(key, {}) or {}
    if not data.get("uid"):
        return None
    save_json(key, {})  # un solo uso
    if _now() > dt.datetime.fromisoformat(data["expires"]):
        return None
    return int(data["uid"])


def panel_link(user_id: int) -> str:
    return f"{settings.PANEL_BASE_URL.rstrip('/')}/panel/entrar?t={create_link_token(user_id)}"
