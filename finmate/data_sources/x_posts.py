"""
Finmate — Posts y comentarios de X (API v2, pago por uso).

Precios de X (oct 2026, docs.x.com/x-api/getting-started/pricing): se cobra por
recurso devuelto. Leer un post de otra cuenta US$ 0,005; leer un usuario
(resolver @cuenta → id) US$ 0,010. Volver a pedir el mismo post otro día se cobra
de nuevo, así que aquí nunca se piden dos veces: se usa `since_id` y se guardan
en la base (services/x_feed.py).

Autenticación: token "Bearer" de la app (console.x.com → app → Keys and tokens).
Va en la variable X_BEARER_TOKEN; si no está, nada de esto se ejecuta ni cobra.
"""
import logging
from typing import Optional

import httpx

from config import settings

logger = logging.getLogger(__name__)

API = "https://api.x.com/2"
TIMEOUT = 20
POST_FIELDS = "created_at,public_metrics,conversation_id,lang,entities,referenced_tweets,author_id"


class XNotConfigured(RuntimeError):
    pass


def token() -> str:
    return (getattr(settings, "X_BEARER_TOKEN", "") or "").strip()


def configured() -> bool:
    return bool(token())


def _get(path: str, params: dict, client=None) -> dict:
    tk = token()
    if not tk:
        raise XNotConfigured("Falta X_BEARER_TOKEN")
    c = client or httpx
    r = c.get(f"{API}{path}", params=params, timeout=TIMEOUT,
              headers={"Authorization": f"Bearer {tk}", "User-Agent": "FinmateBot/1.0"})
    if r.status_code == 429:
        raise RuntimeError("X: límite de consultas (429), se reintenta en la próxima vuelta")
    if r.status_code == 402 or (r.status_code == 403 and "credit" in r.text.lower()):
        raise RuntimeError("X: sin créditos en la cuenta de desarrollador (console.x.com)")
    if r.status_code >= 400:
        raise RuntimeError(f"X: HTTP {r.status_code} {r.text[:160]}")
    return r.json()


def _record(kind: str, n: int) -> None:
    if n:
        try:
            from finmate.services.usage import record_x
            record_x(kind, n)
        except Exception:  # noqa: BLE001
            pass


def lookup_user(handle: str, client=None) -> dict:
    """@cuenta → {"id", "username", "name"} (se cobra 1 lectura de usuario)."""
    handle = handle.lstrip("@").strip()
    data = _get(f"/users/by/username/{handle}", {"user.fields": "name,username,verified,public_metrics"}, client)
    u = data.get("data") or {}
    if not u.get("id"):
        raise RuntimeError(f"X: no existe la cuenta @{handle}")
    _record("user_read", 1)
    return {"id": u["id"], "username": u.get("username") or handle, "name": u.get("name") or handle,
            "followers": (u.get("public_metrics") or {}).get("followers_count")}


def _norm(p: dict, username: str, kind: str = "post", parent: Optional[str] = None) -> dict:
    m = p.get("public_metrics") or {}
    urls = [u.get("expanded_url") for u in ((p.get("entities") or {}).get("urls") or []) if u.get("expanded_url")]
    return {"id": p["id"], "username": username, "text": p.get("text") or "", "created_at": p.get("created_at"),
            "conversation_id": p.get("conversation_id"), "lang": p.get("lang"), "kind": kind, "parent_id": parent,
            "likes": m.get("like_count", 0), "reposts": m.get("retweet_count", 0), "replies": m.get("reply_count", 0),
            "views": m.get("impression_count"), "links": urls[:3],
            "url": f"https://x.com/{username}/status/{p['id']}"}


def user_posts(user_id: str, username: str, since_id: Optional[str] = None, max_results: int = 10,
               client=None) -> list:
    """Posts propios de la cuenta (sin reposts ni respuestas), los más nuevos primero.
    Con `since_id` solo trae (y cobra) los posteriores."""
    params = {"max_results": max(5, min(int(max_results), 100)), "exclude": "retweets,replies",
              "tweet.fields": POST_FIELDS}
    if since_id:
        params["since_id"] = since_id
    data = _get(f"/users/{user_id}/tweets", params, client)
    posts = [_norm(p, username) for p in data.get("data") or []]
    _record("post_read", len(posts))
    return posts


def replies(conversation_id: str, username: str, max_results: int = 10, client=None) -> list:
    """Comentarios (respuestas) a un post, de los últimos 7 días (búsqueda reciente)."""
    params = {"query": f"conversation_id:{conversation_id} is:reply -is:retweet",
              "max_results": max(10, min(int(max_results), 100)), "tweet.fields": POST_FIELDS,
              "expansions": "author_id", "user.fields": "username", "sort_order": "relevancy"}
    data = _get("/tweets/search/recent", params, client)
    users = {u["id"]: u.get("username") for u in ((data.get("includes") or {}).get("users") or [])}
    out = [_norm(p, users.get(p.get("author_id"), "?"), kind="reply", parent=conversation_id)
           for p in data.get("data") or []]
    _record("reply_read", len(out))
    return out


def usage_api(client=None) -> dict:
    """Consumo del proyecto según X (no cobra; sirve para el botón "Probar")."""
    return _get("/usage/tweets", {}, client)
