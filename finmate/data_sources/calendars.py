"""
Finmate — Fuentes de calendario (fechas importantes del mercado).

Cada función baja y normaliza una fuente. Devuelven listas de eventos:
    {"date": "YYYY-MM-DD", "time": "HH:MM" | None, "tz": "America/New_York" | ...,
     "country": "US" | "CL" | "EU" | ..., "kind": "banco_central" | "dato" | "resultados" | "plazo",
     "code": código de indicador (el mismo de follow_indicator) o None,
     "title": texto en español, "impact": "alta" | "media" | "baja",
     "forecast": str | None, "previous": str | None, "symbol": str | None,
     "source": id de la fuente, "note": str | None}

Fuentes (todas gratis):
- Fed (FOMC): página oficial federalreserve.gov/monetarypolicy/fomccalendars.htm
- Banco Central de Chile: calendario de Política Monetaria y Financiera (RPM, IPoM, IEF)
- INE Chile: PDF "Calendario de indicadores de coyuntura" (IPC, desempleo, IPI, comercio, IPP)
- FRED: fechas oficiales de publicación de EE.UU. (IPC, empleo, PIB, PCE, ventas minoristas…)
- Forex Factory (feed JSON de Fair Economy): semana actual del mundo, con pronóstico y dato anterior
- Finnhub: resultados de las grandes empresas de la semana (hora y EPS estimado)
- Alpha Vantage: resultados de empresas de los próximos 3 meses (con la clave que ya existe)
- CMF: plazos legales de entrega de estados financieros (temporada de resultados en Chile)
"""
import csv
import datetime as dt
import html as _html
import io
import logging
import re
from typing import Optional

import httpx

from config import settings

logger = logging.getLogger(__name__)

TIMEOUT = 20
UA = {"User-Agent": "Mozilla/5.0 (compatible; FinmateBot/1.0; +https://web-production-3626a.up.railway.app)"}

FOMC_URL = "https://www.federalreserve.gov/monetarypolicy/fomccalendars.htm"
BCCH_URL = ("https://www.bcentral.cl/web/banco-central/noticias-y-publicaciones/prensa/"
            "calendario-de-politica-monetaria-y-financiera")
INE_URL = "https://www.ine.gob.cl/docs/default-source/prensa-y-comunicacion/calendario/calendario-de-publicaciones.pdf"
FF_URL = "https://nfs.faireconomy.media/ff_calendar_thisweek.json"
ALPHA_URL = "https://www.alphavantage.co/query"
FRED_URL = "https://api.stlouisfed.org/fred/release/dates"

MONTHS_EN = {m: i for i, m in enumerate(
    ["january", "february", "march", "april", "may", "june", "july", "august",
     "september", "october", "november", "december"], start=1)}
MONTHS_ES = {"enero": 1, "febrero": 2, "marzo": 3, "abril": 4, "mayo": 5, "junio": 6, "julio": 7,
             "agosto": 8, "septiembre": 9, "setiembre": 9, "octubre": 10, "noviembre": 11, "diciembre": 12}
MONTHS_ES_SHORT = {"ene": 1, "feb": 2, "mar": 3, "abr": 4, "may": 5, "jun": 6, "jul": 7, "ago": 8,
                   "sep": 9, "sept": 9, "oct": 10, "nov": 11, "dic": 12}

# Feriados fijos de Chile (para reglas de fechas estimadas)
CL_HOLIDAYS = {(1, 1), (5, 1), (5, 21), (6, 29), (8, 15), (9, 18), (9, 19), (10, 12), (11, 1), (12, 8), (12, 25)}

# Reuniones del FOMC sin decisión de tasas (la Fed lo anunció el 12 nov 2026).
FOMC_NO_DECISION = {"2027-10-27"}


def ev(date, title, *, kind="dato", country="US", code=None, time=None, tz=None, impact="media",
       forecast=None, previous=None, symbol=None, source="", note=None) -> dict:
    return {"date": date if isinstance(date, str) else date.isoformat(), "time": time, "tz": tz,
            "country": country, "kind": kind, "code": code, "title": title, "impact": impact,
            "forecast": forecast, "previous": previous, "symbol": symbol, "source": source, "note": note}


