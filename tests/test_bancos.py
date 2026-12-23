"""Bancos conectados con Fintoc: conexión, importación, permisos y seguridad."""
import datetime as dt
import hashlib
import hmac
import json
import logging
import time

import httpx
import pytest

from config import settings
from finmate.data_sources import fintoc
from finmate.services import bank

H = {"X-Finmate": "1"}
TOKEN = "link_abc123_token_SECRETOSECRETO"
TODAY = dt.date.today()


def mov(i, amount, desc, day=None, **k):
    return {"id": i, "amount": amount, "currency": "CLP", "description": desc, "type": "other", "pending": False,
            "post_date": (day or TODAY).isoformat() + "T00:00:00Z", **k}


class FakeFintoc:
    def __init__(self):
        self.movs, self.calls, self.status, self.fail, self.link_id = [], [], "active", {}, "link_abc123"

    def __call__(self, method, url, headers=None, params=None, json=None, timeout=None):
        assert headers["Authorization"] == "sk_test_x"
        self.calls.append((method, url, params, json))
        path = httpx.URL(url).path
        req = httpx.Request(method, url)
        if method in self.fail:
            return httpx.Response(self.fail[method], json={"error": {"code": "boom", "message": TOKEN}}, request=req)
        link = {"id": self.link_id, "status": self.status, "holder_id": "111111111",
                "institution": {"id": "cl_banco_de_chile", "name": "Banco de Chile"},
                "accounts": [{"id": "acc_1", "currency": "CLP", "type": "checking_account"},
                             {"id": "acc_usd", "currency": "USD", "type": "checking_account"}]}
        if path.endswith("/link_intents"):
            return httpx.Response(200, json={"widget_token": "wt_1"}, request=req)
        if path.endswith("/links/exchange"):
            return httpx.Response(200, json={**link, "link_token": TOKEN}, request=req)
        if "/movements" in path:
            assert "acc_usd" not in path
            if "page=2" in url:
                return httpx.Response(200, json=self.movs[2:], request=req)
            head = {"link": '<https://api.fintoc.com/v1/accounts/acc_1/movements?page=2>; rel="next"'} if len(self.movs) > 2 else {}
            return httpx.Response(200, json=self.movs[:2], headers=head, request=req)
        return httpx.Response(200, json=link, request=req)


@pytest.fixture
def fake(monkeypatch):
    f = FakeFintoc()
    monkeypatch.setattr(settings, "FINTOC_SECRET_KEY", "sk_test_x")
    monkeypatch.setattr(settings, "FINTOC_PUBLIC_KEY", "pk_test_x")
    monkeypatch.setattr(settings, "FINTOC_WEBHOOK_SECRET", "whsec")
    monkeypatch.setattr(httpx, "request", f)
    monkeypatch.setattr(bank, "test_mode", lambda: False)
    monkeypatch.setattr(bank, "SYNC_IN_BACKGROUND", False)
    return f


def connect(c, since="mes"):
    r = c.post("/api/bancos", json={"exchange_token": "et_1", "since": since, "consent": True}, headers=H)
    assert r.status_code == 201, r.get_json()
    return r.get_json()["id"]


def txs(c):
    return c.get(f"/api/finanzas/movimientos?year={TODAY.year}&month={TODAY.month}").get_json()["items"]


def resync(bank_id):
    return bank.sync(bank_id)


def test_apagado_sin_claves(client, monkeypatch):
    monkeypatch.setattr(settings, "FINTOC_SECRET_KEY", "")
    assert client.get("/api/bancos").get_json() == {"enabled": False, "items": []}
    assert client.post("/api/bancos/conectar", json={"consent": True}, headers=H).status_code == 404
    assert "fintoc" not in client.get("/panel/gastos").headers["Content-Security-Policy"]


