"""
Finmate - Aplicación Principal
Bot financiero informativo para WhatsApp.

Ejecuta:
  1. Servidor Flask (webhook de WhatsApp)
  2. Scheduler de alertas periódicas
  3. Scheduler de resumen semanal
"""

import asyncio
import logging
import sys
from datetime import datetime

from flask import Flask
from apscheduler.schedulers.background import BackgroundScheduler
from apscheduler.triggers.cron import CronTrigger
from apscheduler.triggers.interval import IntervalTrigger
import pytz

from config import settings
from config.settings import (
    FLASK_PORT,
    FLASK_DEBUG,
    LOG_LEVEL,
    TIMEZONE,
    WEEKLY_SUMMARY_DAY,
    WEEKLY_SUMMARY_HOUR,
    WEEKLY_SUMMARY_MINUTE,
    ALERT_CHECK_INTERVAL_MINUTES,
)
from finmate.whatsapp.webhook import whatsapp_bp
from finmate.alerts.engine import AlertEngine
from finmate.db.models import init_db

# ============================================================
# Logging
# ============================================================
logging.basicConfig(
    level=getattr(logging, LOG_LEVEL, logging.INFO),
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    handlers=[logging.StreamHandler(sys.stdout)],
)
logger = logging.getLogger("finmate")

# Seguridad: ocultar claves y tokens en los logs (antes las URLs de Finnhub y
# Marketaux quedaban con la clave a la vista en Railway).
from finmate.security import logfilter as _logfilter  # noqa: E402

_logfilter.install()

# ============================================================
# Base de datos (Fase 0 — memoria persistente del agente)
# Se corre aquí, a nivel de módulo, para que también se ejecute cuando
# gunicorn importa wsgi.py (no solo con `python main.py`). Si todavía no
# se configuró DATABASE_URL, se loguea el error pero no se cae la app —
# el webhook sigue respondiendo (avisando que falta memoria) y /health
# sigue funcionando para que Railway no marque el deploy como caído.
# ============================================================
try:
    init_db()
    logger.info("Base de datos inicializada (tablas creadas si no existían).")
    try:
        from finmate.db.settings_repo import migrate_legacy_recipients

        migrate_legacy_recipients(settings.WHATSAPP_RECIPIENTS)
    except Exception as _e:  # noqa: BLE001
        logger.warning(f"No pude migrar la lista fija de destinatarios: {_e}")
except Exception as e:
    logger.error(f"No se pudo inicializar la base de datos — ¿falta DATABASE_URL? Detalle: {e}")


# ============================================================
# Flask App
# ============================================================
app = Flask(__name__)
app.config["MAX_CONTENT_LENGTH"] = 2 * 1024 * 1024   # nada legítimo manda más de 2 MB
app.register_blueprint(whatsapp_bp, url_prefix="/whatsapp")

# Seguridad: filtro de tráfico (escaneos, floods, fuerza bruta, anti-CSRF) y
# encabezados de seguridad en todas las respuestas. Ver finmate/security/.
from finmate.security import guard as _guard  # noqa: E402

_guard.install(app)


def _asset_version() -> str:
    """Versión de los CSS/JS: cambia con cada deploy, así el celular no mezcla
    archivos viejos guardados en caché con páginas nuevas (se veían descuadradas)."""
    import hashlib
    import os
    from pathlib import Path

    sha = os.getenv("RAILWAY_GIT_COMMIT_SHA", "")
    if sha:
        return sha[:10]
    h = hashlib.sha1()
    for p in sorted(Path(__file__).parent.joinpath("finmate/web/static/panel").glob("*.*")):
        if p.suffix in (".css", ".js"):
            h.update(p.read_bytes())
    return h.hexdigest()[:10]


app.jinja_env.globals["asset_v"] = _asset_version()

# ============================================================
# Panel web (etapas 2 y 3): API JSON en /api y páginas en /panel.
# Comparten base de datos y funciones con el bot de WhatsApp.
# ============================================================
if settings.FLASK_SECRET_KEY:
    app.secret_key = settings.FLASK_SECRET_KEY
