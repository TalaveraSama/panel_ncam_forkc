/* ============================================================
   NCam Panel — SPA (sin build): router hash + polling por vista
   ============================================================ */
"use strict";

/* ------------------------------------------------ utilidades */

const $ = (sel, el = document) => el.querySelector(sel);

function esc(value) {
  return String(value ?? "").replace(/[&<>"']/g, (c) =>
    ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c])
  );
}

/** CAID/provid/srvid -> hex de 4/6 dígitos. */
function hx(n, w = 4) {
  if (n === null || n === undefined || n === "") return "—";
  const num = Number(n);
  if (Number.isNaN(num)) return esc(String(n));
  return num.toString(16).toUpperCase().padStart(w, "0");
}

/** Número con separadores es-ES. */
function nf(n) {
  if (n === null || n === undefined || n === "") return "—";
  const num = Number(n);
  return Number.isNaN(num) ? esc(String(n)) : num.toLocaleString("es");
}

function pct(part, whole) {
  const p = Number(part);
  const w = Number(whole);
  if (!w || Number.isNaN(p) || Number.isNaN(w)) return "—";
  return `${((p / w) * 100).toFixed(1)} %`;
}

const TYPE_LABEL = { c: "Usuario", m: "Monitor", p: "Proxy", r: "Lector", h: "HTTP" };
const typeLabel = (t) => TYPE_LABEL[t] || t || "—";

function statusPill(s) {
  const t = String(s || "").toUpperCase();
  let cls = "neutral";
  if (/(CARDOK|CONNECTED|ONLINE|ACTIVE|^OK|^ENABLED|ONL W|ONL NO)/.test(t)) cls = "ok";
  else if (/(ERROR|FAIL|EXPIRED|READER DEVICE)/.test(t)) cls = "err";
  else if (/(^OFF|DISABLED|NEEDINIT|UNKNOWN|STOPPED|NO CARD)/.test(t)) cls = "warn";
  else if (/(HTTP|NEWCCAMD)/.test(t)) cls = "info";
  return `<span class="pill ${cls}"><i class="dot"></i>${esc(s || "—")}</span>`;
}

function caidChip(caid, name) {
  if (caid === null || caid === undefined || caid === "") return "";
  const label = name || "";
  return `<span class="chip" title="${esc(label)}">${hx(caid)}${label ? ` <b>${esc(label)}</b>` : ""}</span>`;
}

function portChip(port) {
  return `<span class="chip port" title="Puerto ${esc(port)}">:${esc(port)}</span>`;
}

function card(title, body, headExtra = "", bodyClass = "") {
  return `<div class="card">
    <div class="card-head"><h2>${title}</h2>${headExtra}</div>
    <div class="card-body ${bodyClass}">${body}</div>
  </div>`;
}

function emptyState(icon, title, msg, btnHtml = "") {
  return `<div class="empty">
    <div class="empty-icon">${icon}</div>
    <h3>${title}</h3><p>${msg}</p>${btnHtml}
  </div>`;
}

function renderError(err) {
  const suggestDemo = currentServer !== "demo"
    ? `<button class="btn" id="use-demo">Usar datos demo</button>` : "";
  $("#view").innerHTML = emptyState(
    "⚠",
    "No se pudo cargar",
    esc(err && err.message ? err.message : String(err)),
    `<button class="btn" id="retry">Reintentar</button>${suggestDemo}`
  );
  const retry = $("#retry");
  if (retry) retry.onclick = () => refresh();
  const demo = $("#use-demo");
  if (demo) demo.onclick = () => setServer("demo");
}

/** Conserva foco/cursore de un input tras re-render (escribir + polling). */
function withFocus(id, fn) {
  const prev = document.getElementById(id);
  const had = prev && document.activeElement === prev;
  const pos = prev && prev.selectionStart;
  fn();
  if (had) {
    const next = document.getElementById(id);
    if (next) {
      next.focus();
      try { next.setSelectionRange(pos, pos); } catch (_) { /* no aplica */ }
    }
  }
}

/* --------------------------------------------------- estado */

