"""Deja dormir a la base de datos cuando no hace falta.

Neon cobra (o descuenta del cupo gratis de 100 CU-horas al mes) el tiempo que la
base está despierta, y se duerme sola tras 5 minutos sin consultas. Con trabajos
cada 3-5 minutos día y noche nunca se dormía: el 17 dic 2026 se agotó el cupo y
el bot quedó caído. Ahora, fuera del horario de mercado, esos trabajos corren
juntos una vez cada 30 o 60 minutos.
"""
import datetime as dt
import threading
from typing import Optional
from zoneinfo import ZoneInfo

TZ = ZoneInfo("America/Santiago")
_last: dict = {}
_lock = threading.Lock()


def gap_minutes(now: dt.datetime) -> int:
    """0 = sin espera (lunes a viernes 8:00-18:35, hora de Chile); 30 en la mañana y la
    tarde-noche de esos días; 60 de noche y el fin de semana."""
    local = now.astimezone(TZ)
    t = local.time()
    if t >= dt.time(23) or t < dt.time(6, 30) or local.weekday() >= 5:
        return 60
    return 0 if dt.time(8) <= t < dt.time(18, 35) else 30


def due(job: str, now: Optional[dt.datetime] = None) -> bool:
    """¿Le toca correr a este trabajo? Todos caen en el mismo tramo, así la base
    despierta una sola vez por tramo."""
    now = now or dt.datetime.now(dt.timezone.utc)
    gap = gap_minutes(now)
    if gap == 0:
        return True
    slot = (gap, int(now.timestamp()) // (gap * 60))
    with _lock:
        if _last.get(job) == slot:
            return False
        _last[job] = slot
        return True


def reset() -> None:
    """Solo para tests."""
    with _lock:
        _last.clear()