def _get(url: str, client: Optional[httpx.Client] = None, **kw) -> httpx.Response:
    c = client or httpx
    return c.get(url, headers=UA, timeout=TIMEOUT, follow_redirects=True, **kw)


def _text(html: str) -> str:
    t = re.sub(r"<script.*?</script>|<style.*?</style>", " ", html, flags=re.S | re.I)
    t = _html.unescape(re.sub(r"<[^>]+>", "\n", t))
    return re.sub(r"[ \t]+", " ", re.sub(r"\n\s*\n+", "\n", t))


# ── Fed ─────────────────────────────────────────────────────────────────────
def parse_fomc(html: str) -> list:
    """Reuniones del FOMC de todos los años de la página. La decisión sale el
    segundo día a las 14:00 de Nueva York (conferencia de prensa 14:30)."""
    out = []
    heads = [(m.start(), int(m.group(1))) for m in re.finditer(r"(\d{4}) FOMC Meetings</a>", html)]
    for k, (pos, year) in enumerate(heads):
        body = html[pos:heads[k + 1][0] if k + 1 < len(heads) else len(html)]
        rows = re.findall(r'fomc-meeting__month[^>]*><strong>([^<]+)</strong>.*?fomc-meeting__date[^>]*>([^<]+)<',
                          body, re.S)
        for month_txt, days_txt in rows:
            if "notation" in days_txt.lower() or "unscheduled" in days_txt.lower():
                continue
            sep = "*" in days_txt
            days = re.findall(r"\d{1,2}", days_txt)
            months = [MONTHS_EN.get(_full_month(p)) for p in month_txt.split("/")]
            months = [m for m in months if m]
            if not days or not months:
                continue
            last_day = int(days[-1])
            month = months[-1]
            # "Jan/Feb 31-1": el segundo día cae en el mes siguiente
            year_d = year
            try:
                d = dt.date(year_d, month, last_day)
            except ValueError:
                continue
            iso = d.isoformat()
            if iso in FOMC_NO_DECISION:
                out.append(ev(d, "Reunión de la Fed (sin decisión de tasas, solo estrategia)", kind="banco_central",
                              code="FED_RATE", impact="media", source="fomc", tz="America/New_York"))
                continue
            title = "Decisión de tasas de la Fed (FOMC)"
            note = "Con proyecciones económicas y conferencia de prensa" if sep else "Con conferencia de prensa"
            out.append(ev(d, title, kind="banco_central", code="FED_RATE", time="14:00", tz="America/New_York",
                          impact="alta", source="fomc", note=note))
            # Minutas: tres semanas después de la decisión
            out.append(ev(d + dt.timedelta(days=21), "Minutas de la Fed (FOMC)", kind="banco_central",
                          code="FOMC_MINUTES", time="14:00", tz="America/New_York", impact="media", source="fomc",
                          note="Fecha estimada: 3 semanas después de la reunión"))
    return out


def _full_month(p: str) -> str:
    p = p.strip().lower()
    for name in MONTHS_EN:
        if name.startswith(p[:3]):
            return name
    return p


def fetch_fomc(client=None) -> list:
    r = _get(FOMC_URL, client)
    r.raise_for_status()
    events = parse_fomc(r.text)
    if not events:
        raise RuntimeError("La página de la Fed no trajo reuniones (¿cambió el formato?)")
    return events


# ── Banco Central de Chile ─────────────────────────────────────────────────
_BCCH_SECTIONS = [
    (r"Reuniones de Política Monetaria", "Decisión de tasa del Banco Central (RPM)", "BCCh_RATE", "alta",
     "18:00", "Comunicado desde las 18:00"),
    (r"Informes de Política Monetaria", "Informe de Política Monetaria (IPoM)", "BCCh_IPOM", "media", "09:00", None),
    (r"Minutas RPM", "Minuta de la Reunión de Política Monetaria", "BCCh_MINUTES", "baja", None, None),
    (r"Minutas RPF", "Minuta de la Reunión de Política Financiera", "BCCh_RPF_MINUTES", "baja", None, None),
    (r"Reuniones de Política Financiera", "Reunión de Política Financiera del Banco Central", "BCCh_RPF", "baja",
     None, None),
    (r"Informes de Estabilidad Financiera", "Informe de Estabilidad Financiera (IEF)", "BCCh_IEF", "baja", None, None),
]


