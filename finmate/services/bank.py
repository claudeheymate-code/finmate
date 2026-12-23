"""Bancos conectados: trae los movimientos y los convierte en gastos e ingresos.

Reglas:
  - Cada movimiento entra una sola vez (tabla bank_movements), aunque se vuelva a
    leer o el usuario borre el gasto.
  - Si el usuario ya había anotado a mano un gasto del mismo monto (±3 días), se
    unen: no queda duplicado y se respeta lo que escribió.
  - Los traspasos entre cuentas propias no son gastos: se ignoran.
  - La categoría sale de lo que el usuario corrigió antes, después de palabras
    clave del comercio, y si no calza nada, "Otros". No se manda a ningún modelo.
  - Fintoc no entrega las compras con tarjeta de crédito de personas, solo cuentas
    corrientes y vista: el pago de la tarjeta aparece como un solo cargo.
"""
import base64
import datetime as dt
import hashlib
import json
import logging
import re
import threading
import time
import unicodedata
from typing import Optional

from config import settings
from finmate.data_sources import fintoc
from finmate.db import finance_repo

logger = logging.getLogger(__name__)

CONSENT_VERSION = "2026-12-22"
MAX_LINKS_PER_USER = 3
RESYNC_DAYS = 10                 # se relee un poco hacia atrás: los bancos agregan movimientos tarde
MANUAL_SYNC_SECONDS = 300
MATCH_DAYS = 3
WAITS = (0, 8, 15, 30, 60, 120)    # segundos entre lecturas mientras Fintoc termina de leer el banco
SYNC_IN_BACKGROUND = True        # los tests lo apagan
_locks: dict = {}
_locks_guard = threading.Lock()


# ── Token cifrado ───────────────────────────────────────────────────────

def _fernet():
    from cryptography.fernet import Fernet

    if not settings.FLASK_SECRET_KEY:
        raise RuntimeError("falta FLASK_SECRET_KEY")
    key = hashlib.sha256(b"finmate-bank-v1|" + settings.FLASK_SECRET_KEY.encode()).digest()
    return Fernet(base64.urlsafe_b64encode(key))


def _encrypt(token: str) -> str:
    return _fernet().encrypt(token.encode()).decode()


def _decrypt(value: str) -> Optional[str]:
    from cryptography.fernet import InvalidToken

    try:
        return _fernet().decrypt((value or "").encode()).decode()
    except (InvalidToken, RuntimeError):
        return None


def enabled() -> bool:
    return fintoc.configured() and bool(settings.FLASK_SECRET_KEY)


def test_mode() -> bool:
    return "_test_" in settings.FINTOC_SECRET_KEY


def enabled_for(phone) -> bool:
    """Con claves de prueba solo la ven los números del administrador (WHATSAPP_RECIPIENTS):
    los demás usuarios no podrían conectar su banco real."""
    if not enabled():
        return False
    from finmate.services.usage import phone_key

    return not test_mode() or phone_key(phone) in {phone_key(p) for p in settings.WHATSAPP_RECIPIENTS}


# ── Texto del banco → comercio y categoría ──────────────────────────────

def _plain(text: str) -> str:
    t = unicodedata.normalize("NFD", text or "")
    return "".join(c for c in t if unicodedata.category(c) != "Mn").lower()


_PREFIX = re.compile(r"^(compra(s)?( nacional| internacional)?( con)?( tarjeta)?( de)?( d[eé]bito)?( en)?|"
                     r"pago( en)?( linea)?|cargo( por)?|redcompra|webpay|mercadopago|merpago)\b[\s:*\-]*", re.IGNORECASE)
_INTERNAL = re.compile(r"\b(linea de credito|lin(ea)? cred(ito)?|traspaso entre cuentas|entre mis cuentas)\b")


def merchant_of(mov: dict) -> str:
    """Nombre del comercio o de la persona, legible."""
    amount = mov.get("amount") or 0
    other = mov.get("recipient_account") if amount < 0 else mov.get("sender_account")
    if mov.get("type") == "transfer" and (other or {}).get("holder_name"):
        return " ".join(str(other["holder_name"]).split())[:200]
    text = " ".join(str(mov.get("description") or "").split())
    short = _PREFIX.sub("", text).strip(" -*:") or text
    return (short.title() if short.isupper() else short)[:200]


