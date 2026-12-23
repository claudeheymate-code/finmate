"""Tool del agente: estado de los bancos conectados (conectar se hace en el panel)."""


def tool_get_bank_connections(user_id: int, _input: dict) -> str:
    from config import settings
    from finmate.db.models import User, get_session
    from finmate.services import bank

    s = get_session()
    try:
        user = s.get(User, user_id)
    finally:
        s.close()
    if user is None or not bank.enabled_for(user.phone):
        return "La conexión con bancos todavía no está disponible en Finmate. Puede mandar su cartola en PDF o foto por aquí."
    url = f"{settings.PANEL_BASE_URL.rstrip('/')}/panel/gastos#bancos"
    rows = bank.connections(user_id)
    limits = ("Trae cuentas corrientes y vista; las compras con tarjeta de crédito no vienen detalladas "
              "(para esas, puede mandar el estado de cuenta en PDF).")
    if not rows:
        return f"No tiene bancos conectados. Se conectan en el panel: {url} (nunca por chat). {limits}"
    out = [f"• {r['bank']}: " + ("al día" if r["status"] == "active" else "hay que volver a conectarlo en el panel")
           + f", {r['imported']} movimientos" for r in rows]
    if any(r["test"] for r in rows):
        limits += " OJO: está en modo de prueba, el banco y sus movimientos son ficticios; díselo."
    return "Bancos conectados:\n" + "\n".join(out) + f"\nSe administran en {url}. {limits}"