def parse_bcch(html: str) -> list:
    text = _text(html)
    lines = [ln.strip() for ln in text.split("\n") if ln.strip()]
    out, seen = [], set()
    cur = None  # (title, code, impact, time, note, year)
    for ln in lines:
        head = None
        for pat, title, code, impact, time, note in _BCCH_SECTIONS:
            m = re.search(pat + r".*?(\d{4})", ln)
            if m and len(ln) < 90:
                head = (title, code, impact, time, note, int(m.group(1)))
                break
        if head:
            cur = head
            continue
        if re.match(r"(Calendario|Informe de Sistemas)", ln):
            cur = None
            continue
        if not cur:
            continue
        m = re.search(r"(\d{1,2})(?:\s+de)?\s+([a-záéíóú]+)\s*$", ln.lower())
        if not m or m.group(2) not in MONTHS_ES or len(ln) > 60:
            if len(ln) > 60:
                cur = None
            continue
        title, code, impact, time, note, year = cur
        try:
            d = dt.date(year, MONTHS_ES[m.group(2)], int(m.group(1)))
        except ValueError:
            continue
        key = (code, d)
        if key in seen:
            continue
        seen.add(key)
        out.append(ev(d, title, kind="banco_central", country="CL", code=code, time=time, tz="America/Santiago",
                      impact=impact, source="bcch", note=note))
    return out


# Respaldo con las fechas oficiales publicadas por el Banco Central (se usa si la
# página no responde a un pedido automático). Actualizar en septiembre, cuando
# el Banco Central anuncia el calendario del año siguiente.
BCCH_FALLBACK = {
    "BCCh_RATE": ["2026-01-27", "2026-03-24", "2026-04-28", "2026-06-16", "2026-07-28", "2026-09-08", "2026-10-27",
                  "2026-12-15", "2027-01-26", "2027-03-30", "2027-04-27", "2027-06-15", "2027-07-27", "2027-08-31",
                  "2027-10-26", "2027-12-14"],
    "BCCh_IPOM": ["2026-03-25", "2026-06-17", "2026-09-09", "2026-12-16", "2027-03-31", "2027-06-16", "2027-09-01",
                  "2027-12-15"],
    "BCCh_IEF": ["2026-05-19", "2026-11-17", "2027-05-19", "2027-11-17"],
}


def bcch_fallback() -> list:
    out = []
    for _pat, title, code, impact, time, note in _BCCH_SECTIONS:
        for d in BCCH_FALLBACK.get(code, []):
            out.append(ev(d, title, kind="banco_central", country="CL", code=code, time=time, tz="America/Santiago",
                          impact=impact, source="bcch", note=note))
    return out


def fetch_bcch(client=None) -> list:
    r = _get(BCCH_URL, client)
    events = parse_bcch(r.text) if r.status_code == 200 else []
    if not events:
        raise RuntimeError(f"La página del Banco Central no trajo fechas (HTTP {r.status_code}); "
                           "se usan las fechas oficiales guardadas")
    return events


# ── INE Chile ──────────────────────────────────────────────────────────────
_INE_ROWS = [
    (r"CONSUMIDOR \(IPC\)", "IPC Chile (inflación)", "IPC_CL", "alta", "08:00"),
    (r"EMPLEO NACIONAL", "Desempleo Chile (INE)", "UNEMPLOYMENT_CL", "media", "09:00"),
    (r"PRODUCCI[ÓO]N\s+INDUSTRIAL \(IPI\)", "Producción industrial Chile (IPI)", "IPI_CL", "baja", "09:00"),
    (r"COMERCIO \(IAC\)", "Actividad del comercio Chile (IAC)", "IAC_CL", "media", "09:00"),
    (r"PRODUCTOR \(IPP\)", "Precios al productor Chile (IPP)", "IPP_CL", "baja", "09:00"),
]