def test_pide_autorizacion(client, fake):
    assert client.post("/api/bancos/conectar", json={}, headers=H).status_code == 400
    assert client.post("/api/bancos", json={"exchange_token": "x"}, headers=H).status_code == 400
    assert not fake.calls
    assert client.post("/api/bancos/conectar", json={"consent": True}, headers=H).get_json() == {
        "widget_token": "wt_1", "public_key": "pk_test_x"}


def test_importa_una_sola_vez_y_categoriza(client, fake):
    fake.movs = [mov("m1", -12990, "COMPRA NACIONAL NETFLIX.COM"), mov("m2", -25400, "REDCOMPRA JUMBO LOS DOMINICOS"),
                 mov("m3", 900000, "REMUNERACION"), mov("m4", -5000, "algo raro"),
                 mov("m5", -7000, "pendiente", pending=True), mov("m6", -10, "usd", currency="USD"),
                 mov("m7", -80000, "Transferencia", type="transfer",
                     recipient_account={"holder_id": "11.111.111-1", "holder_name": "Yo Mismo"}),
                 mov("m8", -30000, "Transferencia", type="transfer",
                     recipient_account={"holder_id": "222222222", "holder_name": "Ana Soto"})]
    bid = connect(client)
    got = {t["amount"]: t for t in txs(client)}
    assert set(got) == {-12990, -25400, 900000, -5000, -30000}
    assert got[-12990]["category"] == "Suscripciones" and got[-25400]["category"] == "Comidas"
    assert got[-5000]["category"] == "Otros" and got[-30000]["merchant"] == "Ana Soto"
    assert all(t["from_bank"] and t["date"][:10] == TODAY.isoformat() for t in got.values())
    b = client.get("/api/bancos").get_json()["items"][0]
    assert b["bank"] == "Banco de Chile" and b["imported"] == 5 and b["status"] == "active"
    assert resync(bid) == 0 and len(txs(client)) == 5
    # Borrar un gasto no lo hace volver
    client.delete(f"/api/finanzas/movimientos/{got[-5000]['id']}", headers=H)
    assert resync(bid) == 0 and len(txs(client)) == 4


def test_no_duplica_lo_anotado_a_mano(client, fake):
    r = client.post("/api/finanzas/movimientos", json={"tipo": "gasto", "amount": 25400, "category": "Asados",
                                                      "description": "Asado", "date": TODAY.isoformat()}, headers=H)
    assert r.status_code == 201 and r.get_json()["maybe_duplicate"] is False
    # Dos cargos iguales: uno se une al manual, el otro es un gasto nuevo
    fake.movs = [mov("a", -25400, "JUMBO"), mov("b", -25400, "JUMBO")]
    bid = connect(client)
    got = txs(client)
    assert len(got) == 2 and {t["category"] for t in got} == {"Asados", "Comidas"}
    # Anotar después algo que ya llegó: avisa
    r = client.post("/api/finanzas/movimientos", json={"tipo": "gasto", "amount": 25400, "category": "Asados",
                                                      "date": TODAY.isoformat()}, headers=H)
    assert r.get_json()["maybe_duplicate"] is True
    # Desconectar borrando: lo escrito a mano se queda
    assert client.delete(f"/api/bancos/{bid}", json={"delete_data": True}, headers=H).status_code == 200
    assert [t["category"] for t in txs(client)] == ["Asados", "Asados"]


def test_aprende_la_categoria(client, fake):
    fake.movs = [mov("a", -1000, "KIOSKO DON LUIS 01"), mov("b", -2000, "KIOSKO DON LUIS 02")]
    bid = connect(client)
    first = txs(client)[0]
    r = client.patch(f"/api/finanzas/movimientos/{first['id']}", json={"category": "Comidas"}, headers=H).get_json()
    assert r["also_changed"] == 1 and {t["category"] for t in txs(client)} == {"Comidas"}
    fake.movs = [mov("c", -3000, "KIOSKO DON LUIS 03")]
    resync(bid)
    assert {t["amount"]: t["category"] for t in txs(client)}[-3000] == "Comidas"


