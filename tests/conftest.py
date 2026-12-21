"""Configuración de tests: SQLite temporal, acceso de desarrollo y precios simulados.

Las variables de entorno se fijan ANTES de importar la app, porque
config/settings.py las lee al importarse.
"""
import os
import sys
import tempfile

_DB = os.path.join(tempfile.mkdtemp(prefix="finmate-tests-"), "test.db")
os.environ["DATABASE_URL"] = "sqlite:///" + _DB
os.environ["PANEL_DEV_LOGIN"] = "true"
os.environ["FLASK_DEBUG"] = "true"
os.environ["FLASK_SECRET_KEY"] = "test-secret"
os.environ.setdefault("FINNHUB_API_KEY", "test")
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import pytest  # noqa: E402

PRICES = {
    "AAPL": {"price": 342.37, "change_pct": -0.52, "is_closed": False},
    "MSFT": {"price": 468.20, "change_pct": 0.84, "is_closed": False},
    "TLT": {"price": 88.70, "change_pct": 0.31, "is_closed": False},
    "XOM": {"price": 104.60, "change_pct": -1.87, "is_closed": False},
    "NVDA": {"price": 186.64, "change_pct": 2.78, "is_closed": False},
}
PROFILES = {"AAPL": {"finnhubIndustry": "Technology"}, "MSFT": {"finnhubIndustry": "Technology"},
            "XOM": {"finnhubIndustry": "Energy"}}


@pytest.fixture(autouse=True)
def fake_market(monkeypatch):
    from finmate.services import quotes

    monkeypatch.setattr(quotes, "get_quote", lambda s: PRICES.get(s.upper()))
    monkeypatch.setattr(quotes, "get_profile", lambda s: PROFILES.get(s.upper(), {}))


@pytest.fixture(autouse=True)
def no_calendar_network(monkeypatch):
    """Los tests no bajan calendarios reales; los que los prueban ponen sus eventos."""
    from finmate.data_sources import calendars as src
    from finmate.services import calendar as cal

    for name in ("fetch_fomc", "fetch_bcch", "fetch_ine", "fetch_forexfactory", "fetch_alpha_earnings"):
        monkeypatch.setattr(src, name, lambda *a, **k: [])
    for name in ("fetch_fred", "fetch_finnhub_earnings", "fetch_finnhub_range"):
        monkeypatch.setattr(src, name, lambda *a, **k: [])
    monkeypatch.setattr(src, "bcch_fallback", lambda: [])
    monkeypatch.setattr(cal, "OFFICIAL", {k: (lambda: [], v[1]) for k, v in cal.OFFICIAL.items()})
    monkeypatch.setattr(cal, "_fresh", lambda name, ttl, fetch: fetch() or [])


@pytest.fixture(autouse=True)
def no_premium_network(monkeypatch):
    """Los tests no leen los RSS reales de los grandes medios (los que los prueban usan sus propios datos)."""
    from finmate.data_sources import premium_news

    premium_news._cache.clear()
    monkeypatch.setattr(premium_news, "_all_items", lambda feeds=None: [])


@pytest.fixture(autouse=True)
def whatsapp_window_open(monkeypatch):
    """Por defecto los usuarios de prueba escribieron hace poco (ventana de 24 h de WhatsApp
    abierta). Los tests de la ventana cerrada lo cambian con `window_closed`."""
    from finmate.services import workday

    monkeypatch.setattr(workday, "window_open", lambda *a, **k: True)


@pytest.fixture
def window_closed(monkeypatch):
    from finmate.services import workday

    monkeypatch.setattr(workday, "window_open", lambda *a, **k: False)


@pytest.fixture(scope="session", autouse=True)
def app():
    # Importar main corre init_db() (crea las tablas en la SQLite de tests).
    from main import app as flask_app

    flask_app.config.update(TESTING=True)
    return flask_app


_counter = {"n": 0}


@pytest.fixture
def client(app):
    """Cliente con sesión iniciada como un usuario nuevo (número único por test)."""
    _counter["n"] += 1
    c = app.test_client()
    r = c.post("/api/auth/dev-login", json={"phone": f"+5690000{_counter['n']:04d}"}, headers={"X-Finmate": "1"})
    assert r.status_code == 200, r.get_json()
    return c


def H():
    return {"X-Finmate": "1"}


@pytest.fixture(autouse=True)
def reset_security_guard():
    """Todos los tests salen de la misma IP: se reinician los límites entre tests."""
    from finmate.security import guard

    guard.reset()
    yield
    guard.reset()


@pytest.fixture(autouse=True)
def codigo_en_el_mismo_hilo(monkeypatch):
    """El código de ingreso se manda en un hilo aparte; en los tests, en el mismo."""
    from finmate.web import api

    monkeypatch.setattr(api, "CODE_IN_BACKGROUND", False)


@pytest.fixture(autouse=True)
def jornada_siempre_abierta(request, monkeypatch):
    """Los tests de alertas no deben depender de la hora a la que corren: la
    jornada se considera abierta, salvo en los tests de jornada (marcados)."""
    if request.node.get_closest_marker("jornada_real"):
        return
    from finmate.services import workday

    monkeypatch.setattr(workday, "in_workday", lambda *a, **k: True)


def pytest_configure(config):
    config.addinivalue_line("markers", "jornada_real: usa el horario de jornada real (no el abierto por defecto)")
