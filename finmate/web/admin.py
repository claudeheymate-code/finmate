"""
Panel de administrador (/admin).

Mismo diseño que el panel de usuarios. Se entra solo con Google y solo con
los correos de ADMIN_EMAILS (por defecto claude.heymate@gmail.com).

Pestañas:
- Costos: suscripciones editables + consumo medido de Claude y WhatsApp.
- Usuarios: quién usa Finmate (inicio, último mensaje, mensajes enviados) y su acceso.
- Inbox: solicitudes de acceso de números nuevos (aprobar / rechazar) y feedback.
- Fuentes: de dónde se informa Finmate, con estado, prueba en vivo y notas.
- Sistema: esquema interactivo de las piezas, los recorridos y las variables.
"""
import datetime as dt
import functools
import logging
import secrets
from urllib.parse import urlencode

import httpx
from flask import Blueprint, g, jsonify, redirect, render_template, request, session, url_for

from config import settings

logger = logging.getLogger(__name__)

admin_bp = Blueprint("admin", __name__, template_folder="templates")

GOOGLE_AUTH = "https://accounts.google.com/o/oauth2/v2/auth"
GOOGLE_TOKEN = "https://oauth2.googleapis.com/token"
GOOGLE_USERINFO = "https://openidconnect.googleapis.com/v1/userinfo"

_PAGES = {
    "costos": "Costos",
    "usuarios": "Usuarios",
    "inbox": "Inbox",
    "anuncios": "Anuncios",
    "fuentes": "Fuentes",
    "sistema": "Sistema",
}


# ── Sesión ──────────────────────────────────────────────────────────────

def _redirect_uri() -> str:
    return f"{settings.PANEL_BASE_URL.rstrip('/')}/admin/oauth/callback"


def _is_admin_email(email: str) -> bool:
    return bool(email) and email.strip().lower() in settings.ADMIN_EMAILS


def current_admin():
    from finmate.web import sessions

    email = session.get("admin_email")
    if not _is_admin_email(email or ""):
        return None
    return email if sessions.is_active(session.get("admin_sid"), "admin", email) else None


def _open_admin_session(email: str, name: str) -> None:
    from finmate.web import sessions

    session["admin_email"] = email
    session["admin_name"] = name
    session["admin_sid"] = sessions.open_session("admin", email)
    session.permanent = True


def admin_page(fn):
    @functools.wraps(fn)
    def wrapper(*a, **k):
        if not current_admin():
            return redirect(url_for("admin.login"))
        return fn(*a, **k)
    return wrapper


def admin_api(fn):
    @functools.wraps(fn)
    def wrapper(*a, **k):
        email = current_admin()
        if not email:
            return jsonify({"error": "no_autenticado"}), 401
        if request.method in {"POST", "PUT", "PATCH", "DELETE"} and request.headers.get("X-Finmate") != "1":
            return jsonify({"error": "falta_encabezado_csrf"}), 403
        g.admin = email
        return fn(*a, **k)
    return wrapper


def _err(msg, code=400):
    return jsonify({"error": msg}), code


def _body() -> dict:
    return request.get_json(silent=True) or {}


@admin_bp.get("/login")
def login():
    if current_admin():
        return redirect(url_for("admin.costos"))
    return render_template("admin/login.html", configured=bool(settings.GOOGLE_OAUTH_CLIENT_ID and settings.GOOGLE_OAUTH_CLIENT_SECRET),
                           dev_login=settings.ADMIN_DEV_LOGIN, error=request.args.get("error", ""),
                           redirect_uri=_redirect_uri(), admin_email=settings.ADMIN_EMAILS[0] if settings.ADMIN_EMAILS else "")


@admin_bp.get("/login/google")
def login_google():
    if not (settings.GOOGLE_OAUTH_CLIENT_ID and settings.GOOGLE_OAUTH_CLIENT_SECRET):
        return redirect(url_for("admin.login"))
    state = secrets.token_urlsafe(24)
    session["admin_oauth_state"] = state
    params = {
        "client_id": settings.GOOGLE_OAUTH_CLIENT_ID, "redirect_uri": _redirect_uri(), "response_type": "code",
        "scope": "openid email profile", "state": state, "prompt": "select_account",
    }
    if settings.ADMIN_EMAILS:
        params["login_hint"] = settings.ADMIN_EMAILS[0]
    return redirect(f"{GOOGLE_AUTH}?{urlencode(params)}")


