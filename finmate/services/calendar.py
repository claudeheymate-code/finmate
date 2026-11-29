"""
Finmate — Calendario unificado de fechas importantes.

Junta en una sola lista las fuentes de `data_sources/calendars.py`:
bancos centrales (Fed, Banco Central de Chile y, esta semana, los del mundo),
datos económicos (EE.UU. por FRED, Chile por el INE e Imacec), resultados de
empresas (los de tus activos y las grandes de la semana) y plazos de la CMF.

Guardado:
- Calendarios oficiales del año (Fed, Banco Central, INE) en kv_state, se
  refrescan una vez al día (job en main.py). Si una fuente falla, se queda la
  última versión buena.
- Forex Factory (semana actual, con pronósticos) cada 1 h; FRED cada 6 h;
  grandes empresas de la semana (Finnhub) cada 6 h; Alpha Vantage (3 meses de
  resultados) cada 24 h.

Las horas se muestran en la zona del usuario (por defecto America/Santiago).
"""
import datetime as dt
import logging
import re
import time
from typing import Iterable, Optional
from zoneinfo import ZoneInfo

from config import settings
from finmate.data_sources import calendars as src
from finmate.db.state_store import load_json, save_json

logger = logging.getLogger(__name__)

DEFAULT_TZ = getattr(settings, "TIMEZONE", "America/Santiago") or "America/Santiago"
MAX_BIG_EARNINGS = 10

OFFICIAL = {  # id -> (función, nombre para el admin)
    "fomc": (src.fetch_fomc, "Fed (FOMC)"),
    "bcch": (src.fetch_bcch, "Banco Central de Chile"),
    "ine": (src.fetch_ine, "INE Chile"),
}
TTL = {"fred": 6 * 3600, "forexfactory": 3600, "alpha": 24 * 3600, "big": 6 * 3600, "finnhub": 24 * 3600}

FLAG = {"US": "🇺🇸", "CL": "🇨🇱", "EU": "🇪🇺", "UK": "🇬🇧", "JP": "🇯🇵", "CN": "🇨🇳", "CA": "🇨🇦",
        "AU": "🇦🇺", "CH": "🇨🇭", "NZ": "🇳🇿"}
DIAS = ["Lun", "Mar", "Mié", "Jue", "Vie", "Sáb", "Dom"]
MESES = ["ene", "feb", "mar", "abr", "may", "jun", "jul", "ago", "sep", "oct", "nov", "dic"]

