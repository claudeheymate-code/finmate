"""
Finmate - Recordatorio del día anterior (calendario unificado).

Quien tiene la jornada activada recibe lo de mañana dentro del resumen de
cierre (services/daily_brief.py). Este job (19:07, main.py) es para quienes la
desactivaron: les avisa un día antes de lo que siguen —indicadores
(follow_indicator) y resultados de las empresas de su portafolio o watchlist—
y de las decisiones de la Fed y del Banco Central de Chile.
"""
import datetime as dt
import logging
from typing import Callable, Optional

from config.settings import TEMPLATE_MARKET_NOTIFY

logger = logging.getLogger(__name__)


def _relevant(e: dict) -> bool:
    return bool(e.get("mine")) or (e.get("kind") == "banco_central" and e.get("impact") == "alta"
                                   and e.get("country") in ("US", "CL"))


def _workday_enabled(user_id: int) -> bool:
    try:
        from finmate.db.settings_repo import get_notification_settings

        return get_notification_settings(user_id).get("workday_enabled", True)
    except Exception:  # noqa: BLE001
        return True


def check_macro_reminders(messenger=None, today: Optional[dt.date] = None, users: Optional[list] = None,
                          events_for: Optional[Callable] = None, workday_enabled: Optional[Callable] = None) -> int:
    """Manda el recordatorio de mañana. `users`: [(uid, phone, tz, name)];
    `events_for(uid, day, tz)`: eventos de ese día (para tests)."""
    from finmate.db.state_store import load_json, save_json
    from finmate.services import calendar as cal

    today = today or dt.date.today()
    day = today + dt.timedelta(days=1)
    if users is None:
        from finmate.services.workday import _approved_users
        users = _approved_users()
    events_for = events_for or (lambda uid, d, tz: cal.for_user(uid, d, d, min_impact="alta", tz_name=tz))
    workday_enabled = workday_enabled or _workday_enabled

    key = f"calendar:reminded:{day.isoformat()}"
    done = set(load_json(key, []) or [])
    sent = 0
    for uid, phone, tz, _name in users:
        if uid in done or workday_enabled(uid):
            continue
        try:
            evs = [e for e in events_for(uid, day, tz or cal.DEFAULT_TZ)
                   if e.get("local_date", e["date"]) == day.isoformat() and _relevant(e)]
        except Exception as e:  # noqa: BLE001
            logger.warning(f"Recordatorio: no pude armar el calendario de {uid}: {e}")
            continue
        if not evs:
            continue
        msg = (f"🗓️ *Mañana, {cal.day_label(day.isoformat())}*\n\n" + "\n".join(cal.line(e, with_day=False) for e in evs[:8])
               + "\n\n_Escríbeme después de la publicación y te explico cómo salió._")
        if messenger is None:
            from finmate.whatsapp.messenger import WhatsAppMessenger
            messenger = WhatsAppMessenger()
        try:
            if TEMPLATE_MARKET_NOTIFY:
                from finmate.alerts.pending import queue_pending
                queue_pending(phone, msg)
                ok = messenger.send_template(phone, TEMPLATE_MARKET_NOTIFY, {"1": "Calendario económico"})
            else:
                ok = messenger.send_message(phone, msg)
        except Exception as e:  # noqa: BLE001
            logger.error(f"Error enviando recordatorio a {phone}: {e}")
            ok = False
        if ok:
            sent += 1
            done.add(uid)
    save_json(key, sorted(done))
    logger.info(f"Recordatorios del calendario: {sent} enviados")
    return sent