@admin_bp.get("/oauth/callback")
def oauth_callback():
    state = request.args.get("state", "")
    expected = session.pop("admin_oauth_state", None)
    if not expected or not secrets.compare_digest(state, expected):
        _sec("admin_oauth_error", "low" if not expected else "medium",
             "Llegó una respuesta de Google para el admin sin un ingreso iniciado o con un código de seguridad "
             "distinto. Suele ser una pestaña vieja; si se repite, alguien podría estar intentando colarse.")
        return redirect(url_for("admin.login", error="La sesión de Google venció. Intenta de nuevo."))
    code = request.args.get("code")
    if not code:
        return redirect(url_for("admin.login", error="Google no autorizó el ingreso."))
    try:
        tok = httpx.post(GOOGLE_TOKEN, timeout=10, data={
            "code": code, "client_id": settings.GOOGLE_OAUTH_CLIENT_ID, "client_secret": settings.GOOGLE_OAUTH_CLIENT_SECRET,
            "redirect_uri": _redirect_uri(), "grant_type": "authorization_code"}).json()
        info = httpx.get(GOOGLE_USERINFO, timeout=10,
                         headers={"Authorization": f"Bearer {tok.get('access_token', '')}"}).json()
    except Exception as e:  # noqa: BLE001
        logger.error(f"Admin: error con Google OAuth: {e}")
        return redirect(url_for("admin.login", error="No pude verificar tu cuenta de Google."))
    email = (info.get("email") or "").lower()
    if not info.get("email_verified") or not _is_admin_email(email):
        logger.warning(f"Admin: intento de ingreso rechazado ({email or 'sin correo'})")
        _sec("admin_denied", "high", f"Alguien intentó entrar al panel de administrador con la cuenta de Google "
             f"{email or '(sin correo verificado)'}, que no tiene acceso. Se rechazó.")
        return redirect(url_for("admin.login", error=f"La cuenta {email or ''} no tiene acceso al panel de administrador."))
    _open_admin_session(email, info.get("name") or email)
    logger.info(f"Admin: ingreso de {email}")
    _sec("admin_login", "info", f"Ingreso al panel de administrador con {email}. Si no fuiste tú, cambia la "
         "contraseña de tu cuenta de Google y revisa los accesos.")
    return redirect(url_for("admin.costos"))


def _sec(kind: str, severity: str, detail: str) -> None:
    try:
        from finmate.security.monitor import record_event

        record_event(kind, severity, detail)
    except Exception:  # noqa: BLE001
        pass


@admin_bp.post("/api/dev-login")
def dev_login():
    if not settings.ADMIN_DEV_LOGIN:
        return _err("deshabilitado", 404)
    email = (_body().get("email") or "").lower()
    if not _is_admin_email(email):
        return _err("Correo sin acceso", 403)
    _open_admin_session(email, email)
    return jsonify({"ok": True})


@admin_bp.post("/api/logout")
def logout():
    from finmate.web import sessions

    sessions.close_session(session.pop("admin_sid", None))
    session.pop("admin_email", None)
    session.pop("admin_name", None)
    return jsonify({"ok": True})


# ── Páginas ─────────────────────────────────────────────────────────────

def _render(page: str):
    return render_template("admin/base.html", page=page, title=_PAGES[page], panes=list(_PAGES), pane_titles=_PAGES,
                           admin_email=current_admin(), admin_name=session.get("admin_name") or current_admin())


@admin_bp.get("/")
@admin_page
def costos():
    return _render("costos")


@admin_bp.get("/usuarios")
@admin_page
def usuarios():
    return _render("usuarios")


@admin_bp.get("/inbox")
@admin_page
def inbox():
    return _render("inbox")


@admin_bp.get("/fuentes")
@admin_page
def fuentes():
    return _render("fuentes")


@admin_bp.get("/anuncios")
@admin_page
def anuncios():
    return _render("anuncios")


@admin_bp.get("/sistema")
@admin_page
def sistema():
    return _render("sistema")


@admin_bp.get("/api/sistema")
@admin_api
def api_sistema():
    from finmate.admin.system import describe

    return jsonify(describe())


# ── API: resumen y costos ───────────────────────────────────────────────

PRICES_KEY = "admin:prices"
DEFAULT_PRICES = {
    "claude": {"claude-haiku-5-5": {"in": 0.10, "out": 0.50}},  # USD por millón de tokens
    "whatsapp_template_usd": None,  # USD por mensaje de plantilla (Meta, Chile, categoría Utilidad)
}