# Título de Forex Factory -> código del calendario (para no repetir lo que ya trae FRED
# y sumarle el pronóstico y el dato anterior).
# (patrón, código, ¿es el dato principal?) — del principal sale el pronóstico.
FF_MATCH = [
    (r"^CPI m/m", "CPI_US", True), (r"^Core CPI m/m|^CPI y/y", "CPI_US", False),
    (r"^Non-Farm Employment", "NFP", True), (r"Unemployment Rate|Average Hourly", "NFP", False),
    (r"GDP q/q", "GDP_US", True), (r"Core PCE", "PCE_US", True), (r"^Retail Sales m/m", "RETAIL_SALES_US", True),
    (r"Core Retail Sales", "RETAIL_SALES_US", False), (r"^PPI m/m", "PPI_US", True), (r"^Core PPI", "PPI_US", False),
    (r"JOLTS", "JOLTS_US", True), (r"UoM Consumer Sentiment", "SENTIMENT_US", True),
    (r"UoM Inflation", "SENTIMENT_US", False),
    (r"Federal Funds Rate", "FED_RATE", True), (r"FOMC Statement|FOMC Press", "FED_RATE", False),
    (r"FOMC Meeting Minutes", "FOMC_MINUTES", True),
]
# Títulos frecuentes de Forex Factory en español
FF_ES = {
    "ISM Manufacturing PMI": "PMI manufacturero ISM EE.UU.", "ISM Services PMI": "PMI de servicios ISM EE.UU.",
    "Unemployment Claims": "Solicitudes de subsidio por desempleo EE.UU.",
    "ADP Non-Farm Employment Change": "Empleo privado ADP EE.UU.",
    "CB Consumer Confidence": "Confianza del consumidor (Conference Board) EE.UU.",
    "Durable Goods Orders m/m": "Pedidos de bienes durables EE.UU.", "Prelim GDP q/q": "PIB EE.UU. (preliminar)",
    "Advance GDP q/q": "PIB EE.UU. (avance)", "Final GDP q/q": "PIB EE.UU. (final)",
    "Main Refinancing Rate": "Decisión de tasas del BCE", "Official Bank Rate": "Decisión de tasas del Banco de Inglaterra",
    "BOJ Policy Rate": "Decisión de tasas del Banco de Japón", "Overnight Rate": "Decisión de tasas del Banco de Canadá",
    "Cash Rate": "Decisión de tasas del Banco de Australia", "CPI y/y": "Inflación anual", "CPI m/m": "Inflación mensual",
    "Core CPI m/m": "Inflación subyacente mensual", "GDP q/q": "PIB trimestral", "GDP m/m": "PIB mensual",
    "Employment Change": "Creación de empleo", "Unemployment Rate": "Tasa de desempleo",
    "Retail Sales m/m": "Ventas minoristas", "Manufacturing PMI": "PMI manufacturero", "Services PMI": "PMI de servicios",
    "Flash Manufacturing PMI": "PMI manufacturero (preliminar)", "Flash Services PMI": "PMI de servicios (preliminar)",
    "Monetary Policy Statement": "Comunicado de política monetaria", "Press Conference": "Conferencia de prensa",
    "Average Hourly Earnings m/m": "Salarios por hora EE.UU.", "Non-Farm Employment Change": "Empleo (NFP) EE.UU.",
    "Core PCE Price Index m/m": "Inflación PCE subyacente EE.UU.",
}
COUNTRY_ES = {"EU": "zona euro", "UK": "Reino Unido", "JP": "Japón", "CN": "China", "CA": "Canadá",
              "AU": "Australia", "CH": "Suiza", "NZ": "Nueva Zelanda", "US": "EE.UU."}


# ── Guardado ───────────────────────────────────────────────────────────────
def _key(name: str) -> str:
    return f"calendar:{name}"


def _load(name: str) -> dict:
    data = load_json(_key(name), {})
    return data if isinstance(data, dict) else {}


def _store(name: str, events: list, error: Optional[str] = None) -> dict:
    old = _load(name)
    data = {"events": events if (events or not old.get("events")) else old.get("events", []),
            "updated": time.time() if events else old.get("updated"),
            "checked": time.time(), "error": error, "count": len(events) if events else old.get("count", 0)}
    save_json(_key(name), data)
    return data


def _fresh(name: str, ttl: int, fetch) -> list:
    """Eventos guardados de `name`; vuelve a bajar si pasaron `ttl` segundos."""
    data = _load(name)
    if data.get("events") is not None and time.time() - (data.get("checked") or 0) < ttl:
        return data.get("events") or []
    try:
        events = fetch() or []
        data = _store(name, events)
    except Exception as e:  # noqa: BLE001
        logger.warning(f"Calendario {name}: {e}")
        data = _store(name, [], error=str(e)[:200])
    return data.get("events") or []


def refresh_official() -> dict:
    """Baja los calendarios oficiales del año (job diario). Devuelve {id: nº eventos o error}."""
    result = {}
    for name, (fetch, _label) in OFFICIAL.items():
        try:
            events = fetch()
            _store(name, events)
            result[name] = len(events)
        except Exception as e:  # noqa: BLE001
            logger.warning(f"Calendario {name}: {e}")
            _store(name, [], error=str(e)[:200])
            result[name] = f"error: {str(e)[:120]}"
    return result


