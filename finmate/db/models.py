"""
Finmate - Modelos de base de datos (SQLAlchemy)

Fase 0: `users` y `conversation_history` — lo mínimo para que el agente
tenga memoria persistente entre mensajes.

Fase 1: `portfolio_holdings` y `watchlist_items` — el agente puede manejar
el portafolio y la watchlist del usuario por chat (sumar/restar posiciones,
seguir activos sin tenerlos). `transactions` (historial detallado de compras/
ventas) queda para una fase posterior; por ahora `portfolio_holdings` solo
guarda la posición neta actual por símbolo.
"""
from __future__ import annotations

import datetime as dt

from sqlalchemy import (
    Boolean,
    Column,
    Date,
    DateTime,
    Index,
    Float,
    ForeignKey,
    Integer,
    String,
    Text,
    UniqueConstraint,
    create_engine,
)
from sqlalchemy.orm import DeclarativeBase, Session, relationship, sessionmaker

from config.settings import DATABASE_URL


class Base(DeclarativeBase):
    pass


class User(Base):
    __tablename__ = "users"

    id = Column(Integer, primary_key=True)
    # Número de WhatsApp tal como lo entrega Twilio, ej: "whatsapp:+56912345678"
    phone = Column(String(32), unique=True, nullable=False, index=True)
    name = Column(String(120), nullable=True)
    # Acceso (panel admin → Inbox): "pending" | "approved" | "denied".
    # None = usuario de antes de que existiera la aprobación → aprobado.
    access_status = Column(String(12), nullable=True)
    # Registro: nombre y correo que el usuario le da al bot antes de pedir acceso.
    email = Column(String(160), nullable=True)
    registered_at = Column(DateTime, nullable=True)
    timezone = Column(String(64), nullable=False, default="America/Santiago")
    created_at = Column(DateTime, default=dt.datetime.utcnow, nullable=False)

    conversation_turns = relationship(
        "ConversationTurn", back_populates="user", cascade="all, delete-orphan"
    )
    portfolio_holdings = relationship(
        "PortfolioHolding", back_populates="user", cascade="all, delete-orphan"
    )
    watchlist_items = relationship(
        "WatchlistItem", back_populates="user", cascade="all, delete-orphan"
    )
    personality = relationship(
        "PersonalitySettings", back_populates="user", uselist=False, cascade="all, delete-orphan"
    )
    news_topics = relationship(
        "NewsTopicFollowed", back_populates="user", cascade="all, delete-orphan"
    )
    economic_indicators = relationship(
        "EconomicIndicatorFollowed", back_populates="user", cascade="all, delete-orphan"
    )
    transactions = relationship(
        "Transaction", back_populates="user", cascade="all, delete-orphan"
    )


class ConversationTurn(Base):
    __tablename__ = "conversation_history"

    id = Column(Integer, primary_key=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False, index=True)
    role = Column(String(16), nullable=False)  # "user" | "assistant"
    content = Column(Text, nullable=False)
    timestamp = Column(DateTime, default=dt.datetime.utcnow, nullable=False, index=True)

    user = relationship("User", back_populates="conversation_turns")


class PortfolioHolding(Base):
    """Posición neta actual de un usuario en un símbolo (Fase 1).

    No es un libro de transacciones: cada fila es "cuánto tengo ahora" de
    un ticker. `avg_cost` es opcional (precio promedio de compra) y se usa
    solo para calcular ganancia/pérdida cuando el usuario lo informó.
    """

    __tablename__ = "portfolio_holdings"
    __table_args__ = (UniqueConstraint("user_id", "symbol", name="uq_portfolio_user_symbol"),)

    id = Column(Integer, primary_key=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False, index=True)
    symbol = Column(String(16), nullable=False, index=True)
    quantity = Column(Float, nullable=False)
    avg_cost = Column(Float, nullable=True)
    # Panel web (etapa 1): para las tortas de distribución. Se completan solos
    # la primera vez que se valoriza la posición (ver finmate/services/portfolio.py)
    # y el usuario los puede corregir desde el panel.
    asset_class = Column(String(30), nullable=True)   # "Renta variable" | "Renta fija"
    sector = Column(String(60), nullable=True)         # "Tecnología", "Financiero", "Bonos"...
    created_at = Column(DateTime, default=dt.datetime.utcnow, nullable=False)
    updated_at = Column(
        DateTime, default=dt.datetime.utcnow, onupdate=dt.datetime.utcnow, nullable=False
    )

    user = relationship("User", back_populates="portfolio_holdings")


