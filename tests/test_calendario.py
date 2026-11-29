"""Calendario unificado: fuentes, armado, textos, jornada, recordatorios y tools."""
import datetime as dt
import json
import pathlib

import pytest

from finmate.data_sources import calendars as src
from finmate.services import calendar as cal

FIX = pathlib.Path(__file__).parent / "fixtures" / "calendar"

FED_HTML = """
<div class="panel"><h4><a id="1">2026 FOMC Meetings</a></h4>
<div class="row fomc-meeting"><div class="fomc-meeting__month col"><strong>Jan/Feb</strong></div>
<div class="fomc-meeting__date col">31-1</div></div>
<div class="row fomc-meeting"><div class="fomc-meeting__month col"><strong>December</strong></div>
<div class="fomc-meeting__date col">8-9*</div></div>
<div class="row fomc-meeting"><div class="fomc-meeting__month col"><strong>August</strong></div>
<div class="fomc-meeting__date col">22 (notation vote)</div></div></div>
<div class="panel"><h4><a id="2">2027 FOMC Meetings</a></h4>
<div class="row fomc-meeting"><div class="fomc-meeting__month col"><strong>October</strong></div>
<div class="fomc-meeting__date col">26-27</div></div>
<div class="row fomc-meeting"><div class="fomc-meeting__month col"><strong>November</strong></div>
<div class="fomc-meeting__date col">16-17</div></div></div>
"""

BCCH_HTML = """<div><h3>Calendario de Política Monetaria 2027</h3>
<h4>Reuniones de Política Monetaria (RPM) 2027</h4><ul><li>Lunes 25 y martes 26 de enero</li>
<li>Martes 30 de marzo</li></ul><h4>Informes de Política Monetaria (IPoM) 2027</h4>
<ul><li>Miércoles 31 de marzo</li></ul><h4>Minutas RPF 2026</h4><ul><li>1 de diciembre</li></ul>
<h3>Calendario de Informe de Sistemas de Pago del año 2027</h3><p>Miércoles 4 de agosto</p></div>"""

INE_TEXT = """CALENDARIO 2026
INDICADORES DE COYUNTURA INE
ÍNDICE DE PRECIOS AL
CONSUMIDOR (IPC) 8:00
Día 8 6 6 8 8 8 8 7 8 8 6 7
Período dic-25 ene-26 feb-26
EMPLEO NACIONAL 9:00
Día 29 27 30 29 29 30 31 28 30 29 27 30
INFORMALIDAD LABORAL 9:00
Día 3 5 5 3
"""


# ── Fuentes ────────────────────────────────────────────────────────────────

def test_fomc_decision_segundo_dia_y_excepciones():
    evs = src.parse_fomc(FED_HTML)
    decisions = {e["date"]: e for e in evs if e["code"] == "FED_RATE"}
    assert "2026-02-01" in decisions                       # "Jan/Feb 31-1" -> 1 de febrero
    assert decisions["2026-12-09"]["time"] == "14:00" and "proyecciones" in decisions["2026-12-09"]["note"]
    assert decisions["2027-10-27"]["impact"] == "media" and "sin decisión" in decisions["2027-10-27"]["title"]
    assert decisions["2027-11-17"]["impact"] == "alta"
    assert not any(e["date"].startswith("2026-08") for e in evs)  # votos por escrito no cuentan
    minutes = [e for e in evs if e["code"] == "FOMC_MINUTES"]
    assert any(e["date"] == "2026-12-30" for e in minutes)      # 3 semanas después


def test_banco_central_chile():
    evs = src.parse_bcch(BCCH_HTML)
    got = {(e["code"], e["date"]) for e in evs}
    assert ("BCCh_RATE", "2027-01-26") in got                    # reunión de 2 días: el segundo
    assert ("BCCh_RATE", "2027-03-30") in got and ("BCCh_IPOM", "2027-03-31") in got
    assert ("BCCh_RPF_MINUTES", "2026-12-01") in got
    assert not any(e["date"] == "2027-08-04" for e in evs)       # Informe de Sistemas de Pago no se toma
    assert set(src.BCCH_FALLBACK) >= {"BCCh_RATE", "BCCh_IPOM"} and "2027-03-30" in src.BCCH_FALLBACK["BCCh_RATE"]


def test_ine_ipc_y_desempleo():
    evs = src.parse_ine_text(INE_TEXT)
    ipc = [e for e in evs if e["code"] == "IPC_CL"]
    assert len(ipc) == 12 and ipc[11]["date"] == "2026-12-07" and ipc[0]["time"] == "08:00"
    assert any(e["code"] == "UNEMPLOYMENT_CL" and e["date"] == "2026-12-30" for e in evs)
    assert not any("INFORMALIDAD" in e["title"].upper() for e in evs)