def merchant_key(merchant: str) -> str:
    """Para reconocer el mismo comercio: sin tildes, números ni sucursal."""
    return " ".join(re.sub(r"[^a-z ]+", " ", _plain(merchant)).split()[:3])


# (categorías donde calza, si el usuario las tiene activas; palabras). El orden importa.
_RULES = [
    (("Suscripciones",), ("netflix", "spotify", "disney", "hbo", "max.com", "prime video", "apple.com", "itunes", "youtube",
                          "google one", "icloud", "openai", "chatgpt", "claude.ai", "anthropic", "smart fit", "smartfit",
                          "gimnasio", "pacific fitness", "playstation", "xbox")),
    (("Comidas",), ("uber eats", "ubereats", "rappi", "pedidosya", "pedidos ya", "jumbo", "lider", "unimarc", "santa isabel",
                    "tottus", "acuenta", "ok market", "oxxo", "restaur", "mcdonald", "burger", "starbucks", "cafe",
                    "panader", "pasteler", "sushi", "pizza", "sangucher", "juan maestro", "dominos", "supermercado")),
    (("Copete",), ("botiller", "licorer", "liquidos", "cerveceria", "la barra", "schop")),
    (("Bets",), ("betano", "coolbet", "jugabet", "betsson", "casino", "polla chilena", "loteria", "rojabet")),
    (("Carretes",), ("passline", "puntoticket", "ticketmaster", "ticketplus", "discotheque", "discoteca", "pub ")),
    (("Asados",), ("carniceria", "carnes")),
    (("Regalos",), ("floreria", "flores", "jugueter")),
    (("Transporte", "Auto", "Bencina", "Movilización"), ("copec", "shell", "aramco", "petrobras", "uber", "cabify", "didi",
                                                       "metro ", "bip", "autopista", "costanera norte", "estacionamiento")),
    (("Salud", "Farmacia"), ("farmacia", "cruz verde", "salcobrand", "ahumada", "clinica", "isapre", "fonasa")),
    (("Hogar", "Casa", "Cuentas", "Vivienda"), ("enel", "aguas andinas", "metrogas", "entel", "movistar", "wom", "vtr",
                                              "gasto comun", "arriendo", "sodimac", "easy")),
]


def _learned_key(user_id: int) -> str:
    return f"bankcat:{user_id}"


def _learned(user_id: int) -> dict:
    from finmate.db.state_store import load_json

    return load_json(_learned_key(user_id), {}) or {}


def categorize(merchant: str, description: str, active: list, learned: dict) -> str:
    by_name = {_plain(c): c for c in active}
    mine = by_name.get(_plain(learned.get(merchant_key(merchant), "")))
    if mine:
        return mine
    text = f" {_plain(merchant)} {_plain(description)} "
    for names, words in _RULES:
        cat = next((by_name[_plain(n)] for n in names if _plain(n) in by_name), None)
        if cat and any(w in text for w in words):
            return cat
    return finance_repo.FALLBACK_CATEGORY


def learn_category(user_id: int, tx_id: int, category: str) -> int:
    """El usuario corrigió la categoría de un gasto del banco: se recuerda para ese
    comercio y se aplica a los otros gastos suyos del mismo comercio que seguían en
    "Otros". Devuelve cuántos cambió además de ese."""
    from finmate.db.models import BankMovement, Transaction, get_session
    from finmate.db.state_store import save_json

    s = get_session()
    try:
        rows = (s.query(Transaction).join(BankMovement, BankMovement.transaction_id == Transaction.id)
                .filter(Transaction.user_id == user_id, BankMovement.user_id == user_id).all())
        tx = next((t for t in rows if t.id == tx_id), None)
        key = merchant_key(tx.merchant or tx.description) if tx else ""
        if len(key) < 3:
            return 0
        n = 0
        for t in rows:
            if (t.id != tx_id and t.amount < 0 and t.category == finance_repo.FALLBACK_CATEGORY
                    and category != t.category and merchant_key(t.merchant or t.description) == key):
                t.category = category
                n += 1
        s.commit()
    finally:
        s.close()
    memo = _learned(user_id)
    memo.pop(key, None)
    memo[key] = category
    save_json(_learned_key(user_id), dict(list(memo.items())[-500:]))
    return n


