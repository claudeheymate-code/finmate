"""WhatsApp Cloud API de Meta: verificación del webhook, firma, mensajes entrantes y envío."""
import hashlib
import hmac
import json

import pytest

from finmate.whatsapp import meta_cloud, webhook


def _payload(text="hola", msg_id="wamid.1", frm="56912345678", mtype="text", media=None):
    m = {"from": frm, "id": msg_id, "timestamp": "1", "type": mtype}
    if mtype == "text":
        m["text"] = {"body": text}
    elif media is not None:
        m[mtype] = media
    return {"object": "whatsapp_business_account", "entry": [{"id": "WABA", "changes": [{"field": "messages", "value": {
        "messaging_product": "whatsapp", "metadata": {"phone_number_id": "123"},
        "contacts": [{"wa_id": frm, "profile": {"name": "Joaco"}}], "messages": [m]}}]}]}


@pytest.fixture
def anon(app):
    """Cliente que firma los JSON como Meta (sin firma válida, el webhook rechaza todo)."""
    from flask.testing import FlaskClient

    class Firmado(FlaskClient):
        def post(self, *a, **kw):
            if "json" in kw:
                body = json.dumps(kw.pop("json")).encode()
                sig = hmac.new(meta_cloud.META_APP_SECRET.encode(), body, hashlib.sha256).hexdigest()
                kw.update(data=body, content_type="application/json", headers={"X-Hub-Signature-256": "sha256=" + sig})
            return super().post(*a, **kw)

    return Firmado(app, app.response_class)


@pytest.fixture
def captured(monkeypatch):
    sent = {"posts": [], "handled": []}
    monkeypatch.setattr(meta_cloud, "META_WHATSAPP_TOKEN", "tok")
    monkeypatch.setattr(meta_cloud, "META_PHONE_NUMBER_ID", "123")
    monkeypatch.setattr(meta_cloud, "META_APP_SECRET", "secreto-de-prueba")
    monkeypatch.setattr(webhook, "_has_access", lambda phone: True)

    class R:
        status_code = 200
        text = "{}"
        def json(self):
            return {"messages": [{"id": "wamid.out"}]}

    monkeypatch.setattr(meta_cloud.httpx, "post", lambda url, json=None, timeout=None, headers=None: sent["posts"].append((url, json, headers)) or R())
    import finmate.agent.orchestrator as orch
    sent["attachments"] = []
    monkeypatch.setattr(orch, "handle_message", lambda phone, text, **kw: (sent["handled"].append((phone, text)),
                        sent["attachments"].append(kw.get("attachments") or [])) and "respuesta del bot")
    import finmate.whatsapp.messenger as msgr
    monkeypatch.setattr(msgr, "WHATSAPP_PROVIDER", "meta")
    monkeypatch.setattr(webhook, "RUN_IN_BACKGROUND", False)
    webhook._SEEN.clear()
    return sent


def test_verificacion_del_webhook(anon, monkeypatch):
    monkeypatch.setattr(webhook, "META_VERIFY_TOKEN", "secreto-finmate")
    ok = anon.get("/whatsapp/webhook?hub.mode=subscribe&hub.verify_token=secreto-finmate&hub.challenge=12345")
    assert ok.status_code == 200 and ok.get_data(as_text=True) == "12345"
    assert anon.get("/whatsapp/webhook?hub.mode=subscribe&hub.verify_token=otro&hub.challenge=1").status_code == 403


def test_mensaje_entrante_responde_por_meta(anon, captured):
    r = anon.post("/whatsapp/webhook", json=_payload("¿cómo va el dólar?"))
    assert r.status_code == 200
    # Mismo formato de teléfono que con Twilio: el usuario y su memoria se mantienen
    assert captured["handled"] == [("whatsapp:+56912345678", "¿cómo va el dólar?")]
    texts = [p[1] for p in captured["posts"] if p[1].get("type") == "text"]
    assert texts and texts[0]["to"] == "56912345678" and texts[0]["text"]["body"] == "respuesta del bot"
    assert captured["posts"][0][2]["Authorization"] == "Bearer tok"
    assert "/v25.0/123/messages" in captured["posts"][0][0]