class WatchlistItem(Base):
    """Activo que el usuario sigue sin tenerlo (necesariamente) en el portafolio."""

    __tablename__ = "watchlist_items"
    __table_args__ = (UniqueConstraint("user_id", "symbol", name="uq_watchlist_user_symbol"),)

    id = Column(Integer, primary_key=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False, index=True)
    symbol = Column(String(16), nullable=False, index=True)
    note = Column(String(200), nullable=True)
    created_at = Column(DateTime, default=dt.datetime.utcnow, nullable=False)

    user = relationship("User", back_populates="watchlist_items")


class PersonalitySettings(Base):
    """Configuración de personalidad por usuario (Plan Fase 1)."""

    __tablename__ = "personality_settings"

    id = Column(Integer, primary_key=True)
    user_id = Column(Integer, ForeignKey("users.id"), unique=True, nullable=False)
    humor = Column(Integer, default=5)               # 1-10: 1=serio, 10=muy gracioso
    sarcasmo = Column(Integer, default=3)             # 1-10
    frecuencia_chistes = Column(Integer, default=3)   # 1-10
    nivel_conversador = Column(Integer, default=5)    # 1-10: 1=muy conciso, 10=muy parlanchín
    tono = Column(String(50), default="profesional")  # profesional|casual|amigo
    emojis = Column(Integer, nullable=True)           # 1-10: 1-2 = sin emojis (None = 4)
    created_at = Column(DateTime, default=dt.datetime.utcnow, nullable=False)
    updated_at = Column(
        DateTime, default=dt.datetime.utcnow, onupdate=dt.datetime.utcnow, nullable=False
    )

    user = relationship("User", back_populates="personality")


class NewsTopicFollowed(Base):
    """Temas de noticias que el usuario quiere seguir (Plan Fase 4)."""

    __tablename__ = "news_topics_followed"
    __table_args__ = (UniqueConstraint("user_id", "tipo", "valor", name="uq_news_user_tipo_valor"),)

    id = Column(Integer, primary_key=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False, index=True)
    tipo = Column(String(50), nullable=False)    # ticker | sector | pais | keyword
    valor = Column(String(200), nullable=False)  # AAPL | tecnología | Chile | inflación
    created_at = Column(DateTime, default=dt.datetime.utcnow, nullable=False)

    user = relationship("User", back_populates="news_topics")


class EconomicIndicatorFollowed(Base):
    """Indicadores macroeconómicos que el usuario quiere seguir (Plan Fase 4)."""

    __tablename__ = "economic_indicators_followed"
    __table_args__ = (UniqueConstraint("user_id", "indicator_code", name="uq_eco_user_code"),)

    id = Column(Integer, primary_key=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False, index=True)
    indicator_code = Column(String(50), nullable=False)  # FED_RATE|CPI_US|NFP|GDP_US|IPC_CL
    country = Column(String(10), default="US")
    created_at = Column(DateTime, default=dt.datetime.utcnow, nullable=False)

    user = relationship("User", back_populates="economic_indicators")


