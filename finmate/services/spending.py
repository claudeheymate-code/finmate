"""Resúmenes de gastos por WhatsApp.

  - Semanal: los lunes a las 8:00 (hora de Chile), con los 7 días anteriores
    (de lunes a domingo) comparados con los 7 previos.
  - Mensual: el último día del mes a las 20:00, comparado con el mes anterior.

Los arma el código con lo registrado (a mano, con boletas o desde el banco); no
usa Claude. Cada usuario los apaga en Ajustes o por chat. A quien no ha
registrado ningún gasto en los últimos 60 días no se le escribe.

Si no escribe hace más de 24 h, WhatsApp no deja mandárselo: queda guardado y le
llega apenas vuelva a escribir (el aviso de buenos días del lunes ayuda a eso).
"""
import datetime as dt
import logging
from typing import Optional

from finmate.db import finance_repo

logger = logging.getLogger(__name__)

ACTIVE_DAYS = 60
PENDING_DAYS = 10
MAX_CATEGORIES = 6
SENT_KEY = "spend:sent"
_DAYS = ("lunes", "martes", "miércoles", "jueves", "viernes", "sábado", "domingo")
_MONTHS = ("enero", "febrero", "marzo", "abril", "mayo", "junio", "julio", "agosto", "septiembre", "octubre",
           "noviembre", "diciembre")


def _clp(n: float) -> str:
    return "$" + f"{round(abs(n)):,}".replace(",", ".")


def _month_start(d: dt.date) -> dt.date:
    return d.replace(day=1)