let currentServer = localStorage.getItem("ncam.server") || "";
let serverList = [];
let defaultServer = "";
let pollTimer = null;
let healthTimer = null;
let refreshing = false;
let caidQuery = "";
let openReader = null;
const logState = { lines: [], lastId: 0, paused: false, filter: "" };

/* ------------------------------------------------------ api */

async function api(path, params = {}) {
  const q = new URLSearchParams();
  for (const [k, v] of Object.entries(params)) {
    if (v !== undefined && v !== null && v !== "") q.set(k, v);
  }
  if (currentServer) q.set("server", currentServer);
  const qs = q.toString();
  const res = await fetch(`/api/v1${path}${qs ? `?${qs}` : ""}`);
  if (!res.ok) {
    let msg = `error HTTP ${res.status}`;
    try {
      const data = await res.json();
      if (data.detail) msg = String(data.detail);
    } catch (_) { /* cuerpo no JSON */ }
    throw new Error(msg);
  }
  return res.json();
}

/* -------------------------------------------------- vistas */

const views = {
  dashboard: {
    title: "Panel",
    interval: 5000,
    load: () => api("/status"),
    render: renderDashboard,
  },
  caids: {
    title: "Multi-CAID",
    interval: 6000,
    load: () => api("/caids"),
    render: renderCaids,
  },
  ports: {
    title: "Puertos",
    interval: 15000,
    load: () => api("/ports"),
    render: renderPorts,
  },
  readers: {
    title: "Lectores",
    interval: 6000,
    load: () => api("/readers"),
    render: renderReaders,
  },
  users: {
    title: "Usuarios",
    interval: 8000,
    load: () => api("/users"),
    render: renderUsers,
  },
  log: {
    title: "Registro",
    interval: 2500,
    load: loadLog,
    render: renderLog,
  },
  servers: {
    title: "Servidores",
    interval: 15000,
    load: () => api("/health"),
    render: renderServers,
  },
};

/* ------------------------------------------- dashboard --- */

