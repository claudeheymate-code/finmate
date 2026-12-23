"""Esquema de Finmate para Admin → Sistema: piezas, conexiones, recorridos y variables.

Los textos viven aquí. Del servidor solo sale si cada variable está cargada (sí o no),
nunca su valor. Al agregar una variable o una pieza nueva, sumarla en esta lista.
"""
import os

# Piezas del mapa. zone: apps | puente | railway | cerebro | banco | fuentes | codigo
NODES = [
    {"id": "wa", "zone": "apps", "icon": "chat", "name": "Bot de WhatsApp",
     "what": "Conversar, anotar gastos, mandar fotos de boletas y recibir avisos.", "fail": None},
    {"id": "app", "zone": "apps", "icon": "phone", "name": "App de usuario",
     "what": "Inversiones, gastos, bancos conectados y ajustes de cada persona.", "fail": None},
    {"id": "adm", "zone": "apps", "icon": "shield", "name": "App de administrador",
     "what": "Esta app: costos, usuarios, solicitudes, anuncios, fuentes y seguridad.", "fail": None},

    {"id": "meta", "zone": "puente", "icon": "send", "name": "Meta",
     "what": "La API oficial de WhatsApp. Lleva los mensajes de ida y vuelta.",
     "fail": "El bot no recibe ni manda nada, y no llegan los códigos para entrar a la app."},
    {"id": "google", "zone": "puente", "icon": "key", "name": "Google",
     "what": "Confirma que quien entra a la app de administrador eres tú.",
     "fail": "Nadie puede entrar a la app de administrador. Lo demás sigue igual."},

    {"id": "buzon", "zone": "railway", "icon": "inbox", "name": "Buzón de WhatsApp",
     "what": "Recibe cada mensaje, revisa que de verdad venga de Meta y lo pasa al asistente.",
     "fail": "Los mensajes quedan sin respuesta."},
    {"id": "asistente", "zone": "railway", "icon": "spark", "name": "Asistente",
     "what": "Entiende lo que pides y elige qué herramienta usar.",
     "fail": "El bot recibe los mensajes, pero no sabe qué contestar."},
    {"id": "apiapp", "zone": "railway", "icon": "plug", "name": "API de la app",
     "what": "Entrega a cada persona solo sus datos.", "fail": "La app de usuario no carga."},
    {"id": "servicios", "zone": "railway", "icon": "gear", "name": "Servicios",
     "what": "Los cálculos: portafolio, gastos, bancos, fondos mutuos y fechas importantes.",
     "fail": "Ni el bot ni la app tienen qué mostrar."},
    {"id": "apiadm", "zone": "railway", "icon": "sliders", "name": "API de administrador",
     "what": "Aprueba usuarios, mide costos y muestra la seguridad.", "fail": "Esta app no carga."},
    {"id": "reloj", "zone": "railway", "icon": "clock", "name": "Reloj",
     "what": "Lanza solo los resúmenes, las alertas, la lectura de bancos y los chequeos de seguridad.",
     "fail": "Finmate contesta, pero deja de avisar por su cuenta."},

    {"id": "claude", "zone": "cerebro", "icon": "brain", "name": "Claude",
     "what": "El cerebro: entiende los mensajes, lee boletas y PDF, y redacta.",
     "fail": "El bot no puede contestar. La app sigue mostrando tus datos."},
    {"id": "neon", "zone": "cerebro", "icon": "db", "name": "Neon",
     "what": "La memoria: usuarios, conversaciones, inversiones y gastos.",
     "fail": "Se cae todo. Al volver, hay que reiniciar Railway."},
    {"id": "upstash", "zone": "cerebro", "icon": "bolt", "name": "Upstash",
     "what": "Memoria rápida: guarda por un rato lo que ya se consultó, para no pedirlo de nuevo.",
     "fail": "Todo funciona, un poco más lento."},
    {"id": "fintoc", "zone": "banco", "icon": "bank", "name": "Fintoc",
     "what": "Trae los movimientos de las cuentas que cada persona conecta. Solo puede leer.",
     "fail": "Los gastos del banco dejan de llegar solos. Los que ya llegaron no se pierden."},

    {"id": "finnhub", "zone": "fuentes", "name": "Finnhub", "what": "Precios en vivo y noticias por empresa de EE.UU.",
     "cost": "Gratis: 60 consultas por minuto", "fail": "Sin precios de acciones ni alertas de movimiento."},
    {"id": "marketaux", "zone": "fuentes", "name": "Marketaux", "what": "Más noticias por empresa, con su tono.",
     "cost": "Gratis: 100 consultas al día", "fail": "Llegan menos noticias."},
    {"id": "alpha", "zone": "fuentes", "name": "Alpha Vantage", "what": "Fechas de resultados de las empresas.",
     "cost": "Gratis: 25 consultas al día", "fail": "Faltan fechas de resultados en el calendario."},
    {"id": "fred", "zone": "fuentes", "name": "FRED", "what": "Inflación, empleo, PIB y tasas de EE.UU.",
     "cost": "Gratis", "fail": "Sin datos de la economía de EE.UU."},
    {"id": "bcch", "zone": "fuentes", "name": "Banco Central", "what": "Dólar observado, UF, TPM e IPC de Chile.",
     "cost": "Gratis", "fail": "Sin dólar ni UF en los resúmenes."},
    {"id": "x", "zone": "fuentes", "name": "X", "what": "Posts de las cuentas elegidas en Fuentes.",
     "cost": "Pago por post leído, con tope mensual", "fail": "Desaparece la sección «En X» del resumen."},
    {"id": "guardian", "zone": "fuentes", "name": "The Guardian", "what": "Artículos completos de economía y mundo.",
     "cost": "Gratis: 500 consultas al día", "fail": "El bot usa otros medios."},
    {"id": "openai", "zone": "fuentes", "name": "OpenAI", "what": "Pasa a texto el podcast Primer Click para resumirlo.",
     "cost": "Pago por uso", "fail": "El resumen del podcast sale más corto, desde la descripción."},
    {"id": "podcast", "zone": "fuentes", "name": "Primer Click", "what": "Episodios diarios del podcast del Diario Financiero.",
     "cost": "Gratis, sin clave", "fail": "No llega el resumen del podcast."},
    {"id": "medios", "zone": "fuentes", "name": "Grandes medios", "what": "Titulares de WSJ, Bloomberg, Financial Times, "
     "The Economist, Reuters, CNBC y Diario Financiero.", "cost": "Gratis, sin clave",
     "fail": "Sin la sección «En los grandes medios»."},
    {"id": "bing", "zone": "fuentes", "name": "Bing News", "what": "Noticias sobre cualquier tema.",
     "cost": "Gratis, sin clave", "fail": "El bot encuentra menos sobre temas que no son empresas."},
    {"id": "sec", "zone": "fuentes", "name": "SEC", "what": "Reportes oficiales de las empresas de EE.UU.",
     "cost": "Gratis, sin clave", "fail": "Sin reportes oficiales."},
    {"id": "cmf", "zone": "fuentes", "name": "CMF", "what": "Valor de todos los fondos mutuos de Chile.",
     "cost": "Gratis, sin clave", "fail": "Los fondos se quedan con el último valor guardado."},
    {"id": "fechas", "zone": "fuentes", "name": "Calendarios", "what": "Fechas oficiales de la Fed, el Banco Central y el INE, "
     "y pronósticos de Forex Factory.", "cost": "Gratis, sin clave", "fail": "Se usan las últimas fechas guardadas."},

    {"id": "github", "zone": "codigo", "icon": "branch", "name": "GitHub",
     "what": "Guarda el código. Cada cambio en main se publica solo en Railway.",
     "fail": "Finmate sigue funcionando, pero no se pueden publicar cambios."},
]

