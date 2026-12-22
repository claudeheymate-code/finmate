"""La base de datos tiene que poder dormir fuera del horario de mercado."""
import datetime as dt
from zoneinfo import ZoneInfo

import pytest

from finmate.services import db_saver, workday

TZ = ZoneInfo("America/Santiago")
at = lambda d, h, m=0: dt.datetime(2026, 12, d, h, m, tzinfo=TZ)  # noqa: E731  (21 dic 2026 = lunes)


@pytest.fixture(autouse=True)
def limpio(monkeypatch):
    db_saver.reset()
    monkeypatch.setattr(workday, "_edge_times", None)
    monkeypatch.setattr(workday, "_last_tick", None)
    yield
    db_saver.reset()


@pytest.mark.parametrize("now,gap", [(at(21, 10), 0), (at(21, 18, 30), 0), (at(21, 18, 40), 30), (at(21, 7), 30),
                                     (at(21, 23, 30), 60), (at(21, 3), 60), (at(19, 12), 60)])
def test_tramos(now, gap):
    assert db_saver.gap_minutes(now) == gap


def test_todos_los_trabajos_despiertan_juntos():
    awake = set()
    for i in range(0, 24 * 60, 3):                      # un sábado completo
        now = at(19, 0) + dt.timedelta(minutes=i)
        for job in ("news", "watchlist", "alert_check"):
            if db_saver.due(job, now):
                awake.add(i // 5)
    assert len(awake) <= 25                              # antes: todos los tramos del día (288)


def test_jornada_llega_a_la_hora_sin_consultar_de_mas():
    workday._edge_times = {("America/Santiago", "21:15")}
    asked = [i for i in range(0, 180, 5) if workday.tick_needed(at(21, 20) + dt.timedelta(minutes=i))]
    assert 75 in asked                                   # 21:15 en punto
    assert len(asked) <= 9                               # y si no, solo una vez por tramo


def test_cambiar_la_jornada_relee_los_horarios(client):
    workday._edge_times = set()
    assert client.put("/api/avisos", json={"workday_start": "10:00"}, headers={"X-Finmate": "1"}).status_code == 200
    assert workday._edge_times is None


def test_flujo_de_precios_no_consulta_sin_movimiento():
    from finmate.realtime.price_stream import PriceStream

    t = {"t": 1000.0}
    s = PriceStream(api_key="k", symbols_fn=lambda: ["AAPL"], prev_close_fn=lambda x: 100.0, clock=lambda: t["t"])
    q = {"change_pct": 1.0}
    s.last = {"AAPL": 1}
    s.get_quote = lambda sym: q
    assert not s._worth_evaluating()
    q["change_pct"] = -5.2
    assert s._worth_evaluating() and not s._worth_evaluating()
    q["change_pct"] = -6.5
    assert s._worth_evaluating()                         # siguió moviéndose
    t["t"] += 400
    assert s._worth_evaluating()                         # reintento por si alguien nuevo lo sigue