def _official(name: str) -> list:
    fetch, _ = OFFICIAL[name]
    evs = _fresh(name, 24 * 3600, fetch)
    if not evs and name == "bcch":
        return src.bcch_fallback()
    return evs


def status() -> list:
    """Estado de cada fuente del calendario, para el admin."""
    rows = []
    labels = {**{k: v[1] for k, v in OFFICIAL.items()}, "fred": "FRED (datos EE.UU.)",
              "forexfactory": "Forex Factory (semana, mundo)", "alpha": "Alpha Vantage (resultados 3 meses)"}
    for name, label in labels.items():
        d = _load(name)
        rows.append({"id": name, "name": label, "count": d.get("count", 0), "error": d.get("error"),
                     "updated": d.get("updated"), "checked": d.get("checked")})
    return rows


# ── Armado ─────────────────────────────────────────────────────────────────
def _rule_events(start: dt.date, end: dt.date) -> list:
    out = []
    for year in range(start.year, end.year + 1):
        out += src.imacec_dates(year) + src.cmf_deadlines(year)
    return out


def _ff_events() -> list:
    return _fresh("forexfactory", TTL["forexfactory"], src.fetch_forexfactory)


def _fred_events() -> list:
    return _fresh("fred", TTL["fred"], lambda: src.fetch_fred(days_ahead=60))


def _alpha_events() -> list:
    return _fresh("alpha", TTL["alpha"], src.fetch_alpha_earnings)


def earnings_for(symbols: Iterable[str], start: dt.date, end: dt.date) -> list:
    """Próximos resultados de estos símbolos (Alpha Vantage; si no, Finnhub por símbolo)."""
    syms = {s.upper() for s in symbols if s}
    if not syms:
        return []
    out, found = [], set()
    for e in _alpha_events():
        if e.get("symbol") in syms and start.isoformat() <= e["date"] <= end.isoformat():
            out.append(e)
            found.add(e["symbol"])
    for s in sorted(syms - found)[:15]:
        for e in _fresh(f"finnhub:{s}", TTL["finnhub"], lambda s=s: src.fetch_finnhub_earnings(s)):
            if start.isoformat() <= e["date"] <= end.isoformat():
                out.append(e)
    return out


def big_earnings(start: dt.date, end: dt.date, limit: int = MAX_BIG_EARNINGS) -> list:
    """Las grandes empresas que reportan en el rango (Finnhub), máx. 14 días."""
    end = min(end, start + dt.timedelta(days=14))
    evs = _fresh(f"big:{start.isoformat()}:{end.isoformat()}", TTL["big"], lambda: src.fetch_finnhub_range(start, end))
    return evs[:limit]


def _merge_ff(base: list, ff: list) -> list:
    """Suma pronóstico/dato anterior de Forex Factory a los eventos de EE.UU.
    que ya están (FRED, Fed) y agrega el resto de la semana (mundo)."""
    by_key = {}
    for e in base:
        if e.get("code"):
            by_key.setdefault((e["date"], e["code"]), e)
    extra = []
    for f in ff:
        title_en = f.get("title_en") or f.get("title") or ""
        hit = next(((c, main) for pat, c, main in FF_MATCH if re.search(pat, title_en)), None) \
            if f["country"] == "US" else None
        code, main = hit if hit else (None, False)
        target = by_key.get((f["date"], code)) if code else None
        if target:
            if main and f.get("forecast"):
                target["forecast"], target["previous"] = f["forecast"], f.get("previous")
                target["forecast_label"] = title_en
            if f.get("time"):
                target["time"], target["tz"] = f["time"], f.get("tz") or target.get("tz")
            continue
        if code and any(k[1] == code and k[0] == f["date"] for k in by_key):
            continue
        g = dict(f)
        g["code"] = code
        name = FF_ES.get(title_en, title_en)
        if f["country"] != "US":
            name = f"{name} ({COUNTRY_ES.get(f['country'], f['country'])})"
        elif "EE.UU." not in name and "Fed" not in name:
            name = f"{name} EE.UU."
        g["title"] = name
        extra.append(g)
    return base + extra