def _prices() -> dict:
    from finmate.db.state_store import load_json

    p = load_json(PRICES_KEY, None) or {}
    out = {"claude": dict(DEFAULT_PRICES["claude"]), "whatsapp_template_usd": DEFAULT_PRICES["whatsapp_template_usd"]}
    out["claude"].update(p.get("claude") or {})
    if "whatsapp_template_usd" in p:
        out["whatsapp_template_usd"] = p["whatsapp_template_usd"]
    out["neon_plan"] = p.get("neon_plan")
    return out


def _claude_cost(d: dict, pr) -> float:
    """USD de un bloque de consumo de Claude con el precio por millón de tokens del modelo."""
    if not pr or pr.get("in") is None or pr.get("out") is None:
        return None
    return ((d.get("input_tokens", 0) + 1.25 * d.get("cache_write_tokens", 0) + 0.1 * d.get("cache_read_tokens", 0))
            * pr["in"] + d.get("output_tokens", 0) * pr["out"]) / 1_000_000


def _usage_with_costs(month: str = None) -> dict:
    from finmate.services import db_meter
    from finmate.services.usage import get_usage

    u = get_usage(month)
    prices = _prices()
    models, total = [], 0.0
    known = True
    for model, d in sorted(u["claude"].items()):
        pr = prices["claude"].get(model)
        cost = _claude_cost(d, pr)
        if cost is not None:
            total += cost
        else:
            known = False
        models.append({"model": model, **d, "cost_usd": None if cost is None else round(cost, 4),
                       "price_in": (pr or {}).get("in"), "price_out": (pr or {}).get("out")})
    wa = u["whatsapp"]
    wa_cost = None
    if prices["whatsapp_template_usd"] is not None:
        wa_cost = round((wa.get("template", 0) or 0) * float(prices["whatsapp_template_usd"]), 4)
    try:
        from finmate.services import x_feed

        xu = x_feed.month_usage(u["month"])
        xu["accounts"] = len(x_feed.accounts())
    except Exception:  # noqa: BLE001
        xu = {"post_read": 0, "reply_read": 0, "user_read": 0, "cost_usd": 0.0, "accounts": 0}
    return {"month": u["month"], "claude": models, "claude_cost_usd": round(total, 4), "claude_cost_complete": known,
            "whatsapp": {"text": wa.get("text", 0), "template": wa.get("template", 0), "failed": wa.get("failed", 0),
                         "cost_usd": wa_cost, "template_price_usd": prices["whatsapp_template_usd"]},
            "x": xu, "neon": db_meter.month_usage(prices["neon_plan"], u["month"])}


@admin_bp.get("/api/resumen")
@admin_api
def api_resumen():
    from finmate.admin import subscriptions as subs

    data = subs.list_subscriptions()
    counts = _user_counts()
    return jsonify({"subscriptions": data, "monthly_fixed": subs.monthly_totals(data),
                    "usage": _usage_with_costs(request.args.get("mes")), "users": counts,
                    "feedback_new": _feedback_new_count(), "security": _security_counts()})


def _security_counts() -> dict:
    try:
        from finmate.security.monitor import open_counts

        c = open_counts()
        return {"open": sum(c.values()) - c.get("info", 0), "urgent": c.get("high", 0) + c.get("critical", 0),
                "by_severity": c}
    except Exception:  # noqa: BLE001
        return {"open": 0, "urgent": 0, "by_severity": {}}


# ── API: seguridad ──────────────────────────────────────────────────────

@admin_bp.get("/api/seguridad")
@admin_api
def api_security():
    from finmate.security.checks import last_report
    from finmate.security.monitor import list_events

    return jsonify({"events": list_events(), "counts": _security_counts(), "last_check": last_report()})


@admin_bp.put("/api/seguridad/<int:eid>")
@admin_api
def api_security_status(eid):
    from finmate.security.monitor import set_status

    try:
        n = set_status(eid, _body().get("status", "revisado"))
    except ValueError as e:
        return _err(str(e))
    return jsonify({"ok": True, "updated": n})


@admin_bp.post("/api/seguridad/revisar-todo")
@admin_api
def api_security_all():
    from finmate.security.monitor import set_status

    return jsonify({"ok": True, "updated": set_status(None, "revisado")})


@admin_bp.post("/api/seguridad/chequear")
@admin_api
def api_security_check():
    from finmate.security.checks import run_checks

    return jsonify(run_checks(f"manual ({g.admin})"))