# "fuentes" es el grupo completo; una línea por fuente haría ilegible el mapa.
EDGES = [["wa", "meta"], ["meta", "buzon"], ["app", "apiapp"], ["adm", "google"], ["google", "apiadm"],
         ["buzon", "asistente"], ["apiapp", "servicios"], ["apiadm", "servicios"], ["asistente", "servicios"],
         ["reloj", "servicios"], ["asistente", "claude"], ["servicios", "neon"], ["servicios", "upstash"],
         ["servicios", "fintoc"], ["servicios", "fuentes"], ["github", "railway"]]

CASES = [
    {"id": "pregunta", "name": "Tú preguntas", "example": "¿Cómo va mi portafolio?", "steps": [
        ["wa", "Escribes por WhatsApp."],
        ["meta", "Meta lleva el mensaje a Finmate."],
        ["buzon", "El buzón revisa que sea de verdad y de una persona aprobada."],
        ["asistente", "El asistente recibe el mensaje."],
        ["claude", "Claude entiende qué pides y elige la herramienta de portafolio."],
        ["servicios", "Se calcula cuánto ganas o pierdes…"],
        ["neon", "…con tus posiciones, que están en Neon…"],
        ["finnhub", "…y los precios de ahora, que da Finnhub."],
        ["claude", "Claude redacta la respuesta."],
        ["wa", "Te llega por WhatsApp."]]},
    {"id": "aviso", "name": "Finmate te avisa", "example": "Tu resumen de inicio de jornada", "steps": [
        ["reloj", "Llega tu hora de inicio: 8:30, si no la cambiaste."],
        ["servicios", "Se arma tu resumen."],
        ["fuentes", "Las fuentes dan precios, noticias y calendario."],
        ["neon", "Neon dice qué activos sigues y qué noticias te importan más."],
        ["claude", "Claude explica en un párrafo qué pasó y por qué."],
        ["meta", "Sale por Meta. Si no escribes hace 24 horas, primero va un aviso corto."],
        ["wa", "Lo recibes en WhatsApp."]]},
    {"id": "banco", "name": "Compras con débito", "example": "Un café con tu tarjeta", "steps": [
        ["app", "Una sola vez, conectas tu banco en Mis gastos."],
        ["fintoc", "Fintoc lee los movimientos de tu cuenta."],
        ["reloj", "A las 9:00, 14:00 y 20:00, Finmate busca lo nuevo."],
        ["servicios", "Saca los repetidos y pone la categoría."],
        ["neon", "El gasto queda guardado."],
        ["app", "Aparece en Mis gastos y en tu resumen del lunes."]]},
    {"id": "boleta", "name": "Mandas una boleta", "example": "Una foto por WhatsApp", "steps": [
        ["wa", "Mandas la foto."],
        ["meta", "Meta la entrega."],
        ["buzon", "El buzón la descarga."],
        ["asistente", "El asistente la recibe con tu mensaje."],
        ["claude", "Claude lee el comercio, el monto y la fecha."],
        ["wa", "Te pregunta si está bien antes de guardar."],
        ["neon", "Confirmas y queda en tus gastos."]]},
]