else:
    import secrets as _secrets

    app.secret_key = _secrets.token_hex(32)
    logger.warning(
        "FLASK_SECRET_KEY no está configurada: las sesiones del panel se pierden "
        "con cada reinicio. Cargala en Railway antes de usar el panel en serio."
    )
from datetime import timedelta as _timedelta

app.config.update(
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE="Lax",
    SESSION_COOKIE_SECURE=not FLASK_DEBUG,
    PERMANENT_SESSION_LIFETIME=_timedelta(days=30),
)
from finmate.web.api import api_bp
from finmate.web.panel import panel_bp

app.register_blueprint(api_bp, url_prefix="/api")
app.register_blueprint(panel_bp, url_prefix="/panel")

from finmate.web.admin import admin_bp  # noqa: E402

app.register_blueprint(admin_bp, url_prefix="/admin")


@app.route("/")
def index():
    from flask import redirect

    return redirect("/panel/")


@app.route("/health")
def health():
    return {"status": "ok", "timestamp": datetime.utcnow().isoformat()}


@app.post("/fintoc/webhook")
def fintoc_webhook():
    """Avisos de Fintoc: hay movimientos nuevos o un banco pide volver a conectarse."""
    from flask import request

    from finmate.data_sources import fintoc
    from finmate.services import bank

    if not fintoc.valid_signature(request.get_data(cache=True), request.headers.get("Fintoc-Signature")):
        return {"error": "firma_invalida"}, 403
    event = request.get_json(silent=True)
    if isinstance(event, dict):
        bank.handle_event(event)
    return {"ok": True}


# ============================================================
# Scheduler Jobs
# ============================================================
def _off_hours_skip(job: str) -> bool:
    """Fuera del horario de mercado los trabajos frecuentes corren cada 30-60 min
    para que la base de datos pueda dormir (ver services/db_saver.py)."""
    from finmate.services.db_saver import due

    return not due(job)


def _every(minutes: int):
    """Cada N minutos en punto (:00, :03, :06…) para que todos los trabajos coincidan."""
    return CronTrigger(minute=f"*/{minutes}") if 0 < minutes < 60 and 60 % minutes == 0 else IntervalTrigger(minutes=minutes)


def run_bank_sync():
    """Job 3 veces al día: movimientos nuevos de los bancos conectados."""
    try:
        from finmate.services.bank import sync_all

        n = sync_all()
        if n:
            logger.info(f"Bancos: {n} movimiento(s) nuevos")
    except Exception as e:
        logger.error(f"Error actualizando los bancos (no afecta el resto del bot): {e}")


def run_spending_summary(kind: str):
    """Jobs: resumen de gastos de los lunes ("semana") y de fin de mes ("mes")."""
    try:
        from finmate.services import bank, spending

        bank.sync_all()             # primero lo último de los bancos conectados
        n = spending.run(kind)
        logger.info(f"Gastos: {n} resumen(es) de {kind} enviados")
    except Exception as e:
        logger.error(f"Error en el resumen de gastos (no afecta el resto del bot): {e}", exc_info=True)


def run_alert_check():
    """Job: chequea y envía alertas en tiempo real."""
    if _off_hours_skip("alert_check"):
        return
    logger.info("⏰ Ejecutando chequeo de alertas programado...")
    engine = AlertEngine()
    asyncio.run(engine.check_and_send_alerts())


def run_weekly_summary():
    """Job: genera y envía el resumen semanal."""
    logger.info("📊 Ejecutando resumen semanal programado...")
    engine = AlertEngine()
    asyncio.run(engine.send_weekly_summary())