function renderDashboard(data) {
  const t = data.totals || {};
  const s = data.sysinfo || {};
  const clients = data.clients || [];
  const cwTotal = Number(t.total_cw || 0);

  const kpis = [
    { label: "Uptime", value: data.uptime || "—", sub: `v${esc(data.version || "?")} ${esc(data.revision || "")}`, tone: "" },
    { label: "ECM / min", value: nf(t.total_ecm_min), sub: `${nf(t.total_cw)} ECM en total`, tone: "violet" },
    { label: "CW correctos", value: nf(t.total_cwok), sub: `timeout ${nf(t.total_cwtout)}`, tone: "green" },
    { label: "CW fallidos", value: nf(t.total_cwnok), sub: `ignorados ${nf(t.total_cwign)}`, tone: "red" },
    { label: "Caché", value: nf(t.total_cwcache), sub: `${pct(t.total_cwcache, cwTotal)} de los CW`, tone: "blue" },
    { label: "Lectores", value: `${nf(t.total_active_readers)} / ${nf(t.total_readers)}`, sub: `conectados ${nf(t.total_connected_readers)}`, tone: "amber" },
    { label: "Usuarios", value: `${nf(t.total_active)} / ${nf(t.total_users)}`, sub: `online ${nf(t.total_online)}`, tone: "" },
    { label: "EMM ok", value: nf(t.total_emok), sub: `fallos ${nf(t.total_emnok)}`, tone: "green" },
  ];

  const kpiHtml = kpis.map((k) => `
    <div class="kpi ${k.tone}">
      <div class="label">${k.label}</div>
      <div class="value">${k.value}</div>
      <div class="sub">${k.sub}</div>
    </div>`).join("");

  const clientRows = clients.slice(0, 10).map((c) => `
    <tr>
      <td><b>${esc(c.name || "(sin nombre)")}</b></td>
      <td>${statusPill(typeLabel(c.type)).replace('pill neutral', 'pill info')}</td>
      <td>${caidChip(c.caid)}</td>
      <td>${c.chname ? esc(c.chname) : '<span class="dim">—</span>'}
          ${c.srvid ? `<span class="dim small mono"> srvid ${hx(c.srvid)}</span>` : ""}</td>
      <td class="mono small">${c.answered ? esc(c.answered) : "—"}</td>
      <td class="num mono">${c.ecmtime ? `${esc(c.ecmtime)} ms` : "—"}</td>
      <td class="mono small dim">${esc(c.ip || "")}${c.port ? `:${esc(c.port)}` : ""}</td>
    </tr>`).join("");

  const clientsTable = clients.length ? `
    <div class="table-wrap"><table class="data">
      <thead><tr><th>Cliente</th><th>Tipo</th><th>CAID</th><th>Canal</th><th>Respondió</th><th class="num">ECM</th><th>Origen</th></tr></thead>
      <tbody>${clientRows}</tbody>
    </table></div>
    ${clients.length > 10 ? `<div class="card-body small dim">… y ${clients.length - 10} clientes más</div>` : ""}
  ` : `<div class="card-body"><span class="dim">Sin clientes conectados ahora mismo.</span></div>`;

  const infoRows = [
    ["Versión", `${esc(data.version || "—")} ${esc(data.revision || "")}`],
    ["Build", esc(data.build || "—")],
    ["Fecha / hora NCam", `${esc(data.curdate || "—")} ${esc(data.curtime || "—")}`],
    ["Runtime", esc(data.runtime || "—")],
    ["CPU (load)", esc([s.cpu_load_0, s.cpu_load_1, s.cpu_load_2].filter(Boolean).join("  ") || "—")],
    ["Memoria NCam", esc(s.ncam_rsssize ? `${s.ncam_rsssize} RSS` : (s.mem_cur_used || "—"))],
    ["Memoria usada", esc(s.mem_cur_used && s.mem_cur_total ? `${s.mem_cur_used} / ${s.mem_cur_total}` : "—")],
    ["Procesos", esc(s.server_procs || "—")],
  ].map(([k, v]) => `<tr><td class="muted">${k}</td><td class="mono">${v}</td></tr>`).join("");

  $("#view").innerHTML = `
    <div class="kpis">${kpiHtml}</div>
    <div class="grid-2">
      ${card("Ahora mismo", clientsTable, `<span class="hint">${clients.length} cliente(s)</span>`, "tight")}
      ${card("Servidor", `<div class="table-wrap"><table class="data"><tbody>${infoRows}</tbody></table></div>`)}
    </div>
    <div class="section-gap"></div>
    ${card("Detalle de clientes", clientsTable, "", "tight")}
  `;
}

/* ------------------------------------------- multi-caid --- */

