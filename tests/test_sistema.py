"""Admin → Sistema: el esquema calza con el código y nunca entrega el valor de una variable."""
import pathlib
import re

from finmate.admin import system
from tests.test_admin import H, admin  # noqa: F401

ROOT = pathlib.Path(__file__).parent.parent


def test_solo_admin(client):
    assert client.get("/admin/api/sistema", headers=H).status_code == 401


def test_nunca_sale_un_valor(admin, monkeypatch):  # noqa: F811
    for v in system.VARS:
        monkeypatch.setenv(v[0], "valor-secreto-123")
    r = admin.get("/admin/api/sistema", headers=H)
    assert r.status_code == 200 and "valor-secreto" not in r.get_data(as_text=True)
    d = r.get_json()
    assert d["loaded"] == d["total"] == len(system.VARS)


def test_estados(admin, monkeypatch):  # noqa: F811
    for v in system.VARS:
        monkeypatch.delenv(v[0], raising=False)
    monkeypatch.setenv("FINTOC_SECRET_KEY", "sk_test_x")
    monkeypatch.setenv("PANEL_DEV_LOGIN", "true")
    monkeypatch.setenv("DATABASE_URL", "x")
    d = admin.get("/admin/api/sistema", headers=H).get_json()
    st = {v["name"]: v["state"] for v in d["vars"]}
    assert (st["FINTOC_SECRET_KEY"], st["PANEL_DEV_LOGIN"], st["DATABASE_URL"]) == ("prueba", "peligro", "ok")
    assert (st["ANTHROPIC_API_KEY"], st["GUARDIAN_API_KEY"], st["FMP_API_KEY"]) == ("falta", "opcional", "sin_uso")
    nodes = {n["id"]: n["state"] for n in d["nodes"]}
    assert (nodes["fintoc"], nodes["claude"], nodes["neon"], nodes["guardian"]) == ("prueba", "falta", "ok", "opcional")


def test_el_mapa_no_tiene_piezas_sueltas():
    ids = {n["id"] for n in system.NODES} | {"fuentes", "railway"}
    assert all(a in ids and b in ids for a, b in system.EDGES)
    assert all(s[0] in ids for c in system.CASES for s in c["steps"])
    assert all(v[2] is None or v[2] in ids for v in system.VARS)
    assert {v[1] for v in system.VARS} == {g[0] for g in system.GROUPS}
    code = "".join(p.read_text(encoding="utf-8") for d in ("config", "finmate") for p in (ROOT / d).rglob("*.py")
                   if p.name != "system.py")
    assert not [v[0] for v in system.VARS if v[6] != "sin_uso" and not re.search(rf'"{v[0]}"', code)]