def run_workday_briefs():
    """Job cada 5 min: resumen de inicio y de cierre de la jornada de cada usuario
    (reemplaza a las "alertas de apertura/cierre" que nunca se implementaron)."""
    try:
        from finmate.services.workday import run_workday_tick, tick_needed

        if not tick_needed():
            return
        n = run_workday_tick()
        if n:
            logger.info(f"Jornada: {n} resumen(es) enviados")
    except Exception as e:
        logger.error(f"Error en los resúmenes de jornada (no afecta el resto del bot): {e}", exc_info=True)
    from finmate.services import db_meter

    db_meter.flush()            # aprovecha que la base acaba de usarse


def run_watchlist_alert_check():
    """Job: chequea alertas de watchlist por usuario (Fase 1.5).

    Deliberadamente separado de `run_alert_check` y envuelto en su propio
    try/except: necesita DATABASE_URL (consulta la watchlist por usuario) y
    si falla por lo que sea, no debe tocar el chequeo de alertas broadcast
    (earnings/macro/noticias) que ya funciona en producción. El import de
    `check_watchlist_alerts` se hace aquí adentro, no arriba del archivo, por
    la misma razón: que un problema en ese módulo no le impida ni siquiera
    arrancar al resto del bot.
    """
    if _off_hours_skip("watchlist"):
        return
    logger.info("⏰ Ejecutando chequeo de alertas de watchlist...")
    try:
        from finmate.alerts.watchlist_alerts import check_watchlist_alerts

        check_watchlist_alerts()
    except Exception as e:
        logger.error(f"Error en chequeo de alertas de watchlist (no afecta el resto del bot): {e}")


def run_news_alert_check():
    """Job: noticias nuevas de los activos de cada usuario (Etapa A).
    Separado y con su propio try/except, igual que las alertas de watchlist."""
    if _off_hours_skip("news"):
        return
    try:
        from finmate.alerts.news_alerts import check_news_alerts

        check_news_alerts()
    except Exception as e:
        logger.error(f"Error en alertas de noticias (no afecta el resto del bot): {e}")


def run_x_poll():
    """Job: posts nuevos de las cuentas de X elegidas (no hace nada sin token o sin cuentas)."""
    try:
        from finmate.services.x_feed import poll

        res = poll()
        if res.get("posts") or res.get("replies") or res.get("errors"):
            logger.info(f"X: {res}")
    except Exception as e:
        logger.error(f"Error leyendo X (no afecta el resto del bot): {e}")


def run_calendar_refresh():
    """Job diario: baja los calendarios oficiales (Fed, Banco Central, INE)."""
    try:
        from finmate.services.calendar import refresh_official

        logger.info(f"Calendario actualizado: {refresh_official()}")
    except Exception as e:
        logger.error(f"Error actualizando el calendario (no afecta el resto del bot): {e}")


def run_macro_reminders():
    """Job diario: recordatorio de lo de mañana a quien no usa la jornada."""
    try:
        from finmate.alerts.macro_alerts import check_macro_reminders

        check_macro_reminders()
    except Exception as e:
        logger.error(f"Error en recordatorios macro (no afecta el resto del bot): {e}")


def run_fund_refresh():
    """Job: baja los valores cuota publicados por la CMF (fondos mutuos de Chile)."""
    try:
        from finmate.services import funds

        funds.refresh()
        funds.backfill()  # solo la primera vez (queda marcado en kv_state)
    except Exception as e:
        logger.error(f"Error al actualizar fondos CMF (no afecta el resto del bot): {e}")


def run_podcast_digests():
    """Job: resumen de episodios nuevos de podcasts (Etapa C)."""
    try:
        from finmate.podcasts.digest import check_podcast_digests

        check_podcast_digests()
    except Exception as e:
        logger.error(f"Error en resúmenes de podcasts (no afecta el resto del bot): {e}")


def run_security_daily():
    """Job diario: configuración, integridad de archivos, librerías y consumo."""
    try:
        from finmate.security.checks import run_checks
        from finmate.security.monitor import prune

        run_checks("diario")
        prune()
    except Exception as e:
        logger.error(f"Error en el chequeo diario de seguridad (no afecta el resto del bot): {e}")