function renderCaids(data) {
  const entries = data.caids || [];

  // Puerto servido por 2+ CAIDs = multi-CAID en un solo puerto.
  const owners = {};
  entries.forEach((e) => (e.ports || []).forEach((p) => { owners[p] = (owners[p] || 0) + 1; }));
  const multiPorts = new Set(Object.keys(owners).filter((p) => owners[p] > 1));
  const withAir = entries.filter((e) => (e.channels || []).length > 0).length;
  const inMulti = entries.filter((e) => (e.ports || []).some((p) => multiPorts.has(String(p)))).length;

  const cards = entries.map((e) => {
    const air = (e.channels || []).length > 0;
    const channels = (e.channels || []).length
      ? e.channels.slice(0, 4).map((c) => `
          <div class="chan-row">
            <span class="ch-name">${esc(c.chname || (c.srvid ? `srvid ${hx(c.srvid)}` : "canal"))}</span>
            <span class="ch-meta">${esc(c.client || "")}</span>
            <span class="ch-ms">${c.ecmtime ? `${esc(c.ecmtime)}ms` : ""}</span>
          </div>`).join("")
      : `<div class="dim small">Sin canales activos ahora</div>`;

    const readers = (e.readers || []).length
      ? e.readers.map((r) => `<span class="chip plain">${esc(r)}</span>`).join("")
      : `<span class="dim small">—</span>`;

    const ports = (e.ports || []).map((p) => {
      const multi = multiPorts.has(String(p));
      return `<span class="chip port" title="${multi ? "Puerto multi-CAID" : "Puerto"}">:${esc(p)}${multi ? " ⚡" : ""}</span>`;
    }).join("") || `<span class="dim small">sin puerto asignado</span>`;

    const search = [e.hex, e.name, ...(e.readers || []), ...(e.channels || []).map((c) => c.chname || "")]
      .join(" ").toLowerCase();

    return `
    <article class="caid-card" data-air="${air ? 1 : 0}" data-search="${esc(search)}">
      <header class="caid-head">
        <span class="caid-hex">${esc(e.hex)}</span>
        <span class="caid-name">${esc(e.name)}
          <small>${(e.readers || []).length} lector(es) · ${(e.channels || []).length} canal(es) en aire</small>
        </span>
        ${air ? '<span class="pill ok"><i class="dot pulse"></i>EN AIRE</span>' : ""}
      </header>
      <div class="caid-section">
        <div class="sec-label">Ahora</div>
        ${channels}
      </div>
      <div class="caid-section">
        <div class="sec-label">Lectores</div>
        <div class="chips">${readers}</div>
      </div>
      <footer class="caid-foot">
        <span class="stat" title="Puertos que sirven esta CAID">Puertos ${ports}</span>
        <span class="stat" title="ECM resueltos / totales (media)">ECM <b>${nf(e.ecm_ok)}</b>/${nf(e.ecm_total)}${e.ecm_avg ? ` · <b>${nf(e.ecm_avg)} ms</b>` : ""}</span>
        <span class="stat" title="Entitlements/claves publicados por NCam">Claves <b>${nf(e.entitlements)}</b></span>
      </footer>
    </article>`;
  }).join("");

  const body = entries.length ? `
    <div class="caid-tools">
      <input class="search" id="caid-search" type="search" placeholder="Filtrar por CAID, nombre, canal o lector…" value="${esc(caidQuery)}">
      <div class="summary-chips">
        <span class="chip plain">${entries.length} CAIDs</span>
        <span class="chip green">${withAir} en aire</span>
        <span class="chip port">${multiPorts.size} puerto(s) multi-CAID</span>
        <span class="chip plain">${inMulti} CAIDs en puertos compartidos</span>
      </div>
    </div>
    <div class="caid-grid" id="caid-grid">${cards}</div>
  ` : emptyState("◇", "Sin datos multi-CAID", "NCam no devolvió CAIDs (¿lectores y clientes sin actividad?).");

  $("#view").innerHTML = `
    <div class="note">Vista unificada: cada tarjeta agrega los <b>canales activos</b>, <b>lectores</b>,
    <b>claves</b>, <b>ECM</b> y <b>puertos</b> asociados a una CAID — todo consultado a través de
    <b>un solo puerto</b> (el de este panel).</div>
    ${body}`;

  const input = $("#caid-search");
  if (input) {
    input.addEventListener("input", () => {
      caidQuery = input.value;
      const q = caidQuery.trim().toLowerCase();
      document.querySelectorAll("#caid-grid .caid-card").forEach((el) => {
        el.style.display = !q || el.dataset.search.includes(q) ? "" : "none";
      });
    });
    if (caidQuery) input.dispatchEvent(new Event("input"));
  }
}

/* ------------------------------------------------- puertos */

