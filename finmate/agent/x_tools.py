"""
Finmate - Tool get_x_posts: posts (y comentarios) de las cuentas de X que se
siguen desde Admin → Fuentes. Lee solo lo ya guardado: no genera costo en X.
"""
import datetime as dt

from finmate.security import links
from finmate.services import x_feed


def _ago(iso: str) -> str:
    try:
        d = dt.datetime.utcnow() - dt.datetime.fromisoformat(iso)
    except Exception:  # noqa: BLE001
        return ""
    m = int(d.total_seconds() // 60)
    return f"hace {m} min" if m < 60 else (f"hace {m // 60} h" if m < 1440 else f"hace {m // 1440} d")


def tool_get_x_posts(tool_input: dict = None) -> str:
    tool_input = tool_input or {}
    if not x_feed.accounts():
        return "Todavía no hay cuentas de X configuradas para leer (se agregan en el panel de administrador)."
    try:
        hours = max(1, min(int(tool_input.get("horas") or 24), 24 * 7))
    except (TypeError, ValueError):
        hours = 24
    account = (tool_input.get("cuenta") or "").strip() or None
    query = (tool_input.get("buscar") or "").strip() or None
    posts = x_feed.recent(hours=hours, account=account, query=query, limit=12)
    if not posts:
        who = f"@{account.lstrip('@')}" if account else "las cuentas seguidas"
        return f"No hay posts de {who} en las últimas {hours} h" + (f" que mencionen «{query}»." if query else ".")
    links.allow(p["url"] for p in posts)
    lines = [f"🐦 *Posts en X* (últimas {hours} h)"]
    for p in posts:
        lines.append(f"\n• *@{p['username']}* · {_ago(p['created_at'])} · ❤️ {p['likes']} 🔁 {p['reposts']}\n"
                     f"  {x_feed.short(p, 280)}\n  {p['url']}")
        if tool_input.get("comentarios"):
            for c in x_feed.comments_for(p["id"], limit=3):
                lines.append(f"    ↳ @{c['username']}: {x_feed.short(c, 140)}")
    lines.append("\n_Cuentas seguidas: " + ", ".join("@" + a["handle"] for a in x_feed.accounts()) + "._")
    return "\n".join(lines)