@admin_bp.post("/api/suscripciones")
@admin_api
def api_sub_upsert():
    from finmate.admin import subscriptions as subs

    try:
        data = subs.upsert(_body())
    except ValueError as e:
        return _err(str(e))
    return jsonify({"subscriptions": data, "monthly_fixed": subs.monthly_totals(data)})


@admin_bp.delete("/api/suscripciones/<sid>")
@admin_api
def api_sub_delete(sid):
    from finmate.admin import subscriptions as subs

    data = subs.delete(sid)
    return jsonify({"subscriptions": data, "monthly_fixed": subs.monthly_totals(data)})


@admin_bp.put("/api/precios")
@admin_api
def api_prices():
    from finmate.db.state_store import load_json, save_json

    b = _body()
    p = load_json(PRICES_KEY, {}) or {}
    if "model" in b:
        model = str(b["model"]).strip()[:60]
        try:
            pin, pout = float(b.get("in")), float(b.get("out"))
        except (TypeError, ValueError):
            return _err("Precios inválidos (USD por millón de tokens).")
        if pin < 0 or pout < 0:
            return _err("Los precios no pueden ser negativos.")
        p.setdefault("claude", {})[model] = {"in": pin, "out": pout}
    if "neon_plan" in b:
        from finmate.services.db_meter import PLANS

        if b["neon_plan"] not in PLANS:
            return _err("Plan de Neon: launch o scale.")
        p["neon_plan"] = b["neon_plan"]
    if "whatsapp_template_usd" in b:
        v = b["whatsapp_template_usd"]
        try:
            p["whatsapp_template_usd"] = None if v in (None, "") else max(0.0, float(v))
        except (TypeError, ValueError):
            return _err("Precio de plantilla inválido.")
    if isinstance(b.get("x"), dict):
        cur = p.setdefault("x", {})
        for k in ("post_read", "reply_read", "user_read"):
            if k in b["x"]:
                try:
                    cur[k] = max(0.0, float(b["x"][k]))
                except (TypeError, ValueError):
                    return _err("Precio de X inválido.")
    save_json(PRICES_KEY, p)
    return jsonify(_usage_with_costs())


# ── API: cuentas de X ───────────────────────────────────────────────────

@admin_bp.get("/api/x")
@admin_api
def api_x():
    from finmate.services import x_feed

    return jsonify(x_feed.status())


@admin_bp.post("/api/x/cuentas")
@admin_api
def api_x_add():
    from finmate.services import x_feed

    b = _body()
    try:
        x_feed.add_account(b.get("handle") or "", comments=bool(b.get("comments")), note=b.get("note") or "")
    except ValueError as e:
        return _err(str(e))
    return jsonify(x_feed.status())


@admin_bp.delete("/api/x/cuentas/<handle>")
@admin_api
def api_x_remove(handle):
    from finmate.services import x_feed

    x_feed.remove_account(handle)
    return jsonify(x_feed.status())


@admin_bp.post("/api/x/leer")
@admin_api
def api_x_poll():
    from finmate.services import x_feed

    res = x_feed.poll()
    return jsonify({**x_feed.status(), "result": res})


# ── API: usuarios ───────────────────────────────────────────────────────