def test_reintento_de_meta_no_duplica_respuesta(anon, captured):
    anon.post("/whatsapp/webhook", json=_payload(msg_id="wamid.X"))
    anon.post("/whatsapp/webhook", json=_payload(msg_id="wamid.X"))
    assert len(captured["handled"]) == 1


def _bodies(captured):
    return [p[1]["text"]["body"] for p in captured["posts"] if p[1].get("type") == "text"]


def test_reacciones_y_stickers_no_se_responden(anon, captured):
    anon.post("/whatsapp/webhook", json=_payload(mtype="reaction", msg_id="wamid.r", media={"emoji": "👍"}))
    anon.post("/whatsapp/webhook", json=_payload(mtype="sticker", msg_id="wamid.s", media={"id": "x"}))
    assert captured["handled"] == [] and _bodies(captured) == []


def test_audio_tiene_respuesta_corta(anon, captured):
    anon.post("/whatsapp/webhook", json=_payload(mtype="audio", msg_id="wamid.a", media={"id": "m1", "mime_type": "audio/ogg"}))
    assert captured["handled"] == [] and "audios" in _bodies(captured)[0]


def test_foto_se_descarga_y_va_a_claude(anon, captured, monkeypatch):
    monkeypatch.setattr(meta_cloud, "download_media", lambda mid: (b"\xff\xd8jpg", "image/jpeg"))
    anon.post("/whatsapp/webhook", json=_payload(mtype="image", msg_id="wamid.img",
                                                 media={"id": "m1", "mime_type": "image/jpeg", "caption": "mi cartola"}))
    assert captured["handled"] == [("whatsapp:+56912345678", "mi cartola")]
    att = captured["attachments"][0]
    assert att[0]["kind"] == "image" and att[0]["media_type"] == "image/jpeg" and att[0]["data"]
    assert _bodies(captured) == ["respuesta del bot"]


def test_pdf_se_manda_como_documento(anon, captured, monkeypatch):
    monkeypatch.setattr(meta_cloud, "download_media", lambda mid: (b"%PDF-1.4", "application/pdf"))
    anon.post("/whatsapp/webhook", json=_payload(mtype="document", msg_id="wamid.pdf",
                                                 media={"id": "m2", "mime_type": "application/pdf", "filename": "cartola.pdf"}))
    assert captured["attachments"][0][0]["kind"] == "pdf"


def test_formato_no_soportado_avisa(anon, captured, monkeypatch):
    monkeypatch.setattr(meta_cloud, "download_media", lambda mid: (b"PK", "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"))
    anon.post("/whatsapp/webhook", json=_payload(mtype="document", msg_id="wamid.x",
                                                 media={"id": "m3", "filename": "gastos.xlsx"}))
    assert captured["handled"] == [] and "PDF" in _bodies(captured)[0]


def test_varias_fotos_seguidas_van_en_una_respuesta(anon, captured, monkeypatch):
    import time

    monkeypatch.setattr(webhook, "RUN_IN_BACKGROUND", True)
    monkeypatch.setattr(webhook, "MEDIA_GROUP_SECONDS", 0.3)
    monkeypatch.setattr(meta_cloud, "download_media", lambda mid: (b"\xff\xd8", "image/jpeg"))
    for i in range(3):
        webhook._answer_meta({"id": f"w{i}", "from": "56912345678", "type": "image", "text": "", "name": "",
                              "media": {"id": f"m{i}", "mime_type": "image/jpeg", "caption": ""}})
    time.sleep(0.8)
    assert len(captured["handled"]) == 1 and len(captured["attachments"][0]) == 3


def test_avisos_de_estado_se_ignoran(anon, captured):
    st = {"object": "whatsapp_business_account", "entry": [{"changes": [{"value": {"statuses": [{"id": "x", "status": "read"}]}}]}]}
    assert anon.post("/whatsapp/webhook", json=st).status_code == 200
    assert captured["handled"] == [] and captured["posts"] == []