def test_token_cifrado_y_fuera_de_logs_y_respuestas(client, fake, caplog):
    from finmate.db.models import BankLink, get_session
    from finmate.security.logfilter import redact

    bid = connect(client)
    s = get_session()
    enc = s.get(BankLink, bid).token_enc
    s.close()
    assert TOKEN not in enc and bank._decrypt(enc) == TOKEN
    assert TOKEN not in client.get("/api/bancos").get_data(as_text=True)
    fake.fail = {"GET": 500}
    with caplog.at_level(logging.DEBUG):
        resync(bid)
    assert TOKEN not in caplog.text and "500" in caplog.text
    for url in (f"/v1/links/{TOKEN}", f"/m?link_token={TOKEN}&x=1", "/v1/links/exchange?exchange_token=SECRETOSECRETO"):
        assert "SECRETOSECRETO" not in redact(url)


def test_cada_usuario_ve_solo_lo_suyo(app, client, fake):
    fake.movs = [mov("a", -1000, "X")]
    bid = connect(client)
    otro = app.test_client()
    otro.post("/api/auth/dev-login", json={"phone": "+56966660077"}, headers=H)
    assert otro.get("/api/bancos").get_json()["items"] == []
    assert otro.post(f"/api/bancos/{bid}/actualizar", headers=H).status_code == 404
    assert otro.delete(f"/api/bancos/{bid}", json={}, headers=H).status_code == 404
    assert app.test_client().get("/api/bancos").status_code == 401
    # Cuenta compartida: el mismo movimiento le llega a cada uno
    assert connect(otro) != bid and len(txs(otro)) == 1 and len(txs(client)) == 1


def test_vencida_y_reconectada_no_duplica(client, fake):
    fake.movs = [mov("a", -1000, "X")]
    bid = connect(client)
    fake.status = "login_required"
    resync(bid)
    assert client.get("/api/bancos").get_json()["items"][0]["status"] == "login_required"
    fake.status = "active"
    assert connect(client) == bid
    assert client.get("/api/bancos").get_json()["items"][0]["status"] == "active" and len(txs(client)) == 1


def test_desconectar_corta_en_fintoc(client, fake):
    fake.movs = [mov("a", -1000, "X")]
    bid = connect(client)
    fake.fail = {"PATCH": 500}          # Fintoc caído: no decimos que quedó cortado
    assert client.delete(f"/api/bancos/{bid}", json={}, headers=H).status_code == 502
    assert len(client.get("/api/bancos").get_json()["items"]) == 1
    fake.fail = {}
    assert client.delete(f"/api/bancos/{bid}", json={}, headers=H).status_code == 200
    assert fake.calls[-1][0] == "PATCH" and fake.calls[-1][3] == {"active": False}
    assert client.get("/api/bancos").get_json()["items"] == [] and len(txs(client)) == 1
    fake.link_id = "link_nuevo"         # reconecta de cero: no se repite
    connect(client)
    assert len(txs(client)) == 1


def test_actualizar_con_limite_y_maximo_de_bancos(client, fake):
    bid = connect(client)
    assert client.post(f"/api/bancos/{bid}/actualizar", headers=H).status_code == 429
    for i in (2, 3):
        fake.link_id = f"link_{i}"
        connect(client)
    fake.link_id = "link_4"
    r = client.post("/api/bancos", json={"exchange_token": "e", "consent": True}, headers=H)
    assert r.status_code == 400 and fake.calls[-1][0] == "PATCH"      # la sobrante no queda activa


def test_sin_acceso_no_se_lee_el_banco(client, fake):
    from finmate.db.models import BankLink, User, get_session

    bid = connect(client)
    s = get_session()
    s.get(User, s.get(BankLink, bid).user_id).access_status = "blocked"
    s.commit()
    s.close()
    n = len(fake.calls)
    assert resync(bid) == 0 and len(fake.calls) == n