def run_security_monthly():
    """Job mensual (día 1): chequeo completo + recordatorio de limpieza en el Inbox y por WhatsApp."""
    try:
        from finmate.security.checks import run_monthly_review

        run_monthly_review()
    except Exception as e:
        logger.error(f"Error en la revisión mensual de seguridad (no afecta el resto del bot): {e}")


def start_scheduler():
    """Inicializa y arranca el scheduler."""
    tz = pytz.timezone(TIMEZONE)
    scheduler = BackgroundScheduler(timezone=tz)

    # Chequeo de alertas cada X minutos (solo en horario de mercado: 7am - 11pm)
    scheduler.add_job(
        run_alert_check,
        _every(ALERT_CHECK_INTERVAL_MINUTES),
        id="alert_check",
        name="Chequeo de alertas",
        replace_existing=True,
    )

    # Resumen semanal
    day_map = {
        "mon": "mon", "tue": "tue", "wed": "wed", "thu": "thu",
        "fri": "fri", "sat": "sat", "sun": "sun",
    }
    day = day_map.get(WEEKLY_SUMMARY_DAY.lower(), "sun")

    scheduler.add_job(
        run_weekly_summary,
        CronTrigger(
            day_of_week=day,
            hour=WEEKLY_SUMMARY_HOUR,
            minute=WEEKLY_SUMMARY_MINUTE,
        ),
        id="weekly_summary",
        name="Resumen semanal",
        replace_existing=True,
    )

    # Alertas de watchlist por usuario (Fase 1.5) — mismo intervalo que el
    # chequeo de alertas broadcast de arriba, pero como job separado para
    # que un error aquí nunca afecte earnings/macro/noticias.
    scheduler.add_job(
        run_watchlist_alert_check,
        _every(ALERT_CHECK_INTERVAL_MINUTES),
        id="watchlist_alert_check",
        name="Chequeo de alertas de watchlist",
        replace_existing=True,
    )

    # Noticias de los activos de cada usuario (Etapa A de fuentes)
    scheduler.add_job(
        run_news_alert_check,
        _every(settings.NEWS_CHECK_INTERVAL_MINUTES),
        id="news_alert_check",
        name="Alertas de noticias por usuario",
        replace_existing=True,
    )

    # X: posts nuevos de las cuentas elegidas, cada X_POLL_MINUTES
    from config.settings import X_POLL_MINUTES
    scheduler.add_job(
        run_x_poll,
        "interval",
        minutes=max(15, X_POLL_MINUTES),
        id="x_poll",
        name="Posts de X",
        replace_existing=True,
    )

    # Calendarios oficiales (Fed, Banco Central, INE): 6:13 y 3 min después de arrancar
    scheduler.add_job(
        run_calendar_refresh,
        CronTrigger(hour=6, minute=13),
        id="calendar_refresh",
        name="Calendarios oficiales",
        replace_existing=True,
    )
    scheduler.add_job(
        run_calendar_refresh,
        "date",
        run_date=datetime.now() + _timedelta(minutes=4),
        id="calendar_refresh_boot",
        name="Calendarios oficiales (al arrancar)",
        replace_existing=True,
    )

    # Recordatorio de lo de mañana (quien no usa la jornada), 19:07 hora de Chile
    scheduler.add_job(
        run_macro_reminders,
        CronTrigger(hour=19, minute=7),
        id="macro_reminders",
        name="Recordatorios de datos macro",
        replace_existing=True,
    )

    # Resumen de podcasts (Etapa C): Primer Click sale ~7:15 hora de Chile en
    # días hábiles; se revisa cada 15 min entre 6:30 y 11:45.
    scheduler.add_job(
        run_podcast_digests,
        CronTrigger(day_of_week="mon-fri", hour="6-11", minute="0,15,30,45"),
        id="podcast_digests",
        name="Resumen de podcasts",
        replace_existing=True,
    )

    # Jornada de cada usuario: resumen al inicio y al cierre (revisa cada 5 min)
    scheduler.add_job(run_workday_briefs, _every(5),
                      id="workday_briefs", name="Resúmenes de jornada", replace_existing=True)

    # Resumen de gastos: lunes 8:00 y último día del mes 20:00. La segunda vuelta es por si
    # el servidor se estaba reiniciando a esa hora; a quien ya le llegó no se le repite.
    scheduler.add_job(run_spending_summary, CronTrigger(day_of_week="mon", hour=8, minute="0,30"), args=["semana"],
                      id="spending_week", name="Gastos de la semana", replace_existing=True)
    scheduler.add_job(run_spending_summary, CronTrigger(day="last", hour=20, minute="0,30"), args=["mes"],
                      id="spending_month", name="Gastos del mes", replace_existing=True)

    # Bancos conectados (Fintoc): respaldo de los avisos que llegan a /fintoc/webhook
    scheduler.add_job(run_bank_sync, CronTrigger(hour="9,14,20", minute=0),
                      id="bank_sync", name="Movimientos bancarios", replace_existing=True)
    # Al arrancar: si un reinicio cortó una primera lectura, la retoma
    scheduler.add_job(run_bank_sync, "date", run_date=datetime.now() + _timedelta(minutes=2),
                      id="bank_sync_boot", name="Movimientos bancarios (al arrancar)", replace_existing=True)

    # Seguridad: chequeo diario (4:17) y revisión mensual el día 1 a las 10:07, hora de Chile
    scheduler.add_job(run_security_daily, CronTrigger(hour=4, minute=17),
                      id="security_daily", name="Chequeo diario de seguridad", replace_existing=True)
    scheduler.add_job(run_security_monthly, CronTrigger(day=1, hour=10, minute=7),
                      id="security_monthly", name="Revisión mensual de seguridad", replace_existing=True)

    # Fondos mutuos (CMF): publica con 1 día de retraso. Se revisa en la
    # mañana y en la tarde; al arrancar, una vez a los 3 minutos.
    scheduler.add_job(run_fund_refresh, CronTrigger(hour="9,18", minute=43),
                      id="fund_refresh", name="Fondos mutuos CMF", replace_existing=True)
    scheduler.add_job(run_fund_refresh, "date",
                      run_date=datetime.now() + _timedelta(minutes=3),
                      id="fund_refresh_boot", name="Fondos mutuos CMF (al arrancar)", replace_existing=True)

    scheduler.start()
    logger.info(
        f"Scheduler iniciado: alertas cada {ALERT_CHECK_INTERVAL_MINUTES}min, "
        f"resumen semanal los {WEEKLY_SUMMARY_DAY} a las {WEEKLY_SUMMARY_HOUR}:{WEEKLY_SUMMARY_MINUTE:02d}, "
        f"alertas de watchlist cada {ALERT_CHECK_INTERVAL_MINUTES}min"
    )
    return scheduler


# ============================================================
# Main
# ============================================================
if __name__ == "__main__":
    logger.info("🚀 Iniciando Finmate...")
    logger.info(f"   Timezone: {TIMEZONE}")
    logger.info(f"   Puerto: {FLASK_PORT}")
    logger.info(f"   Alertas cada: {ALERT_CHECK_INTERVAL_MINUTES} min")
    logger.info(f"   Resumen semanal: {WEEKLY_SUMMARY_DAY} {WEEKLY_SUMMARY_HOUR}:{WEEKLY_SUMMARY_MINUTE:02d}")

    # Iniciar scheduler en background
    scheduler = start_scheduler()

    # Ejecutar un chequeo inicial
    logger.info("Ejecutando chequeo inicial de alertas...")
    try:
        run_alert_check()
    except Exception as e:
        logger.warning(f"Chequeo inicial falló (es normal si faltan API keys): {e}")

    # Iniciar Flask
    app.run(host="0.0.0.0", port=FLASK_PORT, debug=FLASK_DEBUG)