def parse_ine_text(text: str) -> list:
    m = re.search(r"CALENDARIO\s+(\d{4})", text)
    if not m:
        return []
    year = int(m.group(1))
    out = []
    for pat, title, code, impact, time in _INE_ROWS:
        mm = re.search(pat + r"[^\n]*\n(?:[^\n]*\n){0,2}?D[íi]a\s+([\d\s]+)\n", text)
        if not mm:
            continue
        days = [int(x) for x in mm.group(1).split()]
        if len(days) != 12:
            continue
        for month, day in enumerate(days, start=1):
            try:
                out.append(ev(dt.date(year, month, day), title, country="CL", code=code, time=time,
                              tz="America/Santiago", impact=impact, source="ine"))
            except ValueError:
                pass
    return out


def fetch_ine(client=None) -> list:
    r = _get(INE_URL, client)
    r.raise_for_status()
    if not r.content.startswith(b"%PDF"):
        raise RuntimeError("El INE no devolvió el PDF del calendario")
    from pypdf import PdfReader

    text = "\n".join((p.extract_text() or "") for p in PdfReader(io.BytesIO(r.content)).pages)
    events = parse_ine_text(text)
    if not events:
        raise RuntimeError("No pude leer las fechas del PDF del INE (¿cambió el formato?)")
    return events


# ── Imacec y plazos de la CMF (reglas, no hay fuente publicada aquí) ──────
def imacec_dates(year: int) -> list:
    """El Banco Central publica el Imacec el primer día hábil de cada mes a las
    8:30 (regla; la fecha exacta puede moverse un día)."""
    out = []
    for month in range(1, 13):
        d = dt.date(year, month, 1)
        while d.weekday() >= 5 or (d.month, d.day) in CL_HOLIDAYS:
            d += dt.timedelta(days=1)
        out.append(ev(d, "Imacec (actividad económica Chile)", country="CL", code="GDP_CL", time="08:30",
                      tz="America/Santiago", impact="alta", source="regla",
                      note="Fecha estimada (primer día hábil del mes)"))
    return out


def cmf_deadlines(year: int) -> list:
    """Plazos de la CMF (NCG 431) para que las empresas chilenas entreguen sus
    estados financieros: 60 días tras marzo y septiembre, 75 tras junio y 90 tras
    diciembre. La mayoría reporta en las semanas previas."""
    out = []
    for close, days, label in ((dt.date(year - 1, 12, 31), 90, "anuales"), (dt.date(year, 3, 31), 60, "del 1er trimestre"),
                               (dt.date(year, 6, 30), 75, "del 2º trimestre"), (dt.date(year, 9, 30), 60, "del 3er trimestre")):
        out.append(ev(close + dt.timedelta(days=days), f"Vence el plazo de resultados {label} de empresas chilenas (CMF)",
                      kind="plazo", country="CL", code="RESULTADOS_CL", impact="media", source="cmf",
                      note="Las empresas suelen publicar sus resultados en las 2-3 semanas previas"))
    return out


# ── FRED (EE.UU.) ──────────────────────────────────────────────────────────
# release_id de FRED -> (título, código, impacto, hora de Nueva York)
FRED_RELEASES = {
    10: ("Inflación EE.UU. (IPC)", "CPI_US", "alta", "08:30"),
    50: ("Informe de empleo EE.UU. (NFP y desempleo)", "NFP", "alta", "08:30"),
    53: ("PIB EE.UU.", "GDP_US", "alta", "08:30"),
    54: ("Inflación PCE e ingreso/gasto personal EE.UU.", "PCE_US", "alta", "08:30"),
    9: ("Ventas minoristas EE.UU. (consumo)", "RETAIL_SALES_US", "media", "08:30"),
    46: ("Precios al productor EE.UU. (PPI)", "PPI_US", "media", "08:30"),
    192: ("Vacantes laborales EE.UU. (JOLTS)", "JOLTS_US", "media", "10:00"),
    91: ("Confianza del consumidor EE.UU. (U. de Michigan)", "SENTIMENT_US", "media", "10:00"),
    13: ("Producción industrial EE.UU.", "INDPRO_US", "baja", "09:15"),
}