function renderPorts(data) {
  const ports = data.ports || [];

  const rows = ports.map((p) => {
    const multi = (p.filters || []).length > 1;
    const filters = (p.filters || []).length
      ? p.filters.map((f) => `
          <div class="port-filter-line">
            ${f.caid !== null && f.caid !== undefined
              ? caidChip(f.caid, null)
              : '<span class="chip plain">cualquier CAID</span>'}
            ${(f.providers || []).length
              ? `<span class="port-provs">prov ${f.providers.map((x) => hx(x, 6)).join(", ")}</span>`
              : ""}
          </div>`).join("")
      : `<div class="port-filter-line"><span class="dim small">Sin filtro CAID (todos los CAID aceptados en este puerto)</span></div>`;

    const badges = [
      multi ? '<span class="pill accent"><i class="dot"></i>MULTI-CAID</span>' : "",
      p.des_key ? '<span class="pill warn"><i class="dot"></i>clave DES</span>' : "",
    ].join("");

    const names = (p.filters || []).map((f) => f.caid).filter((c) => c !== null && c !== undefined);
    const search = [p.protocol, p.port, ...names.map((c) => `${hx(c)}`)].join(" ").toLowerCase();

    return `
    <div class="port-row" data-search="${esc(search)}">
      <span class="port-num mono">${esc(p.port)}</span>
      <span class="port-proto ${esc(p.protocol)}">${esc(p.protocol)}</span>
      <div class="port-filters">${filters}</div>
      <div class="port-badges">${badges}</div>
    </div>`;
  }).join("");

  const multiCount = ports.filter((p) => (p.filters || []).length > 1).length;

  $("#view").innerHTML = `
    <div class="note">Configuración real de NCam (<span class="mono">ncam.conf</span>):
      la sintaxis <span class="mono">puerto@CAID:provid,CAID:provid…</span> permite servir
      <b>varios CAIDs desde un solo puerto</b> newcamd. Aquí se muestran tal cual los parsea NCam.</div>
    ${card(
      "Tabla de puertos",
      ports.length ? rows : emptyState("⌗", "Sin puertos", "No se pudo leer la tabla de puertos de ncam.conf (¿permisos o configuración vacía?)."),
      `<span class="hint">${ports.length} puerto(s) · ${multiCount} multi-CAID</span>`,
      "tight"
    )}`;
}

/* ------------------------------------------------ lectores */

function renderReaders(data) {
  const readers = data.readers || [];
  const configs = data.configs || [];
  const stats = data.stats || {};
  const cfgBy = Object.fromEntries(configs.map((c) => [c.label, c]));

  const rows = readers.map((r) => {
    const st = stats[r.label] || {};
    const cfg = cfgBy[r.label] || null;
    const caidSet = new Set((cfg && cfg.caids) || []);
    if (st.caid) caidSet.add(st.caid);
    (st.ecm_rows || []).forEach((row) => row.caid && caidSet.add(row.caid));
    const caidChips = [...caidSet].map((c) => caidChip(c)).join("") ||
      '<span class="dim small">sin CAID declarada</span>';

    const s = r.stats || {};
    const isOpen = openReader === r.label;

    const ecmRows = (st.ecm_rows || []).length
      ? `<div class="table-wrap"><table class="data">
          <thead><tr><th>CAID</th><th>Provis.</th><th>Srvid</th><th>Canal</th><th class="num">ECM</th><th class="num">Media</th><th>Resultado</th></tr></thead>
          <tbody>${(st.ecm_rows || []).map((row) => `
            <tr>
              <td>${caidChip(row.caid)}</td>
              <td class="mono small dim">${hx(row.provid, 6)}</td>
              <td class="mono small">${hx(row.srvid)}</td>
              <td>${esc(row.channel || "—")}</td>
              <td class="num mono">${nf(row.count)}</td>
              <td class="num mono">${nf(row.avgtime)} ms</td>
              <td>${row.rc >= 0 ? statusPill(row.rcs || String(row.rc)) : '<span class="dim">—</span>'}</td>
            </tr>`).join("")}</tbody></table></div>`
      : `<div class="dim small">Sin historial ECM (aún sin ECMs o lector inactivo).</div>`;

    const emm = st.emm || {};
    const emmChips = `
      <span class="chip green">escritas ${nf(emm.written)}</span>
      <span class="chip plain">saltadas ${nf(emm.skipped)}</span>
      <span class="chip plain">bloqueadas ${nf(emm.blocked)}</span>
      <span class="chip plain">errores ${nf(emm.error)}</span>`;

    const cfgLine = cfg
      ? `<span class="dim small">protocolo <b>${esc(cfg.protocol || "—")}</b>${cfg.device ? ` · ${esc(cfg.device)}` : ""}${cfg.group ? ` · grupo ${esc(cfg.group)}` : ""}${cfg.enabled ? "" : " · <b style='color:#fbbf24'>deshabilitado</b>"}</span>`
      : `<span class="dim small">sin bloque [reader] en ncam.server</span>`;

    return `
      <tr class="clickable ${isOpen ? "open" : ""}" data-label="${esc(r.label)}">
        <td><b>${esc(r.label)}</b><br>${cfgLine}</td>
        <td>${statusPill(r.status)}</td>
        <td class="mono small">${esc(r.protocol || "—")}</td>
        <td><div class="chips">${caidChips}</div></td>
        <td class="num mono">${nf(s.ecmsok)}</td>
        <td class="num mono">${nf(s.ecmsnok)}</td>
        <td class="num mono">${nf(s.ecmstout)}</td>
        <td class="num mono">${nf(s.lbweight)}</td>
      </tr>
      ${isOpen ? `
      <tr class="detail-row">
        <td colspan="8">
          <h4>ECM por CAID — ${esc(r.label)}</h4>
          ${ecmRows}
          <h4 style="margin-top:14px">EMM</h4>
          <div class="chips">${emmChips}</div>
          <div class="detail-grid" style="margin-top:12px">
            <span class="chip plain">EMA total ${nf(st.ecm_total)}</span>
            <span class="chip plain">últimos ${nf(st.ecm_count)}</span>
            <span class="chip plain">IP ${esc(r.ip || "local")}</span>
          </div>
        </td>
      </tr>` : ""}`;
  }).join("");

  const table = readers.length ? `
    <div class="table-wrap"><table class="data">
      <thead><tr>
        <th>Lector</th><th>Estado</th><th>Protocolo</th><th>CAIDs</th>
        <th class="num">ECM ok</th><th class="num">ECM nok</th><th class="num">Timeout</th><th class="num">Peso LB</th>
      </tr></thead>
      <tbody>${rows}</tbody>
    </table></div>` : emptyState("▤", "Sin lectores", "NCam no devolvió lectores.");

  $("#view").innerHTML = card(
    "Lectores",
    table,
    `<span class="hint">${readers.length} lector(es) · clic en una fila para ver ECM/EMM</span>`,
    "tight"
  );

  document.querySelectorAll("tr.clickable").forEach((tr) => {
    tr.addEventListener("click", () => {
      openReader = openReader === tr.dataset.label ? null : tr.dataset.label;
      refresh(true);
    });
  });
}