def _event(app, event, secret="whsec", t=None):
    raw, t = json.dumps(event).encode(), int(t or time.time())
    sig = hmac.new(secret.encode(), f"{t}.".encode() + raw, hashlib.sha256).hexdigest()
    return app.test_client().post("/fintoc/webhook", data=raw, content_type="application/json",
                                  headers={"Fintoc-Signature": f"t={t},v1={sig}"})


def test_webhook(app, client, fake, monkeypatch):
    fake.movs = [mov("a", -1000, "X")]
    connect(client)
    fake.movs = [mov("a", -1000, "X"), mov("b", -2000, "Y")]
    ev = {"type": "account.refresh_intent.succeeded", "data": {"refreshed_object_id": "acc_1"}}
    assert _event(app, ev, secret="otro").status_code == 403
    assert _event(app, ev, t=time.time() - 900).status_code == 403
    assert app.test_client().post("/fintoc/webhook", json=ev).status_code == 403
    assert len(txs(client)) == 1
    assert _event(app, ev).status_code == 200 and len(txs(client)) == 2
    gone = {"type": "account.refresh_intent.movements_removed", "data": {"movements_removed": ["b"]}}
    assert _event(app, gone).status_code == 200 and len(txs(client)) == 1
    _event(app, {"type": "link.credentials_changed", "data": {"id": "link_abc123"}})
    assert client.get("/api/bancos").get_json()["items"][0]["status"] == "login_required"
    monkeypatch.setattr(settings, "FINTOC_WEBHOOK_SECRET", "")
    assert _event(app, ev, secret="").status_code == 403


def test_paginacion_no_sale_de_fintoc():
    assert fintoc._next_url('<https://api.fintoc.com/v1/x?page=2>; rel="next", <https://api.fintoc.com/v1/x?page=9>; rel="last"').endswith("page=2")
    assert fintoc._next_url('<https://api.fintoc.com.malo.cl/x>; rel="next"') is None
    assert fintoc._next_url("") is None


def test_politica_de_contenido(client, fake):
    csp = client.get("/panel/gastos").headers["Content-Security-Policy"]
    assert "script-src 'self' https://js.fintoc.com;" in csp and "frame-src 'self' https://*.fintoc.com" in csp
    assert "fintoc" not in client.get("/admin/").headers["Content-Security-Policy"]


@pytest.mark.parametrize("raw,want", [("COMPRA NACIONAL JUMBO", "Jumbo"), ("REDCOMPRA  COPEC", "Copec"), ("PAGO", "Pago"),
                                      ("Compra Débito Uber Eats", "Uber Eats")])
def test_nombre_del_comercio(raw, want):
    assert bank.merchant_of(mov("x", -1, raw)) == want


def test_desde_cuando():
    d = dt.date(2027, 1, 15)
    assert [bank.start_date(c, d) for c in ("mes", "3meses", "anio", "??")] == [
        dt.date(2027, 1, 1), dt.date(2026, 11, 1), dt.date(2027, 1, 1), dt.date(2027, 1, 1)]


def test_bot_nunca_pide_claves(client, fake):
    from finmate.agent.tools import run_tool

    connect(client)
    from finmate.db.models import BankLink, get_session
    s = get_session()
    uid = s.query(BankLink).order_by(BankLink.id.desc()).first().user_id
    s.close()
    out = run_tool("get_bank_connections", {}, user_id=uid, phone="x")
    assert "Banco de Chile" in out and TOKEN not in out