GROUPS = [["cerebro", "Cerebro y memoria"], ["whatsapp", "WhatsApp"], ["banco", "Banco"],
          ["mercado", "Mercados y noticias"], ["acceso", "Acceso y seguridad"], ["ajustes", "Horarios y ajustes"]]

# (variable, grupo, pieza del mapa, qué hace, costo, qué pasa si falta, tipo)
# tipo: "" normal | "opcional" puede faltar | "sin_uso" ya no hace nada
VARS = [
    ("ANTHROPIC_API_KEY", "cerebro", "claude", "Permite usar Claude para entender mensajes, leer fotos y redactar.",
     "Pago por uso", "El bot no puede contestar.", ""),
    ("DATABASE_URL", "cerebro", "neon", "Dirección y clave de la base donde está todo guardado.", "Pago por uso",
     "Finmate no funciona.", ""),
    ("REDIS_URL", "cerebro", "upstash", "Dirección de la memoria rápida.", "Gratis", "Todo funciona, un poco más lento.", "opcional"),

    ("META_WHATSAPP_TOKEN", "whatsapp", "meta", "Permiso para mandar mensajes desde el número de Finmate.",
     "Gratis hasta un cupo; las plantillas se pagan", "El bot no puede contestar.", ""),
    ("META_PHONE_NUMBER_ID", "whatsapp", "meta", "Dice desde qué número salen los mensajes.", "", "El bot no puede contestar.", ""),
    ("META_WABA_ID", "whatsapp", "meta", "Identifica la cuenta de WhatsApp Business. Al arrancar, asegura que los mensajes lleguen aquí.",
     "", "Hay que revisar esa conexión a mano.", "opcional"),
    ("META_APP_SECRET", "whatsapp", "buzon", "Comprueba que cada mensaje viene de Meta y no de un impostor.", "",
     "El buzón rechaza todos los mensajes.", ""),
    ("META_VERIFY_TOKEN", "whatsapp", "buzon", "Contraseña que Meta usa una vez, al conectar el buzón.", "",
     "No se puede volver a conectar el buzón.", ""),
    ("META_TEMPLATE_MORNING_BRIEF", "whatsapp", "meta", "Nombre de la plantilla aprobada para avisar en la mañana a quien no escribe hace 24 horas.",
     "Se paga por mensaje", "Esas personas no reciben el aviso.", "opcional"),

    ("FINTOC_SECRET_KEY", "banco", "fintoc", "Clave privada para pedir los movimientos del banco.", "", "Nadie puede conectar su banco.", "opcional"),
    ("FINTOC_PUBLIC_KEY", "banco", "fintoc", "Clave pública que abre la ventana para elegir el banco.", "", "Nadie puede conectar su banco.", "opcional"),
    ("FINTOC_WEBHOOK_SECRET", "banco", "fintoc", "Para que Fintoc avise al momento cuando hay movimientos nuevos.", "",
     "Se buscan tres veces al día.", "opcional"),

    ("FINNHUB_API_KEY", "mercado", "finnhub", "Precios en vivo y noticias por empresa.", "Gratis: 60 consultas por minuto",
     "Sin precios de acciones ni alertas de movimiento.", ""),
    ("MARKETAUX_API_KEY", "mercado", "marketaux", "Más noticias por empresa.", "Gratis: 100 consultas al día", "Llegan menos noticias.", "opcional"),
    ("ALPHA_VANTAGE_API_KEY", "mercado", "alpha", "Fechas de resultados de las empresas.", "Gratis: 25 consultas al día",
     "Faltan fechas en el calendario.", "opcional"),
    ("FRED_API_KEY", "mercado", "fred", "Datos de la economía de EE.UU.", "Gratis", "Sin inflación, empleo ni PIB de EE.UU.", "opcional"),
    ("BCCH_API_TOKEN", "mercado", "bcch", "Dólar, UF, TPM e IPC de Chile.", "Gratis", "Sin dólar ni UF en los resúmenes.", "opcional"),
    ("X_BEARER_TOKEN", "mercado", "x", "Lee los posts de las cuentas de X que elegiste en Fuentes.", "Pago por post leído, con tope mensual",
     "No se lee X ni se cobra nada.", "opcional"),
    ("OPENAI_API_KEY", "mercado", "openai", "Pasa a texto el podcast Primer Click.", "Pago por uso", "El resumen del podcast sale más corto.", "opcional"),
    ("GUARDIAN_API_KEY", "mercado", "guardian", "Artículos completos de The Guardian.", "Gratis: 500 consultas al día",
     "El bot usa otros medios.", "opcional"),
    ("FMP_API_KEY", "mercado", None, "Era de una fuente antigua. El código ya no la lee.", "", "No pasa nada: puedes borrarla de Railway.", "sin_uso"),

    ("FLASK_SECRET_KEY", "acceso", "apiapp", "Firma las sesiones de las dos apps y cifra el permiso de cada banco.", "",
     "Si cambia, todos tienen que entrar de nuevo y reconectar su banco.", ""),
    ("GOOGLE_OAUTH_CLIENT_ID", "acceso", "google", "Identifica a Finmate ante Google para entrar a esta app.", "Gratis", "No puedes entrar a esta app.", ""),
    ("GOOGLE_OAUTH_CLIENT_SECRET", "acceso", "google", "Clave que acompaña a la anterior.", "Gratis", "No puedes entrar a esta app.", ""),
    ("WHATSAPP_RECIPIENTS", "acceso", "adm", "Números de administrador: reciben los avisos de seguridad y ven los bancos de prueba.", "",
     "No te llegan esos avisos.", ""),
    ("PANEL_DEV_LOGIN", "acceso", "apiapp", "Dejaría entrar a la app sin código. Es solo para pruebas en un computador: aquí debe estar en false.", "",
     "Queda apagado, que es lo correcto.", "opcional"),

    ("TIMEZONE", "ajustes", "reloj", "Zona horaria de todos los avisos.", "", "Se usa la hora de Chile.", "opcional"),
    ("ALERT_CHECK_INTERVAL_MINUTES", "ajustes", "reloj", "Cada cuántos minutos se buscan alertas de mercado.", "", "Se usan 30 minutos.", "opcional"),
    ("WEEKLY_SUMMARY_DAY", "ajustes", "reloj", "Día del resumen semanal de mercado.", "", "Se manda el domingo.", "opcional"),
    ("WEEKLY_SUMMARY_HOUR", "ajustes", "reloj", "Hora del resumen semanal.", "", "Se manda a las 20.", "opcional"),
    ("WEEKLY_SUMMARY_MINUTE", "ajustes", "reloj", "Minuto del resumen semanal.", "", "Se manda en punto.", "opcional"),
    ("LOG_LEVEL", "ajustes", None, "Cuánto detalle queda en el registro de Railway.", "", "Se usa el detalle normal.", "opcional"),
    ("GOOGLE_CALENDAR_ID", "ajustes", None, "Era para copiar fechas a un Google Calendar. Nunca se terminó de configurar.", "", "No pasa nada.", "sin_uso"),
    ("GOOGLE_CREDENTIALS_FILE", "ajustes", None, "Archivo de permisos para ese mismo Google Calendar.", "", "No pasa nada.", "sin_uso"),
]