def _user_rows(with_lists: bool = False):
    """Usuarios con sus mensajes (y, si se pide, cuántos activos siguen y tienen).

    Todo sale de UNA consulta: antes se hacían 2 consultas extra por usuario y
    la pestaña Usuarios tardaba ~3 s en cargar (Neon está lejos de Railway).
    """
    from sqlalchemy import case, func

    from finmate.db.models import ConversationTurn, PortfolioHolding, User, WatchlistItem, get_session

    s = get_session()
    try:
        month_start = dt.datetime.utcnow().replace(day=1, hour=0, minute=0, second=0, microsecond=0)
        turns = (s.query(ConversationTurn.user_id.label("uid"),
                         func.sum(case((ConversationTurn.role == "user", 1), else_=0)).label("n"),
                         func.max(case((ConversationTurn.role == "user", ConversationTurn.timestamp), else_=None)).label("last"),
                         func.sum(case(((ConversationTurn.role == "user") & (ConversationTurn.timestamp >= month_start), 1),
                                       else_=0)).label("nm"))
                 .group_by(ConversationTurn.user_id).subquery())
        cols = [User, func.coalesce(turns.c.n, 0), turns.c.last, func.coalesce(turns.c.nm, 0)]
        q = s.query(*cols).outerjoin(turns, turns.c.uid == User.id)
        if with_lists:
            wl = (s.query(WatchlistItem.user_id.label("uid"), func.count(WatchlistItem.id).label("n"))
                  .group_by(WatchlistItem.user_id).subquery())
            pf = (s.query(PortfolioHolding.user_id.label("uid"), func.count(PortfolioHolding.id).label("n"))
                  .group_by(PortfolioHolding.user_id).subquery())
            q = (q.add_columns(func.coalesce(wl.c.n, 0), func.coalesce(pf.c.n, 0))
                 .outerjoin(wl, wl.c.uid == User.id).outerjoin(pf, pf.c.uid == User.id))
        rows = []
        for rec in q.order_by(User.created_at.desc()).all():
            u, n, last = rec[0], rec[1], rec[2]
            row = {"id": u.id, "name": u.name or "", "phone": u.phone.replace("whatsapp:", ""),
                   "email": u.email or "",
                   "registered_at": u.registered_at.isoformat() if u.registered_at else None,
                   "created_at": u.created_at.isoformat() if u.created_at else None,
                   "last_message_at": last.isoformat() if last else None, "messages": int(n or 0),
                   "month_messages": int(rec[3] or 0),
                   "window_open": bool(last) and (dt.datetime.utcnow() - last) < dt.timedelta(hours=23.5),
                   "status": u.access_status or "approved"}
            if with_lists:
                row["watchlist"], row["portfolio"] = int(rec[4] or 0), int(rec[5] or 0)
            rows.append(row)
        return rows
    finally:
        s.close()


def _user_counts(rows=None) -> dict:
    if rows is None:
        try:
            rows = _user_rows()
        except Exception as e:  # noqa: BLE001
            logger.warning(f"Admin: no pude contar usuarios: {e}")
            return {}
    week = dt.datetime.utcnow() - dt.timedelta(days=7)
    return {
        "total": len(rows),
        "approved": sum(1 for r in rows if r["status"] == "approved"),
        "pending": sum(1 for r in rows if r["status"] == "pending"),
        "denied": sum(1 for r in rows if r["status"] == "denied"),
        "active_7d": sum(1 for r in rows if r["last_message_at"] and dt.datetime.fromisoformat(r["last_message_at"]) >= week),
        "messages": sum(r["messages"] for r in rows),
    }


TIERS = (("bajo", "Uso bajo", 0, 29), ("medio", "Uso medio", 30, 150), ("alto", "Uso alto", 151, None))
PROJECTION_MSGS = {"bajo": 20, "medio": 80, "alto": 300}   # mensajes al mes de un usuario típico de cada nivel


def _add_costs(rows: list) -> dict:
    """Agrega a cada usuario su costo del mes (Claude + plantillas de WhatsApp, medido por
    usuario) y arma el resumen por nivel de uso. Devuelve el resumen."""
    from finmate.services.usage import get_user_usage, phone_key, tracking_since

    prices = _prices()
    tpl = prices["whatsapp_template_usd"]
    per_user = get_user_usage()
    missing_price = False
    for r in rows:
        u = per_user.get(phone_key(r["phone"])) or {}
        claude = 0.0
        for model, d in (u.get("claude") or {}).items():
            c = _claude_cost(d, prices["claude"].get(model))
            if c is None:
                missing_price = True
            else:
                claude += c
        wa = u.get("wa") or {}
        templates = int(wa.get("template", 0) or 0)
        wa_cost = templates * float(tpl) if tpl is not None else 0.0
        if templates and tpl is None:
            missing_price = True
        total = claude + wa_cost
        r.update({"cost_claude_usd": round(claude, 4), "cost_whatsapp_usd": round(wa_cost, 4),
                  "cost_usd": round(total, 4), "bot_messages": int(sum(v for k, v in wa.items() if k != "failed")),
                  "templates": templates,
                  "cost_per_message_usd": round(total / r["month_messages"], 5) if r["month_messages"] else None})

    # Promedio del mes con TODO el consumo (incluye lo que se midió antes del detalle por usuario)
    g = _usage_with_costs()
    month_total = (g["claude_cost_usd"] or 0) + (g["whatsapp"]["cost_usd"] or 0) + ((g.get("x") or {}).get("cost_usd") or 0)
    month_msgs = sum(r["month_messages"] for r in rows)
    avg_msg = (month_total / month_msgs) if month_msgs else None
    approved = [r for r in rows if r["status"] == "approved"]
    tiers = []
    for key, label, lo, hi in TIERS:
        group = [r for r in approved if r["month_messages"] >= lo and (hi is None or r["month_messages"] <= hi)]
        n = len(group)
        tiers.append({
            "key": key, "label": label, "range": f"{lo}–{hi}" if hi is not None else f"{lo}+",
            "users": n,
            "avg_messages": round(sum(r["month_messages"] for r in group) / n, 1) if n else None,
            "avg_cost_usd": round(sum(r["cost_usd"] for r in group) / n, 4) if n else None,
            "typical_messages": PROJECTION_MSGS[key],
            "projected_usd": round(avg_msg * PROJECTION_MSGS[key], 4) if avg_msg is not None else None,
        })
    return {"month": g["month"], "month_total_usd": round(month_total, 4), "month_messages": month_msgs,
            "avg_cost_per_message_usd": round(avg_msg, 5) if avg_msg is not None else None,
            "tracking_since": tracking_since(), "missing_price": missing_price, "tiers": tiers}