def test_con_claves_de_prueba_solo_la_ve_el_administrador(app, fake, monkeypatch):
    monkeypatch.setattr(bank, "test_mode", lambda: "_test_" in settings.FINTOC_SECRET_KEY)
    monkeypatch.setattr(settings, "WHATSAPP_RECIPIENTS", ["whatsapp:+56966660088"])
    dueno, otro = app.test_client(), app.test_client()
    dueno.post("/api/auth/dev-login", json={"phone": "+56966660088"}, headers=H)
    otro.post("/api/auth/dev-login", json={"phone": "+56966660089"}, headers=H)
    r = dueno.get("/api/bancos").get_json()
    assert r["enabled"] and r["test"]
    assert not otro.get("/api/bancos").get_json()["enabled"]
    assert otro.post("/api/bancos/conectar", json={"consent": True}, headers=H).status_code == 404
    monkeypatch.setattr(settings, "FINTOC_SECRET_KEY", "sk_live_x")
    assert otro.get("/api/bancos").get_json()["enabled"]


def test_primera_lectura_espera_a_fintoc_sin_perder_historial(client, fake, monkeypatch):
    """Recién conectado, Fintoc aún no lee el banco: se insiste y no se recorta el historial."""
    monkeypatch.setattr(bank, "WAITS", (0, 0, 0))
    real, n = fake.__call__, {"links": 0}
    old = TODAY - dt.timedelta(days=40)

    def slow(method, url, **k):
        r = real(method, url, **k)
        path = httpx.URL(url).path
        if "/movements" in path and n["links"] < 3:
            return httpx.Response(200, json=[], request=r.request)
        if path.startswith("/v1/links/link_"):
            n["links"] += 1
            body = r.json()
            body["accounts"][0].update(refreshed_at=None if n["links"] < 3 else "2026-12-23T10:00:00Z")
            return httpx.Response(200, json=body, request=r.request)
        return r

    monkeypatch.setattr(httpx, "request", slow)
    fake.movs = [mov("viejo", -1000, "X", day=old)]
    connect(client, "3meses")
    b = client.get("/api/bancos").get_json()["items"][0]
    assert n["links"] == 3 and b["last_sync"] and b["imported"] == 1
    since = [c[2]["since"] for c in fake.calls if "/movements" in c[1]]
    assert len(set(since)) == 1 and since[0] <= old.isoformat()


def test_actualizar_va_al_banco_aunque_fintoc_no_lo_permita(client, fake, monkeypatch):
    bid = connect(client)
    monkeypatch.setattr(bank, "MANUAL_SYNC_SECONDS", 0)
    fake.movs = [mov("a", -1000, "X")]
    assert client.post(f"/api/bancos/{bid}/actualizar", headers=H).status_code == 200
    assert any(c[0] == "POST" and c[1].endswith("/refresh_intents") for c in fake.calls) and len(txs(client)) == 1
    fake.fail, fake.movs = {"POST": 403}, [mov("a", -1000, "X"), mov("b", -2000, "Y")]
    assert client.post(f"/api/bancos/{bid}/actualizar", headers=H).status_code == 200
    assert len(txs(client)) == 2


def test_lo_ficticio_se_borra(client, fake, monkeypatch):
    monkeypatch.setattr(bank, "test_mode", lambda: "_test_" in settings.FINTOC_SECRET_KEY)
    monkeypatch.setattr(bank, "enabled_for", lambda phone: True)
    client.post("/api/finanzas/movimientos", json={"tipo": "gasto", "amount": 777, "category": "Otros",
                                                  "date": TODAY.isoformat()}, headers=H)
    fake.movs = [mov("a", -1000, "X")]
    bid = connect(client)
    assert client.get("/api/bancos").get_json()["items"][0]["test"] is True and len(txs(client)) == 2
    assert bank.purge_test() == 0                                     # sigue en prueba: no toca nada
    client.delete(f"/api/bancos/{bid}", json={"delete_data": False}, headers=H)
    assert [t["amount"] for t in txs(client)] == [-777]
    connect(client)
    monkeypatch.setattr(settings, "FINTOC_SECRET_KEY", "sk_live_x")
    assert bank.purge_test() == 1 and [t["amount"] for t in txs(client)] == [-777]
    assert client.get("/api/bancos").get_json()["items"] == []