def _local(e: dict, tz_name: str) -> Optional[dt.datetime]:
    if not e.get("time"):
        return None
    try:
        tz = e.get("tz") or "America/New_York"
        if tz.startswith("UTC"):
            src_tz = dt.timezone(dt.timedelta(hours=int(tz[3:] or 0)))
        else:
            src_tz = ZoneInfo(tz)
        h, m = (int(x) for x in e["time"].split(":"))
        d = dt.date.fromisoformat(e["date"])
        return dt.datetime(d.year, d.month, d.day, h, m, tzinfo=src_tz).astimezone(ZoneInfo(tz_name))
    except Exception:  # noqa: BLE001
        return None


def events(start: dt.date, end: dt.date, *, symbols: Iterable[str] = (), followed: Iterable[str] = (),
           big: bool = False, min_impact: str = "media", tz_name: str = DEFAULT_TZ,
           countries: Optional[Iterable[str]] = None) -> list:
    """Eventos entre `start` y `end` (incluidos), ordenados por fecha y hora local.

    - `symbols`: resultados de estas empresas (siempre se incluyen).
    - `followed`: códigos de indicadores que sigue el usuario (siempre se incluyen).
    - `big`: suma las empresas grandes que reportan (Nasdaq).
    - `min_impact`: "alta" deja solo lo más importante (más lo seguido)."""
    followed = set(followed or ())
    syms = [s.upper() for s in symbols or ()]
    base = []
    for name in OFFICIAL:
        base += _official(name)
    base += _fred_events() + _rule_events(start, end)
    try:
        base = _merge_ff(base, _ff_events())
    except Exception as e:  # noqa: BLE001
        logger.warning(f"Calendario: no pude sumar Forex Factory: {e}")
    lo, hi = start.isoformat(), end.isoformat()
    rank = {"alta": 0, "media": 1, "baja": 2}
    keep = []
    for e in base:
        if not (lo <= e["date"] <= hi):
            continue
        if countries and e["country"] not in countries:
            continue
        if e.get("code") in followed or rank.get(e.get("impact"), 1) <= rank.get(min_impact, 1):
            keep.append(e)
    keep += earnings_for(syms, start, end)
    if big:
        mine = {e.get("symbol") for e in keep if e.get("symbol")}
        keep += [e for e in big_earnings(start, end) if e.get("symbol") not in mine]
    # sin repetidos (mismo día y título)
    seen, out = set(), []
    for e in keep:
        k = (e["date"], e.get("symbol") or e.get("code") or e["title"],
             e["title"] if (not e.get("code") or e.get("source") == "forexfactory") else "")
        if k in seen:
            continue
        seen.add(k)
        loc = _local(e, tz_name)
        e = dict(e)
        e["local_date"] = loc.date().isoformat() if loc else e["date"]
        e["local_time"] = loc.strftime("%H:%M") if loc else None
        e["mine"] = bool(e.get("symbol") and e["symbol"] in syms) or e.get("code") in followed
        out.append(e)
    out.sort(key=lambda e: (e["local_date"], e["local_time"] or "99", rank.get(e.get("impact"), 1), e["title"]))
    return out


# ── Texto para WhatsApp ────────────────────────────────────────────────────
def day_label(iso: str) -> str:
    d = dt.date.fromisoformat(iso)
    return f"{DIAS[d.weekday()]} {d.day} {MESES[d.month - 1]}"