@admin_bp.get("/api/usuarios")
@admin_api
def api_users():
    rows = _user_rows(with_lists=True)
    costs = _add_costs(rows)
    return jsonify({"users": rows, "counts": _user_counts(rows), "costs": costs})


@admin_bp.get("/api/badge")
@admin_api
def api_badge():
    """Solo el número del Inbox (pendientes + feedback nuevo + seguridad), sin el
    resumen de costos completo: lo pide cada pestaña al abrir."""
    from finmate.db.models import User, get_session

    pending = 0
    try:
        s = get_session()
        try:
            pending = s.query(User).filter(User.access_status == "pending").count()
        finally:
            s.close()
    except Exception:  # noqa: BLE001
        pass
    sec = _security_counts()
    fb = _feedback_new_count()
    return jsonify({"pending": pending, "feedback_new": fb, "security_open": sec.get("open", 0),
                    "total": pending + fb + sec.get("open", 0)})


@admin_bp.get("/api/usuarios.csv")
@admin_api
def api_users_csv():
    """Descarga de los registrados (nombre, correo, número, fechas, estado) para Excel/Sheets."""
    import csv
    import io

    from flask import Response

    labels = {"approved": "Con acceso", "pending": "Pendiente", "denied": "Rechazado"}
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["Nombre", "Correo", "WhatsApp", "Registro", "Inicio", "Último mensaje", "Mensajes",
                "Mensajes del mes", "Costo del mes (USD)", "Acceso"])
    rows = _user_rows()
    _add_costs(rows)
    for r in rows:
        w.writerow([_csv_text(r["name"]), _csv_text(r["email"]), r["phone"], (r["registered_at"] or "")[:16].replace("T", " "),
                    (r["created_at"] or "")[:16].replace("T", " "), (r["last_message_at"] or "")[:16].replace("T", " "),
                    r["messages"], r["month_messages"], f"{r['cost_usd']:.4f}", labels.get(r["status"], r["status"])])
    fname = f"finmate-usuarios-{dt.date.today().isoformat()}.csv"
    return Response("\ufeff" + buf.getvalue(), mimetype="text/csv; charset=utf-8",
                    headers={"Content-Disposition": f"attachment; filename={fname}"})


def _csv_text(value) -> str:
    """Excel y Sheets ejecutan como fórmula lo que empieza con = + - @. El nombre y el
    correo los escribe cualquiera, así que se les antepone un apóstrofo."""
    v = str(value or "")
    return "'" + v if v.lstrip()[:1] in ("=", "+", "-", "@") or v[:1] in ("\t", "\r", "\n") else v