class Transaction(Base):
    """Transacción de finanzas personales (Plan Fase 5).
    amount negativo = gasto, positivo = ingreso."""

    __tablename__ = "transactions"

    id = Column(Integer, primary_key=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False, index=True)
    amount = Column(Float, nullable=False)        # negativo=gasto, positivo=ingreso
    category = Column(String(100), nullable=False)
    description = Column(String(500))
    date = Column(DateTime, nullable=False, index=True)
    raw_text = Column(String(500))               # texto original del usuario
    # Panel web (etapa 1): para trackear gastos por ocasión y guardar la boleta.
    occasion = Column(String(200), nullable=True)     # "Cumpleaños de la Cata"
    merchant = Column(String(200), nullable=True)     # "Restaurante Liguria"
    receipt_url = Column(String(500), nullable=True)  # foto de la boleta (etapa 5)
    created_at = Column(DateTime, default=dt.datetime.utcnow, nullable=False)

    user = relationship("User", back_populates="transactions")


class BudgetCategory(Base):
    """Categoría de presupuesto — globales (user_id=None) o por usuario (Plan Fase 5)."""

    __tablename__ = "budget_categories"
    __table_args__ = (UniqueConstraint("user_id", "name", name="uq_budget_user_name"),)

    id = Column(Integer, primary_key=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=True)  # NULL = globales/default
    name = Column(String(100), nullable=False)
    monthly_limit = Column(Float, nullable=True)  # None = sin límite
    is_default = Column(Boolean, default=False)


class HiddenCategory(Base):
    """Categoría por defecto que un usuario sacó de su lista (16 nov 2026).
    Las categorías propias se guardan en BudgetCategory con user_id."""

    __tablename__ = "hidden_categories"
    __table_args__ = (UniqueConstraint("user_id", "name", name="uq_hidden_user_name"),)

    id = Column(Integer, primary_key=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False, index=True)
    name = Column(String(100), nullable=False)


class NotificationSettings(Base):
    """Preferencias de avisos por usuario (panel web, etapa 1).

    Reemplaza, por usuario, a los valores globales de config/settings.py:
    WATCHLIST_ALERT_THRESHOLD_PCT y el resumen semanal para todos. Si un
    usuario no tiene fila, se usan los defaults globales.
    """

    __tablename__ = "notification_settings"

    id = Column(Integer, primary_key=True)
    user_id = Column(Integer, ForeignKey("users.id"), unique=True, nullable=False)
    watchlist_threshold_pct = Column(Float, nullable=True)   # None = usar el global
    weekly_summary_enabled = Column(Boolean, nullable=False, default=True)
    news_max_per_day = Column(Integer, nullable=True)  # None = usar el global; 0 = sin avisos de noticias
    # Avisos generales (antes iban a una lista fija de números, WHATSAPP_RECIPIENTS):
    earnings_alerts = Column(String(10), nullable=True)   # "off" | "mine" | "all" (None = "mine")
    macro_alerts = Column(Boolean, nullable=True)         # datos macro publicados (None = no)
    market_news_alerts = Column(Boolean, nullable=True)   # noticias generales del mercado (None = no)
    # Jornada: resumen al inicio y al cierre; avisos solo dentro; fuera, solo responde.
    workday_enabled = Column(Boolean, nullable=True)      # None = sí
    workday_start = Column(String(5), nullable=True)      # "HH:MM" (None = 08:30)
    workday_end = Column(String(5), nullable=True)        # "HH:MM" (None = 18:30)
    workday_weekends = Column(Boolean, nullable=True)     # None = no (solo lunes a viernes)
    spend_weekly_enabled = Column(Boolean, nullable=True)   # resumen de gastos de los lunes (None = sí)
    spend_monthly_enabled = Column(Boolean, nullable=True)  # resumen de gastos de fin de mes (None = sí)
    updated_at = Column(
        DateTime, default=dt.datetime.utcnow, onupdate=dt.datetime.utcnow, nullable=False
    )


