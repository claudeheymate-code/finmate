"""
Finmate — Lectura de X (posts y comentarios de cuentas elegidas).

Cómo funciona:
1. En Admin → Fuentes → "Cuentas de X" se agregan las @cuentas (y si se quieren
   también sus comentarios). La lista vive en kv `x:accounts`.
2. Cada X_POLL_MINUTES (job en main.py) se piden SOLO los posts nuevos de cada
   cuenta (since_id) y se guardan en la tabla x_posts. Cada post se paga una vez.
3. Si la cuenta tiene comentarios activados, a los posts con 1-24 h se les leen
   hasta X_REPLIES_PER_POST comentarios (una sola vez por post).
4. El bot usa lo guardado (sin volver a pagar): tool get_x_posts, el resumen de
   inicio de jornada ("En X", lo que menciona activos del usuario) y la búsqueda
   de detalle de noticias.
5. Tope mensual: si el costo estimado del mes llega a X_MONTHLY_BUDGET_USD, se
   deja de leer hasta el mes siguiente. Costos en Admin → Costos.

Sin X_BEARER_TOKEN o sin cuentas, el job no hace nada (costo cero).
"""
import datetime as dt
import json
import logging
import re
from typing import Iterable, Optional

from config import settings
from finmate.data_sources import x_posts as api
from finmate.db.state_store import load_json, save_json

logger = logging.getLogger(__name__)

ACCOUNTS_KEY = "x:accounts"
STATE_KEY = "x:state"          # {handle: {"since_id": ..., "last_poll": iso, "error": str}}
MAX_ACCOUNTS = 30
KEEP_DAYS = 30
DEFAULT_PRICES = {"post_read": 0.005, "reply_read": 0.005, "user_read": 0.010}   # USD por recurso


# ── Cuentas ────────────────────────────────────────────────────────────────
def _clean_handle(h: str) -> str:
    h = (h or "").strip()
    h = re.sub(r"^https?://(www\.)?(x|twitter)\.com/", "", h, flags=re.I).split("/")[0].split("?")[0]
    h = h.lstrip("@")
    if not re.fullmatch(r"[A-Za-z0-9_]{1,15}", h):
        raise ValueError("Cuenta inválida: usa el @usuario de X (letras, números y _; máx. 15).")
    return h


def accounts() -> list:
    data = load_json(ACCOUNTS_KEY, []) or []
    return data if isinstance(data, list) else []


def add_account(handle: str, comments: bool = False, note: str = "") -> list:
    h = _clean_handle(handle)
    accs = accounts()
    if any(a["handle"].lower() == h.lower() for a in accs):
        for a in accs:
            if a["handle"].lower() == h.lower():
                a["comments"], a["note"] = bool(comments), (note or a.get("note") or "")[:140]
        save_json(ACCOUNTS_KEY, accs)
        return accs
    if len(accs) >= MAX_ACCOUNTS:
        raise ValueError(f"Máximo {MAX_ACCOUNTS} cuentas.")
    accs.append({"handle": h, "user_id": None, "name": None, "comments": bool(comments), "note": (note or "")[:140],
                 "added": dt.datetime.utcnow().isoformat(timespec="minutes")})
    save_json(ACCOUNTS_KEY, accs)
    return accs


def remove_account(handle: str) -> list:
    h = (handle or "").lstrip("@").lower()
    accs = [a for a in accounts() if a["handle"].lower() != h]
    save_json(ACCOUNTS_KEY, accs)
    return accs


# ── Costos y tope ──────────────────────────────────────────────────────────
def prices() -> dict:
    p = (load_json("admin:prices", {}) or {}).get("x") or {}
    return {k: float(p.get(k, v)) for k, v in DEFAULT_PRICES.items()}


def month_usage(month: Optional[str] = None) -> dict:
    from finmate.services.usage import get_usage

    x = get_usage(month).get("x") or {}
    pr = prices()
    cost = sum((x.get(k, 0) or 0) * pr[k] for k in pr)
    return {"post_read": x.get("post_read", 0), "reply_read": x.get("reply_read", 0),
            "user_read": x.get("user_read", 0), "requests": x.get("requests", 0),
            "cost_usd": round(cost, 4), "prices": pr, "budget_usd": settings.X_MONTHLY_BUDGET_USD}


