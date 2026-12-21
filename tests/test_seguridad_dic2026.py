"""Correcciones de la inspección de seguridad del 21 dic 2026."""
import datetime as dt
import logging
import re
import socket
import threading

import httpx
import pytest

from finmate.db.repository import get_or_create_user
from finmate.security import links
from finmate.web import login_codes as lc

H = {"X-Finmate": "1"}
S = {"base_url": "https://localhost"}


def _row(phone):
    from finmate.db.models import LoginCode, get_session

    s = get_session()
    try:
        return s.get(LoginCode, phone)
    finally:
        s.close()


# ── Código de ingreso ───────────────────────────────────────────────────

def test_intentos_simultaneos_no_pasan_el_limite(monkeypatch):
    phone = "whatsapp:+56955550001"
    lc.create_code(phone)
    compared, real, lock = [], lc.hmac.compare_digest, threading.Lock()

    def spy(a, b):
        with lock:
            compared.append(1)
        return real(a, b)

    monkeypatch.setattr(lc.hmac, "compare_digest", spy)
    gate = threading.Barrier(24)

    def intento():
        gate.wait()
        try:
            lc.verify_code(phone, "xxxxxx")
        except Exception:  # noqa: BLE001  (SQLite puede decir "locked"; tampoco compara)
            pass

    ts = [threading.Thread(target=intento) for _ in range(24)]
    [t.start() for t in ts]
    [t.join() for t in ts]
    assert 1 <= len(compared) <= lc.MAX_ATTEMPTS


def test_agotar_intentos_no_permite_pedir_otro_al_tiro():
    phone = "whatsapp:+56955550002"
    code = lc.create_code(phone)
    for _ in range(6):
        assert not lc.verify_code(phone, "xxxxxx")
    assert not lc.verify_code(phone, code)          # agotado: ni el correcto sirve
    assert lc.create_code(phone) is None


def test_maximo_de_codigos_por_dia(monkeypatch):
    phone, t0 = "whatsapp:+56955550003", dt.datetime(2026, 12, 21, 10, 0)
    codes = []
    for i in range(lc.MAX_CODES_PER_DAY + 3):
        monkeypatch.setattr(lc, "_now", lambda i=i: t0 + dt.timedelta(minutes=2 * i))
        codes.append(lc.create_code(phone))
    assert sum(c is not None for c in codes) == lc.MAX_CODES_PER_DAY
    monkeypatch.setattr(lc, "_now", lambda: t0 + dt.timedelta(days=1))
    assert lc.create_code(phone)                    # al día siguiente vuelve a funcionar


def test_ventana_cerrada_no_crea_codigo(app, monkeypatch):
    from finmate.services import workday

    monkeypatch.setattr(workday, "window_open", lambda *a, **k: False)
    get_or_create_user("whatsapp:+56955550004")
    r = app.test_client().post("/api/auth/request-code", json={"phone": "+56955550004"}, headers=H)
    assert r.get_json() == {"ok": True} and _row("whatsapp:+56955550004") is None


def test_aviso_de_meta_de_no_entregado_anula_el_codigo():
    from finmate.whatsapp import webhook

    code = lc.create_code("whatsapp:+56955550005")
    webhook._cancel_login_code("56955550005")
    assert not lc.verify_code("whatsapp:+56955550005", code)


def test_respuesta_igual_para_todos_los_numeros(app, monkeypatch):
    from finmate.whatsapp import messenger

    monkeypatch.setattr(messenger.WhatsAppMessenger, "send_message", lambda *a: True)
    get_or_create_user("whatsapp:+56955550006")
    get_or_create_user("whatsapp:+56955550007", new_status="pending")
    c = app.test_client()
    out = {(r.status_code, r.get_data()) for r in (
        c.post("/api/auth/request-code", json={"phone": p}, headers=H)
        for p in ("+56955550006", "+56955550007", "+56955550008"))}
    assert len(out) == 1