class Feedback(Base):
    """Mensajes de feedback que los usuarios mandan desde el panel web.

    Se guardan siempre (aunque falle el correo), así nada se pierde.
    """

    __tablename__ = "feedback"

    id = Column(Integer, primary_key=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=True, index=True)
    tipo = Column(String(20), nullable=False)          # idea | problema | me_gusta | otro
    rating = Column(Integer, nullable=True)            # 1-5, opcional
    message = Column(Text, nullable=False)
    contact_ok = Column(Boolean, nullable=False, default=False)
    emailed = Column(Boolean, nullable=False, default=False)
    status = Column(String(12), nullable=True)      # panel admin: nuevo | en_curso | resuelto | descartado
    admin_note = Column(Text, nullable=True)
    created_at = Column(DateTime, default=dt.datetime.utcnow, nullable=False)


class SecurityEvent(Base):
    """Actividad sospechosa o avisos de seguridad (panel admin → Inbox → Seguridad).

    Los eventos repetidos (mismo tipo e IP en poco tiempo) se agrupan en una
    sola fila sumando `count`, para que un ataque no llene la base.
    """

    __tablename__ = "security_events"

    id = Column(Integer, primary_key=True)
    kind = Column(String(40), nullable=False, index=True)
    severity = Column(String(10), nullable=False)          # info | low | medium | high | critical
    detail = Column(Text, nullable=False)
    ip = Column(String(64), nullable=True)
    path = Column(String(200), nullable=True)
    count = Column(Integer, nullable=False, default=1)
    status = Column(String(12), nullable=False, default="nuevo")   # nuevo | revisado
    created_at = Column(DateTime, default=dt.datetime.utcnow, nullable=False, index=True)
    last_seen = Column(DateTime, default=dt.datetime.utcnow, nullable=False)


class LoginCode(Base):
    """Código de ingreso al panel, uno por número (ver finmate/web/login_codes.py)."""

    __tablename__ = "login_codes"

    phone = Column(String(32), primary_key=True)
    code_hash = Column(String(64), nullable=True)          # None = usado, anulado o agotado
    created_at = Column(DateTime, nullable=False)
    expires_at = Column(DateTime, nullable=False)
    attempts = Column(Integer, nullable=False, default=0)
    day = Column(String(10), nullable=False)               # día (UTC) al que corresponde sent_today
    sent_today = Column(Integer, nullable=False, default=0)


class WebSession(Base):
    """Sesión abierta del panel o del admin (ver finmate/web/sessions.py)."""

    __tablename__ = "web_sessions"

    id = Column(String(64), primary_key=True)              # hash del identificador de la cookie
    kind = Column(String(10), nullable=False)              # user | admin
    subject = Column(String(160), nullable=False, index=True)
    created_at = Column(DateTime, nullable=False)
    expires_at = Column(DateTime, nullable=False)


class BankLink(Base):
    """Banco conectado por un usuario a través de Fintoc (ver finmate/services/bank.py)."""

    __tablename__ = "bank_links"

    id = Column(Integer, primary_key=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False, index=True)
    link_id = Column(String(80), nullable=False, index=True)      # id de Fintoc (no da acceso a nada)
    institution = Column(String(80), nullable=False)
    token_enc = Column(Text, nullable=False)                      # link_token cifrado
    accounts = Column(Text, nullable=True)                        # JSON con los id de las cuentas
    status = Column(String(20), nullable=False, default="active") # active | login_required
    since = Column(Date, nullable=False)                          # desde cuándo traer movimientos
    last_sync_at = Column(DateTime, nullable=True)
    consent_at = Column(DateTime, nullable=False)
    consent_version = Column(String(20), nullable=False)
    created_at = Column(DateTime, nullable=False)
    is_test = Column(Boolean, nullable=True)                      # banco ficticio (claves de prueba)