def _loaded(name: str) -> bool:
    return bool(os.getenv(name, "").strip())


def _state(name: str, kind: str) -> str:
    """ok | prueba | peligro | falta | opcional | sin_uso"""
    on = _loaded(name)
    if name == "PANEL_DEV_LOGIN" and os.getenv(name, "").strip().lower() == "true":
        return "peligro"
    if kind == "sin_uso":
        return "sin_uso"
    if not on:
        return "opcional" if kind == "opcional" else "falta"
    if name in ("FINTOC_SECRET_KEY", "FINTOC_PUBLIC_KEY") and "_test_" in os.getenv(name, ""):
        return "prueba"
    return "ok"


def describe() -> dict:
    from finmate.agent.tools import TOOLS

    items = [{"name": n, "group": g, "node": node, "what": what, "cost": cost, "fail": fail,
              "loaded": _loaded(n), "state": _state(n, kind)} for n, g, node, what, cost, fail, kind in VARS]
    nodes = []
    for n in NODES:
        states = [v["state"] for v in items if v["node"] == n["id"]]
        # Las piezas del servidor están vivas si esta respuesta llegó; las demás dependen de sus claves.
        state = "ok"
        if n["zone"] != "railway":
            if "falta" in states:
                state = "falta"
            elif "prueba" in states:
                state = "prueba"
            elif states and not any(v["loaded"] for v in items if v["node"] == n["id"]):
                state = "opcional"
        extra = {"what": f"Entiende lo que pides y elige entre {len(TOOLS)} herramientas."} if n["id"] == "asistente" else {}
        nodes.append({"cost": "", "icon": None, **n, **extra, "state": state})
    return {"nodes": nodes, "edges": EDGES, "cases": CASES, "groups": GROUPS, "vars": items,
            "loaded": sum(v["loaded"] for v in items), "total": len(items)}