# ── Conexiones ──────────────────────────────────────────────────────────

def _to_dict(b, imported: int) -> dict:
    return {"id": b.id, "bank": b.institution, "status": b.status, "accounts": len(json.loads(b.accounts or "[]")),
            "last_sync": b.last_sync_at.isoformat() + "Z" if b.last_sync_at else None, "imported": imported,
            "test": bool(b.is_test)}


def connections(user_id: int) -> list:
    from sqlalchemy import func

    from finmate.db.models import BankLink, BankMovement, get_session

    s = get_session()
    try:
        counts = dict(s.query(BankMovement.bank_link_id, func.count()).filter(
            BankMovement.user_id == user_id, BankMovement.transaction_id.isnot(None)).group_by(BankMovement.bank_link_id))
        return [_to_dict(b, counts.get(b.id, 0))
                for b in s.query(BankLink).filter_by(user_id=user_id).order_by(BankLink.id)]
    finally:
        s.close()


def start_date(choice: str, today: Optional[dt.date] = None) -> dt.date:
    """Desde cuándo traer: "mes" (default), "3meses" o "anio"."""
    today = today or finance_repo.today_local()
    if choice == "anio":
        return today.replace(month=1, day=1)
    if choice == "3meses":
        y, m = today.year, today.month - 2
        return dt.date(y - 1, m + 12, 1) if m < 1 else dt.date(y, m, 1)
    return today.replace(day=1)


def connect(user_id: int, exchange_token: str, since: dt.date) -> dict:
    """Guarda la conexión recién autorizada (o renueva una que había vencido)."""
    from finmate.db.models import BankLink, get_session

    link = fintoc.exchange(exchange_token)
    token, inst = link.get("link_token"), link.get("institution") or {}
    if not token or not link.get("id"):
        raise fintoc.FintocError(200, "respuesta sin link_token")
    s = get_session()
    try:
        b = s.query(BankLink).filter_by(user_id=user_id, link_id=link["id"]).one_or_none()
        if b is None:
            if s.query(BankLink).filter_by(user_id=user_id).count() >= MAX_LINKS_PER_USER:
                raise ValueError(f"Puedes conectar hasta {MAX_LINKS_PER_USER} bancos.")
            b = BankLink(user_id=user_id, link_id=link["id"], since=since, created_at=dt.datetime.utcnow())
            s.add(b)
        b.institution = str(inst.get("name") or "Banco")[:80]
        b.token_enc = _encrypt(token)
        b.status = "active"
        b.is_test = test_mode()
        b.accounts = json.dumps([a.get("id") for a in link.get("accounts") or [] if a.get("id")])
        b.consent_at, b.consent_version = dt.datetime.utcnow(), CONSENT_VERSION
        s.commit()
        out = _to_dict(b, 0)
    except ValueError:
        try:
            fintoc.deactivate(token)          # no se guarda: que tampoco quede activa ni se cobre
        except fintoc.FintocError as e:
            logger.error(f"Banco: no pude desactivar una conexión sobrante: {e}")
        raise
    finally:
        s.close()
    sync_soon(out["id"], WAITS)
    return out