def fetch_fred(days_ahead: int = 60, today: Optional[dt.date] = None, client=None) -> list:
    key = getattr(settings, "FRED_API_KEY", "")
    if not key:
        return []
    today = today or dt.date.today()
    end = today + dt.timedelta(days=days_ahead)
    out = []
    for rid, (title, code, impact, time) in FRED_RELEASES.items():
        try:
            r = _get(FRED_URL, client, params={
                "release_id": rid, "api_key": key, "file_type": "json", "realtime_start": today.isoformat(),
                "realtime_end": "9999-12-31", "include_release_dates_with_no_data": "true",
                "sort_order": "asc", "limit": 40})
            if r.status_code != 200:
                continue
            for item in r.json().get("release_dates", []):
                d = dt.date.fromisoformat(item["date"])
                if today <= d <= end:
                    out.append(ev(d, title, code=code, time=time, tz="America/New_York", impact=impact,
                                  source="fred"))
        except Exception as e:  # noqa: BLE001
            logger.warning(f"FRED release {rid}: {e}")
    return out


# ── Forex Factory (semana actual, mundo) ───────────────────────────────────
FF_COUNTRY = {"USD": "US", "EUR": "EU", "GBP": "UK", "JPY": "JP", "CNY": "CN", "CAD": "CA",
              "AUD": "AU", "CHF": "CH", "NZD": "NZ"}
_FF_CB = re.compile(r"(rate decision|cash rate|bank rate|policy rate|interest rate|federal funds|refinanc|"
                    r"monetary policy statement|main refi)", re.I)


def parse_forexfactory(items: list) -> list:
    out = []
    for it in items or []:
        impact = (it.get("impact") or "").lower()
        if impact not in ("high", "medium"):
            continue
        country = FF_COUNTRY.get(it.get("country") or "")
        if not country:
            continue
        try:
            when = dt.datetime.fromisoformat(it["date"])
        except Exception:  # noqa: BLE001
            continue
        title = (it.get("title") or "").strip()
        if "Speaks" in title:  # discursos: solo el del presidente de la Fed
            if country != "US" or "Fed Chair" not in title:
                continue
            title = "Discurso del presidente de la Fed"
        cb = bool(_FF_CB.search(title))
        # Fuera de EE.UU. solo interesan las decisiones de bancos centrales y los datos fuertes de China
        if country != "US" and not cb and not (country == "CN" and impact == "high"):
            continue
        if impact == "medium" and country != "US":
            continue
        out.append({**ev(when.date(), title, kind="banco_central" if cb else "dato", country=country,
                         time=when.strftime("%H:%M"), tz=_tz_from_offset(when),
                         impact="alta" if impact == "high" else "media",
                         forecast=(it.get("forecast") or None), previous=(it.get("previous") or None),
                         source="forexfactory"),
                    "utc": when.astimezone(dt.timezone.utc).isoformat(), "title_en": title})
    return out