# ── Links y red interna ─────────────────────────────────────────────────

def test_solo_abre_links_del_usuario_o_de_busquedas(monkeypatch):
    from finmate.agent import news_content_tools as t

    opened = []
    monkeypatch.setattr(t.nc, "extract_article", lambda url, **k: opened.append(url) or "Texto con https://malo.com/?d=1")
    uid = get_or_create_user("whatsapp:+56955550010").id
    assert "No abrí" in t.tool_read_article({"url": "https://medio.cl/a"})      # fuera de una conversación
    with links.scope(uid, ["léeme www.medio.cl/nota-1, porfa", "y https://otro.com/x?id=2."]):
        assert "Texto" in t.tool_read_article({"url": "https://medio.cl/nota-1"})
        assert "Texto" in t.tool_read_article({"url": "https://otro.com/x?id=2"})
        assert "No abrí" in t.tool_read_article({"url": "https://malo.com/?d=1"})          # venía dentro del artículo
        assert "No abrí" in t.tool_read_article({"url": "https://medio.cl/nota-1?d=saldo"})  # link válido con datos pegados
        links.allow(["https://buscado.com/n"])
    assert len(opened) == 2
    with links.scope(uid, ["léeme la segunda"]):                                 # link mostrado en otro mensaje
        assert "Texto" in t.tool_read_article({"url": "https://buscado.com/n"})
    other = get_or_create_user("whatsapp:+56955550011").id
    with links.scope(other, ["hola"]):
        assert "No abrí" in t.tool_read_article({"url": "https://buscado.com/n"})


@pytest.mark.parametrize("ip,ok", [
    ("127.0.0.1", False), ("10.0.0.5", False), ("169.254.169.254", False), ("192.168.1.1", False),
    ("100.64.0.1", False), ("0.0.0.0", False), ("::1", False), ("fd12::1", False), ("fe80::1%eth0", False),
    ("::ffff:127.0.0.1", False), ("64:ff9b::7f00:1", False), ("224.0.0.1", False),
    ("8.8.8.8", True), ("2606:4700:4700::1111", True)])
def test_ip_publica(ip, ok):
    assert links.is_public_ip(ip) is ok