def disconnect(user_id: int, bank_id: int, delete_data: bool = False) -> Optional[bool]:
    """Corta la conexión y borra el token. None si no existe. Con delete_data borra
    también los gastos que llegaron de ese banco (no los que el usuario anotó)."""
    from finmate.db.models import BankLink, BankMovement, Transaction, get_session

    with _lock_for(bank_id):
        s = get_session()
        try:
            b = s.query(BankLink).filter_by(id=bank_id, user_id=user_id).one_or_none()
            if b is None:
                return None
            delete_data = delete_data or bool(b.is_test)      # los movimientos ficticios nunca se quedan
            token = _decrypt(b.token_enc)
            stopped = True
            if token:
                try:
                    fintoc.deactivate(token)
                except fintoc.FintocError as e:
                    # 401/403/404: el token ya no sirve; no hay nada activo que cortar.
                    stopped = e.status in (401, 403, 404)
                    if not stopped:
                        logger.error(f"Banco: Fintoc no confirmó la desconexión: {e}")
            if not stopped:
                return False
            movs = s.query(BankMovement).filter_by(user_id=user_id, bank_link_id=bank_id)
            if delete_data:
                ids = [m.transaction_id for m in movs if m.transaction_id and m.state == "importado"]
                if ids:
                    s.query(Transaction).filter(Transaction.user_id == user_id, Transaction.id.in_(ids)).delete(
                        synchronize_session=False)
            if delete_data:
                movs.delete(synchronize_session=False)
            else:
                # Se conserva qué movimientos ya entraron: si reconecta, no se duplican.
                movs.update({"bank_link_id": None}, synchronize_session=False)
            s.delete(b)
            s.commit()
            return True
        finally:
            s.close()


# ── Sincronización ──────────────────────────────────────────────────────

def _lock_for(bank_id: int) -> threading.Lock:
    with _locks_guard:
        return _locks.setdefault(bank_id, threading.Lock())


def _rut(value) -> str:
    return re.sub(r"[^0-9k]", "", str(value or "").lower())


def _is_internal(mov: dict, holder: str) -> bool:
    other = (mov.get("recipient_account") if (mov.get("amount") or 0) < 0 else mov.get("sender_account")) or {}
    if holder and _rut(other.get("holder_id")) == holder:
        return True
    return bool(_INTERNAL.search(_plain(str(mov.get("description") or ""))))


def _import(s, user_id: int, bank_id: int, movs: list, holder: str, active: list, learned: dict) -> int:
    from finmate.db.models import BankMovement, Transaction

    ids = [m["id"] for m in movs]
    known = set()
    for i in range(0, len(ids), 500):
        known |= {r[0] for r in s.query(BankMovement.movement_id).filter(
            BankMovement.user_id == user_id, BankMovement.movement_id.in_(ids[i:i + 500]))}
    n = 0
    for m in movs:
        amount = m.get("amount")
        if m["id"] in known or not amount or m.get("pending") or (m.get("currency") or "CLP") != "CLP":
            continue
        known.add(m["id"])
        row = BankMovement(user_id=user_id, movement_id=m["id"], bank_link_id=bank_id, state="ignorado",
                           created_at=dt.datetime.utcnow())
        s.add(row)
        if _is_internal(m, holder):
            continue
        # post_date es la fecha contable: no se convierte de zona horaria (podría caer el día anterior).
        day = dt.datetime.combine(dt.date.fromisoformat(m["post_date"][:10]), dt.time(12))
        merchant = merchant_of(m)
        linked = s.query(BankMovement.transaction_id).filter(
            BankMovement.user_id == user_id, BankMovement.transaction_id.isnot(None))
        s.flush()
        same = (s.query(Transaction).filter(
            Transaction.user_id == user_id, Transaction.amount == float(amount),
            Transaction.date >= day - dt.timedelta(days=MATCH_DAYS, hours=12),
            Transaction.date <= day + dt.timedelta(days=MATCH_DAYS, hours=12),
            Transaction.id.notin_(linked)).all())
        if same:
            tx = min(same, key=lambda t: abs(t.date - day))
            tx.merchant = tx.merchant or merchant
            row.transaction_id, row.state = tx.id, "unido"
            continue
        desc = " ".join(str(m.get("description") or "").split())
        note = " ".join(str(m.get("comment") or "").split())
        tx = Transaction(
            user_id=user_id, amount=float(amount), date=day, merchant=merchant, raw_text=desc[:500],
            description=(merchant + (f" · {note}" if note else ""))[:500],
            category=categorize(merchant, f"{desc} {note}", active, learned) if amount < 0
            else finance_repo.FALLBACK_CATEGORY)
        s.add(tx)
        s.flush()
        row.transaction_id, row.state = tx.id, "importado"
        n += 1
    return n


