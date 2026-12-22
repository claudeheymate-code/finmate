"""Costo de la base de datos (Neon), estimado por el propio bot.

Neon cobra por el tiempo que la base está despierta: se enciende con una consulta y
se duerme sola tras 5 minutos sin ninguna. Aquí se anota cada consulta en memoria y
se suman esos tramos; se guardan aprovechando que la base ya está despierta, para
que medir no la despierte. Tamaño usado: 0,25 CU, el mínimo (comprobado con dic 2026:
100 CU-horas en 396 horas encendida).

No ve lo que pase fuera del bot (p. ej. el editor SQL de Neon): el cobro real está
en la consola de Neon.
"""
import calendar
import datetime as dt
import logging
import threading
import time
from typing import Optional

logger = logging.getLogger(__name__)

IDLE_SECONDS = 300
CU = 0.25
STORAGE_USD_GB = 0.35
PLANS = {"launch": 0.106, "scale": 0.222}      # USD por CU-hora
DEFAULT_PLAN = "launch"
SINCE_KEY = "usage:neon:since"

_lock = threading.Lock()
_last: Optional[float] = None
_pending = 0.0


def touch(now: Optional[float] = None) -> None:
    """Hubo una consulta. Suma el tiempo desde la anterior, o la cola de 5 min si ya se había dormido."""
    global _last, _pending
    now = time.monotonic() if now is None else now
    with _lock:
        if _last is not None:
            _pending += min(max(now - _last, 0), IDLE_SECONDS)
        _last = now


def attach(engine) -> None:
    from sqlalchemy import event

    event.listen(engine, "before_cursor_execute", lambda *a: touch())


def flush(now: Optional[float] = None) -> None:
    """Guarda lo acumulado, solo si la base está despierta."""
    global _pending
    from finmate.db.state_store import load_json, save_json

    now = time.monotonic() if now is None else now
    with _lock:
        if _pending < 1 or _last is None or now - _last > IDLE_SECONDS - 30:
            return
        seconds, _pending = _pending, 0.0
    try:
        if not load_json(SINCE_KEY, None):
            save_json(SINCE_KEY, dt.datetime.utcnow().isoformat(timespec="minutes"))
        key = f"usage:neon:{dt.datetime.utcnow():%Y-%m}"
        data = load_json(key, {}) or {}
        data["awake_seconds"] = round((data.get("awake_seconds") or 0) + seconds, 1)
        save_json(key, data)
    except Exception as e:  # noqa: BLE001
        logger.debug(f"No pude guardar el consumo de la base: {type(e).__name__}")


def _size_gb() -> float:
    from sqlalchemy import text

    from finmate.db.models import get_session

    s = get_session()
    try:
        if s.get_bind().dialect.name != "postgresql":
            return 0.0
        return float(s.execute(text("SELECT pg_database_size(current_database())")).scalar() or 0) / 1024 ** 3
    except Exception:  # noqa: BLE001
        return 0.0
    finally:
        s.close()


def month_usage(plan: Optional[str], month: Optional[str] = None, now: Optional[dt.datetime] = None) -> dict:
    """Horas y costo del mes, y a cuánto llegaría el mes al ritmo actual."""
    from finmate.db.state_store import load_json

    flush()
    now = now or dt.datetime.utcnow()
    current = f"{now:%Y-%m}"
    month = month or current
    plan = plan if plan in PLANS else DEFAULT_PLAN
    seconds = float((load_json(f"usage:neon:{month}", {}) or {}).get("awake_seconds") or 0)
    size = _size_gb()
    storage = size * STORAGE_USD_GB
    hours = seconds / 3600 * CU
    since = load_json(SINCE_KEY, None)
    out = {"plan": plan, "price_cu_hour": PLANS[plan], "plans": PLANS, "awake_hours": round(seconds / 3600, 1),
           "cu_hours": round(hours, 2), "storage_gb": round(size, 3), "since": since,
           "cost_usd": round(hours * PLANS[plan] + storage, 4), "projected_usd": None}
    if month == current and since:
        start = max(now.replace(day=1, hour=0, minute=0, second=0, microsecond=0), dt.datetime.fromisoformat(since))
        measured = (now - start).total_seconds()
        if measured >= 86400:                       # con menos de un día el ritmo engaña
            whole = calendar.monthrange(now.year, now.month)[1] * 86400
            out["projected_usd"] = round(hours * whole / measured * PLANS[plan] + storage, 2)
    return out