def line(e: dict, with_day: bool = True) -> str:
    parts = []
    if with_day:
        parts.append(day_label(e["local_date"]))
    if e.get("local_time"):
        parts.append(e["local_time"])
    head = " ".join(parts)
    icon = "💼" if e.get("kind") == "resultados" else ("🏦" if e.get("kind") == "banco_central" else
                                                     ("📌" if e.get("kind") == "plazo" else FLAG.get(e["country"], "•")))
    txt = f"{'⭐' if e.get('mine') else icon} {e['title']}"
    extra = []
    if e.get("kind") == "resultados":
        if e.get("note"):
            extra.append(e["note"])
        if e.get("forecast"):
            extra.append(f"EPS esperado {e['forecast']}")
    else:
        if e.get("forecast"):
            extra.append(f"pronóstico {e['forecast']}" + (f" (ant. {e['previous']})" if e.get("previous") else ""))
        if e.get("note") and e.get("kind") in ("banco_central", "plazo") or (e.get("note") or "").startswith("Fecha estimada"):
            extra.append(e["note"][0].lower() + e["note"][1:])
    return (f"• *{head}* — " if head else "• ") + txt + (f" · {' · '.join(extra)}" if extra else "")


def agenda_text(events_: list, title: str = "🗓️ *Agenda de la semana*", empty: str = "") -> str:
    if not events_:
        return empty
    lines = [title]
    current = None
    for e in events_:
        if e["local_date"] != current:
            current = e["local_date"]
            lines.append(f"\n*{day_label(current)}*")
        lines.append(line(e, with_day=False))
    return "\n".join(lines)


# ── Por usuario ────────────────────────────────────────────────────────────
def user_context(user_id: Optional[int]) -> tuple:
    """(símbolos del portafolio + watchlist, indicadores que sigue)."""
    syms, followed = [], []
    if not user_id:
        return syms, followed
    try:
        from finmate.services.daily_brief import _user_symbols
        syms = _user_symbols(user_id)[0]
    except Exception:  # noqa: BLE001
        pass
    try:
        from finmate.db.news_repo import get_economic_indicators
        followed = list(get_economic_indicators(user_id) or [])
    except Exception:  # noqa: BLE001
        pass
    return syms, followed


def for_user(user_id: Optional[int], start: dt.date, end: dt.date, *, big: bool = False,
             min_impact: str = "alta", tz_name: str = DEFAULT_TZ) -> list:
    syms, followed = user_context(user_id)
    return events(start, end, symbols=syms, followed=followed, big=big, min_impact=min_impact, tz_name=tz_name)


def _today(tz_name: str) -> dt.date:
    return dt.datetime.now(ZoneInfo(tz_name)).date()


def week_agenda(user_id: Optional[int], tz_name: str = DEFAULT_TZ, today: Optional[dt.date] = None) -> str:
    """Agenda de lunes a domingo (o desde hoy) para el resumen del lunes."""
    today = today or _today(tz_name)
    end = today + dt.timedelta(days=6 - today.weekday())
    evs = for_user(user_id, today, end, big=True, min_impact="alta", tz_name=tz_name)
    return agenda_text(evs[:25])


def tomorrow_lines(user_id: Optional[int], tz_name: str = DEFAULT_TZ, today: Optional[dt.date] = None) -> list:
    """Lo de mañana que le importa al usuario (para el cierre de jornada)."""
    today = today or _today(tz_name)
    t = today + dt.timedelta(days=1)
    if t.weekday() >= 5:  # viernes -> lo del lunes
        t = today + dt.timedelta(days=7 - today.weekday())
    evs = [e for e in for_user(user_id, t, t, min_impact="alta", tz_name=tz_name) if e["local_date"] == t.isoformat()]
    return [line(e, with_day=False) for e in evs[:8]], t


def today_lines(user_id: Optional[int], tz_name: str = DEFAULT_TZ, today: Optional[dt.date] = None) -> list:
    today = today or _today(tz_name)
    evs = [e for e in for_user(user_id, today, today, min_impact="alta", tz_name=tz_name)
           if e["local_date"] == today.isoformat()]
    return [line(e, with_day=False) for e in evs[:8]]