def _next_month(d: dt.date) -> dt.date:
    return dt.date(d.year + d.month // 12, d.month % 12 + 1, 1)


def _transactions(user_id: int, start: dt.date, end: dt.date) -> list:
    """Movimientos con fecha en [start, end)."""
    from finmate.db.models import Transaction, get_session

    s = get_session()
    try:
        return s.query(Transaction).filter(
            Transaction.user_id == user_id, Transaction.date >= dt.datetime.combine(start, dt.time()),
            Transaction.date < dt.datetime.combine(end, dt.time())).all()
    finally:
        s.close()


def _by_category(items: list) -> dict:
    out: dict = {}
    for t in items:
        out[t.category] = out.get(t.category, 0) - t.amount
    return out


def _change(total: float, before: float, what: str) -> str:
    if not before:
        return ""
    pct = round((total - before) / before * 100)
    if pct == 0:
        return f", igual que {what} ({_clp(before)})"
    return f", {abs(pct)}% {'más' if pct > 0 else 'menos'} que {what} ({_clp(before)})"


def compose(user_id: int, kind: str, today: dt.date) -> Optional[str]:
    """Texto del resumen, o None si el usuario no usa los gastos."""
    if kind == "semana":
        end = today
        start, prev = end - dt.timedelta(days=7), end - dt.timedelta(days=14)
        last = end - dt.timedelta(days=1)
        title = "🧾 *Tus gastos de la semana*"
        since = f"{start.day}" if start.month == last.month else f"{start.day} de {_MONTHS[start.month - 1]}"
        label = f"Del {_DAYS[start.weekday()]} {since} al {_DAYS[last.weekday()]} {last.day} de {_MONTHS[last.month - 1]}"
        what = "los 7 días anteriores"
    else:
        start = _month_start(today)
        end, prev = _next_month(start), _month_start(start - dt.timedelta(days=1))
        title = f"🧾 *Tus gastos de {_MONTHS[start.month - 1]}*"
        label = ""
        what = _MONTHS[prev.month - 1]
    if not _transactions(user_id, today - dt.timedelta(days=ACTIVE_DAYS), today + dt.timedelta(days=1)):
        return None
    rows = _transactions(user_id, start, end)
    spent = [t for t in rows if t.amount < 0]
    before = -sum(t.amount for t in _transactions(user_id, prev, start) if t.amount < 0)
    head = title + (f"\n{label}" if label else "")
    if not spent:
        period = "esta semana" if kind == "semana" else "este mes"
        return (f"{head}\n\nNo tienes gastos anotados {period}. Si te faltó alguno, mándame la foto de la boleta "
                "o escríbeme algo como \"gasté 8 lucas en almuerzo\".")
    total = -sum(t.amount for t in spent)
    n = len(spent)
    out = [head, "", f"Gastaste *{_clp(total)}* en {n} {'gasto' if n == 1 else 'gastos'}{_change(total, before, what)}."]
    if kind == "mes":
        out.append(f"Promedio por día: {_clp(total / max(today.day, 1))}.")
        income = sum(t.amount for t in rows if t.amount > 0)
        if income:
            out.append(f"Ingresos anotados: {_clp(income)}.")
    cats = sorted(_by_category(spent).items(), key=lambda kv: -kv[1])
    out += ["", "*En qué se fue*"]
    out += [f"• {c}: {_clp(v)} ({round(v / total * 100)}%)" for c, v in cats[:MAX_CATEGORIES]]
    if len(cats) > MAX_CATEGORIES:
        out.append(f"• Otras {len(cats) - MAX_CATEGORIES} categorías: {_clp(sum(v for _c, v in cats[MAX_CATEGORIES:]))}")
    if n > 3:
        out += ["", "*Los más grandes*"]
        for t in sorted(spent, key=lambda t: t.amount)[:3]:
            name = (t.merchant or t.description or t.occasion or t.category).strip()[:60]
            out.append(f"• {name}: {_clp(t.amount)}, {t.date.day} de {_MONTHS[t.date.month - 1]}")
    out += ["", "¿Falta alguno? Mándame la foto de la boleta y lo anoto."]
    return "\n".join(out)


# ── Envío ───────────────────────────────────────────────────────────────

def _pending_key(user_id: int) -> str:
    return f"spend:pending:{user_id}"


def _send(user_id: int, phone: str, text: str, messenger=None) -> bool:
    if messenger is None:
        from finmate.whatsapp.messenger import WhatsAppMessenger

        messenger = WhatsAppMessenger()
    ok = bool(messenger.send_message(phone, text))
    if ok:
        try:
            from finmate.db.repository import save_turn

            save_turn(user_id, "assistant", text)
        except Exception:  # noqa: BLE001
            pass
    return ok


def run(kind: str, today: Optional[dt.date] = None, messenger=None) -> int:
    """Manda el resumen a quienes corresponda. Se puede correr varias veces: no repite."""
    from finmate.db.settings_repo import get_notification_settings
    from finmate.db.state_store import load_json, save_json
    from finmate.services import workday

    today = today or finance_repo.today_local()
    field = "spend_weekly_enabled" if kind == "semana" else "spend_monthly_enabled"
    period = today.isoformat() if kind == "semana" else f"{today:%Y-%m}"
    sent = load_json(SENT_KEY, {}) or {}
    n = 0
    for uid, phone, _tz, _name in workday._approved_users():
        mark = f"{uid}:{kind}"
        if sent.get(mark) == period:
            continue
        try:
            if not get_notification_settings(uid)[field]:
                continue
            text = compose(uid, kind, today)
            if text is None:
                continue
            if not workday.window_open(uid) or not _send(uid, phone, text, messenger):
                queue = load_json(_pending_key(uid), {}) or {}
                queue[kind] = {"at": today.isoformat(), "text": text}
                save_json(_pending_key(uid), queue)
                logger.info(f"Gastos: resumen ({kind}) del usuario {uid} guardado hasta que escriba")
            else:
                n += 1
        except Exception as e:  # noqa: BLE001
            logger.error(f"Gastos: no pude armar el resumen ({kind}) del usuario {uid}: {type(e).__name__}", exc_info=True)
            continue
        sent[mark] = period
        save_json(SENT_KEY, sent)
    return n


def deliver_pending(phone: str, messenger=None, today: Optional[dt.date] = None) -> int:
    """El usuario acaba de escribir: ahora sí se le puede mandar lo guardado."""
    try:
        from finmate.db.repository import find_user_by_phone
        from finmate.db.state_store import load_json, save_json

        user = find_user_by_phone(phone)
        if user is None or (user.access_status or "approved") != "approved":
            return 0
        queue = load_json(_pending_key(user.id), {}) or {}
        if not queue:
            return 0
        save_json(_pending_key(user.id), {})
        today = today or finance_repo.today_local()
        fresh = [q["text"] for _k, q in sorted(queue.items(), key=lambda kv: kv[1]["at"])
                 if (today - dt.date.fromisoformat(q["at"])).days <= PENDING_DAYS]
        return sum(_send(user.id, phone, t, messenger) for t in fresh)
    except Exception as e:  # noqa: BLE001
        logger.warning(f"Gastos: no pude entregar el resumen guardado: {type(e).__name__}")
        return 0


def tool_get_spending_week(user_id: int, _input: dict) -> str:
    """Tool del bot: gastos de los últimos 7 días, incluido hoy."""
    return compose(user_id, "semana", finance_repo.today_local() + dt.timedelta(days=1)) \
        or "No tiene gastos anotados todavía."