def over_budget() -> bool:
    b = settings.X_MONTHLY_BUDGET_USD
    return b is not None and b >= 0 and month_usage()["cost_usd"] >= b


# ── Lectura ────────────────────────────────────────────────────────────────
def _parse_dt(s) -> Optional[dt.datetime]:
    try:
        return dt.datetime.fromisoformat(str(s).replace("Z", "+00:00")).replace(tzinfo=None)
    except Exception:  # noqa: BLE001
        return None


def _save_posts(posts: list, account: str) -> int:
    from finmate.db.models import XPost, get_session

    if not posts:
        return 0
    s = get_session()
    try:
        n = 0
        for p in posts:
            if s.get(XPost, p["id"]):
                continue
            s.add(XPost(id=p["id"], username=p["username"], account=account, kind=p["kind"],
                        parent_id=p.get("parent_id"), text=p["text"][:4000], url=p.get("url"),
                        links=json.dumps(p.get("links") or []), created_at=_parse_dt(p.get("created_at")),
                        fetched_at=dt.datetime.utcnow(), likes=p.get("likes") or 0, reposts=p.get("reposts") or 0,
                        replies=p.get("replies") or 0, views=p.get("views")))
            n += 1
        s.commit()
        return n
    finally:
        s.close()


def poll(now: Optional[dt.datetime] = None) -> dict:
    """Una vuelta: posts nuevos de cada cuenta y comentarios pendientes."""
    result = {"accounts": 0, "posts": 0, "replies": 0, "errors": [], "skipped": None}
    accs = accounts()
    if not accs:
        result["skipped"] = "sin cuentas"
        return result
    if not api.configured():
        result["skipped"] = "falta X_BEARER_TOKEN"
        return result
    if over_budget():
        result["skipped"] = "tope mensual alcanzado"
        logger.warning("X: tope mensual alcanzado, no se leen posts hasta el próximo mes")
        return result
    now = now or dt.datetime.utcnow()
    state = load_json(STATE_KEY, {}) or {}
    changed_accounts = False
    for a in accs:
        h = a["handle"]
        st = state.setdefault(h.lower(), {})
        try:
            if not a.get("user_id"):
                u = api.lookup_user(h)
                a.update(user_id=u["id"], name=u["name"], handle=u["username"])
                changed_accounts = True
            first = not st.get("since_id")
            posts = api.user_posts(a["user_id"], a["handle"], since_id=st.get("since_id"),
                                   max_results=5 if first else 25)
            if posts:
                st["since_id"] = max(posts, key=lambda p: int(p["id"]))["id"]
            result["posts"] += _save_posts(posts, a["handle"])
            st.update(last_poll=now.isoformat(timespec="minutes"), error=None)
            result["accounts"] += 1
            if a.get("comments"):
                result["replies"] += _fetch_replies(a["handle"], now)
        except api.XNotConfigured:
            result["skipped"] = "falta X_BEARER_TOKEN"
            break
        except Exception as e:  # noqa: BLE001
            st["error"] = str(e)[:200]
            result["errors"].append(f"@{h}: {str(e)[:120]}")
            logger.warning(f"X @{h}: {e}")
        if over_budget():
            result["skipped"] = "tope mensual alcanzado"
            break
    save_json(STATE_KEY, state)
    if changed_accounts:
        save_json(ACCOUNTS_KEY, accs)
    _prune(now)
    return result


def _fetch_replies(handle: str, now: dt.datetime) -> int:
    from finmate.db.models import XPost, get_session

    s = get_session()
    try:
        rows = (s.query(XPost).filter(XPost.account == handle, XPost.kind == "post",
                                      XPost.replies_fetched.is_(False), XPost.replies > 0,
                                      XPost.created_at <= now - dt.timedelta(hours=1),
                                      XPost.created_at >= now - dt.timedelta(hours=24))
                .order_by(XPost.created_at.desc()).limit(5).all())
        ids = [r.id for r in rows]
    finally:
        s.close()
    total = 0
    for pid in ids:
        if over_budget():
            break
        reps = api.replies(pid, handle, max_results=settings.X_REPLIES_PER_POST)
        for r in reps:
            r["parent_id"] = pid
        total += _save_posts(reps, handle)
        s = get_session()
        try:
            row = s.get(XPost, pid)
            if row:
                row.replies_fetched = True
                s.commit()
        finally:
            s.close()
    return total