def approval_message(name) -> str:
    """WhatsApp que recibe el usuario cuando el admin aprueba su acceso."""
    nombre = f" {name.split()[0]}" if name else ""
    link = f"{settings.PANEL_BASE_URL.rstrip('/')}/panel/"
    return (
        f"¡Hola{nombre}! Tu acceso a Finmate fue aprobado 🎉\n\n"
        "Desde ahora puedes escribirme por aquí cuando quieras: te cuento cómo se mueven tus acciones, "
        "te aviso de noticias y resultados importantes, y anoto tus gastos.\n\n"
        "📰 *Tus noticias, a tu medida*\n"
        "Cada noticia que te mande trae botones 1, 2 y 3 para que me digas qué tan relevante fue "
        "(3 = muy relevante):\n"
        "• Nivel 3: te llega por el chat durante el día\n"
        "• Nivel 2: va en tus resúmenes de inicio y cierre de jornada\n"
        "• Nivel 1: solo si me preguntas por el tema\n"
        "No es blanco o negro: si algo te parece 1, no desaparece de inmediato. Te lo voy mostrando "
        "cada vez menos, hasta que tus notas confirmen que no te interesa. Mientras más califiques, "
        "mejor te conozco.\n\n"
        f"📱 *Tu app Finmate*\n{link}\n"
        "• Resumen: cómo va tu portafolio hoy\n"
        "• Inversiones: tus posiciones, ganancias y watchlist\n"
        "• Gastos: en qué se va tu plata cada mes\n"
        "• Ajustes: tu horario, tus avisos, cómo ves tus noticias y cómo te hablo\n"
        "Para entrar, pon tu número y te mando un código por aquí.\n\n"
        "📲 *Agrega el link a tu pantalla de inicio* para usarla como app:\n"
        "• iPhone: ábrelo en Safari → Compartir (□↑) → \"Agregar a inicio\"\n"
        "• Android: ábrelo en Chrome → menú ⋮ → \"Agregar a la pantalla principal\"\n\n"
        "¿Partimos? Cuéntame qué acciones tienes o cuáles te gustaría seguir."
    )


@admin_bp.post("/api/usuarios/<int:uid>/acceso")
@admin_api
def api_user_access(uid):
    """Aprobar, rechazar o volver a pendiente. Al aprobar se le avisa por WhatsApp."""
    from finmate.db.repository import set_access_status

    action = (_body().get("action") or "").lower()
    status = {"approve": "approved", "deny": "denied", "pending": "pending"}.get(action)
    if not status:
        return _err("Acción inválida (approve, deny o pending).")
    user = set_access_status(uid, status)
    if user is None:
        return _err("Usuario no encontrado.", 404)
    if status != "approved":
        from finmate.web import sessions

        sessions.close_all("user", uid)
    notified = None
    if status == "approved":
        try:
            from finmate.agent.setup_tools import set_onboarding_status

            set_onboarding_status(uid, "en_curso")
        except Exception:
            pass
        msg = approval_message(user.name)
        try:
            from finmate.whatsapp.messenger import WhatsAppMessenger

            notified = WhatsAppMessenger().send_message(user.phone, msg)
        except Exception as e:  # noqa: BLE001
            logger.warning(f"Admin: no pude avisar a {user.phone}: {e}")
            notified = False
        if notified:
            try:  # queda en el historial, así el bot sabe que ya le dio la bienvenida
                from finmate.db.repository import save_turn

                save_turn(uid, "assistant", msg)
            except Exception:
                pass
    logger.info(f"Admin {g.admin}: usuario {uid} → {status}")
    return jsonify({"ok": True, "status": status, "notified": notified})


# ── API: anuncios a todos los usuarios ──────────────────────────────────

@admin_bp.get("/api/anuncios")
@admin_api
def api_announcements():
    from finmate.admin import announcements as ann

    return jsonify({"history": ann.history(), "reach": ann.preview_counts("all"),
                    "test_reach": ann.preview_counts("test")})


@admin_bp.post("/api/anuncios")
@admin_api
def api_announcement_send():
    from finmate.admin import announcements as ann

    b = _body()
    try:
        a = ann.send(b.get("title") or "", b.get("body") or "", audience=(b.get("audience") or "all"), admin=g.admin)
    except ValueError as e:
        return _err(str(e))
    return jsonify({"announcement": a, "history": ann.history(), "reach": ann.preview_counts("all"),
                    "test_reach": ann.preview_counts("test")})


@admin_bp.post("/api/anuncios/redactar")
@admin_api
def api_announcement_draft():
    from finmate.admin import announcements as ann

    try:
        return jsonify(ann.draft_with_ai(_body().get("notes") or ""))
    except ValueError as e:
        return _err(str(e))
    except Exception as e:  # noqa: BLE001
        logger.warning(f"Admin: no pude redactar el anuncio: {e}")
        return _err("No pude redactarlo ahora. Intenta de nuevo en un momento.", 502)


@admin_bp.post("/api/anuncios/<int:aid>/cancelar")
@admin_api
def api_announcement_cancel(aid):
    from finmate.admin import announcements as ann

    a = ann.cancel_pending(aid)
    return jsonify({"announcement": a, "history": ann.history()}) if a else _err("Anuncio no encontrado.", 404)


# ── API: inbox (solicitudes + feedback) ─────────────────────────────────