class BankMovement(Base):
    """Movimientos del banco que ya se procesaron, para no repetirlos nunca."""

    __tablename__ = "bank_movements"

    user_id = Column(Integer, ForeignKey("users.id"), primary_key=True)
    movement_id = Column(String(80), primary_key=True)
    bank_link_id = Column(Integer, nullable=True, index=True)
    transaction_id = Column(Integer, nullable=True, index=True)
    state = Column(String(12), nullable=False)                    # importado | unido | ignorado
    created_at = Column(DateTime, nullable=False)


class KVState(Base):
    """Estado JSON de los avisos (dedup y colas), ver finmate/db/state_store.py."""

    __tablename__ = "kv_state"

    key = Column(String(255), primary_key=True)
    value = Column(Text, nullable=False)
    updated_at = Column(DateTime, default=dt.datetime.utcnow, onupdate=dt.datetime.utcnow, nullable=False)


class NewsPreference(Base):
    """Perfil de noticias: qué tan relevante es cada tipo de noticia para el usuario.

    Una fila por usuario y "clave" (sym:NVDA, tema:tasas, tipo:mercado). Se
    alimenta con las notas 1-3 que da el usuario y cambia de a poco (ver
    finmate/services/news_profile.py). `manual_level` lo fija el usuario en el
    panel y manda sobre lo aprendido.
    """

    __tablename__ = "news_preferences"
    __table_args__ = (UniqueConstraint("user_id", "key", name="uq_news_pref"),)

    id = Column(Integer, primary_key=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False, index=True)
    key = Column(String(80), nullable=False)
    label = Column(String(120), nullable=False)
    score_sum = Column(Float, nullable=False, default=0.0)     # suma ponderada (con olvido) de las notas
    weight_n = Column(Float, nullable=False, default=0.0)      # cuántas notas pesa (con olvido)
    ratings = Column(Integer, nullable=False, default=0)       # notas recibidas en total
    manual_level = Column(Integer, nullable=True)              # 1-3 fijado en el panel; None = automático
    updated_at = Column(DateTime, default=dt.datetime.utcnow, onupdate=dt.datetime.utcnow, nullable=False)


class NewsRating(Base):
    """Cada nota 1-3 que el usuario le pone a una noticia (historial del perfil)."""

    __tablename__ = "news_ratings"

    id = Column(Integer, primary_key=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False, index=True)
    news_id = Column(String(20), nullable=False)
    rating = Column(Integer, nullable=False)
    keys = Column(Text, nullable=False)          # JSON con las claves de la noticia
    headline = Column(String(300), nullable=True)
    created_at = Column(DateTime, default=dt.datetime.utcnow, nullable=False)


class NewsDisplaySettings(Base):
    """Dónde ve el usuario las noticias de cada nivel (lo elige en el panel)."""

    __tablename__ = "news_display_settings"

    id = Column(Integer, primary_key=True)
    user_id = Column(Integer, ForeignKey("users.id"), unique=True, nullable=False)
    level3 = Column(String(12), nullable=True)   # "chat" | "resumen"            (None = chat)
    level2 = Column(String(12), nullable=True)   # "resumen" | "chat" | "pedido" (None = resumen)
    level1 = Column(String(12), nullable=True)   # "gradual" | "resumen" | "pedido" (None = gradual)
    updated_at = Column(DateTime, default=dt.datetime.utcnow, onupdate=dt.datetime.utcnow, nullable=False)


class Announcement(Base):
    """Anuncio que el admin manda a todos los usuarios (pestaña Anuncios del panel admin)."""

    __tablename__ = "announcements"

    id = Column(Integer, primary_key=True)
    title = Column(String(120), nullable=True)
    body = Column(Text, nullable=False)
    audience = Column(String(12), nullable=False, default="all")    # "all" | "test"
    created_by = Column(String(160), nullable=True)
    created_at = Column(DateTime, default=dt.datetime.utcnow, nullable=False)