/* ------------------------------------------------ usuarios */

function renderUsers(data) {
  const users = data.users || [];
  const rows = users.map((u) => {
    const s = u.stats || {};
    const nameCell = u.name
      ? `<b>${esc(u.name)}</b>`
      : `<span class="mono dim" title="NCam no publica el nombre en userstats (solo usermd5)">${esc((u.usermd5 || "").replace(/^id_/, "").slice(0, 12))}…</span>`;
    return `
      <tr>
        <td>${nameCell}</td>
        <td>${statusPill(u.status || "—")}</td>
        <td class="mono small">${esc(u.protocol || "—")}</td>
        <td class="mono small dim">${esc(u.ip || "—")}${u.port ? `:${esc(u.port)}` : ""}</td>
        <td class="num mono">${nf(s.cwok)}</td>
        <td class="num mono">${nf(s.cwnok)}</td>
        <td class="num mono">${nf(s.cwcache)}</td>
        <td class="num mono">${nf(s.cwtimeout)}</td>
        <td class="num mono">${nf(s.idle)}</td>
      </tr>`;
  }).join("");

  const table = users.length ? `
    <div class="table-wrap"><table class="data">
      <thead><tr>
        <th>Usuario</th><th>Estado</th><th>Protocolo</th><th>Origen</th>
        <th class="num">CW ok</th><th class="num">CW nok</th><th class="num">Caché</th>
        <th class="num">Timeout</th><th class="num">Idle</th>
      </tr></thead>
      <tbody>${rows}</tbody>
    </table></div>` : emptyState("◯", "Sin usuarios", "NCam no devolvió usuarios.");

  $("#view").innerHTML = card(
    "Usuarios",
    table,
    `<span class="hint">${users.length} cuenta(s)</span>`,
    "tight"
  );
}

/* --------------------------------------------------- log */

