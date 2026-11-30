"""X (Twitter): cuentas, lectura sin repetir cobros, tope mensual, costos en el admin y tool."""
import datetime as dt

import pytest

from config import settings
from finmate.data_sources import x_posts
from finmate.services import x_feed

H = {"X-Finmate": "1"}
ADMIN = "claude.heymate@gmail.com"


class FakeX:
    """Simula la API de X: devuelve posts nuevos según since_id y cuenta lo pedido."""

    def __init__(self):
        now = dt.datetime.utcnow()
        self.posts = {"111": [
            {"id": str(100 + i), "text": f"Post {i} sobre $NVDA y la Fed", "created_at": (now - dt.timedelta(hours=3 + i)).isoformat() + "Z",
             "public_metrics": {"like_count": 10 * i, "retweet_count": i, "reply_count": 4}, "conversation_id": str(100 + i)}
            for i in range(1, 4)]}
        self.calls = []

    def __call__(self, path, params, client=None):
        self.calls.append((path, dict(params)))
        if path.startswith("/users/by/username/"):
            return {"data": {"id": "111", "username": path.rsplit("/", 1)[-1], "name": "Cuenta Prueba"}}
        if path.endswith("/tweets") and path.startswith("/users/"):
            since = int(params.get("since_id") or 0)
            data = [p for p in self.posts["111"] if int(p["id"]) > since]
            return {"data": data[: params["max_results"]], "meta": {"result_count": len(data)}}
        if path == "/tweets/search/recent":
            conv = params["query"].split()[0].split(":")[1]
            return {"data": [{"id": f"9{conv}{k}", "text": f"comentario {k}", "author_id": "7",
                              "created_at": dt.datetime.utcnow().isoformat() + "Z",
                              "public_metrics": {"like_count": k}} for k in range(2)],
                    "includes": {"users": [{"id": "7", "username": "lector"}]}}
        raise AssertionError(path)


@pytest.fixture(autouse=True)
def clean_x():
    """Cada test parte sin cuentas, sin posts guardados y sin consumo."""
    from finmate.db.models import XPost, get_session
    from finmate.db.state_store import save_json
    from finmate.services.usage import _month

    for k in (x_feed.ACCOUNTS_KEY, x_feed.STATE_KEY, f"usage:x:{_month()}", "admin:prices"):
        save_json(k, None)
    s = get_session()
    s.query(XPost).delete()
    s.commit()
    s.close()
    yield


@pytest.fixture
def fake(monkeypatch):
    f = FakeX()
    monkeypatch.setattr(x_posts, "_get", f)
    monkeypatch.setattr(settings, "X_BEARER_TOKEN", "test-token")
    monkeypatch.setattr(settings, "X_MONTHLY_BUDGET_USD", 5.0)
    return f


def test_cuentas_validan_y_aceptan_links():
    assert x_feed.add_account("https://x.com/FederalReserve?s=20")[0]["handle"] == "FederalReserve"
    x_feed.add_account("@federalreserve", comments=True)           # repetida: actualiza, no duplica
    accs = x_feed.accounts()
    assert len(accs) == 1 and accs[0]["comments"] is True
    with pytest.raises(ValueError):
        x_feed.add_account("no válida con espacios")
    assert x_feed.remove_account("FEDERALRESERVE") == []


def test_sin_token_o_sin_cuentas_no_lee_ni_cobra(monkeypatch):
    monkeypatch.setattr(settings, "X_BEARER_TOKEN", "")
    assert x_feed.poll()["skipped"] == "sin cuentas"
    x_feed.add_account("cuenta1")
    assert x_feed.poll()["skipped"] == "falta X_BEARER_TOKEN"
    assert x_feed.month_usage()["cost_usd"] == 0