class AnnouncementDelivery(Base):
    """A quién le llegó cada anuncio y cómo."""

    __tablename__ = "announcement_deliveries"
    __table_args__ = (UniqueConstraint("announcement_id", "user_id", name="uq_announcement_user"),)

    id = Column(Integer, primary_key=True)
    announcement_id = Column(Integer, ForeignKey("announcements.id"), nullable=False, index=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False, index=True)
    # "sent" (llegó al tiro) | "template" (aviso por plantilla, el texto llega al responder)
    # | "pending" (llega cuando vuelva a escribir) | "later" (llegó después) | "failed"
    status = Column(String(12), nullable=False)
    updated_at = Column(DateTime, default=dt.datetime.utcnow, onupdate=dt.datetime.utcnow, nullable=False)


class AlertLog(Base):
    """Log de alertas enviadas — reemplaza JSON state files gradualmente (Plan Fase 6)."""

    __tablename__ = "alerts_log"
    __table_args__ = (UniqueConstraint("user_id", "alert_type", "ref_id", name="uq_alert_log"),)

    id = Column(Integer, primary_key=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=True)  # NULL = broadcast
    alert_type = Column(String(50), nullable=False)    # watchlist|earnings|macro|news|weekly
    ref_id = Column(String(200), nullable=False)        # ej: "AAPL_2026-10-29"
    sent_at = Column(DateTime, default=dt.datetime.utcnow, nullable=False, index=True)


class XPost(Base):
    """Posts y comentarios de X ya leídos (cada uno se paga una sola vez)."""

    __tablename__ = "x_posts"

    id = Column(String(32), primary_key=True)            # id del post en X
    username = Column(String(60), nullable=False, index=True)   # autor
    account = Column(String(60), nullable=False, index=True)    # cuenta seguida a la que pertenece
    kind = Column(String(10), nullable=False, default="post")   # "post" | "reply"
    parent_id = Column(String(32), nullable=True, index=True)   # post al que responde
    text = Column(Text, nullable=False)
    url = Column(String(200), nullable=True)
    links = Column(Text, nullable=True)                   # JSON con los links del post
    created_at = Column(DateTime, nullable=True, index=True)
    fetched_at = Column(DateTime, nullable=False)
    likes = Column(Integer, default=0)
    reposts = Column(Integer, default=0)
    replies = Column(Integer, default=0)
    views = Column(Integer, nullable=True)
    replies_fetched = Column(Boolean, default=False)


class FundQuote(Base):
    """Valor cuota diario de cada serie de fondo mutuo chileno (fuente: CMF).

    Una fila por día + fondo (RUN) + serie. Se guardan los últimos ~45 días
    completos y, para fechas más antiguas, solo el último día de cada mes
    (alcanza para calcular rentabilidad 1 mes, año y 12 meses sin llenar la base).
    """

    __tablename__ = "fund_quotes"
    __table_args__ = (
        UniqueConstraint("date", "run", "serie", name="uq_fund_quote"),
        Index("ix_fund_quotes_run_serie", "run", "serie"),
    )

    id = Column(Integer, primary_key=True)
    date = Column(Date, nullable=False, index=True)
    run = Column(String(12), nullable=False)
    serie = Column(String(20), nullable=False)
    name = Column(String(120), nullable=False)
    admin = Column(String(40), nullable=False)
    tipo = Column(Integer, nullable=True)
    moneda = Column(String(10), nullable=True)
    valor_cuota = Column(Float, nullable=False)
    patrimonio = Column(Float, nullable=True)      # millones de la moneda del fondo
    participes = Column(Integer, nullable=True)


class FollowedFund(Base):
    """Fondo mutuo que sigue un usuario (opcionalmente con cuántas cuotas tiene)."""

    __tablename__ = "followed_funds"
    __table_args__ = (UniqueConstraint("user_id", "run", "serie", name="uq_followed_fund"),)

    id = Column(Integer, primary_key=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False, index=True)
    run = Column(String(12), nullable=False)
    serie = Column(String(20), nullable=False)
    cuotas = Column(Float, nullable=True)
    created_at = Column(DateTime, default=dt.datetime.utcnow, nullable=False)