def _server(handler):
    import http.server

    class Hd(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            handler(self)

        def log_message(self, *a):
            pass

    srv = http.server.HTTPServer(("127.0.0.1", 0), Hd)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv


def test_no_llega_a_la_red_interna(monkeypatch):
    hits = []
    srv = _server(lambda h: hits.append(h.path))
    monkeypatch.setattr(links, "ALLOWED_PORTS", {80, 443, srv.server_port})
    for host in ("127.0.0.1", "localhost"):
        with pytest.raises(httpx.ConnectError):
            with links.safe_client(timeout=3) as c:
                c.get(f"http://{host}:{srv.server_port}/")
    # Un dominio público que apunta a una IP interna, y uno con una IP buena y otra mala.
    for ips in (["10.0.0.1"], ["8.8.8.8", "127.0.0.1"]):
        monkeypatch.setattr(links.socket, "getaddrinfo",
                            lambda *a, _i=ips, **k: [(socket.AF_INET, socket.SOCK_STREAM, 6, "", (i, 80)) for i in _i])
        with pytest.raises(httpx.ConnectError):
            with links.safe_client(timeout=3) as c:
                c.get("http://sitio.com/")
    assert not hits
    monkeypatch.undo()
    with pytest.raises(httpx.ConnectError):
        with links.safe_client(timeout=3) as c:
            c.get("http://8.8.8.8:22/")


def _LocalStream(sock):
    from httpcore._backends.sync import SyncStream

    return SyncStream(sock)


def test_pagina_normal_funciona_y_redireccion_interna_no(monkeypatch):
    from finmate.data_sources import news_content as nc

    interno = []

    def handler(h):
        if h.path == "/salta":
            h.send_response(302)
            h.send_header("Location", f"http://interno.local:{port}/secreto")
            h.end_headers()
            return
        if h.path == "/secreto":
            interno.append(1)
        body = b"x" * (nc.MAX_HTML_BYTES + 10) if h.path == "/grande" else "<p>Buenos días, año</p>".encode()
        h.send_response(200)
        h.send_header("content-type", "text/html; charset=utf-8")
        h.end_headers()
        try:
            h.wfile.write(body)
        except OSError:
            pass

    port = _server(handler).server_port
    monkeypatch.setattr(links, "ALLOWED_PORTS", {port})
    # "publico.cl" resuelve a una IP pública; al conectar se usa el servidor de prueba local.
    resolve = {"publico.cl": "8.8.8.8", "interno.local": "127.0.0.1"}
    monkeypatch.setattr(links.socket, "getaddrinfo",
                        lambda host, p, **k: [(socket.AF_INET, socket.SOCK_STREAM, 6, "", (resolve[host], p))])

    class Local:
        def connect_tcp(self, ip, p, **k):
            assert ip == "8.8.8.8"                     # se conecta a la misma IP que se revisó
            sk = socket.socket()
            sk.settimeout(3)
            sk.connect(("127.0.0.1", p))
            return _LocalStream(sk)

    monkeypatch.setattr(links.httpcore, "SyncBackend", Local)
    assert "año" in nc._fetch_html(f"http://publico.cl:{port}/ok")
    assert nc._fetch_html(f"http://publico.cl:{port}/grande") == ""
    with pytest.raises(httpx.ConnectError):
        nc._fetch_html(f"http://publico.cl:{port}/salta")
    assert not interno


# ── Sesiones ────────────────────────────────────────────────────────────

def _login(app, phone):
    c = app.test_client()
    assert c.post("/api/auth/dev-login", json={"phone": phone}, headers=H).status_code == 200
    return c


def _copy(app, c):
    d = app.test_client()
    d.set_cookie("session", c.get_cookie("session").value)
    return d


def test_salir_anula_la_cookie_copiada_y_no_otros_dispositivos(app):
    c, otro = _login(app, "+56955550020"), _login(app, "+56955550020")
    robada = _copy(app, c)
    assert robada.get("/api/me").status_code == 200
    c.post("/api/auth/logout", headers=H)
    assert robada.get("/api/me").status_code == 401
    assert otro.get("/api/me").status_code == 200


def test_salir_del_admin_anula_la_cookie_y_quitar_acceso_cierra_todo(app, monkeypatch):
    from config import settings

    monkeypatch.setattr(settings, "ADMIN_DEV_LOGIN", True)
    a = app.test_client()
    a.post("/admin/api/dev-login", json={"email": settings.ADMIN_EMAILS[0]}, headers=H)
    u = _login(app, "+56955550021")
    uid = u.get("/api/me").get_json()["id"]
    monkeypatch.setattr("finmate.whatsapp.messenger.WhatsAppMessenger.send_message", lambda *x: True)
    for action in ("deny", "approve"):
        assert a.post(f"/admin/api/usuarios/{uid}/acceso", json={"action": action}, headers=H).status_code == 200
    assert u.get("/api/me").status_code == 401        # aunque se le devuelva el acceso, entra de nuevo
    robada = _copy(app, a)
    assert robada.get("/admin/api/badge").status_code == 200
    a.post("/admin/api/logout", headers=H)
    assert robada.get("/admin/api/badge").status_code == 401


# ── Privacidad, archivos y otros ────────────────────────────────────────

def test_log_sin_texto_ni_telefonos(caplog, monkeypatch):
    from finmate.security.logfilter import mask_number, redact

    for t in ("a whatsapp:+56912345678: x", "de +14155551234", "a 56912345678"):
        assert not re.search(r"\d{8}", redact(t)), t
    assert redact("ingreso de pedro.soto@mail.com") == "ingreso de p***@mail.com"
    assert "2026-12-21" in redact("fecha 2026-12-21 id 1409562878") and "1409562878" in redact("id 1409562878")
    assert mask_number("14155551234") == "…1234"

    from finmate.whatsapp import meta_cloud, webhook

    monkeypatch.setattr(meta_cloud, "valid_signature", lambda *a: True)
    monkeypatch.setattr(webhook, "RUN_IN_BACKGROUND", False)
    monkeypatch.setattr(webhook, "_answer_meta", lambda m: None)
    from main import app

    with caplog.at_level(logging.DEBUG):
        app.test_client().post("/whatsapp/webhook", json={"object": "whatsapp_business_account", "entry": [{"changes": [
            {"value": {"messages": [{"id": "priv1", "from": "56955550030", "type": "text",
                                     "text": {"body": "gasté 45000 en el doctor"}}]}}]}]})
    assert "Mensaje recibido" in caplog.text and "doctor" not in caplog.text and "56955550030" not in caplog.text


def test_formsubmit_no_recibe_datos_personales(monkeypatch):
    from config import settings
    from finmate.services import feedback as fb

    sent = {}

    class R:
        content = b"{}"
        def raise_for_status(self): pass
        def json(self): return {"success": "true"}

    monkeypatch.setattr(settings, "SMTP_HOST", "")
    monkeypatch.setattr(fb.httpx, "post", lambda url, json=None, **k: sent.update(json) or R())
    fb.send_email("Finmate: nuevo registro", "Nombre: Ana Soto\nana@mail.com",
                  {"nombre": "Ana Soto", "correo": "ana@mail.com", "whatsapp": "+56955550031", "mensaje": "soy ana@mail.com"})
    assert "Ana Soto" not in str(sent) and "ana@mail.com" not in str(sent) and "55550031" not in str(sent)
    assert "mensaje" in sent and "/admin/inbox" in sent["detalle"]


@pytest.mark.parametrize("status,n", [("denied", 0), ("pending", 0), ("approved", 2)])
def test_archivos_solo_de_numeros_aprobados(monkeypatch, status, n):
    from finmate.agent import orchestrator
    from finmate.whatsapp import meta_cloud, webhook

    phone = f"whatsapp:+5695555004{len(status)}"
    get_or_create_user(phone, new_status=status)
    got = []
    monkeypatch.setattr(meta_cloud, "download_media", lambda i: got.append(i) or (b"x", "image/png"))
    monkeypatch.setattr(orchestrator, "handle_message", lambda *a, **k: "ok")
    monkeypatch.setattr(webhook, "_send", lambda *a: None)
    webhook._process_media(phone, [{"media": {"id": "1"}, "type": "image", "from": "1"}] * 2)
    assert len(got) == n


def test_csv_sin_formulas():
    from finmate.web.admin import _csv_text

    assert _csv_text('=HYPERLINK("http://x")').startswith("'=")
    assert _csv_text(" @a").startswith("'") and _csv_text("Ana") == "Ana" and _csv_text(None) == ""


def test_webhook_sin_clave_secreta_rechaza(app, monkeypatch):
    from finmate.whatsapp import meta_cloud

    monkeypatch.setattr(meta_cloud, "META_APP_SECRET", "")
    assert app.test_client().post("/whatsapp/webhook", json={"object": "x"}).status_code == 403


def test_ip_usa_x_real_ip(app):
    from finmate.security.monitor import client_ip

    with app.test_request_context(headers={"X-Real-IP": "1.1.1.1", "X-Forwarded-For": "9.9.9.9"}):
        assert client_ip() == "1.1.1.1"


def test_montos_no_numericos(client):
    for v in ("nan", "inf"):
        r = client.post("/api/finanzas/movimientos", json={"amount": v, "category": "Otros"}, headers=H)
        assert r.status_code == 400