def test_reglas_imacec_y_cmf():
    im = src.imacec_dates(2027)
    assert im[0]["date"] == "2027-01-04"                          # 1 ene feriado, 2-3 fin de semana
    assert [e["date"] for e in src.cmf_deadlines(2027)] == ["2027-03-31", "2027-05-30", "2027-09-13", "2027-11-29"]


def test_forexfactory_filtra_y_traduce():
    evs = src.parse_forexfactory(json.loads((FIX / "ff_semana.json").read_text()))
    assert evs and all(e["country"] == "US" or e["kind"] == "banco_central" or e["country"] == "CN" for e in evs)
    nfp = next(e for e in evs if e["title_en"].startswith("Non-Farm"))
    assert nfp["forecast"] and nfp["tz"] == "America/New_York" and nfp["time"] == "08:30"
    assert not any("Speaks" in e["title"] for e in evs)


def test_resultados_alpha_y_finnhub():
    csv_text = "symbol,name,reportDate,fiscalDateEnding,estimate,currency\nAAPL,Apple Inc,2027-01-28,2026-12-31,2.35,USD\n"
    a = src.parse_alpha_csv(csv_text)
    assert a[0]["symbol"] == "AAPL" and a[0]["forecast"] == "2.35" and a[0]["kind"] == "resultados"
    f = src.parse_finnhub_range([{"symbol": "CRM", "date": "2026-12-02", "hour": "amc", "epsEstimate": 2.41},
                                 {"symbol": "TINY", "date": "2026-12-02"}])
    assert [e["symbol"] for e in f] == ["CRM"] and f[0]["note"] == "después del cierre"


# ── Armado ─────────────────────────────────────────────────────────────────

@pytest.fixture
def feed(monkeypatch):
    """Eventos de prueba para la semana del lunes 30 nov 2026."""
    official = {
        "fomc": [src.ev("2026-12-09", "Decisión de tasas de la Fed (FOMC)", kind="banco_central", code="FED_RATE",
                        time="14:00", tz="America/New_York", impact="alta", source="fomc")],
        "bcch": [src.ev("2026-12-15", "Decisión de tasa del Banco Central (RPM)", kind="banco_central",
                        country="CL", code="BCCh_RATE", time="18:00", tz="America/Santiago", impact="alta")],
        "ine": [src.ev("2026-12-07", "IPC Chile (inflación)", country="CL", code="IPC_CL", time="08:00",
                       tz="America/Santiago", impact="alta")],
    }
    monkeypatch.setattr(cal, "OFFICIAL", {k: ((lambda k=k: official[k]), k) for k in official})
    monkeypatch.setattr(src, "fetch_fred", lambda **k: [
        src.ev("2026-12-04", "Informe de empleo EE.UU. (NFP y desempleo)", code="NFP", time="08:30",
               tz="America/New_York", impact="alta", source="fred"),
        src.ev("2026-12-01", "Vacantes laborales EE.UU. (JOLTS)", code="JOLTS_US", time="10:00",
               tz="America/New_York", impact="media", source="fred")])
    ff = src.parse_forexfactory(json.loads((FIX / "ff_semana.json").read_text()))
    monkeypatch.setattr(src, "fetch_forexfactory", lambda: ff)
    monkeypatch.setattr(src, "fetch_alpha_earnings", lambda: [
        src.ev("2026-12-02", "Resultados de Salesforce (CRM)", kind="resultados", symbol="CRM", forecast="2.41")])
    monkeypatch.setattr(src, "fetch_finnhub_range", lambda a, b: [
        src.ev("2026-12-03", "Resultados de AVGO", kind="resultados", symbol="AVGO", source="finnhub")])
    return official


def test_events_une_fuentes_suma_pronostico_y_marca_lo_mio(feed):
    start = dt.date(2026, 11, 30)
    evs = cal.events(start, start + dt.timedelta(days=16), symbols=["CRM"], followed=["JOLTS_US"], big=True,
                     min_impact="alta")
    titles = [e["title"] for e in evs]
    nfp = [e for e in evs if e.get("code") == "NFP"]
    assert len(nfp) == 1 and nfp[0]["forecast"]                    # FRED + pronóstico de Forex Factory, sin repetir
    assert nfp[0]["local_time"] == "10:30"                          # 8:30 Nueva York = 10:30 Chile (verano)
    assert any(e.get("code") == "JOLTS_US" and e["mine"] for e in evs)  # impacto medio, pero lo sigue
    crm = next(e for e in evs if e.get("symbol") == "CRM")
    assert crm["mine"] and "⭐" in cal.line(crm)
    assert any(e.get("symbol") == "AVGO" for e in evs)              # grande de la semana
    assert "Decisión de tasas de la Fed (FOMC)" in titles and "IPC Chile (inflación)" in titles
    assert any(e["country"] == "CL" and e["code"] == "GDP_CL" for e in evs)  # Imacec por regla
    assert [e["local_date"] for e in evs] == sorted(e["local_date"] for e in evs)