def _prune(now: dt.datetime) -> None:
    from finmate.db.models import XPost, get_session

    s = get_session()
    try:
        s.query(XPost).filter(XPost.fetched_at < now - dt.timedelta(days=KEEP_DAYS)).delete()
        s.commit()
    except Exception:  # noqa: BLE001
        s.rollback()
    finally:
        s.close()


# ── Consultas (sin costo: solo lo guardado) ───────────────────────────────
def _row(r) -> dict:
    return {"id": r.id, "username": r.username, "account": r.account, "kind": r.kind, "parent_id": r.parent_id,
            "text": r.text, "url": r.url, "created_at": r.created_at.isoformat() if r.created_at else None,
            "likes": r.likes or 0, "reposts": r.reposts or 0, "replies": r.replies or 0, "views": r.views,
            "links": json.loads(r.links or "[]")}


def recent(hours: int = 24, account: Optional[str] = None, query: Optional[str] = None, kind: str = "post",
           limit: int = 20) -> list:
    from finmate.db.models import XPost, get_session

    s = get_session()
    try:
        q = s.query(XPost).filter(XPost.created_at >= dt.datetime.utcnow() - dt.timedelta(hours=hours))
        if kind:
            q = q.filter(XPost.kind == kind)
        if account:
            q = q.filter(XPost.account.ilike(account.lstrip("@")))
        rows = [_row(r) for r in q.order_by(XPost.created_at.desc()).limit(500).all()]
    finally:
        s.close()
    if query:
        terms = [t for t in re.split(r"[\s,]+", query.lower()) if len(t) > 1]
        rows = [r for r in rows if any(t in r["text"].lower() for t in terms)]
    return rows[:limit]


def comments_for(post_id: str, limit: int = 10) -> list:
    from finmate.db.models import XPost, get_session

    s = get_session()
    try:
        rows = (s.query(XPost).filter(XPost.parent_id == post_id, XPost.kind == "reply")
                .order_by(XPost.likes.desc()).limit(limit).all())
        return [_row(r) for r in rows]
    finally:
        s.close()


def mentions(symbols: Iterable[str], names: Iterable[str] = (), hours: int = 18, limit: int = 3) -> list:
    """Posts recientes que mencionan $TICKER, el ticker o el nombre de la empresa."""
    pats = []
    for s in symbols or ():
        s = s.upper().split(".")[0]
        if len(s) >= 2:
            pats.append(re.compile(rf"(\${re.escape(s)}\b|\b{re.escape(s)}\b)"))
    for n in names or ():
        if n and len(n) >= 4:
            pats.append(re.compile(rf"\b{re.escape(n)}\b", re.I))
    if not pats:
        return []
    hits = [r for r in recent(hours=hours, limit=500) if any(p.search(r["text"]) for p in pats)]
    hits.sort(key=lambda r: -(r["likes"] + 2 * r["reposts"]))
    return hits[:limit]


def short(r: dict, n: int = 180) -> str:
    t = re.sub(r"https?://\S+", "", r["text"]).strip()
    t = re.sub(r"\s+", " ", t)
    return (t[: n - 1] + "…") if len(t) > n else t


def status() -> dict:
    from finmate.db.models import XPost, get_session

    state = load_json(STATE_KEY, {}) or {}
    counts = {}
    try:
        s = get_session()
        try:
            from sqlalchemy import func
            for acc, kind, n in s.query(XPost.account, XPost.kind, func.count()).group_by(XPost.account, XPost.kind):
                counts.setdefault(acc.lower(), {})[kind] = n
        finally:
            s.close()
    except Exception:  # noqa: BLE001
        pass
    rows = []
    for a in accounts():
        st = state.get(a["handle"].lower(), {})
        c = counts.get(a["handle"].lower(), {})
        rows.append({**a, "last_poll": st.get("last_poll"), "error": st.get("error"),
                     "posts": c.get("post", 0), "replies": c.get("reply", 0)})
    return {"configured": api.configured(), "accounts": rows, "usage": month_usage(),
            "over_budget": over_budget(), "poll_minutes": settings.X_POLL_MINUTES,
            "replies_per_post": settings.X_REPLIES_PER_POST}