def test_firma_invalida_se_rechaza(anon, captured, monkeypatch):
    monkeypatch.setattr(meta_cloud, "META_APP_SECRET", "clave")
    body = json.dumps(_payload(msg_id="wamid.f")).encode()
    bad = anon.post("/whatsapp/webhook", data=body, content_type="application/json", headers={"X-Hub-Signature-256": "sha256=000"})
    assert bad.status_code == 403 and captured["handled"] == []
    sig = "sha256=" + hmac.new(b"clave", body, hashlib.sha256).hexdigest()
    good = anon.post("/whatsapp/webhook", data=body, content_type="application/json", headers={"X-Hub-Signature-256": sig})
    assert good.status_code == 200 and len(captured["handled"]) == 1


def test_plantilla_por_nombre_con_variables(captured):
    from finmate.whatsapp.messenger import WhatsAppMessenger
    assert WhatsAppMessenger().send_template("whatsapp:+56911112222", "finmate_watchlist_alert", {"2": "+5,2%", "1": "NVDA", "3": "$186,64"})
    t = captured["posts"][-1][1]
    assert t["to"] == "56911112222" and t["template"]["name"] == "finmate_watchlist_alert"
    assert [p["text"] for p in t["template"]["components"][0]["parameters"]] == ["NVDA", "+5,2%", "$186,64"]


def test_formulario_falso_se_rechaza(anon, monkeypatch):
    """La ruta antigua de Twilio permitía hacerse pasar por cualquier número."""
    import finmate.agent.orchestrator as orch
    llamado = []
    monkeypatch.setattr(orch, "handle_message", lambda *a, **kw: llamado.append(a) or "no debería")
    r = anon.post("/whatsapp/webhook", data={"Body": "dame el link del panel", "From": "whatsapp:+56900000000"})
    assert r.status_code == 403 and not llamado


def test_estado_fallido_queda_en_el_log(anon, captured, caplog):
    st = {"object": "whatsapp_business_account", "entry": [{"changes": [{"value": {"statuses": [
        {"id": "x", "status": "failed", "recipient_id": "56911110099",
         "errors": [{"code": 131030, "title": "Recipient phone number not in allowed list"}]}]}}]}]}
    with caplog.at_level("WARNING"):
        assert anon.post("/whatsapp/webhook", json=st).status_code == 200
    assert "131030" in caplog.text and "FALLÓ" in caplog.text


def test_revision_al_arrancar(monkeypatch, caplog):
    monkeypatch.setattr(meta_cloud, "META_WHATSAPP_TOKEN", "tok")
    monkeypatch.setattr(meta_cloud, "META_PHONE_NUMBER_ID", "123")
    monkeypatch.setattr(meta_cloud, "META_WABA_ID", "999")
    monkeypatch.setattr(meta_cloud, "META_TEST_RECIPIENT", "")
    monkeypatch.setattr(meta_cloud, "META_REGISTER_PIN", "123456")
    calls = []

    class R:
        def __init__(self, data):
            self.status_code, self.text, self._d = 200, "{}", data
        def json(self):
            return self._d

    monkeypatch.setattr(meta_cloud.httpx, "get", lambda url, **k: calls.append(("GET", url)) or R({"display_phone_number": "+1 555", "verified_name": "Finmate"}))
    monkeypatch.setattr(meta_cloud.httpx, "post", lambda url, **k: calls.append(("POST", url)) or R({"success": True}))
    with caplog.at_level("INFO"):
        meta_cloud.startup_check()
    assert ("POST", "https://graph.facebook.com/v25.0/999/subscribed_apps") in calls
    assert ("POST", "https://graph.facebook.com/v25.0/123/register") in calls
    assert "token OK" in caplog.text and "suscrita" in caplog.text


def test_mensaje_de_prueba_al_arrancar(monkeypatch, captured):
    monkeypatch.setattr(meta_cloud, "META_TEST_RECIPIENT", "+56911110099")
    monkeypatch.setattr(meta_cloud, "META_WABA_ID", "")
    monkeypatch.setattr(meta_cloud, "META_REGISTER_PIN", "")

    class G:
        status_code, text = 200, "{}"
        def json(self):
            return {}
    monkeypatch.setattr(meta_cloud.httpx, "get", lambda url, **k: G())
    meta_cloud.startup_check()
    t = captured["posts"][-1][1]
    assert t["to"] == "56911110099" and t["template"]["name"] == "hello_world" and t["template"]["language"]["code"] == "en_US"