def test_agenda_y_manana(feed):
    text = cal.agenda_text(cal.events(dt.date(2026, 11, 30), dt.date(2026, 12, 6), min_impact="alta"))
    assert text.startswith("🗓️ *Agenda de la semana*") and "*Vie 4 dic*" in text and "10:30" in text
    lines, day = cal.tomorrow_lines(None, today=dt.date(2026, 12, 4))   # viernes -> lunes
    assert day == dt.date(2026, 12, 7) and any("IPC Chile" in ln for ln in lines)


def test_bcch_usa_respaldo_si_falla(monkeypatch):
    monkeypatch.setattr(cal, "OFFICIAL", {"fomc": (lambda: [], "x"), "bcch": (lambda: [], "y"), "ine": (lambda: [], "z")})
    monkeypatch.setattr(src, "bcch_fallback", lambda: [src.ev("2026-12-15", "RPM", kind="banco_central",
                                                              country="CL", code="BCCh_RATE", impact="alta")])
    evs = cal.events(dt.date(2026, 12, 14), dt.date(2026, 12, 16), min_impact="alta")
    assert any(e.get("code") == "BCCh_RATE" for e in evs)


# ── Jornada, recordatorios y tools ─────────────────────────────────────────

def test_resumen_cierre_trae_manana_y_lunes_trae_semana():
    from finmate.services import daily_brief

    facts = {"agenda_manana": ["• *10:30* — 🇺🇸 Empleo"], "agenda_manana_dia": (dt.date.today() + dt.timedelta(days=1)).isoformat()}
    assert "🗓️ *Mañana*" in daily_brief.bullets(facts, "end")
    facts = {"agenda_semana": "🗓️ *Agenda de la semana*\n\n*Lun 30 nov*\n• x", "agenda_hoy": ["• y"]}
    out = daily_brief.bullets(facts, "start")
    assert "Agenda de la semana" in out and "🗓️ *Hoy*" not in out


def test_recordatorio_solo_sin_jornada_y_una_vez():
    from finmate.alerts.macro_alerts import check_macro_reminders

    class M:
        def __init__(self):
            self.sent = []

        def send_message(self, to, body):
            self.sent.append((to, body))
            return True

    day = dt.date(2026, 12, 9)
    e_fed = {**src.ev(day, "Decisión de tasas de la Fed (FOMC)", kind="banco_central", code="FED_RATE", impact="alta"),
             "local_date": day.isoformat(), "local_time": "16:00", "mine": False}
    e_other = {**src.ev(day, "Algo menor", impact="media", country="EU"), "local_date": day.isoformat(), "mine": False}
    users = [(1, "whatsapp:+1", "America/Santiago", "A"), (2, "whatsapp:+2", "America/Santiago", "B")]
    m = M()
    args = dict(today=dt.date(2026, 12, 8), users=users, events_for=lambda uid, d, tz: [e_fed, e_other],
                workday_enabled=lambda uid: uid == 2)
    assert check_macro_reminders(m, **args) == 1
    assert m.sent[0][0] == "whatsapp:+1" and "Fed" in m.sent[0][1] and "Algo menor" not in m.sent[0][1]
    assert check_macro_reminders(m, **args) == 0                    # no repite el mismo día


def test_tools_calendario(feed, monkeypatch):
    from finmate.agent import calendar_tools, tools

    monkeypatch.setattr(cal, "_today", lambda tz: dt.date(2026, 11, 30))
    out = tools.run_tool("get_calendar", {"dias": 7, "tipo": "bancos_centrales"}, user_id=None)
    assert "Error interno" in out                                    # necesita usuario
    out = calendar_tools.tool_get_calendar(None, {"dias": 16, "tipo": "bancos_centrales"})
    assert "Fed" in out and "Banco Central" in out and "IPC Chile" not in out
    out = calendar_tools.tool_get_earnings_date({"symbol": "crm"})
    assert "CRM" in out and "Mié 2 dic" in out
    assert "EE.UU." in calendar_tools.tool_get_us_release_calendar()
    assert any(t["name"] == "get_calendar" for t in tools.TOOLS)
