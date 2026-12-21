"""Qué páginas puede abrir el bot, y cómo las abre sin llegar a la red interna.

Dos protecciones independientes:

1. Lista de links permitidos (scope / allow / is_allowed). El contenido de una
   página ajena puede traer instrucciones escondidas para que el bot abra
   "https://sitio-malo/?dato=...". Por eso read_article solo abre links que
   escribió el usuario o que entregó una búsqueda de Finmate; nunca uno que
   aparece dentro de un artículo.
2. safe_client(): cliente HTTP que solo se conecta a direcciones públicas en
   los puertos 80 y 443. La dirección se resuelve y se revisa al conectar (y se
   conecta a esa misma IP), así que también cubre redirecciones y dominios que
   cambian de IP entre la revisión y la conexión.
"""
import contextlib
import ipaddress
import logging
import re
import socket
from contextvars import ContextVar
from typing import Iterable, Optional

import httpcore
import httpx

logger = logging.getLogger("finmate.security")

# ── 1. Links permitidos ─────────────────────────────────────────────────

MAX_REMEMBERED = 150
_URL_RE = re.compile(r"(?:https?://)?(?:[a-z0-9\-]+\.)+[a-z]{2,}(?::\d+)?(?:[/?][^\s<>\"]*)?", re.IGNORECASE)
_scope: ContextVar[Optional[dict]] = ContextVar("finmate_links", default=None)


def normalize(url: str) -> str:
    """Forma comparable: sin esquema, sin www., sin #ancla ni puntuación final."""
    u = re.sub(r"^https?://", "", (url or "").strip(), flags=re.IGNORECASE)
    u = u.split("#", 1)[0].rstrip(".,;:!?)]}'\"*_/")
    host, sep, rest = u.partition("/")
    host = host.lower()
    return (host[4:] if host.startswith("www.") else host) + sep + rest


def _key(user_id: int) -> str:
    return f"links:{user_id}"


def remember(user_id: int, urls: Iterable[str]) -> None:
    """Guarda links que Finmate le mostró al usuario ("léeme la segunda" en otro mensaje)."""
    new = [normalize(u) for u in urls if u]
    if not new:
        return
    try:
        from finmate.db.state_store import load_json, save_json

        old = load_json(_key(user_id), []) or []
        merged = [u for u in old if u not in new] + list(dict.fromkeys(new))
        if merged != old:
            save_json(_key(user_id), merged[-MAX_REMEMBERED:])
    except Exception as e:  # noqa: BLE001
        logger.warning(f"No pude guardar los links mostrados: {type(e).__name__}")


@contextlib.contextmanager
def scope(user_id: int, user_texts: Iterable[str]):
    """Abre la lista de links permitidos para una respuesta del bot."""
    typed = {normalize(m) for t in user_texts for m in _URL_RE.findall(t or "")}
    state = {"user_id": user_id, "ok": typed, "new": []}
    token = _scope.set(state)
    try:
        yield
    finally:
        _scope.reset(token)
        remember(user_id, state["new"])


def allow(urls: Iterable[str]) -> None:
    """Las búsquedas de Finmate registran aquí los links que entregan."""
    state = _scope.get()
    if state is None:
        return
    for u in urls:
        if u:
            state["ok"].add(normalize(u))
            state["new"].append(u)


def is_allowed(url: str) -> bool:
    state = _scope.get()
    if state is None:
        return False
    n = normalize(url)
    if n in state["ok"]:
        return True
    try:
        from finmate.db.state_store import load_json

        return n in (load_json(_key(state["user_id"]), []) or [])
    except Exception:  # noqa: BLE001
        return False


# ── 2. Solo direcciones públicas ────────────────────────────────────────

ALLOWED_PORTS = {80, 443}
_NAT64 = ipaddress.ip_network("64:ff9b::/96")


def is_public_ip(ip: str) -> bool:
    try:
        a = ipaddress.ip_address(ip.split("%", 1)[0])
    except ValueError:
        return False
    if a.version == 6:
        inner = a.ipv4_mapped or a.sixtofour
        if inner is not None:
            return is_public_ip(str(inner))
        if a in _NAT64:
            return False
    return a.is_global and not a.is_multicast


class _PublicOnlyBackend(httpcore.NetworkBackend):
    def __init__(self):
        self._real = httpcore.SyncBackend()

    def connect_tcp(self, host, port, timeout=None, local_address=None, socket_options=None):
        if port not in ALLOWED_PORTS:
            raise httpcore.ConnectError(f"puerto no permitido: {port}")
        try:
            infos = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
        except (OSError, UnicodeError) as e:
            raise httpcore.ConnectError(f"no se pudo resolver el dominio: {type(e).__name__}") from e
        ips = list(dict.fromkeys(i[4][0] for i in infos))
        if not ips or not all(is_public_ip(ip) for ip in ips):
            logger.warning("Se bloqueó la lectura de una dirección interna o reservada.")
            raise httpcore.ConnectError("dirección no permitida")
        error = None
        for ip in ips[:3]:
            try:
                return self._real.connect_tcp(ip, port, timeout=timeout, local_address=local_address,
                                              socket_options=socket_options)
            except (httpcore.ConnectError, httpcore.ConnectTimeout) as e:
                error = e
        raise error

    def connect_unix_socket(self, path, timeout=None, socket_options=None):
        raise httpcore.ConnectError("no permitido")

    def sleep(self, seconds):
        self._real.sleep(seconds)


def safe_client(**kwargs) -> httpx.Client:
    """httpx.Client que solo se conecta a IP públicas (también tras una redirección)."""
    transport = httpx.HTTPTransport()
    transport._pool = httpcore.ConnectionPool(ssl_context=httpx.create_ssl_context(),
                                              network_backend=_PublicOnlyBackend())
    kwargs.setdefault("max_redirects", 5)
    return httpx.Client(transport=transport, trust_env=False, **kwargs)
