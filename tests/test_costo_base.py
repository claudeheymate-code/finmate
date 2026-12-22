"""Costo variable de la base de datos (Neon) en Admin → Costos."""
import datetime as dt

import pytest

from finmate.admin import subscriptions as subs
from finmate.db.state_store import load_json, save_json
from finmate.services import db_meter
from tests.test_admin import H, admin  # noqa: F401


@pytest.fixture(autouse=True)
def limpio(monkeypatch):
    monkeypatch.setattr(db_meter, "_last", None)
    monkeypatch.setattr(db_meter, "_pending", 0.0)


def test_suma_solo_el_tiempo_encendida():
    for t in (0, 60, 120, 7200):       # tres consultas seguidas y otra dos horas después
        db_meter.touch(t)
    assert db_meter._pending == 60 + 60 + 300


def test_no_despierta_la_base_para_guardar(monkeypatch):
    called = []
    monkeypatch.setattr("finmate.db.state_store.load_json", lambda *a: called.append(a))
    db_meter.touch(0)
    db_meter.touch(100)
    db_meter.flush(now=1000)
    assert not called and db_meter._pending == 100


def test_costo_y_proyeccion():
    save_json("usage:neon:2027-01", {"awake_seconds": 100 * 3600})
    save_json(db_meter.SINCE_KEY, "2026-12-22T16:00")
    u = db_meter.month_usage("launch", now=dt.datetime(2027, 1, 11))
    assert u["cu_hours"] == 25 and u["cost_usd"] == pytest.approx(2.65)
    assert u["projected_usd"] == pytest.approx(2.65 * 3.1, abs=0.01)
    assert db_meter.month_usage("scale", now=dt.datetime(2027, 1, 11))["cost_usd"] == pytest.approx(5.55)
    save_json(db_meter.SINCE_KEY, "2027-01-10T20:00")
    assert db_meter.month_usage("launch", now=dt.datetime(2027, 1, 11))["projected_usd"] is None


def test_admin_muestra_y_cambia_el_plan(admin):  # noqa: F811
    assert admin.get("/admin/api/resumen").get_json()["usage"]["neon"]["plan"] == "scale"
    assert admin.put("/admin/api/precios", headers=H, json={"neon_plan": "gratis"}).status_code == 400
    assert admin.put("/admin/api/precios", headers=H, json={"neon_plan": "launch"}).status_code == 200
    n = admin.get("/admin/api/resumen").get_json()["usage"]["neon"]
    assert n["plan"] == "launch" and n["price_cu_hour"] == 0.106


def test_neon_deja_de_figurar_gratis():
    old = load_json(subs.KEY, None)
    save_json(subs.KEY, [{"id": "a", "name": "Neon (Postgres)", "detail": "Base de datos", "cost": 0, "currency": "USD",
                          "cycle": "gratis", "renews_on": "", "url": "", "essential": False, "notes": "Plan gratis."}])
    row = subs.list_subscriptions()[0]
    assert row["cycle"] == "por uso" and row["essential"] and row["id"] == "a"
    subs.upsert({**row, "notes": "mía"})
    assert subs.list_subscriptions()[0]["notes"] == "mía"
    save_json(subs.KEY, old)
