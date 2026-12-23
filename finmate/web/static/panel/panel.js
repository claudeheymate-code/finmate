/* Finmate — panel web. Carga los datos desde /api/* y arma cada pantalla.
   Todo texto que viene del usuario o de la base pasa por esc() antes de
   entrar al HTML. */
(function () {
  "use strict";

  const CAT_COLORS = {
    "Comidas": "#FFB37A", "Carretes": "#009B77", "Asados": "#E2725B", "Regalos": "#3DDBB0",
    "Suscripciones": "#5AA9FF", "Polola": "#FF8FB1", "Copete": "#A99BFF", "Bets": "#E9B949", "Otros": "#94A3B8",
  };
  // Las categorías propias de cada usuario reciben un color estable según su nombre
  const EXTRA_COLORS = ["#7FDBDA", "#B8E986", "#FF9F9F", "#9FB4FF", "#E0A3FF", "#FFD39F", "#8FE3B0", "#A7C7E7"];
  function catColor(name) {
    if (CAT_COLORS[name]) return CAT_COLORS[name];
    let h = 0; for (const ch of String(name)) h = (h * 31 + ch.charCodeAt(0)) >>> 0;
    return EXTRA_COLORS[h % EXTRA_COLORS.length];
  }
  const PALETTE = ["#009B77", "#2F7FD8", "#3DDBB0", "#8B7CF0", "#F59E5B", "#F27BA0", "#94A3B8", "#082448"];
  const CLASS_COLORS = { "Renta variable": "#009B77", "Renta fija": "#5AA9FF" };
  const MONTHS = ["enero", "febrero", "marzo", "abril", "mayo", "junio", "julio", "agosto", "septiembre", "octubre", "noviembre", "diciembre"];

  // ---------- utilidades ----------
  const $ = (sel) => document.querySelector(sel);
  function esc(v) {
    return String(v == null ? "" : v).replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  }
  function sep(n, dec) {
    const parts = Math.abs(n).toFixed(dec).split(".");
    parts[0] = parts[0].replace(/\B(?=(\d{3})+(?!\d))/g, ".");
    return parts.join(",");
  }
  const sign = (n) => (n > 0 ? "+" : n < 0 ? "−" : "");
  const usd = (n, signed) => (n == null ? "—" : (signed ? sign(n) : n < 0 ? "−" : "") + "USD " + sep(n, 2));
  const clp = (n, signed) => (n == null ? "—" : (signed ? sign(n) : n < 0 ? "−" : "") + "$" + sep(n, 0));
  const pct = (n, signed) => (n == null ? "—" : Math.abs(n) < 0.005 ? "0%" : (signed === false ? "" : sign(n)) + sep(n, Math.abs(n) < 1 ? 2 : 1) + "%");
  function delta(text, up) {
    return '<span class="delta ' + (up ? "up" : "down") + '">' + (up ? "▲" : "▼") + " " + esc(text) + "</span>";
  }
  function box(cls, msg) { return '<p class="' + cls + '">' + esc(msg) + "</p>"; }

  async function api(method, path, body) {
    const opts = { method: method, credentials: "same-origin", headers: { "X-Finmate": "1" } };
    if (body !== undefined) { opts.headers["Content-Type"] = "application/json"; opts.body = JSON.stringify(body); }
    // Sin respuesta en un tiempo razonable se avisa, en vez de quedar "Cargando…" para siempre.
    const ctrl = new AbortController();
    const timer = setTimeout(() => ctrl.abort(), path === "/chat" || path === "/finanzas/boleta" ? 90000 : 20000);
    opts.signal = ctrl.signal;
    let r;
    try { r = await fetch("/api" + path, opts); }
    catch (e) {
      throw new Error(e.name === "AbortError" ? "Finmate está tardando más de lo normal. Intenta de nuevo en un momento."
                                              : "Sin conexión. Revisa tu internet e intenta de nuevo.");
    } finally { clearTimeout(timer); }
    if (r.status === 401 && document.body.dataset.page !== "acceso") { location.href = "/panel/acceso"; throw new Error("no_autenticado"); }
    let data = null;
    try { data = await r.json(); } catch (e) { data = null; }
    if (!r.ok) throw new Error((data && data.error) || "Algo falló. Intenta de nuevo.");
    return data;
  }

  /* Torta (donut) con conic-gradient + leyenda.
     parts: [{name, value, color}]; opts: {center, centerLabel, money, onPick, selected} */
  function donut(el, parts, opts) {
    opts = opts || {};
    const money = opts.money || usd;
    const total = parts.reduce((a, p) => a + (p.value || 0), 0);
    let acc = 0;
    const stops = [];
    parts.forEach((p) => {
      if (!p.value) return;
      const a = (acc / total) * 100; acc += p.value; const b = (acc / total) * 100;
      stops.push(p.color + " " + a.toFixed(2) + "% " + b.toFixed(2) + "%");
    });
    const bg = stops.length ? "conic-gradient(" + stops.join(", ") + ")" : "#EDF1F5";
    const aria = (opts.centerLabel || "Distribución") + ": " + parts.map((p) => p.name + " " + pct(total ? (p.value / total) * 100 : 0, false)).join(", ");
    const items = parts.map((p) => {
      const inner = '<span class="dot" style="background:' + p.color + '"></span><span class="name">' + esc(p.name) + '</span><span class="faint small">' + esc(money(p.value)) + '</span><span class="pct">' + esc(pct(total ? (p.value / total) * 100 : 0, false)) + "</span>";
      if (opts.onPick) {
        return '<li><button type="button" data-name="' + esc(p.name) + '" aria-pressed="' + (opts.selected === p.name) + '">' + inner + "</button></li>";
      }
      return '<li><div class="item">' + inner + "</div></li>";
    }).join("");
    el.innerHTML =
      '<div class="donut" role="img" aria-label="' + esc(aria) + '" style="background:' + bg + '"><div class="hole"><span class="faint small">' + esc(opts.centerLabel || "Total") + '</span><span class="num">' + esc(opts.center != null ? opts.center : money(total)) + "</span></div></div>" +
      '<ul class="legend">' + (items || '<li class="faint">Sin datos todavía</li>') + "</ul>";
    if (opts.onPick) {
      el.querySelectorAll("button[data-name]").forEach((b) => b.addEventListener("click", () => opts.onPick(b.dataset.name)));
    }
  }

  // ---------- idioma de la app (ver i18n.js) ----------
  function initLang() {
    const i18n = window.FinmateI18n; if (!i18n) return;
    const btns = document.querySelectorAll("[data-lang]");
    const paint = () => btns.forEach((b) => b.setAttribute("aria-pressed", String(b.dataset.lang === i18n.get())));
    btns.forEach((b) => b.addEventListener("click", () => { i18n.set(b.dataset.lang); paint(); }));
    paint();
  }

  // ---------- comunes: preguntar al bot y salir ----------
  function initShell() {
    const form = $("#ask-form");
    if (form) {
      form.addEventListener("submit", async (e) => {
        e.preventDefault();
        const input = $("#ask-input"); const pop = $("#ask-pop");
        const q = input.value.trim(); if (!q) return;
        pop.hidden = false;
        pop.innerHTML = '<p class="bubble me">' + esc(q) + '</p><p class="bubble bot faint">Pensando…</p>';
        input.value = "";
        try {
          const r = await api("POST", "/chat", { message: q });
          pop.innerHTML = '<p class="bubble me">' + esc(q) + '</p><p class="bubble bot">' + esc(r.reply) + '</p><button class="btn ghost" type="button" id="ask-close" style="align-self:flex-end">Cerrar</button>';
        } catch (err) {
          pop.innerHTML = '<p class="bubble me">' + esc(q) + "</p>" + box("error-box", err.message) + '<button class="btn ghost" type="button" id="ask-close" style="align-self:flex-end">Cerrar</button>';
        }
        const c = $("#ask-close"); if (c) c.addEventListener("click", () => { pop.hidden = true; });
      });
    }
    const out = $("#logout");
    if (out) out.addEventListener("click", async () => { try { await api("POST", "/auth/logout"); } catch (e) {} location.href = "/panel/acceso"; });
  }

  // ---------- Resumen ----------
  async function pageResumen() {
    let d;
    try { d = await api("GET", "/resumen"); } catch (e) { $("#r-stats").innerHTML = box("error-box", e.message); return; }
    const t = d.portfolio.totals; const f = d.finanzas;
    const stat = (label, value, sub) => '<section class="card glass stat"><p class="label">' + esc(label) + '</p><p class="value">' + esc(value) + '</p><div class="sub">' + sub + "</div></section>";
    const diffTxt = f.prev_total_gastos ? (f.diff <= 0 ? clp(-f.diff) + " menos que el mes pasado" : clp(f.diff) + " más que el mes pasado") : f.count + " gastos registrados";
    $("#r-stats").innerHTML =
      stat("Valor del portafolio", t.count ? usd(t.value) : "—", t.count ? delta(usd(t.day_change, true) + " hoy (" + pct(t.day_change_pct) + ")", t.day_change >= 0) : '<span>Todavía no has cargado posiciones</span>') +
      stat("Ganancia total", t.pnl != null ? usd(t.pnl, true) : "—", t.pnl != null ? delta(pct(t.pnl_pct) + " sobre lo invertido", t.pnl >= 0) : "<span>Carga el precio promedio para calcularla</span>") +
      stat("Gastos de " + MONTHS[f.month - 1], clp(f.total_gastos), "<span>" + esc(diffTxt) + (f.top_category ? " · más en " + esc(f.top_category) : "") + "</span>") +
      stat("Alertas activas", String(d.watchlist.length), "<span>" + (d.watchlist.length ? "Watchlist, si algo se mueve más de " + esc(pct(d.avisos.watchlist_threshold_pct, false)) : "Sigue un activo para recibir alertas") + "</span>");

    const rows = [];
    d.portfolio.top_positions.forEach((p) => rows.push(assetRow(p.symbol, "En tu portafolio · " + sep(p.quantity, p.quantity % 1 ? 2 : 0) + " u.", p.price, p.change_pct)));
    d.watchlist.forEach((w) => rows.push(assetRow(w.symbol, "En tu watchlist", w.price, w.change_pct)));
    $("#r-assets").innerHTML = rows.join("") || '<li class="empty">Agrega posiciones o sigue activos desde Mis inversiones.</li>';

    $("#r-chat").innerHTML = d.chat.length
      ? d.chat.map((m) => '<p class="bubble ' + (m.role === "user" ? "me" : "bot") + '">' + esc(m.content.length > 280 ? m.content.slice(0, 280) + "…" : m.content) + "</p>").join("")
      : '<p class="faint">Todavía no hay conversación. Escríbele a Finmate por WhatsApp o desde la barra de arriba.</p>';

    const s = d.seguimientos; const fl = [];
    s.indicadores.forEach((i) => fl.push('<li><div class="grow"><p class="strong">' + esc(i.name) + '</p><p class="faint small">' + esc(i.freq) + " · relevancia " + esc(i.relevance) + '</p></div><span class="muted small">Indicador</span></li>'));
    s.temas.forEach((t2) => fl.push('<li><div class="grow"><p class="strong">' + esc(t2.valor) + '</p><p class="faint small">Tema de noticias · ' + esc(t2.tipo) + '</p></div><span class="muted small">Siguiendo</span></li>'));
    $("#r-follows").innerHTML = fl.join("") || '<li class="empty">No sigues nada todavía. Agrégalo en Ajustes.</li>';
  }
  function assetRow(sym, sub, price, chg) {
    return '<li><span class="ticker">' + esc(sym.slice(0, 5)) + '</span><div class="grow"><p class="strong">' + esc(sym) + '</p><p class="faint small">' + esc(sub) + '</p></div><div class="right"><p class="strong">' + esc(usd(price)) + "</p>" + (chg != null ? delta(pct(chg), chg >= 0) : "") + "</div></li>";
  }

  // ---------- Inversiones ----------
  async function pageInversiones() {
    async function load() {
      let d;
      try { d = await api("GET", "/portafolio"); } catch (e) { $("#i-error").innerHTML = box("error-box", e.message); return; }
      $("#i-error").innerHTML = d.missing_prices.length ? box("error-box", "Sin precio ahora para: " + d.missing_prices.join(", ") + ". No cuentan en los totales.") : "";
      const t = d.totals;
      const mover = (p, i) => '<li><span class="faint num" style="width:18px">' + (i + 1) + '</span><span class="ticker">' + esc(p.symbol.slice(0, 5)) + '</span><div class="grow"><p class="strong">' + esc(p.symbol) + '</p><p class="faint small">' + esc(usd(p.pnl, true)) + "</p></div>" + delta(pct(p.pnl_pct), p.pnl_pct >= 0) + "</li>";
      $("#i-winners").innerHTML = d.top_winners.map(mover).join("") || '<li class="empty">Ninguna posición en ganancia todavía.</li>';
      $("#i-losers").innerHTML = d.top_losers.map(mover).join("") || '<li class="empty">Ninguna posición en pérdida. Bien ahí.</li>';
      donut($("#i-class"), d.by_class.map((g) => ({ name: g.name, value: g.value, color: CLASS_COLORS[g.name] || "#94A3B8" })), { centerLabel: "Tipo de activo", center: d.by_class.length + (d.by_class.length === 1 ? " grupo" : " grupos") });
      donut($("#i-sector"), d.by_sector.map((g, i) => ({ name: g.name, value: g.value, color: PALETTE[i % PALETTE.length] })), { centerLabel: "Sectores", center: d.by_sector.length + (d.by_sector.length === 1 ? " sector" : " sectores") });
      $("#i-totals").innerHTML =
        '<div><p class="faint small">Valor total</p><p class="num strong" style="font-size:22px">' + esc(usd(t.value)) + "</p></div>" +
        '<div><p class="faint small">Invertido</p><p class="num strong" style="font-size:22px">' + esc(usd(t.cost)) + "</p></div>" +
        '<div><p class="faint small">Ganancia</p><p style="font-size:18px">' + (t.pnl != null ? delta(usd(t.pnl, true) + " (" + pct(t.pnl_pct) + ")", t.pnl >= 0) : "—") + "</p></div>";
      $("#i-rows").innerHTML = d.positions.map((p) =>
        "<tr><td><strong>" + esc(p.symbol) + '</strong><br><span class="faint small">' + esc(p.asset_class) + " · " + esc(p.sector) + "</span></td>" +
        '<td class="r">' + esc(sep(p.quantity, p.quantity % 1 ? 2 : 0)) + '</td><td class="r">' + esc(usd(p.avg_cost)) + '</td><td class="r">' + esc(usd(p.price)) + "</td>" +
        '<td class="r">' + (p.change_pct != null ? delta(pct(p.change_pct), p.change_pct >= 0) : "—") + '</td><td class="r strong">' + esc(usd(p.value)) + "</td>" +
        '<td class="r">' + (p.pnl != null ? delta(usd(p.pnl, true) + " · " + pct(p.pnl_pct), p.pnl >= 0) : "—") + '</td><td class="r">' + esc(p.weight_pct != null ? pct(p.weight_pct, false) : "—") + "</td>" +
        '<td class="r"><button class="icon-btn" type="button" data-del="' + esc(p.symbol) + '" aria-label="Quitar ' + esc(p.symbol) + ' del portafolio">✕</button></td></tr>'
      ).join("") || '<tr><td colspan="9" class="empty">Todavía no has cargado posiciones. Usa el formulario de abajo o escríbele al bot.</td></tr>';
      document.querySelectorAll("[data-del]").forEach((b) => b.addEventListener("click", async () => {
        if (!window.confirm("¿Quitar " + b.dataset.del + " de tu portafolio?")) return;
        try { await api("DELETE", "/portafolio/" + encodeURIComponent(b.dataset.del)); load(); } catch (e) { $("#i-error").innerHTML = box("error-box", e.message); }
      }));
      $("#i-updated").textContent = "Actualizado " + new Date().toLocaleTimeString(document.documentElement.lang === "en" ? "en-US" : "es-CL", { hour: "2-digit", minute: "2-digit" });
    }
    async function loadWatch() {
      try {
        const w = await api("GET", "/watchlist");
        $("#i-watch").innerHTML = w.items.map((it) =>
          '<li><span class="ticker">' + esc(it.symbol.slice(0, 5)) + '</span><div class="grow"><p class="strong">' + esc(it.symbol) + '</p><p class="faint small">Aviso si se mueve más de ' + esc(pct(it.threshold_pct, false)) + ' en el día</p></div><div class="right"><p class="strong">' + esc(usd(it.price)) + "</p>" + (it.change_pct != null ? delta(pct(it.change_pct), it.change_pct >= 0) : "") +
          '</div><button class="btn ghost" type="button" data-why="' + esc(it.symbol) + '">¿Por qué se movió?</button><button class="icon-btn" type="button" data-unwatch="' + esc(it.symbol) + '" aria-label="Dejar de seguir ' + esc(it.symbol) + '">✕</button></li>'
        ).join("") || '<li class="empty">No sigues ningún activo todavía.</li>';
        document.querySelectorAll("[data-unwatch]").forEach((b) => b.addEventListener("click", async () => { await api("DELETE", "/watchlist/" + encodeURIComponent(b.dataset.unwatch)); loadWatch(); }));
        document.querySelectorAll("[data-why]").forEach((b) => b.addEventListener("click", async () => {
          const el = $("#explain"); el.innerHTML = '<p class="faint">Buscando noticias…</p>';
          try {
            const x = await api("GET", "/mercado/explicar/" + encodeURIComponent(b.dataset.why));
            el.innerHTML = '<div class="ok-box" style="color:var(--text)"><p class="strong">' + esc(x.symbol) + " · " + esc(usd(x.price)) + " " + (x.change_pct != null ? delta(pct(x.change_pct), x.change_pct >= 0) : "") + "</p>" +
              (x.news.length ? '<ul style="margin:8px 0 0;padding-left:18px">' + x.news.map((n) => "<li>" + (n.url ? '<a href="' + esc(n.url) + '" target="_blank" rel="noopener">' + esc(n.headline) + "</a>" : esc(n.headline)) + ' <span class="faint small">' + esc(n.source) + "</span></li>").join("") + "</ul>" : '<p class="faint small">No encontré noticias recientes que hablen de este activo.</p>') + "</div>";
          } catch (e) { el.innerHTML = box("error-box", e.message); }
        }));
      } catch (e) { $("#i-watch").innerHTML = '<li class="empty">' + esc(e.message) + "</li>"; }
    }
    $("#add-form").addEventListener("submit", async (e) => {
      e.preventDefault();
      try {
        await api("POST", "/portafolio", { symbol: $("#f-sym").value, quantity: $("#f-qty").value, avg_cost: $("#f-avg").value || null });
        $("#add-msg").innerHTML = box("ok-box", "Listo, posición guardada."); e.target.reset(); load();
      } catch (err) { $("#add-msg").innerHTML = box("error-box", err.message); }
    });
    $("#watch-form").addEventListener("submit", async (e) => {
      e.preventDefault();
      try { await api("POST", "/watchlist", { symbol: $("#f-wsym").value }); e.target.reset(); loadWatch(); } catch (err) { $("#explain").innerHTML = box("error-box", err.message); }
    });

    // ---- Fondos mutuos (CMF) ----
    const clp = (n, dec) => (n == null ? "—" : (n < 0 ? "−" : "") + "$" + sep(n, dec == null ? 2 : dec));
    const pctc = (n) => (n == null ? '<span class="faint">—</span>' : delta(pct(n), n >= 0));
    const badge = (a) => { const caps = (a || "").replace(/[^A-ZÁÉÍÓÚ]/g, ""); return caps.length >= 2 && caps.length <= 4 ? caps : (a || "FM").slice(0, 4); };
    const fecha = (iso) => { if (!iso) return ""; const [y, m, d] = iso.split("-"); return Number(d) + "-" + Number(m) + "-" + y; };
    async function loadMyFunds() {
      try {
        const r = await api("GET", "/fondos/mios");
        $("#fm-mine").innerHTML = r.items.map((f) =>
          '<li><span class="ticker">' + esc(badge(f.admin)) + '</span><div class="grow"><p class="strong">' + esc(f.name || f.run) + " · serie " + esc(f.serie) + '</p><p class="faint small">' + esc(f.admin || "") + " · cuota " + esc(clp(f.valor_cuota, 4)) +
          (f.valor ? " · saldo ≈ " + esc(clp(f.valor, 0)) : "") + '</p><p class="small">1 día ' + pctc(f.r_1d) + " · 1 mes " + pctc(f.r_1m) + " · año " + pctc(f.r_ytd) + " · 12m " + pctc(f.r_12m) + "</p></div>" +
          '<label class="faint small" style="display:flex;flex-direction:column;gap:4px">Cuotas<input class="fm-cuotas" type="number" step="any" min="0" value="' + (f.cuotas != null ? esc(f.cuotas) : "") + '" data-cuotas="' + esc(f.run) + "|" + esc(f.serie) + '" aria-label="Cuotas que tienes de ' + esc(f.name || f.run) + '"></label>' +
          '<button class="icon-btn" type="button" data-fmdel="' + esc(f.run) + "|" + esc(f.serie) + '" aria-label="Dejar de seguir ' + esc(f.name || f.run) + '">✕</button></li>'
        ).join("") || '<li class="empty">Todavía no sigues fondos. Búscalos abajo y aprieta «Seguir» en tu serie.</li>';
        document.querySelectorAll("[data-fmdel]").forEach((b) => b.addEventListener("click", async () => {
          const [run, serie] = b.dataset.fmdel.split("|");
          try { await api("DELETE", "/fondos/mios/" + encodeURIComponent(run) + "/" + encodeURIComponent(serie)); loadMyFunds(); } catch (e) { $("#fm-results").innerHTML = box("error-box", e.message); }
        }));
        document.querySelectorAll("[data-cuotas]").forEach((inp) => inp.addEventListener("change", async () => {
          const [run, serie] = inp.dataset.cuotas.split("|");
          try { await api("POST", "/fondos/mios", { run, serie, cuotas: inp.value || 0 }); loadMyFunds(); } catch (e) { $("#fm-results").innerHTML = box("error-box", e.message); }
        }));
      } catch (e) { $("#fm-mine").innerHTML = '<li class="empty">' + esc(e.message) + "</li>"; }
    }
    function seriesTable(rows) {
      return '<div class="table-wrap fm-series"><table><thead><tr><th>Serie</th><th class="r">Valor cuota</th><th class="r">1 día</th><th class="r">1 mes</th><th class="r">Año</th><th class="r">12 meses</th><th><span class="sr-only">Seguir</span></th></tr></thead><tbody>' +
        rows.map((r) => '<tr><td class="fm-s"><strong>' + esc(r.serie) + '</strong></td><td class="r fm-v">' + esc(clp(r.valor_cuota, 4)) + '</td><td class="r" data-label="1 día">' + pctc(r.r_1d) + '</td><td class="r" data-label="1 mes">' + pctc(r.r_1m) + '</td><td class="r" data-label="Año">' + pctc(r.r_ytd) + '</td><td class="r" data-label="12 meses">' + pctc(r.r_12m) +
          '</td><td class="r fm-b"><button class="btn ghost" type="button" data-fmfollow="' + esc(r.run) + "|" + esc(r.serie) + '">Seguir</button></td></tr>').join("") + "</tbody></table></div>";
    }
    function bindFollow(scope) {
      scope.querySelectorAll("[data-fmfollow]").forEach((b) => b.addEventListener("click", async () => {
        const [run, serie] = b.dataset.fmfollow.split("|");
        try { await api("POST", "/fondos/mios", { run, serie }); b.textContent = b.classList.contains("icon-btn") ? "✓" : "Siguiendo ✓"; b.disabled = true; loadMyFunds(); } catch (e) { $("#fm-results").innerHTML = box("error-box", e.message); }
      }));
    }
    async function searchFunds() {
      const el = $("#fm-results"); el.innerHTML = '<p class="faint">Buscando…</p>';
      const qs = new URLSearchParams({ q: $("#fm-q").value.trim(), admin: $("#fm-admin").value, tipo: $("#fm-tipo").value });
      try {
        const r = await api("GET", "/fondos/buscar?" + qs.toString());
        if (!r.latest) { el.innerHTML = box("error-box", "Todavía no se cargan los datos de la CMF. Vuelve a intentar en un rato."); return; }
        el.innerHTML = r.items.map((f) =>
          '<div class="fm-fund"><button type="button" class="fm-head" data-fmrun="' + esc(f.run) + '" aria-expanded="false"><div><p class="strong">' + esc(f.name) + '</p><p class="faint small">' + esc(f.admin) + " · " + esc(f.tipo_nombre) + " · " + esc(f.series.length) + (f.series.length === 1 ? " serie" : " series") + " · RUN " + esc(f.run) +
          '</p></div><span class="faint" aria-hidden="true">▾</span></button><div class="fm-body"></div></div>'
        ).join("") || '<p class="empty">No encontré fondos con esa búsqueda. Prueba con otra palabra o solo con el banco.</p>';
        el.querySelectorAll("[data-fmrun]").forEach((b) => b.addEventListener("click", async () => {
          const body = b.nextElementSibling;
          if (b.getAttribute("aria-expanded") === "true") { b.setAttribute("aria-expanded", "false"); body.innerHTML = ""; return; }
          b.setAttribute("aria-expanded", "true"); body.innerHTML = '<p class="faint small">Cargando series…</p>';
          try { const d = await api("GET", "/fondos/fondo/" + encodeURIComponent(b.dataset.fmrun)); body.innerHTML = seriesTable(d.items); bindFollow(body); } catch (e) { body.innerHTML = box("error-box", e.message); }
        }));
        if (r.items.length === 1) el.querySelector("[data-fmrun]").click();
      } catch (e) { el.innerHTML = box("error-box", e.message); }
    }
    async function loadRank(period) {
      document.querySelectorAll("[data-period]").forEach((b) => b.setAttribute("aria-pressed", String(b.dataset.period === period)));
      try {
        const r = await api("GET", "/fondos/ranking?periodo=" + period + ($("#fm-tipo").value ? "&tipo=" + $("#fm-tipo").value : ""));
        $("#fm-rank").innerHTML = r.items.map((f, i) => '<li><span class="faint num fm-rank-n">' + (i + 1) + '</span><div class="grow"><p class="strong">' + esc(f.name) + " · " + esc(f.serie) + '</p><p class="faint small">' + esc(f.admin) + " · " + esc(f.tipo_nombre) + "</p></div>" + pctc(f["r_" + period]) +
          '<button class="icon-btn" type="button" data-fmfollow="' + esc(f.run) + "|" + esc(f.serie) + '" aria-label="Seguir ' + esc(f.name) + " serie " + esc(f.serie) + '" title="Seguir">＋</button></li>').join("") || '<li class="empty">Todavía no hay historia suficiente para este plazo.</li>';
        bindFollow($("#fm-rank"));
      } catch (e) { $("#fm-rank").innerHTML = '<li class="empty">' + esc(e.message) + "</li>"; }
    }
    async function initFunds() {
      if (!$("#fondos")) return;
      try {
        const st = await api("GET", "/fondos/estado");
        $("#fm-admin").innerHTML = '<option value="">Todas</option>' + st.admins.map((a) => '<option value="' + esc(a.name) + '">' + esc(a.name) + " (" + a.funds + ")</option>").join("");
        if (st.latest) $("#fm-sub").textContent = "Valor cuota oficial de la CMF, de todos los bancos y administradoras · al " + fecha(st.latest);
      } catch (e) { /* sin datos todavía */ }
      $("#fm-form").addEventListener("submit", (e) => { e.preventDefault(); searchFunds(); });
      document.querySelectorAll("[data-period]").forEach((b) => b.addEventListener("click", () => loadRank(b.dataset.period)));
      $("#fm-tipo").addEventListener("change", () => { const on = document.querySelector('[data-period][aria-pressed="true"]'); loadRank(on ? on.dataset.period : "12m"); });
      loadMyFunds(); loadRank("12m");
    }
    load(); loadWatch(); initFunds();
  }

  // ---------- Bancos conectados (Fintoc) ----------
  function loadFintoc() {
    if (window.Fintoc) return Promise.resolve(window.Fintoc);
    return new Promise((ok, fail) => {
      const s = document.createElement("script");
      s.src = "https://js.fintoc.com/v1/";
      s.onload = () => (window.Fintoc ? ok(window.Fintoc) : fail(new Error("No se pudo abrir la ventana del banco. Intenta de nuevo.")));
      s.onerror = () => { s.remove(); fail(new Error("No se pudo abrir la ventana del banco. Revisa tu internet o desactiva el bloqueador de anuncios.")); };
      document.head.appendChild(s);
    });
  }
  async function initBanks(reload) {
    const msg = (html) => { $("#b-msg").innerHTML = html; };
    let items = [], max = 3, confirmId = null;
    function form(open) { $("#b-form").hidden = !open; $("#b-open").hidden = open || items.length >= max; if (!open) { $("#b-ok").checked = false; $("#b-go").disabled = true; } }
    function when(iso) {
      if (!iso) return "trayendo tus movimientos…";
      const min = Math.round((Date.now() - new Date(iso).getTime()) / 60000);
      return "actualizado " + (min < 2 ? "recién" : min < 60 ? "hace " + min + " min" : min < 1440 ? "hace " + Math.round(min / 60) + " h" : "el " + fmtDate(iso.slice(0, 10)));
    }
    function draw() {
      $("#b-open").textContent = items.length ? "Conectar otro" : "Conectar banco";
      $("#b-list").innerHTML = items.map((b) => {
        const ok = b.status === "active";
        const acts = confirmId === b.id
          ? '<div class="bank-actions">' + (b.test ? "" : '<button type="button" class="btn ghost" data-boff="' + b.id + '">Desconectar y dejar los gastos</button>') + '<button type="button" class="btn ghost" data-bdel="' + b.id + '">Desconectar y borrar los gastos</button><button type="button" class="btn ghost" data-bno="1">Cancelar</button></div>'
          : '<div class="bank-actions">' + (ok ? '<button type="button" class="btn ghost" data-bsync="' + b.id + '">Actualizar</button>' : '<button type="button" class="btn" data-bre="1">Volver a conectar</button>') + '<button type="button" class="btn ghost" data-bask="' + b.id + '">Desconectar</button></div>';
        return '<li><div class="grow"><p class="strong">' + esc(b.bank) + (b.test ? " (prueba)" : "") + '</p><p class="small ' + (ok ? "faint" : "down") + '">' +
          esc(ok ? when(b.last_sync) + " · " + b.imported + " movimientos" : "El banco pide que vuelvas a conectarte") + "</p></div>" + acts + "</li>";
      }).join("");
      const on = (sel, fn) => document.querySelectorAll("#b-list " + sel).forEach((el) => el.addEventListener("click", () => fn(el)));
      on("[data-bask]", (el) => { confirmId = Number(el.dataset.bask); draw(); });
      on("[data-bno]", () => { confirmId = null; draw(); });
      on("[data-bre]", () => { msg(""); form(true); });
      on("[data-boff]", (el) => off(el, el.dataset.boff, false));
      on("[data-bdel]", (el) => off(el, el.dataset.bdel, true));
      on("[data-bsync]", async (el) => {
        el.disabled = true;
        try { await api("POST", "/bancos/" + el.dataset.bsync + "/actualizar"); msg('<span class="up small">Buscando movimientos nuevos…</span>'); await settle(true); }
        catch (e) { msg(box("error-box", e.message)); el.disabled = false; }
      });
    }
    async function off(el, id, del) {
      el.disabled = true;
      try {
        await api("DELETE", "/bancos/" + id, { delete_data: del });
        confirmId = null; await load(); await reload();
        msg('<span class="up small">' + (del ? "Listo: banco desconectado y sus gastos borrados." : "Listo: banco desconectado. Tus gastos siguen aquí.") + "</span>");
      } catch (e) { msg(box("error-box", e.message)); el.disabled = false; }
    }
    async function load() {
      const r = await api("GET", "/bancos");
      $("#bancos").hidden = false;
      if (!r.enabled) {            // todavía sin acceso a bancos reales
        $("#b-sub").textContent = "Muy pronto vas a poder conectar tu cuenta y tus gastos llegarán solos. Por ahora, sube tus boletas o tu cartola aquí abajo.";
        $("#b-open").hidden = true; $("#b-form").hidden = true;
        return;
      }
      if (r.test) $("#b-sub").textContent = "Modo de prueba: solo lo ves tú y funciona con bancos ficticios";
      $("#b-test").hidden = !r.test;
      items = r.items; max = r.max || 3; draw(); form(false);
    }
    // Fintoc tarda en leer el banco: se va mirando hasta que termine (o casi dos minutos).
    async function settle(refresh) {
      const total = () => items.reduce((n, b) => n + b.imported, 0), before = refresh ? total() : 0;
      const waits = refresh ? [5000, 12000, 25000] : [4000, 8000, 15000, 30000, 45000];
      for (let i = 0; i < waits.length; i++) {
        await new Promise((ok) => setTimeout(ok, waits[i])); await load();
        if (items.some((b) => b.status !== "active") || (refresh ? total() > before : i > 0 && items.every((b) => b.last_sync))) break;
      }
      await reload();
      const n = total() - before;
      if (items.some((b) => b.status !== "active")) msg("");
      else if (!refresh && items.some((b) => !b.last_sync)) msg('<span class="small muted">El banco está demorando. Puedes cerrar esta página: tus movimientos llegarán solos.</span>');
      else if (n > 0) msg('<span class="up small">' + (refresh ? "Movimientos nuevos: " + n + "." : "Listo: tus movimientos ya están aquí. Para ver otros meses, usa las flechas de arriba.") + "</span>");
      else msg('<span class="small muted">No hay movimientos nuevos.</span>');
    }
    $("#b-open").addEventListener("click", () => { msg(""); form(true); });
    $("#b-cancel").addEventListener("click", () => form(false));
    $("#b-ok").addEventListener("change", (e) => { $("#b-go").disabled = !e.target.checked; });
    $("#b-form").addEventListener("submit", async (e) => {
      e.preventDefault();
      const since = $("#b-since").value;
      $("#b-go").disabled = true; msg("");
      const again = () => { $("#b-go").disabled = !$("#b-ok").checked; };
      try {
        const [F, r] = await Promise.all([loadFintoc(), api("POST", "/bancos/conectar", { consent: true })]);
        const widget = F.create({
          publicKey: r.public_key, widgetToken: r.widget_token,
          onSuccess: async (intent) => {
            try {
              const b = await api("POST", "/bancos", { exchange_token: intent.exchangeToken || intent.exchange_token, since: since, consent: true });
              await load();
              msg('<span class="up small">Listo: ' + esc(b.bank) + " quedó conectado. Estamos trayendo tus movimientos.</span>");
              await settle();
            } catch (err) { msg(box("error-box", err.message)); again(); }
          },
          onExit: again,
        });
        widget.open();
      } catch (err) { msg(box("error-box", err.message)); again(); }
    });
    await load();
  }

  // ---------- Gastos ----------
  async function pageGastos() {
    const now = new Date();
    const state = { year: now.getFullYear(), month: now.getMonth() + 1, cat: null, sel: null, items: [], newCat: null, cats: [] };
    const isNow = () => state.year === now.getFullYear() && state.month === now.getMonth() + 1;
    const iso = (d) => d.getFullYear() + "-" + String(d.getMonth() + 1).padStart(2, "0") + "-" + String(d.getDate()).padStart(2, "0");
    async function goMonth(year, month) {
      state.year = year; state.month = month; state.cat = null; state.sel = null;
      drawMonth();
      try { await loadSummary(); await loadList(); } catch (e) { $("#g-stats").innerHTML = box("error-box", e.message); }
    }
    function drawMonth() {
      $("#m-label").textContent = cap(MONTHS[state.month - 1]) + " " + state.year;
      $("#m-next").disabled = isNow();
    }
    $("#m-prev").addEventListener("click", () => (state.month === 1 ? goMonth(state.year - 1, 12) : goMonth(state.year, state.month - 1)));
    $("#m-next").addEventListener("click", () => (state.month === 12 ? goMonth(state.year + 1, 1) : goMonth(state.year, state.month + 1)));
    drawMonth();

    async function loadSummary() {
      const r = await api("GET", "/finanzas/resumen?anio=" + state.year + "&mes=" + state.month);
      const a = r.actual, p = r.anterior, y = r.anio;
      const diff = a.total_gastos - p.total_gastos;
      $("#g-cur-title").textContent = cap(MONTHS[a.month - 1]) + " " + a.year;
      $("#g-ytd-title").textContent = "En lo que va de " + y.year;
      $("#g-th-cur").textContent = cap(MONTHS[a.month - 1]).slice(0, 3);
      $("#g-th-prev").textContent = "Lst Mth";
      $("#g-th-prev").title = cap(MONTHS[p.month - 1]) + " " + p.year;
      $("#g-stats").innerHTML =
        '<section class="card glass stat"><p class="label">Gastado en ' + esc(MONTHS[a.month - 1]) + '</p><p class="value">' + esc(clp(a.total_gastos)) + '</p><p class="sub">' + a.count + " gastos registrados</p></section>" +
        '<section class="card glass stat"><p class="label">Gastado en ' + esc(MONTHS[p.month - 1]) + '</p><p class="value">' + esc(clp(p.total_gastos)) + '</p><p class="sub">Mes anterior</p></section>' +
        '<section class="card glass stat"><p class="label">Diferencia</p><p class="value ' + (diff > 0 ? "down" : "up") + '">' + esc(clp(diff, true)) + '</p><p class="sub">' + (diff > 0 ? "Vas gastando más que el mes pasado" : diff < 0 ? "Vas gastando menos que el mes pasado" : "Igual que el mes pasado") + "</p></section>";
      const toParts = (m) => m.categories.map((c) => ({ name: c.name, value: c.amount, color: catColor(c.name) }));
      donut($("#g-cur"), toParts(a), { money: clp, centerLabel: "Total", selected: state.cat, onPick: pickCat });
      donut($("#g-ytd"), toParts(y), { money: clp, centerLabel: "Total " + y.year });
      // Tabla comparativa: todas las categorías que aparecen en alguno de los dos meses
      const prevBy = {}; p.categories.forEach((c) => { prevBy[c.name] = c.amount; });
      const names = a.categories.map((c) => c.name);
      p.categories.forEach((c) => { if (names.indexOf(c.name) < 0 && c.amount) names.splice(Math.max(names.length - 1, 0), 0, c.name); });
      const curBy = {}; a.categories.forEach((c) => { curBy[c.name] = c.amount; });
      const cell = (d) => (d === 0 ? '<span class="faint">—</span>' : '<span class="' + (d > 0 ? "down" : "up") + '">' + esc(clp(d, true)) + "</span>");
      $("#g-cmp").innerHTML = names.map((n) => {
        const c = curBy[n] || 0, pv = prevBy[n] || 0;
        return '<tr' + (state.cat === n ? ' class="sel"' : "") + '><td><button type="button" class="cmp-cat" data-cmp="' + esc(n) + '"><span class="dot" style="width:10px;height:10px;background:' + catColor(n) + '"></span><span class="cat-name">' + esc(n) + '</span></button></td><td class="r">' + (c ? esc(clp(c)) : '<span class="faint">$0</span>') + '</td><td class="r">' + (pv ? esc(clp(pv)) : '<span class="faint">$0</span>') + '</td><td class="r">' + cell(c - pv) + "</td></tr>";
      }).join("");
      $("#g-cmp-total").innerHTML = '<tr><td class="strong">Total</td><td class="r strong">' + esc(clp(a.total_gastos)) + '</td><td class="r strong">' + esc(clp(p.total_gastos)) + '</td><td class="r strong">' + cell(diff) + "</td></tr>";
      document.querySelectorAll("[data-cmp]").forEach((b) => b.addEventListener("click", () => pickCat(b.dataset.cmp)));
    }
    async function loadList() {
      const q = "/finanzas/movimientos?anio=" + state.year + "&mes=" + state.month + (state.cat ? "&categoria=" + encodeURIComponent(state.cat) : "");
      const r = await api("GET", q);
      state.items = r.items.filter((t) => t.amount < 0);
      $("#g-list-title").textContent = state.cat ? "Gastos en " + state.cat : "Todos los gastos";
      $("#g-list").innerHTML = state.items.map((t) =>
        '<li><button type="button" data-tx="' + t.id + '" aria-pressed="' + (state.sel === t.id) + '"><span class="dot" style="width:10px;height:10px;background:' + (catColor(t.category)) + '"></span><span class="grow"><span class="strong">' + esc(t.description || t.merchant || t.occasion || "Gasto") + '</span><span class="meta">' + esc([t.merchant !== t.description ? t.merchant : "", t.occasion, fmtDate(t.date), state.cat ? "" : t.category, t.from_bank ? "desde tu banco" : ""].filter(Boolean).join(" · ")) + '</span></span><span class="strong">' + esc(clp(-t.amount)) + "</span></button></li>"
      ).join("") || '<li class="empty">No hay gastos ' + (state.cat ? "en esta categoría " : "") + (isNow() ? "este mes" : "en " + MONTHS[state.month - 1]) + ".</li>";
      document.querySelectorAll("[data-tx]").forEach((b) => b.addEventListener("click", () => { state.sel = Number(b.dataset.tx); state.note = ""; renderDetail(); loadListSel(); }));
      renderDetail();
    }
    function loadListSel() { document.querySelectorAll("[data-tx]").forEach((b) => b.setAttribute("aria-pressed", String(Number(b.dataset.tx) === state.sel))); }
    function renderDetail() {
      const t = state.items.find((x) => x.id === state.sel);
      const el = $("#g-detail");
      if (!t) { el.innerHTML = '<div class="empty" style="text-align:center;min-height:300px;display:flex;align-items:center;justify-content:center"><p>Toca un gasto para ver el detalle y cambiarle la categoría.</p></div>'; return; }
      const opts = (state.cats.indexOf(t.category) < 0 ? [t.category].concat(state.cats) : state.cats).map((c) => '<option value="' + esc(c) + '"' + (c === t.category ? " selected" : "") + ">" + esc(c) + "</option>").join("");
      el.innerHTML =
        "<h2>" + esc(t.description || t.merchant || t.occasion || "Gasto") + '</h2><p class="faint small" style="margin:4px 0 16px">' + esc(fmtDate(t.date)) + " · " + esc(clp(-t.amount)) + "</p>" +
        (t.has_receipt || t.from_bank ? '<p class="faint small">' + (t.from_bank ? "Llegó desde tu banco" : "Leído de una boleta") + "</p>" : "") +
        '<dl class="kv"><div><dt>Comercio</dt><dd>' + esc(t.merchant || "—") + "</dd></div><div><dt>Ocasión</dt><dd>" + esc(t.occasion || "—") + "</dd></div></dl>" +
        '<div class="field" style="margin-top:16px"><label for="recat">Categoría</label><select id="recat">' + opts + '</select></div><p class="faint small" style="margin-top:6px">Al cambiarla, la torta se actualiza.</p>' + (state.note ? '<p class="up small" style="margin-top:6px">' + esc(state.note) + "</p>" : "") +
        '<div class="bank-actions" style="margin-top:16px"><button class="btn ghost" type="button" id="ed-tx">Editar</button><button class="btn ghost" type="button" id="del-tx">Borrar gasto</button></div>' +
        '<form id="ed-form" hidden style="margin-top:16px"><div class="form-grid2">' +
        '<div class="field"><label for="e-amt">Monto (CLP)</label><input id="e-amt" type="number" inputmode="numeric" min="1" step="1" required value="' + Math.round(-t.amount) + '"></div>' +
        '<div class="field"><label for="e-date">Fecha</label><input id="e-date" type="date" required max="' + iso(new Date()) + '" value="' + esc(t.date) + '"></div>' +
        '<div class="field"><label for="e-mer">Comercio</label><input id="e-mer" maxlength="200" value="' + esc(t.merchant) + '"></div>' +
        '<div class="field"><label for="e-desc">Descripción</label><input id="e-desc" maxlength="200" value="' + esc(t.description) + '"></div>' +
        '<div class="field"><label for="e-occ">Ocasión (opcional)</label><input id="e-occ" maxlength="200" value="' + esc(t.occasion) + '"></div></div>' +
        '<div class="bank-actions" style="margin-top:12px"><button class="btn" type="submit">Guardar cambios</button></div><div id="ed-msg" style="margin-top:10px"></div></form>';
      $("#ed-tx").addEventListener("click", () => { $("#ed-form").hidden = !$("#ed-form").hidden; });
      $("#ed-form").addEventListener("submit", async (e) => {
        e.preventDefault();
        try {
          await api("PATCH", "/finanzas/movimientos/" + t.id, { amount: $("#e-amt").value, date: $("#e-date").value, merchant: $("#e-mer").value, description: $("#e-desc").value, occasion: $("#e-occ").value });
          state.note = "Cambios guardados."; await loadSummary(); await loadList();
        } catch (err) { $("#ed-msg").innerHTML = box("error-box", err.message); }
      });
      $("#recat").addEventListener("change", async (e) => {
        const r = await api("PATCH", "/finanzas/movimientos/" + t.id, { category: e.target.value });
        state.note = r.also_changed ? "También cambié " + r.also_changed + (r.also_changed === 1 ? " gasto" : " gastos") + " del mismo comercio." : t.from_bank ? "Anotado: los próximos de este comercio llegarán en esta categoría." : "";
        state.cat = e.target.value; await loadSummary(); await loadList();
      });
      $("#del-tx").addEventListener("click", async () => {
        if (!window.confirm("¿Borrar este gasto? No se puede deshacer.")) return;
        await api("DELETE", "/finanzas/movimientos/" + t.id); state.sel = null; await loadSummary(); await loadList();
      });
    }
    async function pickCat(name) { state.cat = name; state.sel = null; await loadSummary(); await loadList(); }
    function renderNewCats() {
      $("#t-cats").innerHTML = state.cats.map((c) => '<button type="button" class="chip" data-c="' + esc(c) + '" aria-pressed="' + (state.newCat === c) + '"><span class="dot" style="width:10px;height:10px;background:' + (catColor(c)) + '"></span>' + esc(c) + "</button>").join("");
      document.querySelectorAll("[data-c]").forEach((b) => b.addEventListener("click", () => { state.newCat = b.dataset.c; renderNewCats(); updateSave(); }));
    }
    function updateSave() { $("#t-save").disabled = !(Number($("#t-amt").value) > 0 && state.newCat); }
    $("#t-amt").addEventListener("input", updateSave);
    let fromReceipt = false, read = [];
    const say = (html) => { $("#tx-msg").innerHTML = html; };
    const DUP = "Ojo: ya llegó desde tu banco un gasto por el mismo monto en esos días. Si es el mismo, borra uno de los dos.";
    function openForm(it) {
      it = it || {}; fromReceipt = !!it.receipt;
      $("#r-multi").hidden = true; $("#tx-form").hidden = false; $("#t-date").max = iso(new Date());
      $("#t-amt").value = it.amount || ""; $("#t-date").value = it.date || iso(new Date());
      $("#t-mer").value = it.merchant || ""; $("#t-desc").value = it.description || ""; $("#t-occ").value = "";
      state.newCat = state.cats.indexOf(it.category) >= 0 ? it.category : null;
      renderNewCats(); updateSave();
    }
    function closeForms() { $("#tx-form").hidden = true; $("#r-multi").hidden = true; read = []; fromReceipt = false; }
    async function saved(msg, dup, date) {
      closeForms();
      say(box("ok-box", msg) + (dup ? box("error-box", DUP) : ""));
      if (date) { const [y, m] = date.split("-").map(Number); state.year = y; state.month = m; }
      state.cat = null; state.sel = null; drawMonth(); await loadSummary(); await loadList();
    }
    $("#r-hand").addEventListener("click", () => { say(""); openForm(); $("#t-amt").focus(); });
    $("#t-cancel").addEventListener("click", () => { say(""); closeForms(); });
    $("#r-cancel").addEventListener("click", () => { say(""); closeForms(); });
    $("#tx-form").addEventListener("submit", async (e) => {
      e.preventDefault();
      const cat = state.newCat, date = $("#t-date").value;
      $("#t-save").disabled = true;
      try {
        const r = await api("POST", "/finanzas/movimientos", { tipo: "gasto", amount: $("#t-amt").value, category: cat, date: date, merchant: $("#t-mer").value, occasion: $("#t-occ").value, description: $("#t-desc").value, from_receipt: fromReceipt });
        await saved("Listo: el gasto quedó en " + cat + ".", r.maybe_duplicate, date);
      } catch (err) { say(box("error-box", err.message)); updateSave(); }
    });
    // Foto → se achica en el celular (pesa menos y llega más rápido) → se lee → el usuario revisa y guarda.
    const LIMIT = 1400000;
    const toB64 = (blob) => new Promise((ok, fail) => { const f = new FileReader(); f.onload = () => ok(String(f.result).split(",")[1]); f.onerror = () => fail(new Error("No pudimos abrir el archivo.")); f.readAsDataURL(blob); });
    async function shrink(file) {
      if (file.type === "application/pdf") {
        if (file.size > LIMIT) throw new Error("El PDF es muy pesado. Mándaselo al bot por WhatsApp, que acepta archivos más grandes.");
        return file;
      }
      const url = URL.createObjectURL(file);
      try {
        const img = new Image();
        await new Promise((ok, fail) => { img.onload = ok; img.onerror = () => fail(new Error("No pudimos abrir la foto. Intenta con una en JPG o PNG.")); img.src = url; });
        for (const [side, q] of [[1800, 0.85], [1500, 0.75], [1200, 0.6]]) {
          const k = Math.min(1, side / Math.max(img.naturalWidth, img.naturalHeight));
          const c = document.createElement("canvas");
          c.width = Math.max(1, Math.round(img.naturalWidth * k)); c.height = Math.max(1, Math.round(img.naturalHeight * k));
          const x = c.getContext("2d"); x.fillStyle = "#fff"; x.fillRect(0, 0, c.width, c.height); x.drawImage(img, 0, 0, c.width, c.height);
          const blob = await new Promise((ok) => c.toBlob(ok, "image/jpeg", q));
          if (blob && blob.size <= LIMIT) return blob;
        }
        throw new Error("La foto es muy pesada. Intenta con otra.");
      } finally { URL.revokeObjectURL(url); }
    }
    function drawRead() {
      $("#r-list").innerHTML = read.map((it, n) =>
        '<li><input type="checkbox" data-rk="' + n + '" id="rk' + n + '"' + (it.amount ? " checked" : " disabled") + '><label class="grow" for="rk' + n + '"><span class="strong">' + esc(it.merchant || it.description || "Gasto") + " · " + esc(it.amount ? clp(it.amount) : it.original) + '</span><br><span class="faint small">' + esc(fmtDate(it.date)) + (it.amount ? "" : " · no está en pesos: anótalo a mano") + '</span></label><div class="field"><select data-rc="' + n + '" aria-label="Categoría">' +
        state.cats.map((c) => '<option value="' + esc(c) + '"' + (c === it.category ? " selected" : "") + ">" + esc(c) + "</option>").join("") + "</select></div></li>").join("");
      document.querySelectorAll("[data-rk]").forEach((b) => b.addEventListener("change", countRead));
      countRead();
    }
    const picked = () => read.filter((it, n) => { const b = document.querySelector('[data-rk="' + n + '"]'); return b && b.checked; });
    function countRead() { const n = picked().length; $("#r-save").disabled = !n; $("#r-save").textContent = "Guardar " + n + (n === 1 ? " gasto" : " gastos"); }
    $("#r-multi").addEventListener("submit", async (e) => {
      e.preventDefault();
      document.querySelectorAll("[data-rc]").forEach((s) => { read[Number(s.dataset.rc)].category = s.value; });
      const items = picked();
      $("#r-save").disabled = true;
      try {
        const r = await api("POST", "/finanzas/movimientos/lote", { items: items.map((it) => ({ tipo: "gasto", amount: it.amount, category: it.category, date: it.date, merchant: it.merchant, description: it.description, from_receipt: true })) });
        await saved("Listo: guardamos " + r.saved + (r.saved === 1 ? " gasto." : " gastos."), r.maybe_duplicate, items.map((it) => it.date).sort().pop());
      } catch (err) { say(box("error-box", err.message)); countRead(); }
    });
    $("#r-file").addEventListener("change", async (e) => {
      const file = e.target.files[0]; e.target.value = "";
      if (!file) return;
      const btn = document.querySelector(".file-btn");
      closeForms(); btn.classList.add("busy"); say('<p class="muted">Leyendo la boleta… puede tardar unos segundos.</p>');
      try {
        const r = await api("POST", "/finanzas/boleta", { data: await toB64(await shrink(file)) });
        if (r.items.length === 1) {
          const it = r.items[0];
          openForm(Object.assign({ receipt: true }, it));
          say(it.amount ? box("ok-box", "Leímos la boleta. Revisa que esté bien y guárdala.")
                        : box("error-box", "La boleta está en otra moneda (" + it.original + "). Escribe cuánto fue en pesos."));
        } else {
          read = r.items; $("#r-multi").hidden = false; drawRead();
          say(box("ok-box", "Encontramos " + r.items.length + " gastos. Desmarca los que no quieras guardar."));
        }
      } catch (err) { say(box("error-box", err.message)); }
      finally { btn.classList.remove("busy"); }
    });
    $("#g-all").addEventListener("click", () => { state.cat = null; state.sel = null; loadSummary(); loadList(); });
    // Mis categorías: activar/sacar las por defecto, agregar y sacar las propias
    function applyCats(r) {
      state.cats = r.categories;
      if (state.newCat && state.cats.indexOf(state.newCat) < 0) state.newCat = null;
      renderNewCats(); updateSave();
      $("#c-list").innerHTML = r.all.map((c) => {
        if (c.fixed) return '<span class="chip cat-fixed" title="Siempre disponible"><span class="dot" style="width:10px;height:10px;background:' + catColor(c.name) + '"></span>' + esc(c.name) + "</span>";
        const label = (c.active ? "Sacar " : "Usar ") + c.name;
        return '<button type="button" class="chip cat-toggle" data-cat="' + esc(c.name) + '" data-on="' + c.active + '" aria-pressed="' + c.active + '" aria-label="' + esc(label) + '"><span class="dot" style="width:10px;height:10px;background:' + catColor(c.name) + '"></span>' + esc(c.name) + '<span class="cat-x" aria-hidden="true">' + (c.active ? (c.default ? "✓" : "✕") : "+") + "</span></button>";
      }).join("");
      document.querySelectorAll("[data-cat]").forEach((b) => b.addEventListener("click", async () => {
        const on = b.dataset.on === "true";
        try { applyCats(await api("PUT", "/finanzas/categorias", { name: b.dataset.cat, active: !on })); $("#c-msg").innerHTML = ""; await loadSummary(); }
        catch (e) { $("#c-msg").innerHTML = box("error-box", e.message); }
      }));
    }
    $("#c-form").addEventListener("submit", async (e) => {
      e.preventDefault();
      try {
        const r = await api("POST", "/finanzas/categorias", { name: $("#c-name").value });
        applyCats(r); $("#c-name").value = "";
        $("#c-msg").innerHTML = '<span class="up small">Listo: ' + esc(r.added) + " ya aparece para registrar gastos.</span>";
        await loadSummary();
      } catch (err) { $("#c-msg").innerHTML = box("error-box", err.message); }
    });
    try {
      applyCats(await api("GET", "/finanzas/categorias"));
      await loadSummary(); await loadList();
    } catch (e) { $("#g-stats").innerHTML = box("error-box", e.message); }
    try { await initBanks(async () => { await loadSummary(); await loadList(); }); } catch (e) { /* sin bancos: el resto de la pestaña sigue igual */ }
  }
  const cap = (s) => s.charAt(0).toUpperCase() + s.slice(1);
  function fmtDate(iso) { if (!iso) return ""; const [y, m, d] = iso.split("-").map(Number); return d + " " + MONTHS[m - 1].slice(0, 3); void y; }

  // ---------- Ajustes ----------
  async function pageAjustes() {
    const KEYS = ["humor", "sarcasmo", "frecuencia_chistes", "nivel_conversador", "emojis"];
    const st = {};
    function preview() {
      const en = window.FinmateI18n && window.FinmateI18n.get() === "en";
      let base = en ? "Your portfolio is worth USD 14,773 and you're up 14% on what you invested." : "Tu portafolio vale USD 14.773 y vas ganando 14% sobre lo invertido.";
      if (st.tono === "profesional") base = en ? "Your portfolio is valued at USD 14,773, with a cumulative gain of 14.3% over cost." : "Su portafolio se valoriza en USD 14.773, con una ganancia acumulada de 14,3% sobre el costo.";
      if (st.tono === "amigo") base = en ? "Your portfolio is doing well: it's worth USD 14,773 and you're up 14% since you started." : "Tu portafolio anda bien: vale USD 14.773 y vas arriba un 14% desde que empezaste.";
      let extra = "";
      if (st.humor >= 7 && st.frecuencia_chistes >= 5) extra = en ? " If it keeps this up, coffee's on me." : " Si sigue así, te invito yo el café.";
      else if (st.sarcasmo >= 7) extra = en ? " Not bad for someone who checks the app every five minutes." : " Nada mal para alguien que revisa la app cada cinco minutos.";
      if (st.nivel_conversador >= 7) extra += en ? " Want me to tell you what moved the most today?" : " ¿Quieres que te cuente qué movió más hoy?";
      if (st.nivel_conversador <= 2) base = base.split(/[,:]/)[0] + ".";
      const em = st.emojis == null ? 4 : st.emojis;       // 1-2 sin emojis · 5-7 algunos · 8-10 muchos
      if (em >= 8) base = "📈 " + base + " 🙌";
      else if (em >= 5) base = "📈 " + base;
      if (em <= 2) extra = extra.replace(/[\u{1F000}-\u{1FAFF}\u{2600}-\u{27BF}]/gu, "");
      $("#p-preview").textContent = base + extra;
    }
    document.addEventListener("finmate:lang", () => { if (st.tono) preview(); });
    function paintTono() { document.querySelectorAll("[data-tono]").forEach((b) => b.setAttribute("aria-pressed", String(b.dataset.tono === st.tono))); }
    try {
      const p = await api("GET", "/personalidad");
      Object.assign(st, p);
      KEYS.forEach((k) => { const el = $("#p-" + k); if (p[k] == null) p[k] = k === "emojis" ? 4 : 5; st[k] = p[k]; el.value = p[k]; $("#v-" + k).textContent = p[k] + "/10"; el.addEventListener("input", () => { st[k] = Number(el.value); $("#v-" + k).textContent = el.value + "/10"; preview(); }); });
      paintTono(); preview();
    } catch (e) { $("#p-msg").innerHTML = box("error-box", e.message); }
    document.querySelectorAll("[data-tono]").forEach((b) => b.addEventListener("click", () => { st.tono = b.dataset.tono; paintTono(); preview(); }));
    $("#p-form").addEventListener("submit", async (e) => {
      e.preventDefault();
      const body = { tono: st.tono }; KEYS.forEach((k) => { body[k] = Number(st[k]); });
      try { await api("PUT", "/personalidad", body); $("#p-msg").innerHTML = '<span class="up small">Guardado. El bot ya te habla así.</span>'; } catch (err) { $("#p-msg").innerHTML = box("error-box", err.message); }
    });

    let catalog = [];
    function renderFollows(s) {
      $("#s-temas").innerHTML = s.temas.map((t) => '<span class="tag-x">' + esc(t.valor) + ' <span class="faint small">' + esc(t.tipo) + '</span><button type="button" data-unf="' + esc(t.tipo) + "|" + esc(t.valor) + '" aria-label="Dejar de seguir ' + esc(t.valor) + '">✕</button></span>').join("") || '<span class="faint small">Ninguno</span>';
      $("#s-inds").innerHTML = s.indicadores.map((i) => '<span class="tag-x">' + esc(i.name) + '<button type="button" data-unf="indicador|' + esc(i.code) + '" aria-label="Dejar de seguir ' + esc(i.name) + '">✕</button></span>').join("") || '<span class="faint small">Ninguno</span>';
      document.querySelectorAll("[data-unf]").forEach((b) => b.addEventListener("click", async () => {
        const [tipo, ...rest] = b.dataset.unf.split("|");
        try { renderFollows(await api("DELETE", "/seguimientos", { tipo: tipo, valor: rest.join("|") })); } catch (e) { $("#s-msg").innerHTML = box("error-box", e.message); }
      }));
    }
    function renderValueField() {
      const wrap = $("#s-valor-wrap");
      if ($("#s-tipo").value === "indicador") {
        wrap.innerHTML = '<label for="s-valor">Qué seguir</label><select id="s-valor">' + catalog.map((c) => '<option value="' + esc(c.code) + '">' + esc(c.name) + "</option>").join("") + "</select>";
      } else {
        wrap.innerHTML = '<label for="s-valor">Qué seguir</label><input id="s-valor" maxlength="200" required placeholder="Ej: bancos regionales">';
      }
    }
    try {
      const s = await api("GET", "/seguimientos"); catalog = s.catalogo; renderFollows(s); renderValueField();
    } catch (e) { $("#s-msg").innerHTML = box("error-box", e.message); }
    $("#s-tipo").addEventListener("change", renderValueField);
    $("#s-form").addEventListener("submit", async (e) => {
      e.preventDefault();
      try { renderFollows(await api("POST", "/seguimientos", { tipo: $("#s-tipo").value, valor: $("#s-valor").value })); $("#s-msg").innerHTML = ""; if ($("#s-valor").tagName === "INPUT") $("#s-valor").value = ""; } catch (err) { $("#s-msg").innerHTML = box("error-box", err.message); }
    });

    try {
      const a = await api("GET", "/avisos");
      $("#a-thr").value = a.watchlist_threshold_pct; $("#a-weekly").checked = a.weekly_summary_enabled;
      if ($("#a-spw")) { $("#a-spw").checked = a.spend_weekly_enabled !== false; $("#a-spm").checked = a.spend_monthly_enabled !== false; }
      if ($("#a-news")) $("#a-news").value = a.news_max_per_day;
      if ($("#a-earn")) $("#a-earn").value = a.earnings_alerts || "mine";
      if ($("#a-macro")) $("#a-macro").checked = !!a.macro_alerts;
      if ($("#a-mnews")) $("#a-mnews").checked = !!a.market_news_alerts;
      if ($("#w-form")) {
        $("#w-on").checked = a.workday_enabled !== false;
        $("#w-start").value = a.workday_start || "08:30"; $("#w-end").value = a.workday_end || "18:30";
        $("#w-weekends").checked = !!a.workday_weekends;
        const sync = () => document.querySelectorAll("#w-form .w-row").forEach((r) => { r.style.opacity = $("#w-on").checked ? "" : ".45"; });
        $("#w-on").addEventListener("change", sync); sync();
      }
    } catch (e) { $("#a-msg").innerHTML = box("error-box", e.message); }
    if ($("#w-form")) $("#w-form").addEventListener("submit", async (e) => {
      e.preventDefault();
      const body = { workday_enabled: $("#w-on").checked, workday_start: $("#w-start").value, workday_end: $("#w-end").value,
                     workday_weekends: $("#w-weekends").checked };
      try {
        await api("PUT", "/avisos", body);
        $("#w-msg").innerHTML = '<span class="up small">' + (body.workday_enabled
          ? "Jornada guardada: de " + body.workday_start + " a " + body.workday_end + "." : "Jornada desactivada.") + "</span>";
      } catch (err) { $("#w-msg").innerHTML = box("error-box", err.message); }
    });
    // Tus noticias: dónde se ve cada nivel y lo aprendido por tema
    if ($("#n-form")) {
      const STATUS = { aprendiendo: "Aprendiendo", estable: "Aprendido", fijado: "Fijado por ti", descartado: "Ya no te lo muestro" };
      const GROUP = { sym: "Empresa", tema: "Tema", tipo: "Tipo" };
      function renderNews(d) {
        $("#n-l3").value = d.display.level3; $("#n-l2").value = d.display.level2; $("#n-l1").value = d.display.level1;
        $("#n-prof").innerHTML = d.profile.map((r) => {
          const bar = Math.max(0, Math.min(100, ((r.score - 1) / 2) * 100));
          const sel = '<select data-nkey="' + esc(r.key) + '" aria-label="Nivel de ' + esc(r.label) + '">' +
            '<option value="auto"' + (r.manual ? "" : " selected") + ">Automático</option>" +
            [3, 2, 1].map((n) => '<option value="' + n + '"' + (r.manual === n ? " selected" : "") + ">Fijar en " + n + "</option>").join("") + "</select>";
          return '<li><span class="lvl lvl-' + r.level + '" aria-label="Nivel ' + r.level + '">' + r.level + "</span>" +
            '<div class="grow"><p class="strong">' + esc(r.label) + '</p><p class="faint small">' + esc(GROUP[r.group] || "") + " · " +
            esc(STATUS[r.status] || r.status) + " · " + r.ratings + (r.ratings === 1 ? " nota" : " notas") + "</p></div>" +
            '<span class="n-bar" aria-hidden="true"><span style="width:' + bar.toFixed(0) + '%"></span></span>' +
            '<div class="field" style="flex:0 0 150px">' + sel + "</div></li>";
        }).join("") || '<li><p class="faint small">Todavía no calificas noticias. Por ahora te llegan como siempre.</p></li>';
        $("#n-topic").innerHTML = d.topics.map((t) => '<option value="' + esc(t.key) + '">' + esc(t.label) + "</option>").join("");
        document.querySelectorAll("[data-nkey]").forEach((el) => el.addEventListener("change", async () => {
          const level = el.value === "auto" ? null : Number(el.value);
          try { renderNews(await api("PUT", "/noticias/perfil", { key: el.dataset.nkey, level: level })); $("#n-add-msg").innerHTML = ""; }
          catch (err) { $("#n-add-msg").innerHTML = box("error-box", err.message); }
        }));
      }
      try { renderNews(await api("GET", "/noticias/perfil")); } catch (e) { $("#n-msg").innerHTML = box("error-box", e.message); }
      $("#n-form").addEventListener("submit", async (e) => {
        e.preventDefault();
        try {
          renderNews(await api("PUT", "/noticias/display", { level3: $("#n-l3").value, level2: $("#n-l2").value, level1: $("#n-l1").value }));
          $("#n-msg").innerHTML = '<span class="up small">Guardado.</span>';
        } catch (err) { $("#n-msg").innerHTML = box("error-box", err.message); }
      });
      $("#n-add").addEventListener("submit", async (e) => {
        e.preventDefault();
        try {
          renderNews(await api("PUT", "/noticias/perfil", { key: $("#n-topic").value, level: Number($("#n-lvl").value) }));
          $("#n-add-msg").innerHTML = '<span class="up small">Listo, quedó fijado.</span>';
        } catch (err) { $("#n-add-msg").innerHTML = box("error-box", err.message); }
      });
    }
    $("#a-form").addEventListener("submit", async (e) => {
      e.preventDefault();
      const body = { watchlist_threshold_pct: $("#a-thr").value, weekly_summary_enabled: $("#a-weekly").checked };
      if ($("#a-news")) body.news_max_per_day = parseInt($("#a-news").value || "0", 10);
      if ($("#a-earn")) body.earnings_alerts = $("#a-earn").value;
      if ($("#a-macro")) body.macro_alerts = $("#a-macro").checked;
      if ($("#a-mnews")) body.market_news_alerts = $("#a-mnews").checked;
      if ($("#a-spw")) { body.spend_weekly_enabled = $("#a-spw").checked; body.spend_monthly_enabled = $("#a-spm").checked; }
      try { await api("PUT", "/avisos", body); $("#a-msg").innerHTML = '<span class="up small">Avisos guardados.</span>'; } catch (err) { $("#a-msg").innerHTML = box("error-box", err.message); }
    });
  }

  // ---------- Acceso: código por WhatsApp (o modo desarrollo) ----------
  function pageAcceso() {
    const dev = $("#dev-login");
    if (dev) {
      dev.addEventListener("submit", async (e) => {
        e.preventDefault();
        try { await api("POST", "/auth/dev-login", { phone: $("#phone").value }); location.href = "/panel/"; } catch (err) { $("#login-msg").innerHTML = box("error-box", err.message); }
      });
      return;
    }
    const req = $("#code-request"), ver = $("#code-verify"), msg = $("#login-msg");
    if (!req) return;
    req.addEventListener("submit", async (e) => {
      e.preventDefault();
      msg.innerHTML = "";
      const btn = req.querySelector("button"); btn.disabled = true;
      try {
        await api("POST", "/auth/request-code", { phone: $("#phone").value });
        req.style.display = "none"; ver.style.display = "flex";
        msg.innerHTML = '<span class="up small">Si ese número tiene acceso a Finmate, te llegará un código por WhatsApp. ¿No llega en un minuto? Escríbele "panel" a Finmate y te manda un link para entrar.</span>';
        $("#code").focus();
      } catch (err) { msg.innerHTML = box("error-box", err.message); }
      btn.disabled = false;
    });
    ver.addEventListener("submit", async (e) => {
      e.preventDefault();
      try { await api("POST", "/auth/verify-code", { phone: $("#phone").value, code: $("#code").value }); location.href = "/panel/"; }
      catch (err) { msg.innerHTML = box("error-box", err.message); }
    });
    $("#code-back").addEventListener("click", () => { ver.style.display = "none"; req.style.display = "flex"; msg.innerHTML = ""; });
  }


  // ---------- celular: pestañas abajo y deslizar entre pestañas ----------
  // Las 5 pestañas están en la misma página, lado a lado (base.html). Al
  // arrastrar, el riel sigue al dedo y la pestaña vecina ya se ve; al soltar,
  // termina de deslizarse sin recargar nada (como Instagram). La URL se
  // actualiza con history.pushState, así "atrás" y recargar siguen funcionando.
  function initTabs(modules) {
    const rail = $(".rail"); const track = document.getElementById("track"); const main = document.getElementById("main");
    if (!rail || !track || !main) return;
    const links = Array.from(rail.querySelectorAll("a"));
    const panes = Array.from(track.querySelectorAll(".pane"));
    const names = panes.map((p) => p.dataset.pane);
    const pill = rail.querySelector(".tab-pill");
    const mq = window.matchMedia("(max-width: 760px)");
    const calm = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    const EASE = "cubic-bezier(.22,.8,.24,1)";
    let idx = names.indexOf(document.body.dataset.page);
    if (idx < 0) return;
    let moveToken = 0;
    // estado del gesto con el dedo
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
      if (!pill || !mq.matches) return;
      const cur = links[idx]; const n = links[idx + (frac > 0 ? 1 : -1)];
      let left = cur.offsetLeft, w = cur.offsetWidth;
      if (n && frac) { const f = Math.min(Math.abs(frac), 1); left += (n.offsetLeft - cur.offsetLeft) * f; w += (n.offsetWidth - cur.offsetWidth) * f; }
      pill.style.transition = ms === 0 ? "none" : "";
      pill.style.transform = "translateX(" + left + "px)"; pill.style.width = w + "px";
      const near = n && Math.abs(frac) > 0.5 ? n : cur;
      links.forEach((a) => a.classList.toggle("lit", a === near));
    }
    // Las pestañas vecinas se alinean con lo que el usuario está viendo
    // (si bajó en la página, la vecina se muestra desde arriba igual).
    // Al soltar (on=false) se limpian TODAS, incluida la que quedó activa: antes
    // la nueva pestaña conservaba el desplazamiento y aparecía un espacio en
    // blanco bajo el encabezado (o la pantalla entera en blanco).
    function alignNeighbors(on) {
      const y = on ? window.scrollY : 0;
      panes.forEach((p, i) => { p.style.transform = y && i !== idx ? "translateY(" + y + "px)" : ""; });
    }
    function markActive() {
      panes.forEach((p, i) => {
        const on = i === idx;
        p.classList.toggle("active", on);
        if (on) { p.removeAttribute("aria-hidden"); p.inert = false; } else { p.setAttribute("aria-hidden", "true"); p.inert = true; }
      });
      links.forEach((a, i) => { if (i === idx) a.setAttribute("aria-current", "page"); else a.removeAttribute("aria-current"); });
      document.body.dataset.page = names[idx];
      document.title = "Finmate — " + (links[idx].getAttribute("title") || "");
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
        if (token !== moveToken) return;   // otro cambio de pestaña empezó después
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
      // Precarga los datos de las vecinas para que se vean al deslizar
      setTimeout(() => { startPane(idx - 1); startPane(idx + 1); }, ms + 150);
    }

    function layout() {
      if (mq.matches) { setTrack(-idx * width(), 0); placePill(0, 0); }
      else { track.style.transform = ""; track.style.transition = ""; }
    }
    markActive(); layout();
    window.addEventListener("resize", layout);
    // Volver a la app (cambiar de app o de pestaña del navegador): se deja todo
    // en su lugar por si quedó un gesto o una animación a medias. Si estuvo
    // más de 10 minutos en segundo plano, se recarga para traer datos frescos.
    let hiddenAt = 0;
    function recover() {
      on = false; lock = null; dx = 0; moveToken++;
      rail.classList.remove("dragging");
      alignNeighbors(false); markActive(); layout();
      track.style.transition = "none";
    }
    document.addEventListener("visibilitychange", () => {
      if (document.hidden) { hiddenAt = Date.now(); recover(); return; }
      if (hiddenAt && Date.now() - hiddenAt > 10 * 60 * 1000) { location.reload(); return; }
      recover();
    });
    window.addEventListener("pageshow", (e) => { if (e.persisted) location.reload(); });
    mq.addEventListener ? mq.addEventListener("change", layout) : mq.addListener(layout);
    window.addEventListener("popstate", () => {
      const i = links.findIndex((a) => a.href === location.href || a.pathname === location.pathname);
      if (i >= 0 && mq.matches) goTo(i, { push: false }); else if (i >= 0) location.reload();
    });
    // Precarga las vecinas apenas termina de cargar la pestaña actual
    setTimeout(() => { if (mq.matches) { startPane(idx - 1); startPane(idx + 1); } }, 600);

    // Tocar una pestaña desliza sin recargar (en computador navega normal)
    links.forEach((a, i) => a.addEventListener("click", (e) => {
      if (!mq.matches || e.metaKey || e.ctrlKey) return;
      e.preventDefault();
      goTo(i, { ms: Math.min(260 + 60 * Math.abs(i - idx), 420) });
    }));

    // Arrastrar con el dedo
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
      vx = 0.8 * ((x - lastX) / Math.max(now - lastT, 1)) + 0.2 * vx;  // px/ms suavizado
      lastX = x; lastT = now;
      const atEdge = (mx > 0 && idx === 0) || (mx < 0 && idx === panes.length - 1);
      dx = atEdge ? mx / 3 : mx;   // resistencia en los extremos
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
      // La duración sigue la velocidad del dedo: un gesto rápido termina rápido
      const remaining = Math.abs(-target * w - (-idx * w + dx));
      const ms = Math.round(Math.max(160, Math.min(340, flick ? remaining / Math.abs(vx) : remaining * 0.9)));
      if (target !== idx) goTo(target, { ms: ms });
      else { setTrack(-idx * w, ms); placePill(0); setTimeout(() => alignNeighbors(false), ms + 20); }
    }
    main.addEventListener("touchend", end);
    main.addEventListener("touchcancel", end);
  }

  // ---------- celular: la barra de abajo se esconde al bajar y vuelve al subir ----------
  function initAutoHideRail() {
    const rail = $(".rail"); if (!rail) return;
    const mq = window.matchMedia("(max-width: 760px)");
    let lastY = window.scrollY, acc = 0, ticking = false;
    function update() {
      ticking = false;
      const y = Math.max(window.scrollY, 0);
      const dy = y - lastY; lastY = y;
      if (!mq.matches) { rail.classList.remove("rail-hidden"); return; }
      // cerca del inicio o del final de la página, siempre visible
      const nearBottom = window.innerHeight + y >= document.documentElement.scrollHeight - 40;
      if (y < 60 || nearBottom) { acc = 0; rail.classList.remove("rail-hidden"); return; }
      acc = (acc > 0) === (dy > 0) ? acc + dy : dy;   // suma solo en la misma dirección
      if (acc > 24) rail.classList.add("rail-hidden");
      else if (acc < -12) rail.classList.remove("rail-hidden");
    }
    window.addEventListener("scroll", () => { if (!ticking) { ticking = true; requestAnimationFrame(update); } }, { passive: true });
    // Al cambiar de pestaña o tocar un campo, la barra vuelve
    document.addEventListener("finmate:pane", () => { acc = 0; lastY = window.scrollY; rail.classList.remove("rail-hidden"); });
  }

  // ---------- celular: evitar el zoom accidental ----------
  // iOS ignora user-scalable=no en Safari, así que también se bloquea el
  // gesto de pellizcar y el doble toque (además, los campos usan 16px para
  // que iOS no haga zoom al tocarlos; ver panel.css).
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

  // ---------- feedback ----------
  function pageFeedback() {
    const st = { tipo: null, rating: null };
    const text = $("#fb-text"), send = $("#fb-send"), out = $("#fb-out");
    function refresh() {
      $("#fb-count").textContent = text.value.length + "/2000";
      send.disabled = !(st.tipo && text.value.trim().length >= 5);
    }
    function group(sel, key, attr) {
      document.querySelectorAll(sel + " [data-" + attr + "]").forEach((b) => b.addEventListener("click", () => {
        const v = b.dataset[attr]; st[key] = st[key] === v && key === "rating" ? null : v;
        document.querySelectorAll(sel + " [data-" + attr + "]").forEach((x) => x.setAttribute("aria-pressed", String(x.dataset[attr] === st[key])));
        refresh();
      }));
    }
    group("#fb-tipo", "tipo", "tipo"); group("#fb-rating", "rating", "rating");
    text.addEventListener("input", refresh); refresh();
    $("#fb-form").addEventListener("submit", async (e) => {
      e.preventDefault(); if (send.disabled) return;
      send.disabled = true; out.innerHTML = '<span class="faint small">Enviando…</span>';
      try {
        await api("POST", "/feedback", { tipo: st.tipo, rating: st.rating ? Number(st.rating) : null, message: text.value.trim(), contact: $("#fb-contact").checked });
        out.innerHTML = '<span class="up small">¡Gracias! Tu mensaje ya le llegó al equipo de Finmate.</span>';
        text.value = ""; st.tipo = null; st.rating = null; $("#fb-contact").checked = false;
        document.querySelectorAll("#fb-form [aria-pressed]").forEach((x) => x.setAttribute("aria-pressed", "false"));
        refresh();
      } catch (err) { out.innerHTML = box("error-box", err.message); refresh(); }
    });
  }

  const page = document.body.dataset.page;
  const MODULES = { resumen: pageResumen, inversiones: pageInversiones, gastos: pageGastos, ajustes: pageAjustes, feedback: pageFeedback };
  preventZoom();
  if (page === "acceso") pageAcceso();
  else { initShell(); initLang(); (MODULES[page] || function () {})(); initTabs(MODULES); initAutoHideRail(); }
})();