async function loadLog() {
  if (logState.paused) return { lines: logState.lines };
  const data = await api("/log", { lastid: logState.lastId });
  const incoming = data.lines || [];
  if (incoming.length) {
    logState.lines = logState.lines.concat(incoming).slice(-800);
    logState.lastId = Math.max(logState.lastId, ...incoming.map((l) => l.id));
  }
  return { lines: logState.lines };
}

function logLevel(text) {
  const t = String(text);
  if (/\bERROR\b|invalid|denied|failed|unauthorized/i.test(t)) return "err";
  if (/\bWARN(ING)?\b|stale|disabled after/i.test(t)) return "warn";
  return "";
}

function renderLog(data) {
  const q = logState.filter.trim().toLowerCase();
  const lines = (data.lines || []).filter(
    (l) => !q || l.text.toLowerCase().includes(q) || (l.usr || "").toLowerCase().includes(q)
  );

  const listHtml = lines.length
    ? lines.map((l) => `
        <div class="log-line ${logLevel(l.text)}">
          <span class="lid">${l.id}</span>
          <span class="lusr">${esc(l.usr || "—")}</span>
          <span class="ltxt">${esc(l.text)}</span>
        </div>`).join("")
    : `<div class="dim" style="padding:14px">Sin líneas ${q ? "que coincidan con el filtro" : "aún"}…</div>`;

  const wasBottom = (() => {
    const el = $("#log-box");
    if (!el) return true;
    return el.scrollHeight - el.scrollTop - el.clientHeight < 48;
  })();

  withFocus("log-filter", () => {
    $("#view").innerHTML = card(
      "Registro en vivo",
      `<div class="log-toolbar">
        <input class="search" id="log-filter" type="search" placeholder="Filtrar texto o usuario…" value="${esc(logState.filter)}">
        <button class="btn ${logState.paused ? "paused" : ""}" id="log-pause">${logState.paused ? "▸ Reanudar" : "⏸ Pausar"}</button>
        <button class="btn ghost" id="log-clear">Limpiar</button>
        <span class="live-tag"><i class="dot ${logState.paused ? "warn" : "ok pulse"}"></i>
          ${logState.paused ? "pausado" : "en vivo"} · ${lines.length} línea(s)</span>
      </div>
      <div class="log" id="log-box">${listHtml}</div>`,
      `<span class="hint">lastid=${logState.lastId}</span>`,
      "tight"
    );
  });

  const box = $("#log-box");
  if (box && wasBottom && !logState.paused) box.scrollTop = box.scrollHeight;

  const filter = $("#log-filter");
  if (filter) {
    filter.addEventListener("input", () => {
      logState.filter = filter.value;
      refresh(true);
    });
  }
  const pause = $("#log-pause");
  if (pause) {
    pause.addEventListener("click", () => {
      logState.paused = !logState.paused;
      refresh(true);
    });
  }
  const clear = $("#log-clear");
  if (clear) {
    clear.addEventListener("click", () => {
      logState.lines = [];
      refresh(true);
    });
  }
}

/* ---------------------------------------------- servers --- */

function renderServers(data) {
  const servers = data.servers || [];
  const active = currentServer || data.default || "";

  const cards = servers.map((s) => {
    const isActive = s.id === active;
    return `
    <article class="server-card ${isActive ? "active" : ""}">
      <div class="s-name">
        ${esc(s.name)}
        ${s.demo ? '<span class="pill info"><i class="dot"></i>demo</span>' : ""}
        ${isActive ? '<span class="pill accent"><i class="dot"></i>activo</span>' : ""}
      </div>
      <div class="s-meta">
        <span>id <span class="mono">${esc(s.id)}</span></span>
        <span>estado ${statusPill(s.ok ? "ONLINE" : "OFFLINE")}</span>
        ${s.ok
          ? `<span>versión <span class="mono">${esc(s.version || "—")} ${esc(s.revision || "")}</span></span>
             <span>uptime <span class="mono">${esc(s.uptime || "—")}</span></span>`
          : ""}
      </div>
      ${s.error ? `<div class="s-error">${esc(s.error)}</div>` : ""}
      <div class="s-actions">
        <button class="btn ${isActive ? "ghost" : ""}" data-server="${esc(s.id)}" ${isActive ? "disabled" : ""}>
          ${isActive ? "En uso" : "Usar este servidor"}
        </button>
      </div>
    </article>`;
  }).join("");

  $("#view").innerHTML = `
    <div class="note">El panel consulta todos los servidores a través de
      <b>un solo puerto</b> (el suyo). Añada más instancias NCam en
      <span class="mono">panel.json</span> y cambie entre ellas aquí o en el selector superior.</div>
    <div class="server-grid">${cards}</div>`;

  document.querySelectorAll("[data-server]").forEach((btn) => {
    btn.addEventListener("click", () => setServer(btn.dataset.server));
  });
}

