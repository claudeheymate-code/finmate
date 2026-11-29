"""
Finmate - Tools del calendario unificado (services/calendar.py).

- get_calendar: fechas importantes de los próximos días (bancos centrales,
  datos económicos de EE.UU. y Chile, resultados de empresas, plazos CMF),
  marcando lo que el usuario tiene o sigue.
- get_earnings_date: cuándo presenta resultados una empresa.
"""
import datetime as dt

from finmate.services import calendar as cal

_KINDS = {"bancos_centrales": {"banco_central"}, "datos": {"dato"}, "resultados": {"resultados"},
          "plazos": {"plazo"}}
_COUNTRIES = {"eeuu": {"US"}, "us": {"US"}, "chile": {"CL"}, "cl": {"CL"},
              "mundo": {"EU", "UK", "JP", "CN", "CA", "AU", "CH", "NZ"}}


def tool_get_calendar(user_id, tool_input: dict = None) -> str:
    tool_input = tool_input or {}
    try:
        days = max(1, min(int(tool_input.get("dias") or 7), 60))
    except (TypeError, ValueError):
        days = 7
    kinds = _KINDS.get((tool_input.get("tipo") or "").lower())
    countries = _COUNTRIES.get((tool_input.get("pais") or "").lower())
    solo_mio = bool(tool_input.get("solo_lo_mio"))
    tz = cal.DEFAULT_TZ
    start = cal._today(tz)
    end = start + dt.timedelta(days=days - 1)
    syms, followed = cal.user_context(user_id)
    evs = cal.events(start, end, symbols=syms, followed=followed, big=days <= 14 and not solo_mio,
                     min_impact="alta" if days > 14 else "media", tz_name=tz, countries=countries)
    if kinds:
        evs = [e for e in evs if e.get("kind") in kinds]
    if solo_mio:
        evs = [e for e in evs if e.get("mine")]
    if not evs:
        return (f"No encontré fechas importantes en los próximos {days} días con ese filtro. "
                "Puede que alguna fuente no haya respondido; prueba de nuevo más tarde.")
    title = f"🗓️ *Fechas importantes — próximos {days} días*"
    text = cal.agenda_text(evs[:40], title=title)
    if len(evs) > 40:
        text += f"\n\n_…y {len(evs) - 40} más. Pídeme un rango más corto o un tipo (bancos centrales, datos, resultados)._"
    text += ("\n\n_⭐ = lo que tienes o sigues. Horas de Chile. Fuentes: Fed, Banco Central, INE, FRED, Forex Factory, "
             "Finnhub/Alpha Vantage y CMF._")
    return text


def tool_get_earnings_date(tool_input: dict = None) -> str:
    symbol = ((tool_input or {}).get("symbol") or "").upper().strip()
    if not symbol:
        return "Dime de qué empresa (ticker, ej. AAPL)."
    start = cal._today(cal.DEFAULT_TZ)
    evs = cal.earnings_for([symbol], start, start + dt.timedelta(days=120))
    if not evs:
        return (f"No encontré una fecha de resultados para {symbol} en los próximos 4 meses. "
                "Si es una empresa chilena, suelen reportar antes del plazo de la CMF "
                "(60 días tras marzo y septiembre, 75 tras junio y 90 tras diciembre).")
    e = sorted(evs, key=lambda x: x["date"])[0]
    extra = [x for x in (e.get("note"), f"EPS esperado {e['forecast']}" if e.get("forecast") else None) if x]
    return (f"💼 *{symbol}* presenta resultados el *{cal.day_label(e['date'])}*"
            + (f" ({', '.join(extra)})" if extra else "") + ". La fecha puede cambiar si la empresa la confirma distinta.")


def tool_get_us_release_calendar(_input: dict = None) -> str:
    """Compatibilidad: próximos 14 días de datos y la Fed en EE.UU."""
    start = cal._today(cal.DEFAULT_TZ)
    evs = cal.events(start, start + dt.timedelta(days=13), min_impact="media", countries={"US"})
    evs = [e for e in evs if e.get("kind") in ("dato", "banco_central")]
    if not evs:
        return "No encontré publicaciones importantes de EE.UU. en las próximas dos semanas (o las fuentes no respondieron)."
    return cal.agenda_text(evs[:30], title="🗓️ *Próximos datos de EE.UU.* (14 días, horas de Chile)") + \
        "\n\n_Dime «sígueme el IPC de EE.UU.» (o el empleo, la Fed…) y te aviso el día antes._"