def _feedback_new_count() -> int:
    try:
        from finmate.db.models import Feedback, get_session

        s = get_session()
        try:
            return s.query(Feedback).filter((Feedback.status.is_(None)) | (Feedback.status == "nuevo")).count()
        finally:
            s.close()
    except Exception:
        return 0


@admin_bp.get("/api/inbox")
@admin_api
def api_inbox():
    from finmate.db.models import ConversationTurn, Feedback, User, get_session

    s = get_session()
    try:
        pending = []
        for u in s.query(User).filter(User.access_status.in_(["pending", "denied"])).order_by(User.created_at.desc()).all():
            msgs = (s.query(ConversationTurn).filter_by(user_id=u.id, role="user")
                    .order_by(ConversationTurn.timestamp.desc()).limit(3).all())
            pending.append({"id": u.id, "name": u.name or "", "phone": u.phone.replace("whatsapp:", ""),
                            "email": u.email or "", "registered": bool(u.registered_at),
                            "status": u.access_status, "created_at": u.created_at.isoformat() if u.created_at else None,
                            "messages": [{"text": m.content[:300], "at": m.timestamp.isoformat()} for m in reversed(msgs)]})
        fbs = []
        for f, u in (s.query(Feedback, User).outerjoin(User, User.id == Feedback.user_id)
                     .order_by(Feedback.created_at.desc()).limit(200).all()):
            fbs.append({"id": f.id, "tipo": f.tipo, "rating": f.rating, "message": f.message,
                        "contact_ok": f.contact_ok, "created_at": f.created_at.isoformat() if f.created_at else None,
                        "status": f.status or "nuevo", "note": f.admin_note or "",
                        "user": {"name": (u.name if u else "") or "", "phone": u.phone.replace("whatsapp:", "") if u else ""}})
        return jsonify({"requests": pending, "feedback": fbs})
    finally:
        s.close()


@admin_bp.put("/api/feedback/<int:fid>")
@admin_api
def api_feedback_update(fid):
    from finmate.db.models import Feedback, get_session

    b = _body()
    s = get_session()
    try:
        f = s.get(Feedback, fid)
        if f is None:
            return _err("Feedback no encontrado.", 404)
        if "status" in b:
            if b["status"] not in ("nuevo", "en_curso", "resuelto", "descartado"):
                return _err("Estado inválido.")
            f.status = b["status"]
        if "note" in b:
            f.admin_note = str(b["note"] or "")[:2000]
        s.commit()
        return jsonify({"ok": True})
    finally:
        s.close()


# ── API: fuentes ────────────────────────────────────────────────────────

@admin_bp.get("/api/fuentes")
@admin_api
def api_sources():
    from finmate.admin import sources

    return jsonify({"sources": sources.catalog(), "ideas": sources.get_ideas()})


@admin_bp.post("/api/fuentes/<sid>/probar")
@admin_api
def api_source_test(sid):
    from finmate.admin import sources

    if not any(s["id"] == sid for s in sources.SOURCES):
        return _err("Fuente desconocida", 404)
    return jsonify(sources.test_source(sid))


@admin_bp.put("/api/fuentes/<sid>/nota")
@admin_api
def api_source_note(sid):
    from finmate.admin import sources

    try:
        sources.save_note(sid, _body().get("note", ""))
    except ValueError as e:
        return _err(str(e))
    return jsonify({"ok": True})



@admin_bp.get("/api/acceso-medios")
@admin_api
def api_news_access():
    from finmate.admin import news_access

    return jsonify(news_access.overview())


@admin_bp.post("/api/acceso-medios/chequear")
@admin_api
def api_news_access_check():
    from finmate.admin import news_access

    news_access.check()
    return jsonify(news_access.overview())


@admin_bp.post("/api/fondos/importar")
@admin_api
def api_funds_import():
    """Importa Excel diarios de la CMF (export «por fecha», todas las administradoras)."""
    from finmate.services import funds

    files = request.files.getlist("files")
    if not files:
        return _err("Elige uno o más archivos .xls de la CMF.")
    results = []
    for f in files[:20]:
        content = f.read(5 * 1024 * 1024 + 1)
        if len(content) > 5 * 1024 * 1024:
            results.append({"file": f.filename, "error": "archivo muy grande"})
            continue
        try:
            results.append({"file": f.filename, **funds.import_file(content)})
        except Exception as e:  # noqa: BLE001
            results.append({"file": f.filename, "error": str(e)[:160]})
    funds.prune()
    return jsonify({"results": results, "status": funds.status()})