def test_lee_una_vez_guarda_y_registra_costo(fake):
    x_feed.add_account("cuenta1")
    r = x_feed.poll()
    assert r["posts"] == 3 and not r["errors"]
    assert fake.calls[1][1]["max_results"] == 5 and "since_id" not in fake.calls[1][1]   # primera vez: pocos
    u = x_feed.month_usage()
    assert u["user_read"] == 1 and u["post_read"] == 3
    assert u["cost_usd"] == pytest.approx(1 * 0.010 + 3 * 0.005)
    # segunda vuelta: pide desde el último (since_id), no repite ni cobra lo mismo
    r2 = x_feed.poll()
    assert r2["posts"] == 0 and fake.calls[-1][1]["since_id"] == "103"
    assert not any(c[0].startswith("/users/by/") for c in fake.calls[2:])   # el id de la cuenta quedó guardado
    assert x_feed.month_usage()["post_read"] == 3


def test_comentarios_solo_si_la_cuenta_los_tiene(fake):
    x_feed.add_account("sin_coment")
    x_feed.poll()
    assert not any(c[0] == "/tweets/search/recent" for c in fake.calls)
    x_feed.add_account("sin_coment", comments=True)
    r = x_feed.poll()
    assert r["replies"] == 6                                        # 3 posts × 2 comentarios
    assert x_feed.month_usage()["reply_read"] == 6
    x_feed.poll()                                                   # no los vuelve a pedir
    assert sum(1 for c in fake.calls if c[0] == "/tweets/search/recent") == 3
    top = x_feed.comments_for("101")
    assert top[0]["username"] == "lector" and top[0]["likes"] == 1


def test_tope_mensual_pausa_la_lectura(fake, monkeypatch):
    monkeypatch.setattr(settings, "X_MONTHLY_BUDGET_USD", 0.0)
    x_feed.add_account("cuenta1")
    assert x_feed.poll()["skipped"] == "tope mensual alcanzado" and fake.calls == []


def test_tool_y_menciones(fake):
    from finmate.agent.tools import run_tool

    assert "no hay cuentas" in run_tool("get_x_posts", {}).lower()
    x_feed.add_account("cuenta1", comments=True)
    x_feed.poll()
    out = run_tool("get_x_posts", {"buscar": "NVDA", "comentarios": True})
    assert "@cuenta1" in out and "x.com/cuenta1/status/" in out and "↳ @lector" in out
    m = x_feed.mentions(["NVDA"])
    assert m and m[0]["likes"] == 30                                 # el más comentado primero
    assert x_feed.mentions(["AAPL"]) == []


def test_resumen_trae_en_x():
    from finmate.services import daily_brief

    facts = {"en_x": [{"user": "cuenta1", "text": "NVDA rompe máximos", "url": "https://x.com/cuenta1/status/1", "likes": 5}]}
    out = daily_brief.bullets(facts, "start")
    assert "🐦 *En X*" in out and "@cuenta1" in out


@pytest.fixture
def admin(app, monkeypatch):
    monkeypatch.setattr(settings, "ADMIN_DEV_LOGIN", True)
    c = app.test_client()
    assert c.post("/admin/api/dev-login", json={"email": ADMIN}, headers=H).status_code == 200
    return c


def test_admin_cuentas_y_costos(admin, fake):
    r = admin.post("/admin/api/x/cuentas", json={"handle": "@cuenta1", "comments": False, "note": "macro"}, headers=H)
    assert r.status_code == 200 and r.get_json()["accounts"][0]["handle"] == "cuenta1"
    assert admin.post("/admin/api/x/cuentas", json={"handle": "mal handle"}, headers=H).status_code == 400
    d = admin.post("/admin/api/x/leer", headers=H).get_json()
    assert d["result"]["posts"] == 3 and d["accounts"][0]["posts"] == 3
    usage = admin.get("/admin/api/resumen", headers=H).get_json()["usage"]
    assert usage["x"]["post_read"] == 3 and usage["x"]["cost_usd"] == pytest.approx(0.025)
    # precios editables
    u2 = admin.put("/admin/api/precios", json={"x": {"post_read": 0.01, "reply_read": 0.01}}, headers=H).get_json()
    assert u2["x"]["cost_usd"] == pytest.approx(0.010 + 3 * 0.01)
    assert admin.delete("/admin/api/x/cuentas/cuenta1", headers=H).get_json()["accounts"] == []
    page = admin.get("/admin/fuentes").get_data(as_text=True)
    assert 'id="x-card"' in page and 'id="u-x"' in page