def sync(bank_id: int) -> int:
    """Trae lo nuevo de una conexión. Devuelve cuántos movimientos agregó."""
    from finmate.db.models import BankLink, User, get_session

    lock = _lock_for(bank_id)
    if not lock.acquire(blocking=False):
        return 0                              # ya se está sincronizando
    s = get_session()
    try:
        b = s.get(BankLink, bank_id)
        user = s.get(User, b.user_id) if b else None
        if user is None or user.access_status not in (None, "approved"):
            return 0                          # sin acceso a Finmate no se lee su banco
        token = _decrypt(b.token_enc)
        try:
            if token is None:
                raise fintoc.FintocError(401, "token ilegible")
            link = fintoc.get_link(token)
            if link.get("status") in ("login_required", "inactive"):
                raise fintoc.FintocError(401, link["status"])
            since = b.since
            if b.last_sync_at:
                since = max(since, (b.last_sync_at - dt.timedelta(days=RESYNC_DAYS)).date())
            accounts = [a for a in link.get("accounts") or []
                        if (a.get("currency") or "CLP") == "CLP" and "credit" not in str(a.get("type") or "")]
            movs = [m for a in accounts for m in fintoc.movements(a["id"], token, since.isoformat())]
        except fintoc.FintocError as e:
            if e.status in (401, 403, 404):
                b.status = "login_required"
                s.commit()
            logger.warning(f"Banco: no pude leer la conexión {bank_id}: {e}")
            return 0
        n = _import(s, b.user_id, b.id, movs, _rut(link.get("holder_id")),
                    finance_repo.get_categories(b.user_id), _learned(b.user_id))
        b.accounts = json.dumps([a["id"] for a in accounts])
        b.status, b.is_test = "active", test_mode()
        # Recién conectado, Fintoc todavía está leyendo el banco (refreshed_at vacío). Hasta que
        # termine no se marca al día: si no, la próxima lectura miraría solo los últimos días
        # y se perdería el historial.
        if b.last_sync_at or all(a.get("refreshed_at", True) for a in accounts):
            b.last_sync_at = dt.datetime.utcnow()
        s.commit()
        logger.info(f"Banco: conexión {bank_id} al día, {n} movimiento(s) nuevos.")
        return n
    except Exception as e:  # noqa: BLE001
        s.rollback()
        logger.error(f"Banco: error sincronizando la conexión {bank_id}: {type(e).__name__}", exc_info=True)
        return 0
    finally:
        s.close()
        lock.release()


def _ready(bank_id: int) -> bool:
    from finmate.db.models import BankLink, get_session

    s = get_session()
    try:
        b = s.get(BankLink, bank_id)
        return b is None or b.status != "active" or b.last_sync_at is not None
    finally:
        s.close()


def _sync_waiting(bank_id: int, waits: tuple) -> None:
    """Primera lectura: insiste hasta que Fintoc termine de leer el banco."""
    for w in waits:
        time.sleep(w)
        sync(bank_id)
        if _ready(bank_id):
            return


def _refresh_and_sync(bank_id: int, token: Optional[str]) -> None:
    """Botón "Actualizar": pide ir al banco ahora y lee lo que llegue."""
    asked = False
    try:
        if token:
            fintoc.refresh(token)
            asked = True
    except fintoc.FintocError as e:
        logger.info(f"Banco: sin actualización inmediata, leo lo último que tiene Fintoc ({e})")
    sync(bank_id)
    for w in (12, 25) if asked and SYNC_IN_BACKGROUND else ():
        time.sleep(w)
        sync(bank_id)


def _run(fn, *args) -> None:
    if SYNC_IN_BACKGROUND:
        threading.Thread(target=fn, args=args, daemon=True).start()
    else:
        fn(*args)


def sync_soon(bank_id: int, waits: tuple = (0,)) -> None:
    _run(_sync_waiting, bank_id, waits)


