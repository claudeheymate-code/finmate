"""Resumen de gastos (lunes y fin de mes) y boletas leídas desde el panel."""
import base64
import datetime as dt
from types import SimpleNamespace

import pytest

from finmate.db import finance_repo, settings_repo
from finmate.services import receipts, spending

H = {"X-Finmate": "1"}
MONDAY = dt.date(2026, 12, 21)
JPG = base64.b64encode(b"\xff\xd8\xff\xe0" + b"0" * 50).decode()


class Messenger:
    def __init__(self, ok=True):
        self.sent, self.ok = [], ok

    def send_message(self, phone, text):
        self.sent.append((phone, text))
        return self.ok


_n = {"i": 0}


@pytest.fixture
def user(app, monkeypatch):
    from finmate.db.repository import get_or_create_user
    from finmate.db.state_store import save_json
    from finmate.services import workday

    _n["i"] += 1
    u = get_or_create_user(f"whatsapp:+5698800{_n['i']:04d}")
    monkeypatch.setattr(workday, "_approved_users", lambda: [(u.id, u.phone, "America/Santiago", "")])
    save_json(spending.SENT_KEY, {})
    return u


def add(u, amount, day, cat="Comidas", merchant="", **k):
    return finance_repo.add_transaction(u.id, amount, cat, merchant or "x", dt.datetime.combine(day, dt.time(12)),
                                        merchant=merchant, **k)


def D(n):
    return MONDAY - dt.timedelta(days=n)


def test_semana_son_los_7_dias_anteriores(user):
    add(user, -10000, D(1), "Comidas", "Jumbo")        # domingo
    add(user, -20000, D(7), "Carretes", "Bar")         # lunes pasado
    add(user, -5000, D(3), "Comidas", "Copec")
    add(user, -1000, D(2), "Comidas", "Kiosko")
    add(user, 900000, D(2), "Otros")                   # ingreso: no es gasto
    add(user, -99999, MONDAY)                          # hoy: va en la próxima
    add(user, -40000, D(8))                            # semana anterior
    t = spending.compose(user.id, "semana", MONDAY)
    assert "Del lunes 14 al domingo 20 de diciembre" in t
    assert "*$36.000* en 4 gastos, 10% menos que los 7 días anteriores ($40.000)" in t
    assert t.index("Carretes: $20.000 (56%)") < t.index("Comidas: $16.000 (44%)")
    assert "• Bar: $20.000, 14 de diciembre" in t and "Kiosko" not in t and "99.999" not in t


def test_mes_compara_con_el_anterior(user):
    add(user, -60000, dt.date(2026, 12, 31))
    add(user, -2000, dt.date(2026, 12, 1))
    add(user, 100000, dt.date(2026, 12, 5), "Otros")
    add(user, -31000, dt.date(2026, 11, 30))
    t = spending.compose(user.id, "mes", dt.date(2026, 12, 31))
    assert "gastos de diciembre" in t and "*$62.000* en 2 gastos, 100% más que noviembre ($31.000)" in t
    assert "Promedio por día: $2.000" in t and "Ingresos anotados: $100.000" in t


def test_cambio_de_anio(user):
    add(user, -1000, dt.date(2027, 1, 31))
    add(user, -500, dt.date(2026, 12, 31))
    assert "que diciembre ($500)" in spending.compose(user.id, "mes", dt.date(2027, 1, 31))
    assert "Del lunes 28 de diciembre al domingo 3 de enero" in spending.compose(user.id, "semana", dt.date(2027, 1, 4))


def test_se_manda_una_vez_y_solo_a_quien_usa_gastos(user):
    m = Messenger()
    assert spending.run("semana", MONDAY, m) == 0 and not m.sent       # nunca ha anotado nada
    add(user, -1000, D(20))
    assert spending.run("semana", MONDAY, m) == 1
    assert "No tienes gastos anotados esta semana" in m.sent[0][1]
    assert spending.run("semana", MONDAY, m) == 0 and len(m.sent) == 1
    assert spending.run("semana", MONDAY + dt.timedelta(days=7), m) == 1


def test_se_puede_apagar(user):
    add(user, -1000, D(1))
    settings_repo.set_notification_settings(user.id, spend_weekly_enabled=False)
    m = Messenger()
    assert spending.run("semana", MONDAY, m) == 0 and spending.run("mes", dt.date(2026, 12, 31), m) == 1


def test_ventana_cerrada_llega_cuando_escribe(user, window_closed):
    add(user, -1000, D(1))
    m = Messenger()
    assert spending.run("semana", MONDAY, m) == 0 and not m.sent
    assert spending.deliver_pending(user.phone, m, today=MONDAY) == 1 and "$1.000" in m.sent[0][1]
    assert spending.deliver_pending(user.phone, m, today=MONDAY) == 0
    spending.run("semana", MONDAY + dt.timedelta(days=7), m)
    assert spending.deliver_pending(user.phone, m, today=MONDAY + dt.timedelta(days=30)) == 0      # ya no sirve


def test_horarios_programados(monkeypatch):
    import main

    monkeypatch.setattr(main.BackgroundScheduler, "start", lambda self: None)
    jobs = {j.id: j for j in main.start_scheduler().get_jobs()}
    tz = jobs["spending_week"].trigger.timezone
    after = dt.datetime(2026, 12, 22, 12, tzinfo=tz)
    assert jobs["spending_week"].trigger.get_next_fire_time(None, after).isoformat()[:16] == "2026-12-28T08:00"
    assert jobs["spending_month"].trigger.get_next_fire_time(None, after).isoformat()[:16] == "2026-12-31T20:00"


