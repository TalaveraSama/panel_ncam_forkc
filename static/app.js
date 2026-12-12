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
  const msg = err && err.message ? err.message : String(err);
  const suggestDemo = currentServer !== "demo"
    ? `<button class="btn" id="use-demo">Usar datos demo</button>` : "";
  // Pista de diagnóstico cuando falla la conexión con el webif de NCam.
  const hint = /sin conexión|HTTP 403|HTTP 502/.test(msg)
    ? `<div class="error-hint">
         <b>Posibles causas:</b> NCam no está corriendo en esa máquina ·
         <span class="mono">[webif] httpport</span> de <span class="mono">ncam.conf</span>
         distinto al de <span class="mono">base_url</span> en <span class="mono">panel.json</span> ·
         NCam en otra máquina: revisa la IP y <span class="mono">httpallowed</span> (da
         <span class="mono">HTTP 403</span> si la IP del panel no está permitida).
         Tras editar <span class="mono">panel.json</span>: <span class="mono">sudo systemctl restart ncam-panel</span>.
       </div>`
    : "";
  $("#view").innerHTML = emptyState(
    "⚠",
    "No se pudo cargar",
    esc(msg) + hint,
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

/** Envía POST/PUT/DELETE con JSON (CRUD de resellers). */
async function apiSend(method, path, body) {
  const q = currentServer ? `?server=${encodeURIComponent(currentServer)}` : "";
  const res = await fetch(`/api/v1${path}${q}`, {
    method,
    headers: body ? { "Content-Type": "application/json" } : undefined,
    body: body ? JSON.stringify(body) : undefined,
  });
  if (!res.ok && res.status !== 204) {
    let msg = `error HTTP ${res.status}`;
    try {
      const data = await res.json();
      if (data.detail) {
        msg = typeof data.detail === "string" ? data.detail : JSON.stringify(data.detail);
      }
    } catch (_) { /* cuerpo no JSON */ }
    throw new Error(msg);
  }
  return res.status === 204 ? null : res.json();
}

/** Copia al portapapeles con feedback en el botón. */
async function copyText(text, btn) {
  try {
    await navigator.clipboard.writeText(text);
  } catch (_) {
    const ta = document.createElement("textarea");
    ta.value = text;
    ta.style.position = "fixed";
    ta.style.opacity = "0";
    document.body.appendChild(ta);
    ta.select();
    try { document.execCommand("copy"); } catch (_) { /* noop */ }
    ta.remove();
  }
  if (btn) {
    const old = btn.textContent;
    btn.textContent = "✓ Copiado";
    setTimeout(() => { btn.textContent = old; }, 1300);
  }
}

/* --------------------------------------------------- estado */

let currentServer = localStorage.getItem("ncam.server") || "";
let serverList = [];
let defaultServer = "";
let pollTimer = null;
let healthTimer = null;
let refreshing = false;
let sessionInfo = null;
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
  resellers: {
    title: "Resellers",
    interval: 8000,
    load: () => api("/resellers"),
    render: renderResellers,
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
      : `<span class="mono dim" title="entrada interna sin nombre (cliente HTTP)">${esc((u.usermd5 || "").replace(/^id_/, "").slice(0, 12))}…</span>`;
    // NCam reporta "offline (disabled)" / "expired" — no solo "disabled".
    const disabled = u.status.includes("disabled");
    const actions = u.name ? `
        <td class="user-actions">
          <button class="btn ghost" data-user-edit="${esc(u.name)}" title="Editar contraseña/grupo/CAIDs">✏️</button>
          <button class="btn ghost" data-user-toggle="${esc(u.name)}" data-enabled="${disabled ? "1" : "0"}" title="${disabled ? "Activar" : "Desactivar"}">${disabled ? "▶" : "⏸"}</button>
          <button class="btn danger" data-user-del="${esc(u.name)}" title="Eliminar línea">🗑</button>
        </td>` : `<td></td>`;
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
        <td class="num mono">${nf(s.idle)}</td>${actions}
      </tr>`;
  }).join("");

  const table = users.length ? `
    <div class="table-wrap"><table class="data">
      <thead><tr>
        <th>Usuario</th><th>Estado</th><th>Protocolo</th><th>Origen</th>
        <th class="num">CW ok</th><th class="num">CW nok</th><th class="num">Caché</th>
        <th class="num">Timeout</th><th class="num">Idle</th><th>Acciones</th>
      </tr></thead>
      <tbody>${rows}</tbody>
    </table></div>` : emptyState(
      "◯",
      "Sin usuarios",
      "NCam no devolvió usuarios. Crea el primero con el botón de arriba.",
      `<button class="btn" id="user-add-empty">＋ Añadir usuario</button>`
    );

  $("#view").innerHTML = card(
    "Usuarios",
    table,
    `<div style="display:flex;align-items:center;gap:10px">
       <span class="hint">${users.length} cuenta(s)</span>
       <button class="btn" id="user-add">＋ Añadir usuario</button>
     </div>`,
    "tight"
  );

  const openCreate = () => openUserModal({ mode: "create" });
  const addBtn = $("#user-add");
  if (addBtn) addBtn.onclick = openCreate;
  const addEmpty = $("#user-add-empty");
  if (addEmpty) addEmpty.onclick = openCreate;

  document.querySelectorAll("[data-user-edit]").forEach((btn) => {
    btn.onclick = () => {
      const u = users.find((x) => x.name === btn.dataset.userEdit);
      openUserModal({ mode: "edit", name: btn.dataset.userEdit, data: u });
    };
  });

  document.querySelectorAll("[data-user-toggle]").forEach((btn) => {
    btn.onclick = async () => {
      const name = btn.dataset.userToggle;
      const enable = btn.dataset.enabled === "1";
      try {
        await apiSend("POST", `/users/${encodeURIComponent(name)}/enabled`, { enabled: enable });
        refresh(true);
      } catch (err) {
        alert(err.message);
      }
    };
  });

  document.querySelectorAll("[data-user-del]").forEach((btn) => {
    btn.onclick = async () => {
      const name = btn.dataset.userDel;
      if (!confirm(`¿Eliminar la línea "${name}" de NCam? Se borrará de ncam.user y el cliente perderá acceso.`)) return;
      try {
        await apiSend("DELETE", `/users/${encodeURIComponent(name)}`);
        refresh(true);
      } catch (err) {
        alert(err.message);
      }
    };
  });
}

/** Modal de creación/edición de línea (cuenta NCam). */
function openUserModal(state) {
  const editing = state.mode === "edit";
  const name = state.name || "";

  const overlay = document.createElement("div");
  overlay.className = "modal-overlay";
  overlay.id = "usr-modal";
  overlay.innerHTML = `
    <div class="modal" role="dialog" aria-modal="true">
      <div class="modal-head">
        <h3>${editing ? `Editar línea “${esc(name)}”` : "Nueva línea (usuario NCam)"}</h3>
        <button class="modal-close" aria-label="Cerrar">✕</button>
      </div>
      <form id="usr-form">
        <div class="modal-body">
          <div id="usr-form-error" class="form-error" style="display:none"></div>
          <div class="form-grid">
            <div class="field full">
              <label for="f-u-name">Usuario</label>
              <input id="f-u-name" class="mono" ${editing ? "disabled" : "required"} maxlength="32"
                     value="${esc(name)}" placeholder="cliente01">
              <span class="hint">${editing ? "el nombre de la línea no se puede cambiar" : "letras, números, punto, guion bajo o guion (1-32)"}</span>
            </div>
            <div class="field full">
              <label for="f-u-pass">Contraseña</label>
              <input id="f-u-pass" class="mono" type="password" ${editing ? "" : "required"} maxlength="64"
                     placeholder="${editing ? "vacío = no cambiar" : "secret123"}">
            </div>
            <div class="field">
              <label for="f-u-group">Grupo</label>
              <input id="f-u-group" class="mono"
                     value="${esc(editing && state.data && state.data.group ? state.data.group : "1")}" placeholder="1">
              <span class="hint">grupo NCam de la cuenta</span>
            </div>
            <div class="field">
              <label for="f-u-caids">CAIDs (opcional)</label>
              <input id="f-u-caids" class="mono"
                     value="${esc(editing && state.data ? (state.data.caids || "") : "")}"
                     placeholder="0500, 1810">
              <span class="hint">${editing
                ? "precargado de ncam.user; vacío = sin restricción"
                : "hex separadas por coma; vacío = todas"}</span>
            </div>
          </div>
        </div>
        <div class="modal-foot">
          <button type="button" class="btn ghost" id="usr-cancel">Cancelar</button>
          <button type="submit" class="btn">${editing ? "Guardar cambios" : "Crear línea"}</button>
        </div>
      </form>
    </div>`;
  document.body.appendChild(overlay);

  const close = () => overlay.remove();
  overlay.querySelector(".modal-close").onclick = close;
  overlay.querySelector("#usr-cancel").onclick = close;
  overlay.addEventListener("click", (e) => { if (e.target === overlay) close(); });

  overlay.querySelector("#usr-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    const errBox = overlay.querySelector("#usr-form-error");
    errBox.style.display = "none";
    const username = editing ? name : overlay.querySelector("#f-u-name").value.trim();
    const password = overlay.querySelector("#f-u-pass").value;
    const group = overlay.querySelector("#f-u-group").value.trim() || "1";
    const caids = overlay.querySelector("#f-u-caids").value.trim();
    if (!editing && !username) {
      errBox.textContent = "El usuario es obligatorio.";
      errBox.style.display = "block";
      return;
    }
    if (!editing && !password) {
      errBox.textContent = "La contraseña es obligatoria.";
      errBox.style.display = "block";
      return;
    }
    try {
      if (editing) {
        const body = {};
        if (password) body.password = password;
        if (group) body.group = group;
        body.caids = caids; // "" = quitar restricción
        await apiSend("PUT", `/users/${encodeURIComponent(username)}`, body);
      } else {
        await apiSend("POST", "/users", { username, password, group, caids });
      }
      close();
      refresh(true);
    } catch (err) {
      errBox.textContent = err.message;
      errBox.style.display = "block";
    }
  });
}

/* ---------------------------------------------- resellers -- */

/** Reseller -> cuerpo ResellerInput (para PUT de toggle/edición). */
function inputFromReseller(r, extra = {}) {
  return {
    name: r.name,
    usernames: r.usernames || [],
    password: r.password || "",
    protocol: r.protocol || "newcamd",
    port: r.port ?? null,
    caids: r.caids || [],
    status: r.status || "activo",
    quota_lines: r.quota_lines ?? null,
    note: r.note || "",
    login_username: r.login_username || "",
    login_password: r.login_password || "",
    ...extra,
  };
}

function renderResellers(data) {
  const list = data.resellers || [];
  const sum = data.summary || { total: list.length, active: 0, lines_now: 0 };

  const cards = list.map((r) => {
    const c = r.card || {};
    const live = r.live || {};
    const lines = live.lines || [];
    const cw = live.cw;
    const quota = r.quota_lines;
    const used = live.lines_now || 0;
    const pctQuota = quota ? Math.min(100, Math.round((used / quota) * 100)) : 0;

    const lineRows = lines.length
      ? lines.slice(0, 5).map((l) => `
          <div class="res-line-row">
            <span class="chip" style="padding:1px 7px">${l.caid != null ? hx(l.caid) : "—"}</span>
            <span class="rl-ch">${esc(l.chname || (l.srvid != null ? `srvid ${hx(l.srvid)}` : "sin canal"))}</span>
            <span class="rl-meta">${esc(l.protocol || "")}</span>
            <span class="rl-ms">${l.ecmtime ? `${esc(l.ecmtime)}ms` : ""}</span>
          </div>`).join("")
      : `<div class="dim small">Sin líneas conectadas ahora</div>`;

    const caidList = c.caids || [];
    const caidChips = caidList.slice(0, 12).map((x) =>
      `<span class="chip" title="${esc(x.name)}">${esc(x.hex)}</span>`
    ).join("") + (caidList.length > 12
      ? `<span class="chip plain">+${caidList.length - 12}</span>` : "");

    const pwdWarn = c.pwd_matches_ncam_user === false
      ? `<div class="conn-warn">⚠ La contraseña del panel no coincide con la de
           <span class="mono">ncam.user</span> para <span class="mono">${esc(c.username || "—")}</span>.</div>`
      : "";

    return `
    <article class="res-card ${r.status === "activo" ? "" : "suspended"}">
      <header class="res-head">
        <span class="res-name">${esc(r.name)}
          <small>${(r.usernames || []).map(esc).join(", ") || "sin cuenta NCam"}${r.created ? ` · desde ${esc(r.created)}` : ""}</small>
        </span>
        ${statusPill(r.status === "activo" ? "ACTIVO" : "SUSPENDIDO")}
        <span class="chip plain">${esc(c.protocol || r.protocol)}</span>
      </header>

      <div class="res-stats">
        <div class="res-stat">
          <div class="rs-label">Líneas ahora</div>
          <div class="rs-value">${used}${quota ? ` <small>/ ${quota}</small>` : ""}</div>
          ${quota ? `<div class="quota-bar ${pctQuota >= 100 ? "full" : ""}"><i style="width:${pctQuota}%"></i></div>` : ""}
        </div>
        <div class="res-stat">
          <div class="rs-label">CW correctos</div>
          <div class="rs-value">${cw ? nf(cw.ok) : "—"}</div>
        </div>
        <div class="res-stat">
          <div class="rs-label">Caché / nok</div>
          <div class="rs-value">${cw ? nf(cw.cache) : "—"} <small>${cw ? nf(cw.nok) : ""}</small></div>
        </div>
      </div>

      <div class="res-lines">
        <div class="sec-label">Líneas activas</div>
        ${lineRows}
        ${lines.length > 5 ? `<div class="dim small">… y ${lines.length - 5} más</div>` : ""}
      </div>

      <div class="conn-card">
        <div class="conn-inner">
          <div class="conn-brand">
            <span>📡 ${esc(c.brand || "Conexión NCam")}</span>
            <span class="cb-host">${esc(c.host || "—")}</span>
          </div>
          <div class="conn-rows">
            <div class="conn-row">
              <div class="cr-label">Puerto</div>
              <div class="cr-value big">${c.port != null ? esc(c.port) : "—"}${c.multi ? " ⚡" : ""}</div>
            </div>
            <div class="conn-row">
              <div class="cr-label">Protocolo</div>
              <div class="cr-value">${esc(c.protocol || "—")}${c.multi ? " · multi-CAID" : ""}</div>
            </div>
            <div class="conn-row">
              <div class="cr-label">Usuario</div>
              <div class="cr-value">${esc(c.username || "—")}</div>
            </div>
            <div class="conn-row">
              <div class="cr-label">Contraseña</div>
              <div class="cr-value">${esc(c.password || "—")}</div>
            </div>
            <div class="conn-row wide">
              <div class="cr-label">CAIDs servidas${c.group ? ` · grupo ${esc(c.group)}` : ""}</div>
              <div class="conn-caids">${caidChips || '<span class="dim small">—</span>'}</div>
            </div>
          </div>
          ${c.note ? `<div class="conn-note">${esc(c.note)}</div>` : ""}
          ${pwdWarn}
          <div class="conn-actions">
            <button class="btn copy" data-copy="text" data-id="${esc(r.id)}">📋 Copiar texto</button>
            <button class="btn copy" data-copy="pass" data-id="${esc(r.id)}">Copiar contraseña</button>
            <button class="btn copy" data-copy="user" data-id="${esc(r.id)}">Copiar usuario</button>
          </div>
        </div>
      </div>

      <footer class="res-actions">
        <button class="btn ghost" data-res-edit="${esc(r.id)}">✏️ Editar</button>
        <button class="btn ghost" data-res-toggle="${esc(r.id)}">${r.status === "activo" ? "⏸ Suspender" : "▶ Activar"}</button>
        <button class="btn danger" data-res-del="${esc(r.id)}">🗑 Eliminar</button>
      </footer>
    </article>`;
  }).join("");

  $("#view").innerHTML = `
    <div class="note">Los <b>resellers</b> agrupan cuentas NCam y presentan su
      <b>tarjeta de conexión</b> —host, puerto multi-CAID, CAIDs y credenciales— lista para
      compartir. El host y la marca salen de
      <span class="mono">panel.json → servers[].presentation</span> de cada servidor.</div>
    <div class="res-tools">
      <div class="summary-chips">
        <span class="chip plain">${sum.total} reseller(s)</span>
        <span class="chip green">${sum.active} activo(s)</span>
        <span class="chip port">${sum.lines_now} línea(s) en vivo</span>
      </div>
      <button class="btn" id="res-new" style="margin-left:auto">＋ Nuevo reseller</button>
    </div>
    ${list.length
      ? `<div class="res-grid">${cards}</div>`
      : emptyState(
          "▤",
          "Sin resellers",
          "Crea el primero para presentar su conexión.",
          `<button class="btn" id="res-new-empty">＋ Nuevo reseller</button>`
        )}`;

  const openCreate = () => openResellerModal({ mode: "create" });
  const newBtn = $("#res-new");
  if (newBtn) newBtn.onclick = openCreate;
  const newEmpty = $("#res-new-empty");
  if (newEmpty) newEmpty.onclick = openCreate;

  document.querySelectorAll("[data-copy]").forEach((btn) => {
    btn.onclick = () => {
      const r = list.find((x) => x.id === btn.dataset.id);
      if (!r || !r.card) return;
      const kind = btn.dataset.copy;
      const text = kind === "text" ? r.card.text
        : kind === "pass" ? r.card.password
        : r.card.username;
      copyText(text || "", btn);
    };
  });

  document.querySelectorAll("[data-res-edit]").forEach((btn) => {
    btn.onclick = () => {
      const r = list.find((x) => x.id === btn.dataset.resEdit);
      if (r) openResellerModal({ mode: "edit", id: r.id, data: r });
    };
  });

  document.querySelectorAll("[data-res-toggle]").forEach((btn) => {
    btn.onclick = async () => {
      const r = list.find((x) => x.id === btn.dataset.resToggle);
      if (!r) return;
      try {
        await apiSend("PUT", `/resellers/${r.id}`, inputFromReseller(r, {
          status: r.status === "activo" ? "suspendido" : "activo",
        }));
        refresh(true);
      } catch (err) {
        alert(err.message);
      }
    };
  });

  document.querySelectorAll("[data-res-del]").forEach((btn) => {
    btn.onclick = async () => {
      const r = list.find((x) => x.id === btn.dataset.resDel);
      if (!r) return;
      if (!confirm(`¿Eliminar el reseller "${r.name}"?`)) return;
      try {
        await apiSend("DELETE", `/resellers/${r.id}`);
        refresh(true);
      } catch (err) {
        alert(err.message);
      }
    };
  });
}

/** Modal de creación/edición de reseller. */
function openResellerModal(state) {
  const r = state.mode === "edit" ? state.data : null;
  const title = r ? "Editar reseller" : "Nuevo reseller";
  const protoOptions = ["newcamd", "cccam", "radegast", "gbox", "camd35"];

  const overlay = document.createElement("div");
  overlay.className = "modal-overlay";
  overlay.id = "res-modal";
  overlay.innerHTML = `
    <div class="modal" role="dialog" aria-modal="true">
      <div class="modal-head">
        <h3>${title}</h3>
        <button class="modal-close" aria-label="Cerrar">✕</button>
      </div>
      <form id="res-form">
        <div class="modal-body">
          <div id="res-form-error" class="form-error" style="display:none"></div>
          <div class="form-grid">
            <div class="field full">
              <label for="f-name">Nombre</label>
              <input id="f-name" required maxlength="80" value="${esc(r ? r.name : "")}" placeholder="Distribuidor Norte">
            </div>
            <div class="field full">
              <label for="f-users">Cuentas NCam</label>
              <input id="f-users" class="mono" value="${esc(r ? (r.usernames || []).join(", ") : "")}" placeholder="reseller1, reseller2">
              <span class="hint">usernames de ncam.user que pertenecen a este reseller (separados por coma)</span>
            </div>
            <div class="field">
              <label for="f-pass">Contraseña de línea</label>
              <input id="f-pass" class="mono" value="${esc(r ? r.password : "")}" placeholder="secret123">
              <span class="hint">vacío = usar la de ncam.user</span>
            </div>
            <div class="field">
              <label for="f-proto">Protocolo</label>
              <select id="f-proto">
                ${protoOptions.map((p) => `<option value="${p}" ${(r ? r.protocol : "newcamd") === p ? "selected" : ""}>${p}</option>`).join("")}
              </select>
            </div>
            <div class="field">
              <label for="f-port">Puerto asignado</label>
              <input id="f-port" type="number" min="1" max="65535" value="${r && r.port != null ? r.port : ""}" placeholder="vacío = primero del protocolo">
            </div>
            <div class="field">
              <label for="f-quota">Cuota de líneas</label>
              <input id="f-quota" type="number" min="1" value="${r && r.quota_lines != null ? r.quota_lines : ""}" placeholder="vacío = sin límite">
            </div>
            <div class="field full">
              <label for="f-caids">CAIDs (opcional)</label>
              <input id="f-caids" class="mono" value="${esc(r ? (r.caids || []).map((c) => hx(c)).join(", ") : "")}" placeholder="0500, 0604, 1810 — vacío = todas">
              <span class="hint">hex separadas por coma; restringe las CAIDs de su tarjeta</span>
            </div>
            <div class="field">
              <label for="f-status">Estado</label>
              <select id="f-status">
                <option value="activo" ${(r ? r.status : "activo") === "activo" ? "selected" : ""}>activo</option>
                <option value="suspendido" ${r && r.status === "suspendido" ? "selected" : ""}>suspendido</option>
              </select>
            </div>
            <div class="field">
              <label for="f-login-user">Usuario de acceso al panel</label>
              <input id="f-login-user" class="mono" value="${esc(r ? r.login_username || "" : "")}" placeholder="opcional" maxlength="32">
              <span class="hint">vacío = este reseller no entra al panel</span>
            </div>
            <div class="field">
              <label for="f-login-pass">Contraseña de acceso</label>
              <input id="f-login-pass" class="mono" type="password" value="${esc(r ? r.login_password || "" : "")}" placeholder="mínimo 4" maxlength="128">
              <span class="hint">su sesión solo ve sus resellers; nada del resto del panel</span>
            </div>
            <div class="field full">
              <label for="f-note">Nota para la tarjeta</label>
              <textarea id="f-note" placeholder="Activación inmediata · soporte WhatsApp…">${esc(r ? r.note : "")}</textarea>
            </div>
          </div>
        </div>
        <div class="modal-foot">
          <button type="button" class="btn ghost" id="res-cancel">Cancelar</button>
          <button type="submit" class="btn">${r ? "Guardar cambios" : "Crear reseller"}</button>
        </div>
      </form>
    </div>`;
  document.body.appendChild(overlay);

  const close = () => overlay.remove();
  overlay.querySelector(".modal-close").onclick = close;
  overlay.querySelector("#res-cancel").onclick = close;
  overlay.addEventListener("click", (e) => { if (e.target === overlay) close(); });

  overlay.querySelector("#res-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    const errBox = overlay.querySelector("#res-form-error");
    errBox.style.display = "none";
    const name = overlay.querySelector("#f-name").value.trim();
    if (!name) {
      errBox.textContent = "El nombre es obligatorio.";
      errBox.style.display = "block";
      return;
    }
    const body = {
      name,
      usernames: overlay.querySelector("#f-users").value.split(",").map((s) => s.trim()).filter(Boolean),
      password: overlay.querySelector("#f-pass").value,
      protocol: overlay.querySelector("#f-proto").value,
      port: overlay.querySelector("#f-port").value ? Number(overlay.querySelector("#f-port").value) : null,
      quota_lines: overlay.querySelector("#f-quota").value ? Number(overlay.querySelector("#f-quota").value) : null,
      caids: overlay.querySelector("#f-caids").value.split(/[,\s]+/).filter(Boolean)
        .map((s) => parseInt(s, 16)).filter((n) => !Number.isNaN(n)),
      status: overlay.querySelector("#f-status").value,
      note: overlay.querySelector("#f-note").value,
      login_username: overlay.querySelector("#f-login-user").value.trim(),
      login_password: overlay.querySelector("#f-login-pass").value,
    };
    try {
      if (state.mode === "edit") await apiSend("PUT", `/resellers/${state.id}`, body);
      else await apiSend("POST", "/resellers", body);
      close();
      refresh(true);
    } catch (err) {
      errBox.textContent = err.message;
      errBox.style.display = "block";
    }
  });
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

/* ------------------------------------------------ sesión/login --- */

async function fetchMe() {
  try {
    const res = await fetch("/api/v1/auth/me");
    if (res.ok) return await res.json();
  } catch (_) { /* sin red → panel abierto */ }
  return { enabled: false, role: "admin", user: null };
}

function showLogin() {
  if (document.getElementById("login-screen")) return;
  const ov = document.createElement("div");
  ov.className = "login-screen";
  ov.id = "login-screen";
  ov.innerHTML = `
    <div class="login-card">
      <div class="login-brand">
        <svg viewBox="0 0 32 32" width="34" height="34" aria-hidden="true"><path d="M16 2l12 7v14l-12 7L4 23V9z" fill="#22d3ee" opacity=".9"/><path d="M10 20V12l6 4 6-4v8" stroke="#0a0e15" stroke-width="2.4" fill="none" stroke-linecap="round" stroke-linejoin="round"/></svg>
        <div><strong>NCam Panel</strong><small>inicia sesión para continuar</small></div>
      </div>
      <form id="login-form" novalidate>
        <div id="login-error" class="form-error" style="display:none"></div>
        <div class="field">
          <label for="lg-user">Usuario</label>
          <input id="lg-user" class="mono" autocomplete="username" required>
        </div>
        <div class="field">
          <label for="lg-pass">Contraseña</label>
          <input id="lg-pass" type="password" autocomplete="current-password" required>
        </div>
        <button type="submit" class="btn login-btn">Entrar</button>
      </form>
    </div>`;
  document.body.appendChild(ov);
  ov.querySelector("#login-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    const errBox = ov.querySelector("#login-error");
    errBox.style.display = "none";
    const username = ov.querySelector("#lg-user").value.trim();
    const password = ov.querySelector("#lg-pass").value;
    try {
      const res = await fetch("/api/v1/auth/login", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ username, password }),
      });
      if (!res.ok) {
        const data = await res.json().catch(() => ({}));
        throw new Error(data.detail || `error HTTP ${res.status}`);
      }
      location.reload();
    } catch (err) {
      errBox.textContent = err.message;
      errBox.style.display = "block";
    }
  });
  ov.querySelector("#lg-user").focus();
}

function applySessionUI() {
  const lo = document.getElementById("logout-btn");
  if (lo && sessionInfo && sessionInfo.enabled) {
    lo.style.display = "";
    const label = sessionInfo.role === "reseller"
      ? `reseller: ${sessionInfo.name || sessionInfo.user}`
      : `admin: ${sessionInfo.user}`;
    lo.title = `Cerrar sesión — ${label}`;
    lo.onclick = async () => {
      try { await fetch("/api/v1/auth/logout", { method: "POST" }); } catch (_) {}
      location.reload();
    };
  }

  // Reseller: sin selector de servidor, sin salud NCam, solo su vista.
  if (sessionInfo && sessionInfo.role === "reseller") {
    document.querySelectorAll("#nav a").forEach((a) => {
      a.style.display = a.dataset.view === "resellers" ? "" : "none";
    });
    const srv = document.querySelector(".srv-label");
    if (srv) srv.style.display = "none";
    const health = document.getElementById("health");
    if (health) health.style.display = "none";
    const side = document.getElementById("side-status");
    if (side) {
      side.innerHTML =
        `<span class="pill ok"><i class="dot"></i>${esc(sessionInfo.name || sessionInfo.user)}</span>`;
    }
    currentServer = ""; // el backend resuelve su servidor por defecto
    if (location.hash !== "#/resellers") location.hash = "#/resellers";
  }
}

/* --------------------------------------------------- boot */

async function boot() {
  startClock();
  sessionInfo = await fetchMe();
  if (sessionInfo.enabled && !sessionInfo.role) {
    showLogin();
    return;
  }
  applySessionUI();
  const isAdmin = !sessionInfo || sessionInfo.role !== "reseller";
  if (isAdmin) await refreshServerSelect();
  window.addEventListener("hashchange", route);
  await route();
  if (isAdmin) {
    refreshHealth();
    healthTimer = setInterval(refreshHealth, 15000);
  }
}

document.addEventListener("DOMContentLoaded", boot);