def request_sync(user_id: int, bank_id: int) -> str:
    """Botón "Actualizar": "ok", "espera" (muy seguido) o "no_existe"."""
    from finmate.db.models import BankLink, get_session

    s = get_session()
    try:
        b = s.query(BankLink).filter_by(id=bank_id, user_id=user_id).one_or_none()
        if b is None:
            return "no_existe"
        if b.last_sync_at and (dt.datetime.utcnow() - b.last_sync_at).total_seconds() < MANUAL_SYNC_SECONDS:
            return "espera"
        token = _decrypt(b.token_enc)
    finally:
        s.close()
    _run(_refresh_and_sync, bank_id, token)
    return "ok"


def purge_test() -> int:
    """Al pasar a las claves reales: borra los bancos ficticios y los gastos que trajeron."""
    if not enabled() or test_mode():
        return 0
    from finmate.db.models import BankLink, BankMovement, Transaction, get_session

    s = get_session()
    try:
        ids = [r[0] for r in s.query(BankLink.id).filter(BankLink.is_test.is_(True))]
        if not ids:
            return 0
        movs = s.query(BankMovement).filter(BankMovement.bank_link_id.in_(ids))
        txs = [m.transaction_id for m in movs if m.transaction_id and m.state == "importado"]
        for i in range(0, len(txs), 500):
            s.query(Transaction).filter(Transaction.id.in_(txs[i:i + 500])).delete(synchronize_session=False)
        movs.delete(synchronize_session=False)
        s.query(BankLink).filter(BankLink.id.in_(ids)).delete(synchronize_session=False)
        s.commit()
        logger.info(f"Banco: {len(ids)} conexión(es) de prueba borradas con sus {len(txs)} movimientos.")
        return len(ids)
    finally:
        s.close()


def sync_all() -> int:
    """Job: respaldo por si no llegó el aviso de Fintoc."""
    if not enabled():
        return 0
    purge_test()
    from finmate.db.models import BankLink, User, get_session

    s = get_session()
    try:
        ids = [r[0] for r in s.query(BankLink.id).join(User, User.id == BankLink.user_id).filter(
            BankLink.status == "active", (User.access_status.is_(None)) | (User.access_status == "approved"))]
    finally:
        s.close()
    return sum(sync(i) for i in ids)


def handle_event(event: dict) -> None:
    """Avisos de Fintoc (la firma ya se revisó en la ruta)."""
    from finmate.db.models import BankLink, BankMovement, Transaction, get_session

    kind, data = str(event.get("type") or ""), event.get("data") or {}
    if not isinstance(data, dict):
        return
    s = get_session()
    try:
        if kind == "link.credentials_changed":
            s.query(BankLink).filter_by(link_id=str(data.get("id") or "")).update({"status": "login_required"})
            s.commit()
        elif kind == "account.refresh_intent.movements_removed":
            removed = [str(i) for i in data.get("movements_removed") or []]
            for m in s.query(BankMovement).filter(BankMovement.movement_id.in_(removed)).all():
                if m.transaction_id and m.state == "importado":
                    s.query(Transaction).filter_by(id=m.transaction_id, user_id=m.user_id).delete()
                m.transaction_id, m.state = None, "ignorado"
            s.commit()
        elif kind.startswith("account.refresh_intent."):
            acc = str(data.get("refreshed_object_id") or data.get("account_id") or "")
            ids = [b.id for b in s.query(BankLink).all() if acc and acc in json.loads(b.accounts or "[]")]
            s.close()
            for i in ids:
                sync_soon(i)
    finally:
        s.close()


def similar_from_bank(user_id: int, amount: float, day: dt.date) -> bool:
    """¿Ya llegó del banco un movimiento igual en esos días? (para avisar de un posible duplicado)."""
    from finmate.db.models import BankMovement, Transaction, get_session

    at = dt.datetime.combine(day, dt.time(12))
    s = get_session()
    try:
        return s.query(Transaction.id).join(BankMovement, BankMovement.transaction_id == Transaction.id).filter(
            BankMovement.user_id == user_id, BankMovement.state == "importado", Transaction.amount == float(amount),
            Transaction.date >= at - dt.timedelta(days=MATCH_DAYS), Transaction.date <= at + dt.timedelta(days=MATCH_DAYS),
        ).first() is not None
    finally:
        s.close()