def _tz_from_offset(when: dt.datetime) -> str:
    off = when.utcoffset()
    hours = int(off.total_seconds() // 3600) if off is not None else 0
    return {-5: "America/New_York", -4: "America/New_York"}.get(hours, f"UTC{hours:+d}")


def fetch_forexfactory(client=None) -> list:
    r = _get(FF_URL, client)
    if r.status_code == 429 or not r.text.strip().startswith("["):
        raise RuntimeError(f"Forex Factory no respondió (HTTP {r.status_code}, límite de consultas)")
    return parse_forexfactory(r.json())


# ── Resultados de empresas ─────────────────────────────────────────────────
# Grandes empresas de EE.UU. (para "quién reporta esta semana"): las más seguidas
# por capitalización. El calendario de Finnhub (clave gratis) trae todas las que
# reportan; aquí se filtran estas.
MEGACAPS = {
    "AAPL", "MSFT", "NVDA", "GOOGL", "GOOG", "AMZN", "META", "TSLA", "AVGO", "BRK.B", "LLY", "JPM", "V", "UNH", "XOM",
    "MA", "ORCL", "COST", "HD", "PG", "JNJ", "NFLX", "WMT", "ABBV", "BAC", "CRM", "KO", "CVX", "MRK", "AMD", "ADBE",
    "PEP", "TMO", "CSCO", "ACN", "MCD", "LIN", "ABT", "WFC", "DIS", "INTU", "QCOM", "IBM", "TXN", "CAT", "GE", "AMGN",
    "VZ", "PFE", "NOW", "GS", "MS", "UBER", "PLTR", "SNOW", "MU", "INTC", "NKE", "SBUX", "BA", "SHOP", "TSM", "ASML",
    "BABA", "SQM", "LTM", "BCH", "BSAC", "CCU", "ENIC", "AZO", "LULU", "FDX", "MDB", "PANW", "CRWD", "DELL", "HPQ",
}
_HOURS = {"bmo": "antes de la apertura", "amc": "después del cierre"}


def parse_finnhub_range(items: list) -> list:
    out = []
    for it in items or []:
        sym = (it.get("symbol") or "").upper()
        if sym not in MEGACAPS or not it.get("date"):
            continue
        eps = it.get("epsEstimate")
        out.append(ev(it["date"], f"Resultados de {sym}", kind="resultados", symbol=sym, impact="media",
                      forecast=(f"{eps:.2f}" if isinstance(eps, (int, float)) else None), source="finnhub",
                      note=_HOURS.get(it.get("hour") or "")))
    return out


def fetch_finnhub_range(start: dt.date, end: dt.date, client=None) -> list:
    key = getattr(settings, "FINNHUB_API_KEY", "")
    if not key:
        return []
    r = _get("https://finnhub.io/api/v1/calendar/earnings", client,
             params={"from": start.isoformat(), "to": end.isoformat(), "token": key})
    r.raise_for_status()
    return parse_finnhub_range(r.json().get("earningsCalendar") or [])


def parse_alpha_csv(text: str) -> list:
    out = []
    for row in csv.DictReader(io.StringIO(text or "")):
        sym = (row.get("symbol") or "").upper()
        date = row.get("reportDate") or ""
        if not sym or not re.match(r"\d{4}-\d{2}-\d{2}$", date):
            continue
        eps = (row.get("estimate") or "").strip() or None
        name = (row.get("name") or sym).strip()
        out.append(ev(date, f"Resultados de {name} ({sym})", kind="resultados", symbol=sym, impact="media",
                      forecast=eps, source="alpha"))
    return out


def fetch_alpha_earnings(horizon: str = "3month", client=None) -> list:
    key = getattr(settings, "ALPHA_VANTAGE_API_KEY", "")
    if not key:
        return []
    r = _get(ALPHA_URL, client, params={"function": "EARNINGS_CALENDAR", "horizon": horizon, "apikey": key})
    r.raise_for_status()
    if not r.text.startswith("symbol"):
        raise RuntimeError("Alpha Vantage no devolvió el calendario (¿límite diario de la clave?)")
    return parse_alpha_csv(r.text)


def fetch_finnhub_earnings(symbol: str, today: Optional[dt.date] = None, client=None) -> list:
    key = getattr(settings, "FINNHUB_API_KEY", "")
    if not key:
        return []
    today = today or dt.date.today()
    r = _get("https://finnhub.io/api/v1/calendar/earnings", client, params={
        "symbol": symbol, "from": today.isoformat(), "to": (today + dt.timedelta(days=120)).isoformat(), "token": key})
    if r.status_code != 200:
        return []
    out = []
    hours = _HOURS
    for it in r.json().get("earningsCalendar") or []:
        eps = it.get("epsEstimate")
        out.append(ev(it["date"], f"Resultados de {symbol}", kind="resultados", symbol=symbol.upper(),
                      impact="media", forecast=(f"{eps:.2f}" if isinstance(eps, (int, float)) else None),
                      source="finnhub", note=hours.get(it.get("hour") or "")))
    return out