def test_fecha_en_hora_de_chile(monkeypatch):
    real = dt.datetime

    class Late(dt.datetime):
        @classmethod
        def now(cls, tz=None):
            return real(2026, 12, 22, 1, 30, tzinfo=dt.timezone.utc).astimezone(tz)      # 22:30 del 21 en Chile

    monkeypatch.setattr(finance_repo.dt, "datetime", Late)
    assert finance_repo.today_local() == dt.date(2026, 12, 21)


# ── Boletas ─────────────────────────────────────────────────────────────

@pytest.fixture
def claude(monkeypatch):
    from finmate.agent import orchestrator

    box = SimpleNamespace(out={"legible": True, "gastos": []}, calls=[], fail=False)

    def create(**k):
        box.calls.append(k)
        if box.fail:
            raise RuntimeError("x")
        return SimpleNamespace(content=[SimpleNamespace(type="tool_use", input=box.out)], usage=None)

    client = SimpleNamespace(messages=SimpleNamespace(create=create))
    client.with_options = lambda **k: client
    monkeypatch.setattr(orchestrator, "_client", client)
    return box


def post(client, data=JPG):
    return client.post("/api/finanzas/boleta", json={"data": data}, headers=H)


def gasto(**k):
    return {"monto": 12990, "moneda": "CLP", "comercio": "Jumbo", "fecha": "2026-12-20", "categoria": "Comidas", **k}


def test_lee_y_no_guarda_hasta_confirmar(client, claude):
    claude.out["gastos"] = [gasto()]
    it = post(client).get_json()["items"]
    assert it == [{"amount": 12990, "original": None, "merchant": "Jumbo", "description": "", "category": "Comidas",
                   "date": it[0]["date"]}]
    q = "/api/finanzas/movimientos?anio=2026&mes=12"
    assert client.get(q).get_json()["items"] == []
    r = client.post("/api/finanzas/movimientos/lote", json={"items": [{**it[0], "date": "2026-12-20", "from_receipt": True}]},
                    headers=H)
    assert r.status_code == 201 and r.get_json()["saved"] == 1
    saved = client.get(q).get_json()["items"][0]
    assert saved["amount"] == -12990 and saved["has_receipt"] and saved["date"] == "2026-12-20"


def test_datos_raros_se_limpian(client, claude):
    claude.out["gastos"] = [gasto(fecha="2099-01-01", categoria="Inventada"), gasto(monto=-5), gasto(monto="x"),
                            gasto(monto=20.5, moneda="usd"), "basura"]
    items = post(client).get_json()["items"]
    assert len(items) == 2
    assert items[0]["date"] == finance_repo.today_local().isoformat() and items[0]["category"] == "Comidas"
    assert items[1]["amount"] is None and items[1]["original"] == "USD 20.5"


def test_archivos_invalidos_no_llegan_a_claude(client, claude, app):
    for bad in ("", "###", base64.b64encode(b"MZ hola").decode(),
                base64.b64encode(b"\xff\xd8\xff" + b"0" * receipts.MAX_BYTES).decode()):
        assert post(client, bad).status_code == 400
    assert app.test_client().post("/api/finanzas/boleta", json={"data": JPG}, headers=H).status_code == 401
    assert not claude.calls


def test_ilegible_error_y_tope_diario(client, claude, monkeypatch):
    claude.out = {"legible": False, "gastos": [gasto()]}
    assert "No alcanzamos a leer" in post(client).get_json()["error"]
    claude.fail = True
    assert "Intenta de nuevo" in post(client).get_json()["error"]
    monkeypatch.setattr(receipts, "MAX_PER_DAY", 2)
    assert "máximo" in post(client).get_json()["error"] and len(claude.calls) == 2


def test_lote_es_todo_o_nada(client):
    ok = {"amount": 100, "category": "Comidas", "date": "2026-12-01"}
    r = client.post("/api/finanzas/movimientos/lote", json={"items": [ok, {**ok, "amount": 0}]}, headers=H)
    assert r.status_code == 400 and "Gasto 2" in r.get_json()["error"]
    assert client.get("/api/finanzas/movimientos?anio=2026&mes=12").get_json()["items"] == []
    assert client.post("/api/finanzas/movimientos/lote", json={"items": []}, headers=H).status_code == 400


def test_editar_monto_y_fecha(app, client):
    t = client.post("/api/finanzas/movimientos", json={"amount": 100, "category": "Comidas", "date": "2026-12-01"},
                    headers=H).get_json()
    url = f"/api/finanzas/movimientos/{t['id']}"
    r = client.patch(url, json={"amount": "2500", "date": "2026-11-30", "merchant": "Kiosko"}, headers=H).get_json()
    assert (r["amount"], r["date"], r["merchant"]) == (-2500, "2026-11-30", "Kiosko")
    assert client.patch(url, json={"amount": 0}, headers=H).status_code == 400
    assert client.patch(url, json={"date": "2090-01-01"}, headers=H).status_code == 400
    otro = app.test_client()
    otro.post("/api/auth/dev-login", json={"phone": "+56988119911"}, headers=H)
    assert otro.patch(url, json={"amount": 1}, headers=H).status_code == 404


def test_tool_de_la_semana(user):
    from finmate.agent.tools import run_tool

    add(user, -7000, finance_repo.today_local())
    assert "$7.000" in run_tool("get_spending_week", {}, user_id=user.id, phone="x")
