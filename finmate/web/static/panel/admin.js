/* Finmate — panel de administrador. */
(function () {
  "use strict";
  const $ = (s, el) => (el || document).querySelector(s);
  const $$ = (s, el) => Array.from((el || document).querySelectorAll(s));
  const esc = (v) => String(v == null ? "" : v).replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  const box = (cls, msg) => `<div class="${cls}">${esc(msg)}</div>`;
  const okMsg = (msg) => `<span class="up small">${esc(msg)}</span>`;
  const page = document.body.dataset.page || "";

  async function api(method, path, body) {
    const opts = { method, headers: { "X-Finmate": "1" }, credentials: "same-origin" };
    if (body !== undefined) { opts.headers["Content-Type"] = "application/json"; opts.body = JSON.stringify(body); }
    const ctrl = new AbortController();
    const timer = setTimeout(() => ctrl.abort(), path.includes("probar") || path.includes("chequear") ? 60000 : 20000);
    opts.signal = ctrl.signal;
    let r;
    try { r = await fetch("/admin/api" + path, opts); }
    catch (e) { throw new Error(e.name === "AbortError" ? "El servidor está tardando más de lo normal. Intenta de nuevo." : "Sin conexión."); }
    finally { clearTimeout(timer); }
    if (r.status === 401 && page !== "admin-login") { location.href = "/admin/login"; throw new Error("no_autenticado"); }
    let data = {};
    try { data = await r.json(); } catch (e) { /* sin cuerpo */ }
    if (!r.ok) throw new Error(data.error || ("Error " + r.status));
    if (method === "GET") cachePut(path, data);
    else cacheClear();   // algo cambió (aprobar, revisar, guardar): lo guardado ya no sirve
    return data;
  }

  // ---------- datos al instante ----------
  // Cada pestaña del admin es una página aparte. Para que no quede "Cargando…"
  // 1-3 s al cambiar, se guarda lo último que llegó de cada consulta (solo en
  // esta sesión del navegador) y se muestra de inmediato mientras llega lo nuevo.
  const CK = "fm-admin:";
  function cachePut(path, data) { try { sessionStorage.setItem(CK + path, JSON.stringify({ t: Date.now(), d: data })); } catch (e) { /* sin espacio o modo privado */ } }
  function cacheGet(path) { try { return JSON.parse(sessionStorage.getItem(CK + path) || "null"); } catch (e) { return null; } }
  function cacheClear() { try { Object.keys(sessionStorage).filter((k) => k.startsWith(CK)).forEach((k) => sessionStorage.removeItem(k)); } catch (e) {} }
  // Muestra lo guardado (si hay) y después lo nuevo, solo si cambió.
  async function live(path, render, onError) {
    const c = cacheGet(path);
    let shown = null;
    if (c) { try { render(c.d, true); shown = JSON.stringify(c.d); } catch (e) { shown = null; } }
    try {
      const d = await api("GET", path);
      if (JSON.stringify(d) !== shown) render(d, false);
    } catch (e) { if (shown === null && onError) onError(e); }
  }
  // Con la página ya lista, trae en segundo plano los datos de las otras pestañas
  const PRELOAD = ["/badge", "/resumen", "/usuarios", "/inbox", "/seguridad", "/anuncios", "/fuentes", "/sistema"];
  function preloadOthers() {
    const later = window.requestIdleCallback || ((f) => setTimeout(f, 300));
    setTimeout(() => later(async () => {
      for (const p of PRELOAD) {
        const c = cacheGet(p);
        if (c && Date.now() - c.t < 60000) continue;
        try { await api("GET", p); } catch (e) { return; }
      }
    }), 1200);
  }

  const fmtDate = (iso, withTime) => {
    if (!iso) return "—";
    const d = new Date(iso + (iso.endsWith("Z") || iso.includes("+") ? "" : "Z"));
    const opts = withTime ? { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" } : { day: "numeric", month: "short", year: "numeric" };
    return d.toLocaleString("es-CL", opts);
  };
  const ago = (iso) => {
    if (!iso) return "nunca";
    const d = new Date(iso + (iso.endsWith("Z") || iso.includes("+") ? "" : "Z"));
    const m = Math.round((Date.now() - d.getTime()) / 60000);
    if (m < 1) return "recién"; if (m < 60) return `hace ${m} min`;
    const h = Math.round(m / 60); if (h < 24) return `hace ${h} h`;
    const days = Math.round(h / 24); return days < 30 ? `hace ${days} d` : fmtDate(iso);
  };
  const money = (v, cur) => {
    if (v == null) return "—";
    if (cur === "CLP") return "$" + Math.round(v).toLocaleString("es-CL") + " CLP";
    return "US$" + Number(v).toLocaleString("es-CL", { minimumFractionDigits: 2, maximumFractionDigits: v < 1 && v > 0 ? 4 : 2 });
  };
  const num = (v) => (v == null ? "—" : Number(v).toLocaleString("es-CL"));
  const STATUS = { approved: ["ok", "Con acceso"], pending: ["wait", "Pendiente"], denied: ["no", "Rechazado"] };
  const stPill = (s) => { const [c, t] = STATUS[s] || ["muted", s]; return `<span class="st ${c}">${t}</span>`; };

  // ---------- Común ----------
  function initCommon() {
    const out = $("#logout");
    if (out) out.addEventListener("click", async () => { cacheClear(); try { await api("POST", "/logout"); } catch (e) {} location.href = "/admin/login"; });
    const badge = $("#inbox-badge");
    if (badge) live("/badge", (d) => {
      const n = d.total || 0;
      badge.textContent = n > 99 ? "99+" : n; badge.hidden = !(n > 0);
    });
    preloadOthers();
  }

  // ---------- Login ----------
  function pageLogin() {
    cacheClear();
    const f = $("#admin-dev-login"); if (!f) return;
    f.addEventListener("submit", async (e) => {
      e.preventDefault();
      try { await api("POST", "/dev-login", { email: $("#admin-email").value }); location.href = "/admin/"; }
      catch (err) { $("#login-msg").innerHTML = box("error-box", err.message); }
    });
  }

  // ---------- Costos ----------
  let SUBS = [];
  let NEON = null;
  const subCost = (s) => s.cycle === "gratis" ? "Gratis"
    : s.cycle === "por uso" && /^neon/i.test(s.name) && NEON && NEON.cost_usd != null ? money(NEON.cost_usd, "USD") + '<p class="cell-sub">este mes</p>'
    : money(s.cost, s.currency);
  function renderCostos(d) {
    SUBS = d.subscriptions || [];
    const fx = d.monthly_fixed || {};
    $("#st-fixed").textContent = money(fx.USD, "USD");
    $("#st-fixed-sub").textContent = fx.CLP ? "+ " + money(fx.CLP, "CLP") + " · sin contar prepagos ni uso" : "Sin contar prepagos ni consumo por uso";
    const u = d.usage || {};
    $("#st-claude").textContent = money(u.claude_cost_usd, "USD");
    const calls = (u.claude || []).reduce((a, m) => a + (m.calls || 0), 0);
    $("#st-claude-sub").textContent = `${num(calls)} respuestas del modelo${u.claude_cost_complete === false ? " · falta precio de algún modelo" : ""}`;
    const wa = u.whatsapp || {};
    $("#st-wa").textContent = num((wa.text || 0) + (wa.template || 0)) + " msj";
    $("#st-wa-sub").textContent = `${num(wa.template || 0)} con plantilla (se cobran)${wa.cost_usd != null ? " · " + money(wa.cost_usd, "USD") : ""}`;
    const db = u.neon || {};
    $("#st-db").textContent = money(db.cost_usd, "USD");
    $("#st-db-sub").textContent = db.projected_usd != null ? `Al ritmo actual, ${money(db.projected_usd, "USD")} al mes` : "Variable · midiendo el ritmo del mes";
    const us = d.users || {};
    $("#st-users").textContent = num(us.approved);
    $("#st-users-sub").textContent = `${num(us.active_7d)} activos en 7 días · ${num(us.pending)} pendientes`;
    NEON = db;
    renderSubs(d.monthly_fixed);
    renderUsage(u);
  }

  function renderSubs() {
    const tb = $("#sub-rows"); if (!tb) return;
    if (!SUBS.length) { tb.innerHTML = '<tr><td colspan="6" class="empty">No hay suscripciones. Agrega la primera.</td></tr>'; return; }
    tb.innerHTML = SUBS.map((s) => `<tr class="clickable" data-id="${esc(s.id)}">
      <td><p class="cell-title">${esc(s.name)}${s.essential ? '<span class="ess">esencial</span>' : ""}</p><p class="cell-sub">${esc(s.detail)}</p></td>
      <td class="nowrap" data-label="Ciclo">${esc(s.cycle)}</td>
      <td class="r" data-label="Costo">${subCost(s)}</td>
      <td class="nowrap" data-label="Renueva">${s.renews_on ? fmtDate(s.renews_on) : "—"}</td>
      <td class="hide-sm"><span class="cell-sub">${esc(s.notes)}</span></td>
      <td class="r">${s.url ? `<a href="${esc(s.url)}" target="_blank" rel="noopener">Facturación ↗</a>` : ""}</td></tr>`).join("");
    $$("tr.clickable", tb).forEach((tr) => tr.addEventListener("click", (e) => {
      if (e.target.closest("a")) return;   // el link de facturación abre su página, no el formulario
      openSubForm(SUBS.find((s) => s.id === tr.dataset.id));
    }));
  }

  function openSubForm(s) {
    const f = $("#sub-form"); f.hidden = false;
    s = s || { id: "", name: "", detail: "", cost: 0, currency: "USD", cycle: "mensual", renews_on: "", url: "", notes: "", essential: false };
    $("#sf-id").value = s.id || ""; $("#sf-name").value = s.name; $("#sf-detail").value = s.detail || "";
    $("#sf-cost").value = s.cost; $("#sf-currency").value = s.currency; $("#sf-cycle").value = s.cycle;
    $("#sf-renews").value = s.renews_on || ""; $("#sf-url").value = s.url || ""; $("#sf-notes").value = s.notes || "";
    $("#sf-essential").checked = !!s.essential; $("#sf-delete").hidden = !s.id; $("#sf-msg").innerHTML = "";
    f.scrollIntoView({ behavior: "smooth", block: "center" }); $("#sf-name").focus();
  }

  function renderUsage(u) {
    if ($("#u-month")) $("#u-month").textContent = `Mes ${u.month || ""}: lo que el bot usó de cada servicio.`;
    const tb = $("#u-claude");
    if (tb) {
      const rows = u.claude || [];
      tb.innerHTML = rows.length ? rows.map((m) => `<tr>
        <td class="nowrap"><span class="cell-title">${esc(m.model)}</span></td>
        <td class="r" data-label="Respuestas">${num(m.calls)}</td><td class="r" data-label="Tokens entrada">${num(m.input_tokens)}</td><td class="r" data-label="Tokens salida">${num(m.output_tokens)}</td>
        <td class="r nowrap" data-label="Precio US$/M (entrada / salida)"><input class="price-in" data-model="${esc(m.model)}" data-k="in" type="number" min="0" step="0.01" value="${m.price_in ?? ""}" aria-label="Precio entrada"> /
          <input class="price-in" data-model="${esc(m.model)}" data-k="out" type="number" min="0" step="0.01" value="${m.price_out ?? ""}" aria-label="Precio salida"></td>
        <td class="r" data-label="Costo">${m.cost_usd == null ? '<span class="faint">falta precio</span>' : money(m.cost_usd, "USD")}</td></tr>`).join("")
        : '<tr><td colspan="6" class="empty">Todavía no hay consumo registrado este mes.</td></tr>';
      $$(".price-in", tb).forEach((inp) => inp.addEventListener("change", async () => {
        const model = inp.dataset.model;
        const pin = $(`.price-in[data-model="${model}"][data-k="in"]`, tb).value, pout = $(`.price-in[data-model="${model}"][data-k="out"]`, tb).value;
        if (pin === "" || pout === "") return;
        try { renderUsage(await api("PUT", "/precios", { model, in: pin, out: pout })); } catch (e) { alertBox(e.message); }
      }));
    }
    const wa = u.whatsapp || {};
    const ul = $("#u-wa");
    if (ul) ul.innerHTML = `
      <li><div class="grow"><p class="strong">Respuestas y mensajes de texto</p><p class="faint small">Gratis dentro de las 24 h desde que el usuario escribió</p></div><span class="num">${num(wa.text)}</span></li>
      <li><div class="grow"><p class="strong">Avisos con plantilla</p><p class="faint small">Los que inicia el bot fuera de la ventana de 24 h; Meta los cobra</p></div><span class="num">${num(wa.template)}${wa.cost_usd != null ? " · " + money(wa.cost_usd, "USD") : ""}</span></li>
      <li><div class="grow"><p class="strong">Fallidos</p><p class="faint small">Mensajes que Meta rechazó</p></div><span class="num ${wa.failed ? "down" : ""}">${num(wa.failed)}</span></li>`;
    const wp = $("#wa-price-in"); if (wp && wa.template_price_usd != null && document.activeElement !== wp) wp.value = wa.template_price_usd;
    const db = u.neon || {};
    const ud = $("#u-db");
    if (ud) ud.innerHTML = `
      <li><div class="grow"><p class="strong">Tiempo encendida</p><p class="faint small">Medido desde ${db.since ? fmtDate(db.since, true) : "hoy"} · se duerme sola tras 5 minutos sin uso</p></div><span class="num">${num(db.awake_hours || 0)} h</span></li>
      <li><div class="grow"><p class="strong">Horas que cobra Neon (CU-hora)</p><p class="faint small">Tamaño mínimo: un cuarto de CU por cada hora encendida</p></div><span class="num">${num(db.cu_hours || 0)}</span></li>
      <li><div class="grow"><p class="strong">Costo estimado del mes</p><p class="faint small">Incluye ${Number(db.storage_gb || 0).toFixed(2).replace(".", ",")} GB guardados</p></div><span class="num">${money(db.cost_usd || 0, "USD")}</span></li>
      <li><div class="grow"><p class="strong">Mes completo al ritmo actual</p><p class="faint small">Se calcula después de un día de medición</p></div><span class="num">${db.projected_usd != null ? money(db.projected_usd, "USD") : "—"}</span></li>`;
    const dp = $("#db-plan-in"); if (dp && db.plan && document.activeElement !== dp) dp.value = db.plan;
    const x = u.x || {};
    const ux = $("#u-x");
    if (ux) ux.innerHTML = `
      <li><div class="grow"><p class="strong">Posts leídos</p><p class="faint small">Posts nuevos de las cuentas seguidas (${num(x.accounts || 0)} cuenta${x.accounts === 1 ? "" : "s"})</p></div><span class="num">${num(x.post_read || 0)}</span></li>
      <li><div class="grow"><p class="strong">Comentarios leídos</p><p class="faint small">Solo en cuentas con comentarios activados</p></div><span class="num">${num(x.reply_read || 0)}</span></li>
      <li><div class="grow"><p class="strong">Cuentas agregadas</p><p class="faint small">Se cobra 1 vez por cuenta, al empezar a leerla</p></div><span class="num">${num(x.user_read || 0)}</span></li>
      <li><div class="grow"><p class="strong">Costo estimado del mes</p><p class="faint small">Tope mensual US$ ${x.budget_usd != null ? Number(x.budget_usd).toFixed(2) : "—"}: al llegar se deja de leer hasta el mes siguiente</p></div><span class="num ${x.budget_usd && x.cost_usd >= x.budget_usd ? "down" : ""}">${money(x.cost_usd || 0, "USD")}</span></li>`;
    const pr = x.prices || {};
    const xp = $("#x-price-post"); if (xp && pr.post_read != null && document.activeElement !== xp) xp.value = pr.post_read;
    const xu = $("#x-price-user"); if (xu && pr.user_read != null && document.activeElement !== xu) xu.value = pr.user_read;
  }

  function alertBox(msg) { const m = $("#sf-msg") || $("#us-msg"); if (m) m.innerHTML = box("error-box", msg); }

  function pageCostos() {
    $("#sub-add").addEventListener("click", () => openSubForm(null));
    $("#sf-cancel").addEventListener("click", () => { $("#sub-form").hidden = true; });
    $("#sub-form").addEventListener("submit", async (e) => {
      e.preventDefault();
      const body = { id: $("#sf-id").value || undefined, name: $("#sf-name").value, detail: $("#sf-detail").value, cost: $("#sf-cost").value,
        currency: $("#sf-currency").value, cycle: $("#sf-cycle").value, renews_on: $("#sf-renews").value, url: $("#sf-url").value,
        notes: $("#sf-notes").value, essential: $("#sf-essential").checked };
      try { const d = await api("POST", "/suscripciones", body); SUBS = d.subscriptions; renderSubs(); $("#sub-form").hidden = true; refreshStats(); }
      catch (err) { $("#sf-msg").innerHTML = box("error-box", err.message); }
    });
    $("#sf-delete").addEventListener("click", async () => {
      const id = $("#sf-id").value; if (!id) return;
      try { const d = await api("DELETE", "/suscripciones/" + encodeURIComponent(id)); SUBS = d.subscriptions; renderSubs(); $("#sub-form").hidden = true; refreshStats(); }
      catch (err) { $("#sf-msg").innerHTML = box("error-box", err.message); }
    });
    $("#wa-price").addEventListener("submit", async (e) => {
      e.preventDefault();
      try { renderUsage(await api("PUT", "/precios", { whatsapp_template_usd: $("#wa-price-in").value })); $("#wa-msg").innerHTML = okMsg("Guardado."); }
      catch (err) { $("#wa-msg").innerHTML = box("error-box", err.message); }
    });
    $("#db-plan-in").addEventListener("change", async (e) => {
      try { await api("PUT", "/precios", { neon_plan: e.target.value }); e.target.blur(); await refreshStats(); $("#db-msg").innerHTML = okMsg("Guardado."); }
      catch (err) { $("#db-msg").innerHTML = box("error-box", err.message); }
    });
    $("#x-price").addEventListener("submit", async (e) => {
      e.preventDefault();
      const post = $("#x-price-post").value, user = $("#x-price-user").value;
      const x = {}; if (post !== "") { x.post_read = post; x.reply_read = post; } if (user !== "") x.user_read = user;
      try { renderUsage(await api("PUT", "/precios", { x })); $("#x-price-msg").innerHTML = okMsg("Guardado."); }
      catch (err) { $("#x-price-msg").innerHTML = box("error-box", err.message); }
    });
  }
  async function refreshStats() { try { renderCostos(await api("GET", "/resumen")); } catch (e) {} }

  // ---------- Usuarios ----------
  let USERS = [], UFILTER = "all";
  function renderUsers() {
    const q = ($("#us-q").value || "").toLowerCase();
    const rows = USERS.filter((u) => (UFILTER === "all" || u.status === UFILTER) && (!q || (u.name + " " + u.phone + " " + (u.email || "")).toLowerCase().includes(q)));
    const tb = $("#us-rows");
    tb.innerHTML = rows.length ? rows.map((u) => `<tr>
      <td><p class="cell-title">${esc(u.name || "Sin nombre")}</p>${u.email ? `<p class="cell-sub"><a href="mailto:${esc(u.email)}">${esc(u.email)}</a></p>` : '<p class="cell-sub faint">Sin correo</p>'}</td>
      <td class="nowrap" data-label="WhatsApp">+${esc(u.phone.replace(/^\+/, ""))}</td>
      <td class="nowrap hide-sm" data-label="Inicio">${fmtDate(u.created_at)}</td>
      <td class="nowrap" data-label="Último mensaje" title="${esc(fmtDate(u.last_message_at, true))}">${ago(u.last_message_at)}${u.status === "approved" ? (u.window_open
        ? ' <span class="st ok" title="Escribió en las últimas 24 h: el bot puede mandarle avisos y resúmenes">24 h</span>'
        : ' <span class="st wait" title="No escribe hace más de 24 h: WhatsApp no deja mandarle nada hasta que escriba. Sus resúmenes y avisos se guardan y le llegan cuando vuelva a escribir.">Ventana cerrada</span>') : ""}</td>
      <td class="r" data-label="Mensajes" title="Este mes: ${num(u.month_messages)}">${num(u.messages)}<p class="cell-sub">${num(u.month_messages)} este mes</p></td>
      <td class="r nowrap" data-label="Costo del mes" title="Claude ${esc(money(u.cost_claude_usd, "USD"))} · WhatsApp ${esc(money(u.cost_whatsapp_usd, "USD"))} (${num(u.templates)} plantillas) · ${num(u.bot_messages)} mensajes del bot">${money(u.cost_usd, "USD")}${u.cost_per_message_usd != null ? `<p class="cell-sub">${money(u.cost_per_message_usd, "USD")} por mensaje</p>` : ""}</td>
      <td class="r hide-sm">${num(u.watchlist)}</td><td class="r hide-sm">${num(u.portfolio)}</td>
      <td data-label="Acceso">${stPill(u.status)}</td>
      <td><div class="row-actions">${actionButtons(u)}</div></td></tr>`).join("")
      : '<tr><td colspan="10" class="empty">No hay usuarios con ese filtro.</td></tr>';
    bindAccess(tb, loadUsers, "#us-msg");
  }
  function actionButtons(u) {
    if (u.status === "approved") return `<button class="btn ghost sm danger" data-uid="${u.id}" data-act="deny">Quitar acceso</button>`;
    if (u.status === "pending") return `<button class="btn sm" data-uid="${u.id}" data-act="approve">Aprobar</button><button class="btn ghost sm danger" data-uid="${u.id}" data-act="deny">Rechazar</button>`;
    return `<button class="btn ghost sm" data-uid="${u.id}" data-act="approve">Dar acceso</button>`;
  }
  function bindAccess(root, reload, msgSel) {
    $$("button[data-act]", root).forEach((b) => b.addEventListener("click", async () => {
      b.disabled = true;
      try {
        const r = await api("POST", `/usuarios/${b.dataset.uid}/acceso`, { action: b.dataset.act });
        let msg = r.status === "approved" ? "Acceso aprobado." : r.status === "denied" ? "Acceso rechazado." : "Listo.";
        if (r.status === "approved") msg += r.notified ? " Se le avisó por WhatsApp." : " No se pudo avisar por WhatsApp (pasaron más de 24 h desde su último mensaje); se enterará cuando vuelva a escribir.";
        $(msgSel).innerHTML = okMsg(msg);
        await reload();
      } catch (e) { $(msgSel).innerHTML = box("error-box", e.message); b.disabled = false; }
    }));
  }
  async function loadUsers() { showUsers(await api("GET", "/usuarios")); }
  function showUsers(d) {
    USERS = d.users || [];
    const c = d.counts || {};
    $("#us-approved").textContent = num(c.approved); $("#us-active").textContent = num(c.active_7d);
    $("#us-pending").textContent = num(c.pending); $("#us-msgs").textContent = num(c.messages);
    renderCosts(d.costs);
    renderUsers();
  }
  function renderCosts(k) {
    if (!k || !$("#us-tiers")) return;
    $("#us-tiers").innerHTML = k.tiers.map((t) => `<div class="tier">
      <p class="label">${esc(t.label)} <span class="faint">· ${esc(t.range)} mensajes al mes</span></p>
      <p class="value num">${t.projected_usd != null ? money(t.projected_usd, "USD") : "—"}<span class="faint small"> /mes</span></p>
      <p class="faint small">Estimado para ~${num(t.typical_messages)} mensajes al mes</p>
      <p class="small" style="margin-top:8px">${t.users ? `${num(t.users)} ${t.users === 1 ? "usuario" : "usuarios"} hoy · promedio real ${money(t.avg_cost_usd, "USD")} con ${num(t.avg_messages)} mensajes` : '<span class="faint">Nadie en este nivel todavía</span>'}</p>
    </div>`).join("");
    const since = k.tracking_since ? fmtDate(k.tracking_since, true) : "hoy";
    $("#us-costs-note").textContent = `Mes ${k.month}: ${money(k.month_total_usd, "USD")} en total por ${num(k.month_messages)} mensajes de usuarios`
      + (k.avg_cost_per_message_usd != null ? ` (≈ ${money(k.avg_cost_per_message_usd, "USD")} por mensaje, incluye resúmenes y avisos).` : ".")
      + ` El costo de cada usuario se mide desde ${since}; lo anterior solo entra en el total y en el estimado.`
      + (k.missing_price ? " Falta el precio de algún modelo o de las plantillas en Costos: esos montos no están sumados." : "");
  }
  function pageUsuarios() {
    $("#us-q").addEventListener("input", renderUsers);
    $$("#us-filter .chip").forEach((ch) => ch.addEventListener("click", () => {
      $$("#us-filter .chip").forEach((x) => x.setAttribute("aria-pressed", "false")); ch.setAttribute("aria-pressed", "true");
      UFILTER = ch.dataset.f; renderUsers();
    }));
    live("/usuarios", showUsers, (e) => { $("#us-rows").innerHTML = `<tr><td colspan="10">${box("error-box", e.message)}</td></tr>`; });
  }

  // ---------- Inbox ----------
  let FB = [], FFILTER = "open";
  const TIPOS = { idea: "Idea", problema: "Problema", me_gusta: "Me gusta", otro: "Otro" };
  function renderRequests(reqs) {
    const ul = $("#ib-req");
    const pend = reqs.filter((r) => r.status === "pending"), den = reqs.filter((r) => r.status === "denied");
    if (!reqs.length) { ul.innerHTML = '<li class="empty">No hay solicitudes. Cuando un número nuevo le escriba a Finmate, aparecerá aquí.</li>'; return; }
    const item = (r) => `<li><div class="inbox-item">
        <p class="strong">${esc(r.name || "Sin nombre")} <span class="faint">· +${esc(r.phone.replace(/^\+/, ""))}</span></p>
        ${r.email ? `<p class="small"><a href="mailto:${esc(r.email)}">${esc(r.email)}</a></p>` : ""}
        <div class="meta">${stPill(r.status)}${r.registered ? "" : '<span class="st muted">Aún no da nombre y correo</span>'}<span>Escribió por primera vez ${fmtDate(r.created_at, true)}</span></div>
        ${(r.messages || []).map((m) => `<div class="quote">${esc(m.text)}</div>`).join("")}
      </div><div class="row-actions">${actionButtons(r)}</div></li>`;
    ul.innerHTML = pend.map(item).join("") + (den.length ? `<li class="faint small" style="border-top:0;padding-top:20px">Rechazados (${den.length})</li>` + den.map(item).join("") : "");
    if (!pend.length && den.length) ul.insertAdjacentHTML("afterbegin", '<li class="empty">No hay solicitudes pendientes.</li>');
    bindAccess(ul, loadInbox, "#ib-req-msg");
  }
  function renderFeedback() {
    const ul = $("#ib-fb");
    const rows = FB.filter((f) => FFILTER === "all" || (FFILTER === "open" ? ["nuevo", "en_curso"].includes(f.status) : f.status === FFILTER));
    if (!rows.length) { ul.innerHTML = '<li class="empty">Nada por aquí.</li>'; return; }
    ul.innerHTML = rows.map((f) => `<li data-fid="${f.id}"><div class="inbox-item">
        <div class="meta"><span class="tipo">${esc(TIPOS[f.tipo] || f.tipo)}</span>${f.rating ? `<span>${"★".repeat(f.rating)}${"☆".repeat(5 - f.rating)}</span>` : ""}
          <span>${fmtDate(f.created_at, true)}</span><span>· ${esc(f.user.name || "Sin nombre")}${f.user.phone ? " (+" + esc(f.user.phone.replace(/^\+/, "")) + ")" : ""}</span>
          ${f.contact_ok ? '<span class="st ok">Acepta que lo contacten</span>' : ""}</div>
        <div class="quote">${esc(f.message)}</div></div>
      <div class="fb-tools">
        <div class="field"><label class="sr-only" for="fs-${f.id}">Estado</label><select id="fs-${f.id}" data-k="status">
          ${["nuevo", "en_curso", "resuelto", "descartado"].map((s) => `<option value="${s}" ${s === f.status ? "selected" : ""}>${{ nuevo: "Nuevo", en_curso: "En curso", resuelto: "Resuelto", descartado: "Descartado" }[s]}</option>`).join("")}</select></div>
        <div class="field"><label class="sr-only" for="fn-${f.id}">Nota interna</label><textarea id="fn-${f.id}" data-k="note" placeholder="Nota interna (qué vas a hacer)">${esc(f.note)}</textarea></div>
        <span class="small fb-msg"></span></div></li>`).join("");
    $$("li[data-fid]", ul).forEach((li) => {
      const fid = li.dataset.fid;
      $$("[data-k]", li).forEach((el) => el.addEventListener("change", async () => {
        const body = { [el.dataset.k]: el.value };
        try { await api("PUT", "/feedback/" + fid, body); const f = FB.find((x) => String(x.id) === fid); f[el.dataset.k] = el.value; $(".fb-msg", li).innerHTML = okMsg("Guardado."); if (el.dataset.k === "status") setTimeout(renderFeedback, 600); }
        catch (e) { $(".fb-msg", li).innerHTML = box("error-box", e.message); }
      }));
    });
  }
  async function loadInbox() { showInbox(await api("GET", "/inbox")); }
  function showInbox(d, fromCache) {
    const typing = document.activeElement && document.activeElement.closest && document.activeElement.closest("#ib-fb");
    if (typing && fromCache === false) return;   // no borrar lo que estás escribiendo
    FB = d.feedback || [];
    renderRequests(d.requests || []);
    renderFeedback();
  }
  // ---------- Inbox: seguridad ----------
  let SEC = [], SFILTER = "open";
  const SEV = { critical: "Crítico", high: "Alto", medium: "Medio", low: "Bajo", info: "Info" };
  function renderSecurity(d) {
    if (d) {
      SEC = d.events || [];
      const c = d.counts || {}, box = $("#sec-status"), last = d.last_check || {};
      box.classList.remove("warn", "bad");
      if (c.urgent) { box.classList.add("bad"); $("#sec-title").textContent = `${c.urgent} alerta(s) importante(s) por revisar`; }
      else if (c.open) { box.classList.add("warn"); $("#sec-title").textContent = `${c.open} aviso(s) por revisar`; }
      else $("#sec-title").textContent = "Todo en orden";
      $("#sec-sub").textContent = last.at ? `Último chequeo automático: ${fmtDate(last.at, true)} (${last.trigger || ""})${last.ok ? " · sin problemas" : ""}` : "Todavía no corre el primer chequeo automático.";
    }
    const ul = $("#sec-list");
    const rows = SEC.filter((e) => SFILTER === "all" || (e.status === "nuevo" && e.severity !== "info"));
    if (!rows.length) { ul.innerHTML = `<li class="empty">${SFILTER === "all" ? "Sin eventos registrados." : "Nada por revisar. 👌"}</li>`; return; }
    ul.innerHTML = rows.map((e) => `<li data-eid="${e.id}" class="${e.status === "revisado" ? "sec-done" : ""}"><div class="inbox-item">
        <p class="strong">${esc(e.title)}</p>
        <div class="meta"><span class="st sev-${esc(e.severity)}">${SEV[e.severity] || esc(e.severity)}</span>
          <span>${fmtDate(e.last_seen, true)}</span>${e.count > 1 ? `<span>· ${num(e.count)} veces</span>` : ""}
          ${e.ip ? `<span>· IP ${esc(e.ip)}</span>` : ""}${e.path ? `<span>· ${esc(e.path)}</span>` : ""}</div>
        <div class="quote sec-detail">${esc(e.detail)}</div></div>
      <div class="row-actions">${e.status === "nuevo" ? `<button class="btn ghost sm" data-sec="revisado">Revisado</button>` : `<button class="btn ghost sm" data-sec="nuevo">Volver a abrir</button>`}</div></li>`).join("");
    $$("button[data-sec]", ul).forEach((b) => b.addEventListener("click", async () => {
      const li = b.closest("li"); b.disabled = true;
      try { await api("PUT", "/seguridad/" + li.dataset.eid, { status: b.dataset.sec }); await loadSecurity(); }
      catch (err) { $("#sec-msg").innerHTML = box("error-box", err.message); b.disabled = false; }
    }));
  }
  async function loadSecurity() { renderSecurity(await api("GET", "/seguridad")); }
  function initSecurity() {
    if (!$("#sec-list")) return;
    $$("#sec-filter .chip").forEach((ch) => ch.addEventListener("click", () => {
      $$("#sec-filter .chip").forEach((x) => x.setAttribute("aria-pressed", "false")); ch.setAttribute("aria-pressed", "true");
      SFILTER = ch.dataset.f; renderSecurity();
    }));
    $("#sec-all").addEventListener("click", async () => {
      try { await api("POST", "/seguridad/revisar-todo"); await loadSecurity(); $("#sec-msg").innerHTML = okMsg("Todo marcado como revisado."); }
      catch (e) { $("#sec-msg").innerHTML = box("error-box", e.message); }
    });
    $("#sec-check").addEventListener("click", async (ev) => {
      const b = ev.currentTarget; b.disabled = true; b.textContent = "Revisando…";
      try {
        const r = await api("POST", "/seguridad/chequear");
        await loadSecurity();
        $("#sec-msg").innerHTML = okMsg(r.ok ? "Chequeo terminado: sin problemas." : "Chequeo terminado: revisa los avisos nuevos.");
      } catch (e) { $("#sec-msg").innerHTML = box("error-box", e.message); }
      b.disabled = false; b.textContent = "Ejecutar chequeo ahora";
    });
    live("/seguridad", (d) => renderSecurity(d), (e) => { $("#sec-list").innerHTML = `<li>${box("error-box", e.message)}</li>`; });
  }

  function pageInbox() {
    initSecurity();
    $$("#fb-filter .chip").forEach((ch) => ch.addEventListener("click", () => {
      $$("#fb-filter .chip").forEach((x) => x.setAttribute("aria-pressed", "false")); ch.setAttribute("aria-pressed", "true");
      FFILTER = ch.dataset.f; renderFeedback();
    }));
    live("/inbox", showInbox, (e) => { $("#ib-req").innerHTML = `<li>${box("error-box", e.message)}</li>`; });
  }

  // ---------- Fuentes ----------
  function renderSources(list) {
    const g = $("#src-grid");
    g.innerHTML = list.map((s) => `<article class="card glass src-card" data-sid="${esc(s.id)}">
      <div style="display:flex;justify-content:space-between;gap:10px;align-items:flex-start">
        <div><p class="kind">${esc(s.kind)}</p><h3>${esc(s.name)}</h3></div>
        ${s.configured ? (s.needs_key ? '<span class="st ok">Configurada</span>' : '<span class="st ok">Sin clave</span>') : '<span class="st wait">Falta clave</span>'}</div>
      <dl><div><dt>Qué entrega</dt><dd>${esc(s.gives)}</dd></div><div><dt>Para qué la usa Finmate</dt><dd>${esc(s.used_for)}</dd></div>
        <div><dt>Plan y límites</dt><dd>${esc(s.plan)}${s.env ? ` · <code>${esc(s.env)}</code>` : ""}</dd></div></dl>
      <div class="field"><label class="sr-only" for="sn-${esc(s.id)}">Notas</label><textarea id="sn-${esc(s.id)}" placeholder="Notas o ideas sobre esta fuente">${esc(s.note)}</textarea></div>
      <p class="test faint"></p>
      <div class="foot"><button class="btn ghost sm" type="button" data-test>Probar</button>${s.url ? `<a class="small" href="${esc(s.url)}" target="_blank" rel="noopener">Documentación ↗</a>` : ""}</div>
    </article>`).join("");
    $$(".src-card", g).forEach((card) => {
      const sid = card.dataset.sid;
      $("[data-test]", card).addEventListener("click", () => testSource(card));
      $("textarea", card).addEventListener("change", async (e) => {
        try { await api("PUT", `/fuentes/${sid}/nota`, { note: e.target.value }); $(".test", card).innerHTML = okMsg("Nota guardada."); }
        catch (err) { $(".test", card).innerHTML = box("error-box", err.message); }
      });
    });
  }
  async function testSource(card) {
    const t = $(".test", card), b = $("[data-test]", card);
    b.disabled = true; t.className = "test faint"; t.textContent = "Probando…";
    try {
      const r = await api("POST", `/fuentes/${card.dataset.sid}/probar`);
      t.className = "test " + (r.ok ? "up" : "down");
      t.textContent = (r.ok ? "✓ Funciona" : "✗ Falló") + (r.detail ? " — " + r.detail : "") + (r.ms != null ? ` (${r.ms} ms)` : "");
    } catch (e) { t.className = "test down"; t.textContent = e.message; }
    b.disabled = false;
  }
  function renderAccess(d) {
    const cls = { completo: "ok", mixto: "warn", titular: "muted" };
    const words = { abierto: "abierto", pago: "de pago", bloqueado: "bloqueado", "poco texto": "poco texto" };
    $("#na-table tbody").innerHTML = (d.rows || []).map((r) => `<tr>
      <td data-label="Medio"><strong>${esc(r.name)}</strong></td>
      <td data-label="Acceso"><span class="st ${cls[r.access] || "muted"}">${esc(r.label)}</span>${r.changed ? ' <span class="small down">cambió</span>' : ""}</td>
      <td data-label="Cómo llega">${esc(r.via)}</td>
      <td data-label="Qué significa">${esc(r.note)}${r.articles && r.articles.length ? `<br><span class="faint small">Últimos artículos: ${r.articles.map((a) => esc(words[a] || a)).join(", ")}</span>` : ""}</td>
    </tr>`).join("");
    $("#na-when").textContent = d.checked_at ? "Última comprobación en vivo: " + new Date(d.checked_at).toLocaleString("es-CL") : "Aún sin comprobación en vivo (se muestra lo revisado el 26 nov 2026).";
  }
  function renderX(d) {
    const st = $("#x-status"); if (!st) return;
    const u = d.usage || {};
    const cost = `Este mes: ${num((u.post_read || 0) + (u.reply_read || 0))} posts leídos · ${money(u.cost_usd || 0, "USD")} de ${money(u.budget_usd || 0, "USD")}`;
    st.innerHTML = !d.configured
      ? box("warn-box", "Falta la clave: crea una app en console.x.com, compra créditos y carga el «Bearer Token» como X_BEARER_TOKEN en Railway. Mientras tanto no se lee nada ni se cobra nada.")
      : (d.over_budget ? box("error-box", "Se llegó al tope mensual: no se leen posts hasta el próximo mes. " + cost)
        : `<span class="st ok">Conectado</span> Se revisa cada ${num(d.poll_minutes)} min. ${cost}`);
    const tb = $("#x-rows");
    const rows = d.accounts || [];
    tb.innerHTML = rows.length ? rows.map((a) => `<tr>
      <td><p class="cell-title"><a href="https://x.com/${esc(a.handle)}" target="_blank" rel="noopener">@${esc(a.handle)}</a>${a.name ? ` <span class="faint small">${esc(a.name)}</span>` : ""}</p>${a.note ? `<p class="cell-sub">${esc(a.note)}</p>` : ""}${a.error ? `<p class="cell-sub down">${esc(a.error)}</p>` : ""}</td>
      <td data-label="Comentarios">${a.comments ? "Sí" : "No"}</td>
      <td class="r" data-label="Posts guardados">${num(a.posts || 0)}${a.replies ? ` <span class="faint small">+ ${num(a.replies)} coment.</span>` : ""}</td>
      <td class="nowrap" data-label="Última lectura">${a.last_poll ? esc(a.last_poll.replace("T", " ")) + " UTC" : "—"}</td>
      <td class="r"><button class="btn ghost sm danger" type="button" data-x-del="${esc(a.handle)}">Quitar</button></td></tr>`).join("")
      : '<tr><td colspan="5" class="empty">Todavía no hay cuentas. Agrega la primera abajo cuando decidas cuáles seguir.</td></tr>';
    $$("[data-x-del]", tb).forEach((b) => b.addEventListener("click", async () => {
      try { renderX(await api("DELETE", "/x/cuentas/" + encodeURIComponent(b.dataset.xDel))); } catch (e) { $("#x-msg").innerHTML = box("error-box", e.message); }
    }));
  }

  function pageFuentes() {
    live("/x", renderX, (e) => { $("#x-status").innerHTML = box("error-box", e.message); });
    $("#x-form").addEventListener("submit", async (e) => {
      e.preventDefault();
      try {
        renderX(await api("POST", "/x/cuentas", { handle: $("#x-handle").value, note: $("#x-note").value, comments: $("#x-comments").checked }));
        $("#x-handle").value = ""; $("#x-note").value = ""; $("#x-comments").checked = false; $("#x-msg").innerHTML = okMsg("Agregada.");
      } catch (err) { $("#x-msg").innerHTML = box("error-box", err.message); }
    });
    $("#x-poll").addEventListener("click", async () => {
      const b = $("#x-poll"); b.disabled = true; $("#x-msg").innerHTML = "Leyendo…";
      try {
        const d = await api("POST", "/x/leer"); renderX(d); const r = d.result || {};
        $("#x-msg").innerHTML = r.skipped ? box("warn-box", "No se leyó: " + r.skipped) : okMsg(`${num(r.posts)} posts y ${num(r.replies)} comentarios nuevos.` + (r.errors && r.errors.length ? " Errores: " + r.errors.join("; ") : ""));
      } catch (err) { $("#x-msg").innerHTML = box("error-box", err.message); }
      b.disabled = false;
    });
    live("/acceso-medios", renderAccess, (e) => { $("#na-table tbody").innerHTML = `<tr><td colspan="4">${box("error-box", e.message)}</td></tr>`; });
    $("#na-check").addEventListener("click", async () => {
      const b = $("#na-check"); b.disabled = true; $("#na-when").textContent = "Comprobando los últimos artículos de cada medio…";
      try { renderAccess(await api("POST", "/acceso-medios/chequear")); } catch (e) { $("#na-when").textContent = e.message; }
      b.disabled = false;
    });
    live("/fuentes", (d, fromCache) => {
      const a = document.activeElement;
      if (fromCache === false && a && (a.closest("#src-grid") || a.id === "src-ideas")) return;   // estás escribiendo
      renderSources(d.sources || []); $("#src-ideas").value = d.ideas || "";
    }, (e) => { $("#src-grid").innerHTML = box("error-box", e.message); });
    $("#src-test-all").addEventListener("click", async () => { for (const c of $$(".src-card")) await testSource(c); });
    const imp = $("#cmf-import-btn");
    if (imp) imp.addEventListener("click", async () => {
      const files = $("#cmf-files").files;
      if (!files.length) { $("#cmf-import-msg").innerHTML = box("error-box", "Elige uno o más archivos .xls."); return; }
      const fd = new FormData(); for (const f of files) fd.append("files", f);
      imp.disabled = true; $("#cmf-import-msg").innerHTML = '<p class="faint">Importando…</p>';
      try {
        const r = await fetch("/admin/api/fondos/importar", { method: "POST", body: fd, headers: { "X-Finmate": "1" }, credentials: "same-origin" });
        const d = await r.json();
        if (!r.ok) throw new Error(d.error || ("Error " + r.status));
        $("#cmf-import-msg").innerHTML = "<ul>" + d.results.map((x) => "<li>" + esc(x.file) + ": " + (x.error ? '<span class="down">' + esc(x.error) + "</span>" : esc(x.date) + " · " + esc(x.series) + " series") + "</li>").join("") + "</ul>" +
          '<p class="faint small">Ahora hay ' + esc(d.status.dates) + " fechas guardadas.</p>";
        $("#cmf-files").value = "";
      } catch (e) { $("#cmf-import-msg").innerHTML = box("error-box", e.message); }
      imp.disabled = false;
    });
    $("#src-ideas-save").addEventListener("click", async () => {
      try { await api("PUT", "/fuentes/_ideas/nota", { note: $("#src-ideas").value }); $("#src-ideas-msg").innerHTML = okMsg("Ideas guardadas."); }
      catch (e) { $("#src-ideas-msg").innerHTML = box("error-box", e.message); }
    });
  }

  // ---------- Anuncios ----------
  const AN_EXAMPLE = {
    title: "Ahora tus noticias se adaptan a ti",
    body: "Desde hoy, cada noticia que te mande trae botones 1, 2 y 3 para que me digas qué tan relevante fue (3 = muy relevante).\n\n" +
      "*Qué pasa con cada nivel*\n" +
      "• 3: te llega por el chat durante el día\n" +
      "• 2: va en tus resúmenes de inicio y cierre de jornada\n" +
      "• 1: solo si me preguntas por el tema\n\n" +
      "No es blanco o negro: si algo te parece 1, no desaparece de inmediato. Te lo voy mostrando cada vez menos, hasta que tus notas confirmen que no te interesa.\n\n" +
      "Puedes ver y cambiar lo que aprendí en tu app, en Ajustes → Tus noticias.",
  };
  // Formato de WhatsApp: *negrita*, _cursiva_, ~tachado~
  function waFormat(text) {
    return esc(text)
      .replace(/(^|[\s(])\*([^*\n]+)\*(?=[\s).,!?:;]|$)/g, "$1<strong>$2</strong>")
      .replace(/(^|[\s(])_([^_\n]+)_(?=[\s).,!?:;]|$)/g, "$1<em>$2</em>")
      .replace(/(^|[\s(])~([^~\n]+)~(?=[\s).,!?:;]|$)/g, "$1<s>$2</s>");
  }
  const AN_ST = { sent: ["ok", "Llegó"], later: ["ok", "Llegó después"], template: ["wait", "Aviso por plantilla"],
                  pending: ["wait", "Espera que escriba"], failed: ["no", "No llegó"] };
  function pageAnuncios() {
    const DKEY = "fm-admin-anuncio-borrador";
    let aud = "test", confirmAll = false, reach = { total: 0, now: 0, later: 0 }, testReach = { total: 0 };
    const title = $("#an-title"), body = $("#an-body");
    function message() {
      const t = title.value.trim().replace(/\*/g, ""), b = body.value.trim();
      return b ? (t ? "📣 *" + t + "*\n\n" + b : "📣 " + b) : "";
    }
    function paint() {
      const m = message();
      $("#an-preview").innerHTML = m ? waFormat(m) : '<span class="faint">Tu anuncio aparecerá aquí.</span>';
      $("#an-count").textContent = body.value.length + " / 3000";
      try { localStorage.setItem(DKEY, JSON.stringify({ t: title.value, b: body.value })); } catch (e) {}
    }
    function paintReach() {
      $$("#an-aud .chip").forEach((c) => c.setAttribute("aria-pressed", String(c.dataset.aud === aud)));
      $("#an-reach").textContent = aud === "test"
        ? `Te llega a ti (${testReach.total} ${testReach.total === 1 ? "número de admin" : "números de admin"}), para revisar cómo se ve.`
        : `${reach.total} usuarios con acceso: ${reach.now} lo reciben ahora y ${reach.later} cuando vuelvan a escribir (WhatsApp no deja escribirles antes).`;
      resetConfirm();
    }
    function resetConfirm() {
      confirmAll = false;
      $("#an-send").textContent = aud === "test" ? "Enviar prueba" : `Enviar a ${reach.total} usuarios`;
      $("#an-send").disabled = aud === "all" && !reach.total;
      $("#an-cancel").hidden = true;
    }
    function renderHistory(list) {
      $("#an-list").innerHTML = list.map((a) => {
        const c = a.counts, stats = Object.keys(AN_ST).filter((k) => c[k]).map((k) =>
          `<span class="st ${AN_ST[k][0]}">${AN_ST[k][1]}: ${c[k]}</span>`).join("");
        return `<li class="ann-item" style="display:block"><div style="display:flex;flex-wrap:wrap;gap:10px;justify-content:space-between;align-items:flex-start">
          <div><p class="strong">${esc(a.title || a.body.slice(0, 60) + (a.body.length > 60 ? "…" : ""))}</p>
            <p class="faint small">${fmtDate(a.created_at, true)} · ${a.audience === "test" ? "Prueba" : "Todos los usuarios"} · ${a.delivered} de ${a.total} ya lo tienen</p></div>
          <div class="row-actions"><button class="btn ghost sm" type="button" data-an-toggle>Ver texto</button>
            ${c.pending ? `<button class="btn ghost sm" type="button" data-an-stop="${a.id}">Dejar de entregar</button>` : ""}</div></div>
          <div class="ann-stats">${stats}</div><div class="ann-text" hidden>${waFormat(a.text)}</div></li>`;
      }).join("") || '<li class="empty">Todavía no mandas anuncios.</li>';
      $$("[data-an-toggle]").forEach((b) => b.addEventListener("click", () => {
        const t = $(".ann-text", b.closest("li")); t.hidden = !t.hidden; b.textContent = t.hidden ? "Ver texto" : "Ocultar";
      }));
      $$("[data-an-stop]").forEach((b) => b.addEventListener("click", async () => {
        try { const r = await api("POST", `/anuncios/${b.dataset.anStop}/cancelar`); renderHistory(r.history); }
        catch (e) { $("#an-msg").innerHTML = box("error-box", e.message); }
      }));
    }
    function apply(d) {
      reach = d.reach || reach; testReach = d.test_reach || testReach;
      renderHistory(d.history || []); paintReach();
    }
    try { const dr = JSON.parse(localStorage.getItem(DKEY) || "null"); if (dr) { title.value = dr.t || ""; body.value = dr.b || ""; } } catch (e) {}
    paint();
    [title, body].forEach((el) => el.addEventListener("input", () => { paint(); resetConfirm(); }));
    $("#an-example").addEventListener("click", () => {
      if (body.value.trim() && body.value.trim() !== AN_EXAMPLE.body && !confirmReplace()) return;
      title.value = AN_EXAMPLE.title; body.value = AN_EXAMPLE.body; paint();
    });
    let replaceArmed = false;
    function confirmReplace() {
      if (replaceArmed) { replaceArmed = false; return true; }
      replaceArmed = true; $("#an-msg").innerHTML = '<span class="faint small">Ya tienes un texto. Toca "Usar ejemplo" otra vez para reemplazarlo.</span>';
      setTimeout(() => { replaceArmed = false; }, 5000); return false;
    }
    $$("#an-aud .chip").forEach((c) => c.addEventListener("click", () => { aud = c.dataset.aud; paintReach(); }));
    $("#an-ai").addEventListener("click", async () => {
      const b = $("#an-ai"); b.disabled = true; const old = b.textContent; b.textContent = "Redactando…";
      try {
        const notes = (title.value.trim() ? title.value.trim() + "\n" : "") + body.value;
        const r = await api("POST", "/anuncios/redactar", { notes: notes });
        if (r.title) title.value = r.title; body.value = r.body; paint(); resetConfirm();
        $("#an-msg").innerHTML = okMsg("Listo. Revísalo y ajústalo antes de enviar.");
      } catch (e) { $("#an-msg").innerHTML = box("error-box", e.message); }
      b.disabled = false; b.textContent = old;
    });
    $("#an-cancel").addEventListener("click", resetConfirm);
    $("#an-form").addEventListener("submit", async (e) => {
      e.preventDefault();
      if (body.value.trim().length < 5) { $("#an-msg").innerHTML = box("error-box", "Escribe el mensaje del anuncio."); return; }
      if (aud === "all" && !confirmAll) {      // segundo toque para confirmar: no se puede deshacer
        confirmAll = true; $("#an-send").textContent = `Sí, enviar a ${reach.total} usuarios`; $("#an-cancel").hidden = false;
        $("#an-msg").innerHTML = '<span class="faint small">Un anuncio enviado no se puede borrar de WhatsApp. ¿Confirmas?</span>'; return;
      }
      const btn = $("#an-send"); btn.disabled = true;
      try {
        const r = await api("POST", "/anuncios", { title: title.value, body: body.value, audience: aud });
        apply(r);
        const c = r.announcement.counts;
        if (aud === "all") {
          title.value = ""; body.value = ""; paint();
          $("#an-msg").innerHTML = okMsg(`Enviado: ${c.sent} lo recibieron ahora, ${c.pending + c.template} cuando vuelvan a escribir${c.failed ? `, ${c.failed} fallaron` : ""}.`);
        } else {
          $("#an-msg").innerHTML = c.failed ? box("error-box", "La prueba no llegó. Revisa la configuración de WhatsApp.") : okMsg("Prueba enviada. Revisa tu WhatsApp.");
        }
      } catch (err) { $("#an-msg").innerHTML = box("error-box", err.message); }
      btn.disabled = false; resetConfirm();
    });
    live("/anuncios", apply, (e) => { $("#an-list").innerHTML = `<li>${box("error-box", e.message)}</li>`; });
  }

  // Barra fina arriba mientras abre la otra pestaña (así se nota que está cargando)
  function showProgress() {
    let bar = $(".nav-progress");
    if (!bar) { bar = document.createElement("div"); bar.className = "nav-progress"; document.body.appendChild(bar); }
    requestAnimationFrame(() => bar.classList.add("go"));
  }

  // ---------- Sistema: mapa interactivo ----------
  function pageSistema() {
    const I = {
      chat: '<path d="M21 12a8 8 0 0 1-11.6 7.1L4 20l1-4.6A8 8 0 1 1 21 12z"/>',
      phone: '<rect x="7" y="2.5" width="10" height="19" rx="2.5"/><path d="M11 18h2"/>',
      shield: '<path d="M12 3l7.5 3v5.5c0 4.6-3.1 8-7.5 9.5-4.4-1.5-7.5-4.9-7.5-9.5V6z"/><path d="M9 12l2.2 2.2L15.5 10"/>',
      send: '<path d="M22 2 11 13"/><path d="M22 2 15 22l-4-9-9-4z"/>',
      key: '<circle cx="8" cy="15" r="4.5"/><path d="M11.3 11.7 20 3M16 7l3 3"/>',
      inbox: '<path d="M3 13h5l1.5 3h5L16 13h5"/><path d="M5.5 5h13L21 13v6a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-6z"/>',
      spark: '<path d="M12 3l2 6.5L20.5 12 14 14l-2 7-2-7-6.5-2L10 9.5z"/>',
      plug: '<path d="M9 3v5M15 3v5M6 8h12v3a6 6 0 0 1-12 0zM12 17v4"/>',
      gear: '<circle cx="12" cy="12" r="3.2"/><path d="M12 2.5v3M12 18.5v3M2.5 12h3M18.5 12h3M5.3 5.3l2.1 2.1M16.6 16.6l2.1 2.1M5.3 18.7l2.1-2.1M16.6 7.4l2.1-2.1"/>',
      sliders: '<path d="M4 6h10M18 6h2M4 12h4M12 12h8M4 18h12"/><circle cx="16" cy="6" r="2"/><circle cx="10" cy="12" r="2"/><circle cx="18" cy="18" r="2"/>',
      clock: '<circle cx="12" cy="12" r="9"/><path d="M12 7v5l3.5 2"/>',
      brain: '<path d="M12 5a3 3 0 0 0-5.8 1A3.5 3.5 0 0 0 4 12a3.5 3.5 0 0 0 2.5 5.5A3 3 0 0 0 12 19zM12 5a3 3 0 0 1 5.8 1A3.5 3.5 0 0 1 20 12a3.5 3.5 0 0 1-2.5 5.5A3 3 0 0 1 12 19z"/>',
      db: '<ellipse cx="12" cy="5.5" rx="7.5" ry="3"/><path d="M4.5 5.5v13c0 1.7 3.4 3 7.5 3s7.5-1.3 7.5-3v-13M4.5 12c0 1.7 3.4 3 7.5 3s7.5-1.3 7.5-3"/>',
      bolt: '<path d="M13 2.5 5 13.5h6l-1 8 8-11h-6z"/>',
      bank: '<path d="M3 9.5 12 4l9 5.5zM5 10v8M10 10v8M14 10v8M19 10v8M3 20.5h18"/>',
      branch: '<circle cx="6" cy="5" r="2.5"/><circle cx="6" cy="19" r="2.5"/><circle cx="18" cy="8" r="2.5"/><path d="M6 7.5v9M18 10.5c0 4-6 3-10.5 6.5"/>',
    };
    const STATE = { ok: "Funcionando", prueba: "En prueba: solo datos ficticios", falta: "Falta cargarla en Railway", opcional: "Opcional, sin cargar", sin_uso: "Sin uso", peligro: "Encendida: apágala en Railway" };
    const map = $("#sys-map"), varsBox = $("#sys-vars"), player = $(".sys-player"), casesBox = $(".sys-cases"), stepBox = $(".sys-step");
    const NS = "http://www.w3.org/2000/svg", calm = matchMedia("(prefers-reduced-motion: reduce)").matches;
    let D = null, N = {}, svg = null, lines = [], cur = null, step = 0, playing = false, timer = 0, raf = 0, pinned = null, over = null;
    const isTall = () => matchMedia("(max-width: 1080px)").matches;
    const tip = document.createElement("div"); tip.className = "sys-tip"; tip.id = "sys-tip"; tip.setAttribute("role", "tooltip"); document.body.appendChild(tip);
    const el = (id) => id === "railway" ? $(".sys-rail", map) : id === "fuentes" ? $(".sys-src", map) : map.querySelector('[data-node="' + id + '"]');
    const isSrc = (id) => (N[id] || {}).zone === "fuentes";
    const svgIcon = (n) => n && I[n] ? '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">' + I[n] + "</svg>" : "";
    const node = (id, cls) => { const n = N[id]; return '<button type="button" class="sys-node s-' + n.state + " " + (cls || "") + '" data-node="' + id + '" aria-describedby="sys-tip">' + svgIcon(n.icon) + "<span>" + esc(n.name) + '</span><i class="dot"></i></button>'; };

    function render(d) {
      stop(); cur = null; player.hidden = true; hideTip();
      D = d; N = {}; d.nodes.forEach((n) => { N[n.id] = n; });
      map.classList.remove("focus");
      map.innerHTML =
        '<div class="sys-col z-apps"><p class="sys-label">Lo que usan las personas</p>' + node("wa") + node("app") + node("adm") + "</div>" +
        '<div class="sys-col z-puente"><p class="sys-label">Por dónde pasa</p>' + node("meta") + '<span class="gap"></span>' + node("google") + "</div>" +
        '<div class="sys-rail"><p class="sys-label">Railway: el servidor de Finmate</p>' + ["buzon", "asistente", "apiapp", "servicios", "apiadm", "reloj"].map((i) => node(i)).join("") + "</div>" +
        '<div class="sys-right"><p class="sys-label">Servicios conectados</p><div class="sys-trio">' + ["claude", "neon", "upstash", "fintoc"].map((i) => node(i)).join("") + "</div></div>" + node("github", "sys-git") +
        '<div class="sys-src"><p>Mercados y noticias</p><div class="sys-chips">' + d.nodes.filter((n) => n.zone === "fuentes").map((n) => '<button type="button" class="sys-chip s-' + n.state + '" data-node="' + n.id + '" aria-describedby="sys-tip"><i class="dot"></i>' + esc(n.name) + "</button>").join("") + "</div></div>";
      svg = document.createElementNS(NS, "svg"); svg.setAttribute("class", "sys-lines"); svg.setAttribute("aria-hidden", "true"); map.appendChild(svg);
      draw();
      casesBox.innerHTML = d.cases.map((c) => '<button type="button" data-case="' + c.id + '" aria-pressed="false">▶ ' + esc(c.name) + "</button>").join("");
      varsBox.innerHTML = d.groups.map(([g, name]) => '<div class="sys-group"><h3>' + esc(name) + '</h3><div class="sys-chips">' +
        d.vars.filter((v) => v.group === g).map((v) => '<button type="button" class="sys-var s-' + v.state + '" data-var="' + v.name + '" aria-describedby="sys-tip"><i class="dot"></i>' + v.name + "</button>").join("") + "</div></div>").join("");
      $("#sys-count").textContent = d.loaded + " cargadas de " + d.total + " que conoce Finmate. Aquí nunca se muestran sus valores.";
      $$(".sys-legend li").forEach((li) => { if (!$(".dot", li)) li.insertAdjacentHTML("afterbegin", '<i class="dot"></i>'); });
    }

    // Línea suave entre dos piezas, según dónde quedó cada una en la pantalla
    function curve(a, b) {
      const m = map.getBoundingClientRect(), r = a.getBoundingClientRect(), s = b.getBoundingClientRect();
      const ax = r.left - m.left + r.width / 2, ay = r.top - m.top + r.height / 2, bx = s.left - m.left + s.width / 2, by = s.top - m.top + s.height / 2;
      const gapX = Math.max(s.left - r.right, r.left - s.right), gapY = Math.max(s.top - r.bottom, r.top - s.bottom);
      const f = (n) => n.toFixed(1);
      if (gapX >= gapY) {
        const d = bx > ax ? 1 : -1, x1 = ax + d * r.width / 2, x2 = bx - d * s.width / 2, k = Math.max(Math.abs(x2 - x1) / 2, 14) * d;
        return "M" + f(x1) + " " + f(ay) + " C" + f(x1 + k) + " " + f(ay) + " " + f(x2 - k) + " " + f(by) + " " + f(x2) + " " + f(by);
      }
      const d = by > ay ? 1 : -1, y1 = ay + d * r.height / 2, y2 = by - d * s.height / 2, k = Math.max(Math.abs(y2 - y1) / 2, 14) * d;
      return "M" + f(ax) + " " + f(y1) + " C" + f(ax) + " " + f(y1 + k) + " " + f(bx) + " " + f(y2 - k) + " " + f(bx) + " " + f(y2);
    }
    // GitHub → Railway: por el pasillo libre, primero hacia el lado y después hacia arriba
    function corner(a, b) {
      const m = map.getBoundingClientRect(), r = a.getBoundingClientRect(), s = b.getBoundingClientRect();
      const x = s.left - m.left + 8, y = r.top - m.top + r.height / 2;
      return "M" + (r.right - m.left) + " " + y + " H" + (x - 18) + " Q" + x + " " + y + " " + x + " " + (y - 18) + " V" + (s.bottom - m.top + 12);
    }
    function mk(tag, cls) { const e = document.createElementNS(NS, tag); if (cls) e.setAttribute("class", cls); svg.appendChild(e); return e; }
    function draw() {
      if (!svg || !map.clientWidth) return;
      svg.textContent = "";
      // Mapa vertical (celular): lo que entra o sale del servidor se dibuja desde su borde,
      // para que ninguna línea pase por detrás de otra pieza.
      const tall = isTall(), server = (id) => (N[id] || {}).zone === "railway";
      lines = D.edges.filter(([a]) => !(tall && a === "github")).map(([a, b]) => {
        const cross = server(a) !== server(b), end = (id) => el(cross && server(id) && (tall || b === "fuentes") ? "railway" : id);
        const p = mk("path"); p.setAttribute("d", a === "github" ? corner(el(a), el(b)) : curve(end(a), end(b))); return { a, b, p };
      });
    }

    // Resaltar una pieza y lo que está conectado a ella
    function light(id) {
      const group = isSrc(id) ? "fuentes" : id;
      map.classList.add("focus");
      $$(".on", map).forEach((e) => e.classList.remove("on"));
      const near = new Set([id, group]);
      lines.forEach((l) => { const hit = l.a === group || l.b === group; l.p.setAttribute("class", hit ? "on" : ""); if (hit) { near.add(l.a); near.add(l.b); } });
      if (near.has("railway")) $$(".sys-rail .sys-node", map).forEach((e) => near.add(e.dataset.node));
      if (near.has("fuentes") && !isSrc(id)) D.nodes.forEach((n) => { if (n.zone === "fuentes") near.add(n.id); });
      near.forEach((n) => { const e = el(n); if (e && n !== "railway") e.classList.add("on"); });
    }
    function unlight() {
      $$(".on", map).forEach((e) => e.classList.remove("on"));
      lines.forEach((l) => l.p.setAttribute("class", ""));
      if (!cur) map.classList.remove("focus");
    }

    function showTip(btn) {
      let h = "", rows = [];
      if (btn.dataset.var) {
        const v = D.vars.find((x) => x.name === btn.dataset.var), n = N[v.node];
        h = "<h4>" + esc(v.name) + "</h4><p>" + esc(v.what) + "</p>";
        rows = [["Estado", v.state === "ok" ? "Cargada" : STATE[v.state]], ["Es de", n && n.name], ["Costo", v.cost], [v.name === "FLASK_SECRET_KEY" ? "Cuidado" : "Sin ella", v.fail]];
      } else {
        const n = N[btn.dataset.node], vs = D.vars.filter((v) => v.node === n.id).map((v) => v.name);
        h = "<h4>" + esc(n.name) + "</h4><p>" + esc(n.what) + "</p>";
        rows = [["Estado", n.state === "ok" ? "" : n.state === "falta" ? "Le falta una clave en Railway" : STATE[n.state]], ["Costo", n.cost || (D.vars.find((v) => v.node === n.id && v.cost) || {}).cost], ["Si falla", n.fail], ["Variables", vs.join(", ")]];
      }
      rows = rows.filter((r) => r[1]);
      tip.innerHTML = h + (rows.length ? "<dl>" + rows.map((r) => "<dt>" + r[0] + "</dt><dd>" + esc(r[1]) + "</dd>").join("") + "</dl>" : "");
      over = btn; place();
      tip.classList.add("show");
    }
    function place() {
      const r = over.getBoundingClientRect(), w = tip.offsetWidth, t = tip.offsetHeight, bottom = innerHeight - (mq.matches ? 96 : 12);
      let y = r.bottom + 10; if (y + t > bottom && r.top - t - 10 > 8) y = r.top - t - 10;
      tip.style.left = Math.max(12, Math.min(r.left + r.width / 2 - w / 2, innerWidth - w - 12)) + "px";
      tip.style.top = Math.max(8, Math.min(y, Math.max(bottom - t, 8))) + "px";
    }
    function hideTip() { tip.classList.remove("show"); pinned = null; over = null; }

    const pick = (t) => t.closest && t.closest("#sys-map [data-node], #sys-vars [data-var]");
    function enter(b) { showTip(b); if (b.dataset.node && !playing) light(b.dataset.node); }
    function leave() { hideTip(); if (D) unlight(); }
    const root = $('[data-pane="sistema"]');
    root.addEventListener("pointerover", (e) => { if (e.pointerType === "touch") return; const b = pick(e.target); if (b) enter(b); });
    root.addEventListener("pointerout", (e) => { if (e.pointerType === "touch") return; const b = pick(e.target); if (b && !b.contains(e.relatedTarget)) leave(); });
    root.addEventListener("focusin", (e) => { const b = pick(e.target); if (b && b.matches(":focus-visible")) enter(b); });
    root.addEventListener("focusout", (e) => { if (pick(e.target)) leave(); });
    document.addEventListener("click", (e) => {
      const b = pick(e.target);
      if (!b) { if (pinned) leave(); return; }
      if (matchMedia("(hover: none)").matches && pinned === b) { leave(); return; }
      enter(b); pinned = b;
    });
    document.addEventListener("keydown", (e) => { if (e.key === "Escape") leave(); });
    // La explicación sigue a su pieza al bajar la página, y se va cuando la pieza sale de la pantalla
    window.addEventListener("scroll", () => {
      if (!over) return;
      const r = over.getBoundingClientRect();
      if (r.bottom < 0 || r.top > innerHeight) leave(); else place();
    }, { passive: true });
    document.addEventListener("finmate:pane", () => { leave(); if (!D) return; if (document.body.dataset.page !== "admin-sistema") closeCase(); else draw(); });

    // ----- Recorridos -----
    function stop() { clearTimeout(timer); cancelAnimationFrame(raf); }
    function pause() { stop(); playing = false; setPlay(); }
    function setPlay() { const b = $('[data-sys="play"]', player); b.textContent = playing ? "❚❚" : "▶"; b.setAttribute("aria-label", playing ? "Pausar" : "Reproducir"); }
    function closeCase() {
      pause(); cur = null; player.hidden = true;
      if (player.classList.contains("float")) { player.classList.remove("float"); casesBox.after(player); }
      $$(".now, .seen", map).forEach((e) => e.classList.remove("now", "seen"));
      $$("button", casesBox).forEach((b) => b.setAttribute("aria-pressed", "false"));
      map.classList.remove("focus"); draw();
    }
    function show(i, animate) {
      stop(); step = i;
      const [id, text] = cur.steps[i], to = el(id);
      draw(); map.classList.add("focus");
      $$(".now, .seen, .on", map).forEach((e) => e.classList.remove("now", "seen", "on"));
      cur.steps.slice(0, i).forEach(([k]) => { const e = el(k); if (e) e.classList.add("seen"); });
      stepBox.innerHTML = "<b>Paso " + (i + 1) + " de " + cur.steps.length + " · " + esc(N[id] ? N[id].name : "Mercados y noticias") + "</b><span>" + esc(text) + "</span>";
      $('[data-sys="prev"]', player).disabled = i === 0;
      // En el celular el mapa no cabe entero: la explicación queda fija arriba y la página sigue al recorrido
      if (isTall()) {
        const r = to.getBoundingClientRect();
        if (r.top < 150 || r.bottom > innerHeight - 110) window.scrollTo({ top: r.top + scrollY - innerHeight / 2 + r.height / 2, behavior: calm ? "auto" : "smooth" });
      }
      const arrive = () => {
        to.classList.add("now");
        if (id === "fuentes") $$(".sys-chip", map).forEach((c) => c.classList.add("seen"));
        if (playing) timer = setTimeout(() => { if (step < cur.steps.length - 1) show(step + 1, true); else { playing = false; setPlay(); } }, 2400);
      };
      if (i === 0) { arrive(); return; }
      const path = mk("path", "trail"); path.setAttribute("d", curve(el(cur.steps[i - 1][0]), to));
      if (!animate || calm) { arrive(); return; }
      const dot = mk("circle"), len = path.getTotalLength(), t0 = performance.now(); dot.setAttribute("r", 8);
      (function go(t) {
        const f = Math.max(0, Math.min((t - t0) / 650, 1)), p = path.getPointAtLength(len * (1 - Math.pow(1 - f, 2)));
        dot.setAttribute("cx", p.x); dot.setAttribute("cy", p.y);
        if (f < 1) raf = requestAnimationFrame(go); else { dot.remove(); arrive(); }
      })(t0);
    }
    casesBox.addEventListener("click", (e) => {
      const b = e.target.closest("[data-case]"); if (!b) return;
      if (cur && cur.id === b.dataset.case) { closeCase(); return; }
      cur = D.cases.find((c) => c.id === b.dataset.case);
      $$("button", casesBox).forEach((x) => x.setAttribute("aria-pressed", String(x === b)));
      player.hidden = false;
      if (isTall()) { player.classList.add("float"); document.body.appendChild(player); }
      playing = true; setPlay(); show(0, true);
    });
    player.addEventListener("click", (e) => {
      const b = e.target.closest("[data-sys]"); if (!b || !cur) return;
      if (b.dataset.sys === "play") {
        if (playing) { pause(); return; }
        playing = true; setPlay(); show(step < cur.steps.length - 1 ? step + 1 : 0, true); return;
      }
      pause();
      if (b.dataset.sys === "next") { if (step < cur.steps.length - 1) show(step + 1, true); else closeCase(); }
      else if (step > 0) show(step - 1, false);
    });

    if (window.ResizeObserver) new ResizeObserver(() => { if (!D) return; if (cur) show(step, false); else draw(); }).observe(map);
    live("/sistema", render, (e) => { map.innerHTML = box("error-box", e.message); varsBox.innerHTML = ""; });
  }

  // ---------- celular: igual que la app de usuarios ----------
  // Barra de pestañas abajo con la "píldora" azul, se esconde al bajar,
  // deslizar con el dedo cambia de pestaña y no se puede hacer zoom.
  const mq = window.matchMedia("(max-width: 760px)");
  // Celular: las 5 pestañas están en la misma página, lado a lado (base.html).
  // Al arrastrar, el riel sigue al dedo y la vecina ya se ve; al soltar termina
  // de deslizarse sin recargar (igual que el panel de usuarios). La URL se
  // actualiza con history.pushState. En computador los enlaces navegan normal.
  function initTabs(modules) {
    const rail = $(".rail"); const track = document.getElementById("track"); const main = document.getElementById("main");
    if (!rail || !track || !main) return;
    const links = $$("a", rail);
    const panes = $$(".pane", track);
    const names = panes.map((p) => p.dataset.pane);
    const pill = $(".tab-pill", rail);
    const calm = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    const EASE = "cubic-bezier(.22,.8,.24,1)";
    let idx = names.indexOf((document.body.dataset.page || "").replace(/^admin-/, ""));
    if (idx < 0) return;
    let moveToken = 0;
    let sx = 0, sy = 0, lastX = 0, lastT = 0, vx = 0, dx = 0, lock = null, on = false;
    const started = new Set([names[idx]]);

    function startPane(i) {
      const n = names[i];
      if (!n || started.has(n)) return;
      started.add(n);
      try { (modules[n] || function () {})(); } catch (e) { /* cada pestaña maneja sus errores */ }
    }
    const width = () => track.parentElement.clientWidth;
    function setTrack(px, ms) {
      track.style.transition = ms ? "transform " + ms + "ms " + EASE : "none";
      track.style.transform = "translate3d(" + px + "px,0,0)";
    }
    function placePill(frac, ms) {
      if (!pill) return;
      const cur = links[idx]; const n = links[idx + (frac > 0 ? 1 : -1)];
      let left = cur.offsetLeft, w = cur.offsetWidth;
      if (n && frac) { const f = Math.min(Math.abs(frac), 1); left += (n.offsetLeft - cur.offsetLeft) * f; w += (n.offsetWidth - cur.offsetWidth) * f; }
      pill.style.transition = ms === 0 ? "none" : "";
      pill.style.transform = "translateX(" + left + "px)"; pill.style.width = w + "px";
      const near = n && Math.abs(frac) > 0.5 ? n : cur;
      links.forEach((a) => a.classList.toggle("lit", a === near));
    }
    function alignNeighbors(onDrag) {
      const y = onDrag ? window.scrollY : 0;
      panes.forEach((p, i) => { p.style.transform = y && i !== idx ? "translateY(" + y + "px)" : ""; });
    }
    function markActive() {
      panes.forEach((p, i) => {
        const act = i === idx;
        p.classList.toggle("active", act);
        if (act) { p.removeAttribute("aria-hidden"); p.inert = false; } else { p.setAttribute("aria-hidden", "true"); p.inert = true; }
      });
      links.forEach((a, i) => { if (i === idx) a.setAttribute("aria-current", "page"); else a.removeAttribute("aria-current"); });
      document.body.dataset.page = "admin-" + names[idx];
      document.title = "Finmate Admin — " + (panes[idx].dataset.title || links[idx].getAttribute("title") || "");
    }
    function goTo(i, opts) {
      opts = opts || {};
      if (i < 0 || i >= panes.length) return;
      const ms = calm || opts.instant ? 0 : (opts.ms || 300);
      if (i === idx) { setTrack(-idx * width(), ms); placePill(0); return; }
      startPane(i);
      alignNeighbors(true);
      idx = i;
      placePill(0);
      setTrack(-idx * width(), ms);
      const token = ++moveToken;
      const finish = () => {
        if (token !== moveToken) return;
        markActive();
        document.dispatchEvent(new Event("finmate:pane"));
        alignNeighbors(false);
        window.scrollTo(0, 0);
        track.style.transition = "none";
      };
      if (ms) setTimeout(finish, ms + 20); else finish();
      if (opts.push !== false && links[idx].href !== location.href) {
        try { history.pushState({ pane: names[idx] }, "", links[idx].href); } catch (e) {}
      }
      setTimeout(() => { startPane(idx - 1); startPane(idx + 1); }, ms + 150);
    }
    function layout() {
      if (mq.matches) { setTrack(-idx * width(), 0); placePill(0, 0); }
      else { track.style.transform = ""; track.style.transition = ""; }
    }
    markActive(); layout();
    window.addEventListener("resize", layout);
    // Al volver a la app se deja todo en su lugar (por si quedó un gesto a medias)
    document.addEventListener("visibilitychange", () => {
      on = false; lock = null; dx = 0; moveToken++;
      rail.classList.remove("dragging");
      alignNeighbors(false); markActive(); layout();
      track.style.transition = "none";
    });
    mq.addEventListener ? mq.addEventListener("change", layout) : mq.addListener(layout);
    window.addEventListener("popstate", () => {
      const i = links.findIndex((a) => a.href === location.href || a.pathname === location.pathname);
      if (i >= 0 && mq.matches) goTo(i, { push: false }); else if (i >= 0) location.reload();
    });
    setTimeout(() => { if (mq.matches) { startPane(idx - 1); startPane(idx + 1); } }, 600);

    links.forEach((a, i) => a.addEventListener("click", (e) => {
      if (e.metaKey || e.ctrlKey) return;
      e.preventDefault();
      if (!mq.matches) { if (i !== idx) { showProgress(); location.href = a.href; } return; }
      goTo(i, { ms: Math.min(260 + 60 * Math.abs(i - idx), 420) });
    }));

    function scrollsX(el) {
      for (; el && el !== main; el = el.parentElement) {
        const ox = getComputedStyle(el).overflowX;
        if ((ox === "auto" || ox === "scroll") && el.scrollWidth > el.clientWidth + 2) return true;
      }
      return false;
    }
    main.addEventListener("touchstart", (e) => {
      on = false;
      if (!mq.matches || e.touches.length !== 1) return;
      const t = e.target;
      if (t.closest("input, textarea, select, [data-noswipe]") || scrollsX(t)) return;
      on = true; lock = null; dx = 0; vx = 0;
      sx = lastX = e.touches[0].clientX; sy = e.touches[0].clientY; lastT = performance.now();
    }, { passive: true });
    main.addEventListener("touchmove", (e) => {
      if (!on) return;
      const x = e.touches[0].clientX, mx = x - sx, my = e.touches[0].clientY - sy;
      if (lock === null) {
        if (Math.abs(mx) < 8 && Math.abs(my) < 8) return;
        lock = Math.abs(mx) > Math.abs(my) * 1.2 ? "x" : "y";
        if (lock === "x") { alignNeighbors(true); startPane(idx - 1); startPane(idx + 1); rail.classList.add("dragging"); }
      }
      if (lock !== "x") return;
      e.preventDefault();
      const now = performance.now();
      vx = 0.8 * ((x - lastX) / Math.max(now - lastT, 1)) + 0.2 * vx;
      lastX = x; lastT = now;
      const atEdge = (mx > 0 && idx === 0) || (mx < 0 && idx === panes.length - 1);
      dx = atEdge ? mx / 3 : mx;
      setTrack(-idx * width() + dx, 0);
      placePill(atEdge ? 0 : -dx / width(), 0);
    }, { passive: false });
    function end() {
      if (!on) return; on = false;
      rail.classList.remove("dragging");
      if (lock !== "x") return;
      const w = width();
      const flick = Math.abs(vx) > 0.35;
      let target = idx;
      if (flick) target = idx + (vx < 0 ? 1 : -1);
      else if (Math.abs(dx) > w * 0.35) target = idx + (dx < 0 ? 1 : -1);
      target = Math.max(0, Math.min(panes.length - 1, target));
      const remaining = Math.abs(-target * w - (-idx * w + dx));
      const ms = Math.round(Math.max(160, Math.min(340, flick ? remaining / Math.abs(vx) : remaining * 0.9)));
      if (target !== idx) goTo(target, { ms: ms });
      else { setTrack(-idx * w, ms); placePill(0); setTimeout(() => alignNeighbors(false), ms + 20); }
    }
    main.addEventListener("touchend", end);
    main.addEventListener("touchcancel", end);
  }

  // Celular: la barra de abajo se esconde al bajar y vuelve al subir
  function initAutoHideRail() {
    const rail = $(".rail"); if (!rail) return;
    let lastY = window.scrollY, acc = 0, ticking = false;
    function update() {
      ticking = false;
      const y = Math.max(window.scrollY, 0), dy = y - lastY; lastY = y;
      if (!mq.matches) { rail.classList.remove("rail-hidden"); return; }
      const nearBottom = window.innerHeight + y >= document.documentElement.scrollHeight - 40;
      if (y < 60 || nearBottom) { acc = 0; rail.classList.remove("rail-hidden"); return; }
      acc = (acc > 0) === (dy > 0) ? acc + dy : dy;
      if (acc > 24) rail.classList.add("rail-hidden"); else if (acc < -12) rail.classList.remove("rail-hidden");
    }
    window.addEventListener("scroll", () => { if (!ticking) { ticking = true; requestAnimationFrame(update); } }, { passive: true });
    document.addEventListener("finmate:pane", () => { acc = 0; lastY = window.scrollY; rail.classList.remove("rail-hidden"); });
  }
  function preventZoom() {
    ["gesturestart", "gesturechange", "gestureend"].forEach((ev) => document.addEventListener(ev, (e) => e.preventDefault(), { passive: false }));
    document.addEventListener("touchmove", (e) => { if (e.touches.length > 1) e.preventDefault(); }, { passive: false });
    let lastTap = 0;
    document.addEventListener("touchend", (e) => {
      const now = Date.now();
      if (now - lastTap < 300 && !e.target.closest("input, textarea, select")) e.preventDefault();
      lastTap = now;
    }, { passive: false });
  }

  // Al volver con "atrás" el navegador muestra la página guardada en memoria
  // (con la pestaña equivocada marcada y datos viejos): se recarga. Lo mismo si
  // la app estuvo más de 10 minutos en segundo plano.
  function freshOnReturn() {
    window.addEventListener("pageshow", (e) => { if (e.persisted) location.reload(); });
    let hiddenAt = 0;
    document.addEventListener("visibilitychange", () => {
      if (document.hidden) { hiddenAt = Date.now(); return; }
      if (hiddenAt && Date.now() - hiddenAt > 10 * 60 * 1000) location.reload();
    });
  }

  preventZoom();
  freshOnReturn();
  if (page === "admin-login") pageLogin();
  else {
    const MODULES = {
      costos: () => { live("/resumen", renderCostos); pageCostos(); },
      usuarios: pageUsuarios, inbox: pageInbox, anuncios: pageAnuncios, fuentes: pageFuentes, sistema: pageSistema,
    };
    initCommon();
    const cur = page.replace(/^admin-/, "");
    try { (MODULES[cur] || function () {})(); } catch (e) {}
    initTabs(MODULES);
    initAutoHideRail();
  }
})();