/* ------------------------------------------ infra UI ----- */

function currentViewKey() {
  const hash = location.hash.replace(/^#\/?/, "");
  return views[hash] ? hash : "dashboard";
}

async function refresh(silent = false) {
  if (refreshing) return;
  const key = currentViewKey();
  const view = views[key];
  refreshing = true;
  try {
    const data = await view.load();
    if (currentViewKey() === key) view.render(data);
  } catch (err) {
    if (!silent) renderError(err);
    else console.warn("poll:", err);
  } finally {
    refreshing = false;
  }
}

function startPolling(interval) {
  stopPolling();
  pollTimer = setInterval(() => refresh(true), interval);
}

function stopPolling() {
  if (pollTimer) clearInterval(pollTimer);
  pollTimer = null;
}

async function route() {
  const key = currentViewKey();
  const view = views[key];
  stopPolling();
  document.querySelectorAll("#nav a").forEach((a) => {
    a.classList.toggle("active", a.dataset.view === key);
  });
  $("#view-title").textContent = view.title;
  await refresh();
  startPolling(view.interval);
}

function setServer(id) {
  currentServer = id;
  localStorage.setItem("ncam.server", id);
  const sel = $("#server-select");
  if (sel) sel.value = id;
  logState.lastId = 0; // el log es por servidor
  refresh();
  refreshHealth();
}

async function refreshServerSelect() {
  try {
    const data = await api("/servers");
    serverList = data.servers || [];
    defaultServer = data.default || "";
    if (!currentServer || !serverList.some((s) => s.id === currentServer)) {
      currentServer = defaultServer;
    }
    const sel = $("#server-select");
    sel.innerHTML = serverList
      .map((s) => `<option value="${esc(s.id)}">${esc(s.name)}${s.demo ? " (demo)" : ""}</option>`)
      .join("");
    sel.value = currentServer;
    sel.onchange = () => setServer(sel.value);
  } catch (err) {
    console.warn("servers:", err);
  }
}

async function refreshHealth() {
  try {
    const data = await api("/health");
    const sid = currentServer || data.default;
    const s = (data.servers || []).find((x) => x.id === sid);
    const health = $("#health");
    const text = $("#health-text");
    const side = $("#side-status");
    if (s && s.ok) {
      health.innerHTML = `<i class="dot ok"></i><span id="health-text">${esc(s.revision || s.version || "conectado")}</span>`;
      if (side) side.innerHTML = `<span class="pill ok"><i class="dot"></i>${esc(s.name)}</span>`;
    } else if (s) {
      health.innerHTML = `<i class="dot err"></i><span id="health-text">${esc(s.error || "sin conexión")}</span>`;
      if (side) side.innerHTML = `<span class="pill err"><i class="dot"></i>${esc(s.name)}</span>`;
    }
    health.title = s ? `${s.name}: ${s.ok ? "conectado" : s.error || "error"}` : "";
  } catch (err) {
    console.warn("health:", err);
  }
}

function startClock() {
  const tick = () => {
    const el = $("#clock");
    if (el) el.textContent = new Date().toLocaleTimeString("es");
  };
  tick();
  setInterval(tick, 1000);
}

/* --------------------------------------------------- boot */

async function boot() {
  startClock();
  await refreshServerSelect();
  window.addEventListener("hashchange", route);
  await route();
  refreshHealth();
  healthTimer = setInterval(refreshHealth, 15000);
}

document.addEventListener("DOMContentLoaded", boot);
