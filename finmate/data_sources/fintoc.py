"""Cliente de Fintoc (https://docs.fintoc.com): lee los movimientos de las cuentas
bancarias que cada usuario conecta. Solo lectura: Finmate no puede mover dinero.

La clave del banco la escribe el usuario en la ventana de Fintoc; nunca pasa por
Finmate. Lo que se guarda es un `link_token` cifrado (ver services/bank.py).
"""
import hashlib
import hmac
import logging
import re
import time
from typing import Optional
from urllib.parse import urlparse

import httpx

from config import settings

logger = logging.getLogger(__name__)

BASE = "https://api.fintoc.com/v1"
TIMEOUT = 25
MAX_PAGES = 40


class FintocError(Exception):
    """Mensaje sin la URL: las direcciones de Fintoc llevan el token de la conexión."""

    def __init__(self, status: int, detail: str = ""):
        self.status = status
        super().__init__(f"Fintoc respondió {status}" + (f": {detail}" if detail else ""))


def configured() -> bool:
    return bool(settings.FINTOC_SECRET_KEY and settings.FINTOC_PUBLIC_KEY)


def _request(method: str, url: str, **kw) -> httpx.Response:
    try:
        r = httpx.request(method, url, timeout=TIMEOUT,
                          headers={"Authorization": settings.FINTOC_SECRET_KEY, "Accept": "application/json"}, **kw)
    except httpx.HTTPError as e:
        raise FintocError(0, type(e).__name__) from None
    if r.status_code >= 400:
        try:
            err = (r.json() or {}).get("error") or {}
            detail = str(err.get("code") or err.get("type") or "")[:80]
        except Exception:  # noqa: BLE001
            detail = ""
        raise FintocError(r.status_code, detail)
    return r


def create_link_intent() -> str:
    """Abre un intento de conexión y devuelve el widget_token para la ventana de Fintoc."""
    r = _request("POST", f"{BASE}/link_intents",
                 json={"country": "cl", "holder_type": "individual", "product": "movements"})
    return r.json()["widget_token"]


def exchange(exchange_token: str) -> dict:
    """Cambia el token temporal de la ventana por la conexión (trae link_token una sola vez)."""
    return _request("GET", f"{BASE}/links/exchange", params={"exchange_token": exchange_token}).json()


def get_link(link_token: str) -> dict:
    return _request("GET", f"{BASE}/links/{link_token}").json()


def refresh(link_token: str) -> None:
    """Pide a Fintoc que vaya ahora al banco (demora unos segundos). Si la cuenta de Fintoc no
    tiene esa función, o se pidió hace menos de 5 minutos, responde con error."""
    _request("POST", f"{BASE}/refresh_intents", params={"link_token": link_token})


def deactivate(link_token: str) -> None:
    """Deja de actualizar (y de cobrar) la conexión."""
    _request("PATCH", f"{BASE}/links/{link_token}", json={"active": False})


def _next_url(header: str) -> Optional[str]:
    for part in (header or "").split(","):
        m = re.match(r'\s*<([^>]+)>;\s*rel="next"', part)
        if m:
            u = urlparse(m.group(1))
            # La clave secreta solo se manda a Fintoc, diga lo que diga el encabezado.
            return m.group(1) if u.scheme == "https" and u.hostname == "api.fintoc.com" else None
    return None


def movements(account_id: str, link_token: str, since: str) -> list:
    """Movimientos confirmados desde `since` (AAAA-MM-DD), todas las páginas."""
    out = []
    url, params = f"{BASE}/accounts/{account_id}/movements", {"link_token": link_token, "since": since, "per_page": 300}
    for _ in range(MAX_PAGES):
        r = _request("GET", url, **({"params": params} if params else {}))
        out += r.json() or []
        url, params = _next_url(r.headers.get("link", "")), None
        if not url:
            break
    return out


def ping() -> int:
    """Prueba la clave (Admin → Fuentes). Devuelve cuántas conexiones hay."""
    return len(_request("GET", f"{BASE}/links").json() or [])


def valid_signature(raw: bytes, header: Optional[str], now: Optional[float] = None) -> bool:
    """Fintoc-Signature: t=<segundos>,v1=<HMAC-SHA256 de "t.cuerpo">. Sin secreto se rechaza todo."""
    secret = settings.FINTOC_WEBHOOK_SECRET
    if not secret or not header:
        return False
    parts = dict(p.strip().split("=", 1) for p in header.split(",") if "=" in p)
    t, sig = parts.get("t", ""), parts.get("v1", "")
    if not t.isdigit() or abs((now or time.time()) - int(t)) > 300:
        return False
    good = hmac.new(secret.encode(), f"{t}.".encode() + raw, hashlib.sha256).hexdigest()
    return hmac.compare_digest(good.encode(), sig.encode())