# ============================================================
# Engine / sesión
# ============================================================
# El engine se crea de forma perezosa (recién cuando se usa) y no al
# importar el módulo: así, si todavía no se configuró DATABASE_URL (p. ej.
# antes de provisionar Neon), la app entera no se cae al arrancar — el
# error queda contenido a los try/except de main.py y del orquestador.
#
# pool_pre_ping evita errores por conexiones que Neon/Railway cierran por
# inactividad; el pool se mantiene chico porque es un solo worker de gunicorn.
_engine = None
_SessionLocal = None


def _ensure_engine() -> None:
    global _engine, _SessionLocal
    if _engine is None:
        if not DATABASE_URL:
            raise RuntimeError(
                "DATABASE_URL no está configurada — provisiona Postgres "
                "(ver plan, decisión 02) y agrega la variable en Railway."
            )
        if DATABASE_URL.startswith("sqlite"):
            _engine = create_engine(DATABASE_URL, connect_args={"check_same_thread": False},
                                    hide_parameters=True)
        else:
            _engine = create_engine(
                DATABASE_URL, pool_pre_ping=True, pool_size=5, max_overflow=5,
                pool_recycle=300, connect_args={"connect_timeout": 10},
                hide_parameters=True,       # los errores de la base no copian datos personales al log
            )
        from finmate.services import db_meter

        db_meter.attach(_engine)            # mide cuánto está despierta la base (Admin → Costos)
        _SessionLocal = sessionmaker(bind=_engine, expire_on_commit=False)


# Columnas agregadas después de que las tablas ya existían en producción.
# create_all() no agrega columnas a tablas existentes, así que init_db() las
# agrega con ALTER TABLE si faltan (todas son opcionales, sin riesgo de
# perder datos). Cuando esto crezca, conviene pasar a Alembic.
_ADDED_COLUMNS = {
    "bank_links": {"is_test": "BOOLEAN"},
    "portfolio_holdings": {"asset_class": "VARCHAR(30)", "sector": "VARCHAR(60)"},
    "users": {"access_status": "VARCHAR(12)", "email": "VARCHAR(160)", "registered_at": "TIMESTAMP"},
    "feedback": {"status": "VARCHAR(12)", "admin_note": "TEXT"},
    "personality_settings": {"emojis": "INTEGER"},
    "notification_settings": {
        "news_max_per_day": "INTEGER",
        "earnings_alerts": "VARCHAR(10)",
        "macro_alerts": "BOOLEAN",
        "market_news_alerts": "BOOLEAN",
        "workday_enabled": "BOOLEAN",
        "workday_start": "VARCHAR(5)",
        "workday_end": "VARCHAR(5)",
        "workday_weekends": "BOOLEAN",
        "spend_weekly_enabled": "BOOLEAN",
        "spend_monthly_enabled": "BOOLEAN",
    },
    "transactions": {
        "occasion": "VARCHAR(200)",
        "merchant": "VARCHAR(200)",
        "receipt_url": "VARCHAR(500)",
    },
}


def _ensure_added_columns() -> None:
    from sqlalchemy import inspect, text

    insp = inspect(_engine)
    existing_tables = set(insp.get_table_names())
    with _engine.begin() as conn:
        for table, cols in _ADDED_COLUMNS.items():
            if table not in existing_tables:
                continue
            present = {c["name"] for c in insp.get_columns(table)}
            for col, ddl in cols.items():
                if col not in present:
                    conn.execute(text(f"ALTER TABLE {table} ADD COLUMN {col} {ddl}"))


def init_db() -> None:
    """Crea las tablas si no existen y agrega las columnas nuevas que falten."""
    _ensure_engine()
    Base.metadata.create_all(bind=_engine)
    _ensure_added_columns()


def get_session() -> Session:
    _ensure_engine()
    return _SessionLocal()
