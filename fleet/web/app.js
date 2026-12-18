"use strict";
/* HeapOS Fleet dashboard. No libraries: plain DOM and hand-drawn SVG. */
const $app = document.getElementById("app");
const NS = "http://www.w3.org/2000/svg";
const state = { view: "fleet", fleet: null, minutes: 60, drawer: null, catalog: null, cat: "all", first: true, tokens: [], created: null, events: [] };

/* ---------- small helpers ---------- */
function h(tag, props, ...kids) {
  const el = document.createElement(tag);
  for (const [k, v] of Object.entries(props || {})) {
    if (v == null || v === false) continue;
    if (k === "class") el.className = v;
    else if (k.startsWith("on")) el.addEventListener(k.slice(2), v);
    else if (k === "style" && typeof v === "object") Object.assign(el.style, v);
    else if (k === "value") el.value = v;
    else el.setAttribute(k, v === true ? "" : v);
  }
  for (const kid of kids.flat(9)) if (kid != null && kid !== false) el.append(kid.nodeType ? kid : document.createTextNode(kid));
  return el;
}
function s(tag, attrs, ...kids) {
  const el = document.createElementNS(NS, tag);
  for (const [k, v] of Object.entries(attrs || {})) el.setAttribute(k, v);
  for (const kid of kids.flat()) if (kid) el.append(kid);
  return el;
}
const fmtBytes = (n) => { if (n == null) return "–"; const u = ["B", "KB", "MB", "GB", "TB"]; let i = 0; while (n >= 1000 && i < 4) { n /= 1000; i++; } return (n >= 100 || i === 0 ? Math.round(n) : n.toFixed(1)) + " " + u[i]; };
const fmtRate = (n) => (n == null ? "–" : fmtBytes(n) + "/s");
const pct = (a, b) => (b ? Math.round((100 * a) / b) : 0);
function ago(ts) {
  if (!ts) return "never";
  const d = Math.max(0, Date.now() / 1000 - ts);
  if (d < 45) return "just now";
  if (d < 3600) return Math.round(d / 60) + " min ago";
  if (d < 86400) return Math.round(d / 3600) + " h ago";
  return Math.round(d / 86400) + " days ago";
}
function uptime(sec) {
  if (sec == null) return "–";
  const d = Math.floor(sec / 86400), hr = Math.floor((sec % 86400) / 3600), m = Math.floor((sec % 3600) / 60);
  return d ? `${d} d ${hr} h` : hr ? `${hr} h ${m} min` : `${m} min`;
}
const editionName = (e) => ({ nixos: "NixOS", fedora: "Fedora" }[e] || e || "Linux");
function toast(text) {
  document.querySelector(".toast")?.remove();
  const t = h("div", { class: "toast", role: "status" }, text);
  document.body.append(t);
  setTimeout(() => t.remove(), 3800);
}
async function api(path, opts = {}) {
  const init = { method: opts.method || "GET", headers: { "X-HF": "1" }, credentials: "same-origin" };
  if (opts.body !== undefined) { init.body = JSON.stringify(opts.body); init.headers["Content-Type"] = "application/json"; }
  const r = await fetch(path, init);
  let data = {};
  try { data = await r.json(); } catch (_) {}
  if (r.status === 401 && path !== "/api/login") { showGate(); throw new Error("signed out"); }
  if (!r.ok) throw new Error(data.error || "That did not work.");
  return data;
}
function copy(text) {
  navigator.clipboard?.writeText(text).then(() => toast("Copied"), () => toast("Copy it by hand: select the text and press Ctrl+C"));
}

/* ---------- status of one server ---------- */
function health(sv) {
  if (!sv.online) return { led: "bad", label: "Offline" };
  const problems = [];
  if (sv.failed?.length) problems.push(sv.failed.length + " service" + (sv.failed.length > 1 ? "s" : "") + " failed");
  if (sv.updates?.result === "failed") problems.push("last update failed");
  if (sv.updates?.restart_needed) problems.push("restart needed");
  if ((sv.cpu ?? 0) > 92) problems.push("CPU is saturated");
  if (pct(sv.disk_used, sv.disk_total) > 92) problems.push("disk almost full");
  return problems.length ? { led: "warn", label: problems.join(", ") } : { led: "ok", label: "Healthy" };
}
function updateChip(sv) {
  const u = sv.updates || {};
  if (!sv.online) return null;
  if (u.restart_needed) return h("span", { class: "chip warn" }, "Restart needed");
  if (u.result === "failed") return h("span", { class: "chip bad" }, "Update failed");
  if (u.result === "running") return h("span", { class: "chip" }, "Updating");
  if (u.result === "updated") return h("span", { class: "chip ok" }, "Updated " + ago(u.time));
  if (u.result === "current") return h("span", { class: "chip ok" }, "Up to date");
  return h("span", { class: "chip" }, "No update yet");
}

/* ---------- drawing ---------- */
function cells(value, n = 0) {
  const lit = Math.round((Math.min(100, value || 0) / 100) * 12);
  const box = h("div", { class: "cells" + (value > 90 ? " crit" : value > 75 ? " hot" : "") });
  for (let i = 0; i < 12; i++) { const c = h("i", { class: i < lit ? "on" : "" }); c.style.setProperty("--n", i); box.append(c); }
  return box;
}
function path(points, w, hgt, max, pad = 2) {
  if (points.length < 2) return "";
  const step = (w - pad * 2) / (points.length - 1);
  return points.map((v, i) => (i ? "L" : "M") + (pad + i * step).toFixed(1) + " " + (hgt - pad - (Math.min(v, max) / max) * (hgt - pad * 2)).toFixed(1)).join(" ");
}
function sparkline(values) {
  const w = 120, hh = 32, svg = s("svg", { viewBox: `0 0 ${w} ${hh}`, class: "spark", preserveAspectRatio: "none", "aria-hidden": "true" });
  if (values.length > 1) {
    const d = path(values, w, hh, 100, 3);
    svg.append(s("path", { d: d + ` L${w - 3} ${hh} L3 ${hh} Z`, fill: "var(--blue)", opacity: ".14" }), s("path", { d, fill: "none", stroke: "var(--blue)", "stroke-width": "1.5", "stroke-linejoin": "round", "vector-effect": "non-scaling-stroke" }));
  }
  return svg;
}
/* a labelled line chart; series is [{ts, ...}], keys are the fields to draw */
function chart(series, keys, { max = null, height = 100, unit = "" } = {}) {
  const w = 600, hh = height;
  const svg = s("svg", { viewBox: `0 0 ${w} ${hh}`, class: "chart", preserveAspectRatio: "none", role: "img" });
  const top = max ?? Math.max(1, ...series.flatMap((p) => keys.map((k) => p[k.key] || 0))) * 1.15;
  for (let i = 0; i <= 3; i++) {
    const y = 2 + (i * (hh - 4)) / 3;
    svg.append(s("line", { x1: 0, x2: w, y1: y, y2: y, stroke: "var(--rule-soft)", "stroke-width": 1, "vector-effect": "non-scaling-stroke" }));
  }
  keys.forEach((k, idx) => {
    const vals = series.map((p) => p[k.key] || 0);
    const d = path(vals, w, hh, top, 2);
    if (!d) return;
    if (idx === 0) svg.append(s("path", { d: d + ` L${w - 2} ${hh} L2 ${hh} Z`, fill: k.color, opacity: ".13" }));
    svg.append(s("path", { d, fill: "none", stroke: k.color, "stroke-width": 1.8, "stroke-linejoin": "round", "vector-effect": "non-scaling-stroke" }));
  });
  return svg;
}

/* ---------- sign-in ---------- */
function showGate(message) {
  state.drawer = null;
  const input = h("input", { type: "password", id: "pw", autocomplete: "current-password", required: true, "aria-label": "Dashboard password" });
  const err = h("div", { class: "muted", role: "alert" }, message || "");
  const form = h("form", { onsubmit: async (e) => {
    e.preventDefault();
    try { await api("/api/login", { method: "POST", body: { password: input.value } }); await boot(); }
    catch (x) { err.textContent = x.message; err.style.color = "var(--bad)"; input.select(); }
  } },
  h("div", { class: "brand" }, logo(), h("div", {}, "HeapOS Fleet", h("small", {}, "Every server you run, in one place"))),
  h("label", { class: "field" }, "Password", input), err,
  h("button", { class: "btn primary", type: "submit" }, "Sign in"),
  h("p", { class: "muted", style: { margin: 0, fontSize: "12.5px" } }, "The first password is saved on the hub in /var/lib/heap-fleet-hub/admin-password."));
  $app.replaceChildren(h("div", { class: "gate" }, form));
  input.focus();
}
function logo() {
  return s("svg", { viewBox: "0 0 32 32", "aria-hidden": "true" },
    s("rect", { width: 32, height: 32, rx: 8, fill: "var(--blue)" }),
    s("rect", { x: 7, y: 8, width: 18, height: 4, rx: 2, fill: "#fff" }),
    s("rect", { x: 7, y: 14, width: 18, height: 4, rx: 2, fill: "#fff", opacity: ".8" }),
    s("rect", { x: 7, y: 20, width: 18, height: 4, rx: 2, fill: "#fff", opacity: ".6" }));
}

/* ---------- shell ---------- */
function shell(content) {
  const f = state.fleet, t = f?.totals || {};
  const nav = (id, label, count, attn) => h("button", { "aria-current": state.view === id ? "page" : null, onclick: () => { state.view = id; state.first = false; render(); } }, label, count != null && h("span", { class: "count" + (attn ? " attn" : "") }, count));
  return h("div", { class: "shell" },
    h("aside", { class: "rail" },
      h("div", { class: "brand" }, logo(), h("div", {}, "Fleet", h("small", {}, "HeapOS"))),
      h("nav", { class: "nav", "aria-label": "Sections" },
        nav("fleet", "Servers", t.servers != null ? `${t.online}/${t.servers}` : null, t.online < t.servers),
        nav("apps", "Apps"),
        nav("updates", "Updates", t.restart || null, true),
        nav("add", "Add a server"),
        nav("account", "Hub")),
      h("div", { class: "rail-foot" }, h("span", {}, "Hub " + (f?.version || "")), h("button", { class: "btn small", onclick: async () => { await api("/api/logout", { method: "POST" }); showGate(); } }, "Sign out"))),
    h("main", { class: "main" }, content));
}

/* ---------- the fleet view ---------- */
function viewFleet() {
  const f = state.fleet, t = f.totals;
  const head = h("div", { class: "head" },
    h("div", {}, h("h1", {}, t.servers === 0 ? "No servers yet" : `${t.online} of ${t.servers} servers online`),
      h("p", {}, t.servers === 0 ? "Add one and it shows up here within ten seconds." : t.failed || t.restart ? [t.failed ? `${t.failed} failed service${t.failed > 1 ? "s" : ""}` : null, t.failed && t.restart ? ", " : "", t.restart ? `${t.restart} waiting for a restart` : null] : "Nothing needs your attention.")),
    seg());
  if (t.servers === 0) return [head, h("div", { class: "panel empty" }, h("strong", {}, "Your fleet is empty"), "Open Add a server for a one-line command or an answers file.", h("div", { style: { marginTop: "14px" } }, h("button", { class: "btn primary", onclick: () => { state.view = "add"; render(); } }, "Add a server")))];
  const memp = pct(t.mem_used, t.mem_total);
  const strip = h("section", { class: "strip", "aria-label": "Whole fleet" },
    h("div", { class: "legend" }, h("span", {}, "Average CPU", h("b", {}, t.cpu + "%")), h("span", {}, "Memory in use", h("b", {}, memp + "%"))),
    h("div", { class: "totals" }, h("div", {}, h("strong", {}, fmtRate(t.rx)), h("span", {}, "coming in")), h("div", {}, h("strong", {}, fmtRate(t.tx)), h("span", {}, "going out"))),
    h("div", { class: "chart" }, chart(f.series, [{ key: "cpu", color: "var(--blue)" }], { max: 100, height: 96 })));
  const rack = h("section", { class: "rack" + (state.first ? " power-on" : ""), "aria-label": "Servers" }, f.servers.map((sv, i) => unit(sv, i)));
  const events = state.events.length ? h("section", { class: "panel", style: { marginTop: "18px" } }, h("header", {}, h("h2", {}, "Recent events")), h("div", { class: "list" }, state.events.slice(0, 8).map((e) => h("div", {}, h("span", {}, e.text), h("small", {}, ago(e.ts)))))) : null;
  return [head, strip, rack, events];
}
function seg() {
  return h("div", { class: "seg", role: "group", "aria-label": "Time range" }, [[60, "1 hour"], [360, "6 hours"], [1440, "24 hours"]].map(([m, l]) => h("button", { "aria-pressed": state.minutes === m, onclick: async () => { state.minutes = m; await refresh(); } }, l)));
}
function unit(sv, i) {
  const hl = health(sv);
  const el = h("button", { class: "unit" + (sv.online ? "" : " off"), style: `--u:${i}`, onclick: () => openDrawer(sv.id), "aria-label": `${sv.name}: ${hl.label}. Open details.` },
    h("div", { class: "ear" }, h("i", { class: "screw" }), h("i", { class: "led " + hl.led, title: hl.label }), h("i", { class: "screw" })),
    h("div", { class: "who" }, h("strong", {}, sv.name), h("span", {}, [editionName(sv.edition), sv.address].filter(Boolean).join(", ") || "Waiting for first report"), h("span", {}, sv.online ? "Up " + uptime(sv.uptime) : "Last seen " + ago(sv.last_seen))),
    sv.online ? h("div", { class: "gauges" },
      h("div", { class: "gauge" }, h("small", {}, "CPU", h("b", {}, Math.round(sv.cpu ?? 0) + "%")), cells(sv.cpu)),
      h("div", { class: "gauge" }, h("small", {}, "Memory", h("b", {}, pct(sv.mem_used, sv.mem_total) + "%")), cells(pct(sv.mem_used, sv.mem_total))),
      h("div", { class: "gauge" }, h("small", {}, "Disk", h("b", {}, pct(sv.disk_used, sv.disk_total) + "%")), cells(pct(sv.disk_used, sv.disk_total)))) : h("div", { class: "muted" }, hl.label),
    h("div", { class: "spark-wrap" }, sv.online ? h("div", { class: "net" }, h("span", {}, "in ", h("b", {}, fmtRate(sv.rx))), h("span", {}, "out ", h("b", {}, fmtRate(sv.tx)))) : null, sv.online ? sparkline(sv.spark || []) : null),
    h("div", { class: "chips" }, updateChip(sv), sv.failed?.length ? h("span", { class: "chip bad" }, sv.failed.length + " failed") : null, (sv.apps || []).length ? h("span", { class: "chip" }, sv.apps.length + " app" + (sv.apps.length > 1 ? "s" : "")) : null));
  el.querySelectorAll(".cells").forEach((c, g) => c.querySelectorAll("i").forEach((x) => x.style.setProperty("--n", Number(x.style.getPropertyValue("--n")) + g * 2)));
  return el;
}

/* ---------- the drawer ---------- */
async function openDrawer(id, tab = "overview") {
  state.drawer = { id, tab, data: null, series: null };
  renderDrawer();
  await loadDrawer();
}
async function loadDrawer() {
  const d = state.drawer; if (!d) return;
  try {
    const [data, series] = await Promise.all([api("/api/servers/" + d.id), api(`/api/servers/${d.id}/series?minutes=${state.minutes}`)]);
    if (state.drawer?.id !== d.id) return;
    d.data = data; d.series = series.series; renderDrawer();
  } catch (e) { if (e.message !== "signed out") toast(e.message); }
}
function closeDrawer() { state.drawer = null; document.querySelector(".drawer")?.remove(); document.querySelector(".scrim")?.remove(); }
async function command(id, kind, args, label) {
  try { await api(`/api/servers/${id}/command`, { method: "POST", body: { kind, args } }); toast(label + " is queued. The server picks it up within ten seconds."); setTimeout(loadDrawer, 3000); }
  catch (e) { toast(e.message); }
}
function renderDrawer() {
  const keep = document.querySelector(".drawer .body")?.scrollTop || 0;
  document.querySelector(".drawer")?.remove(); document.querySelector(".scrim")?.remove();
  const d = state.drawer; if (!d) return;
  const sv = d.data;
  const tabs = ["overview", "services", "ssh", "apps", "updates", "history"];
  const names = { overview: "Overview", services: "Services", ssh: "SSH", apps: "Apps", updates: "Updates", history: "History" };
  const hl = sv ? health(sv) : null;
  const panel = h("aside", { class: "drawer", role: "dialog", "aria-modal": "true", "aria-label": sv ? sv.name : "Server" },
    h("header", {}, h("div", { class: "title" }, h("div", { style: { display: "flex", gap: "12px", alignItems: "center" } }, hl && h("i", { class: "led " + hl.led }), h("div", {}, h("h2", {}, sv ? sv.name : "Loading"), sv && h("span", { class: "muted" }, hl.label))), h("button", { class: "btn small", onclick: closeDrawer, "aria-label": "Close" }, "Close")),
      h("div", { class: "tabs", role: "tablist" }, tabs.map((t) => h("button", { role: "tab", "aria-selected": d.tab === t, onclick: () => { d.tab = t; renderDrawer(); } }, names[t])))),
    h("div", { class: "body" }, sv ? drawerTab(sv, d) : h("div", { class: "muted" }, "Loading...")));
  document.body.append(h("div", { class: "scrim", onclick: closeDrawer }), panel);
  panel.querySelector(".body").scrollTop = keep;
}
function drawerTab(sv, d) {
  const id = sv.id;
  if (d.tab === "overview") {
    const last = (k) => d.series?.length ? d.series[d.series.length - 1][k] : 0;
    return [
      h("div", { class: "charts" },
        box("CPU", Math.round(sv.cpu ?? 0) + "%", chart(d.series || [], [{ key: "cpu", color: "var(--blue)" }], { max: 100, height: 70 })),
        box("Memory", pct(sv.mem_used, sv.mem_total) + "%", chart(d.series || [], [{ key: "mem", color: "var(--blue)" }], { max: 100, height: 70 })),
        box("Network in", fmtRate(sv.rx), chart(d.series || [], [{ key: "rx", color: "var(--ok)" }], { height: 70 })),
        box("Network out", fmtRate(sv.tx), chart(d.series || [], [{ key: "tx", color: "var(--warn)" }], { height: 70 }))),
      h("section", { class: "panel" }, h("header", {}, h("h2", {}, "This server")), h("div", { class: "pad" }, h("dl", { class: "facts" },
        fact("System", sv.info?.os || editionName(sv.edition)), fact("Kernel", sv.kernel), fact("Address", sv.address, true), fact("Processor", `${sv.info?.cpu_model || "unknown"}, ${sv.cores} cores`),
        fact("Load", (sv.load || []).join("  ")), fact("Temperature", sv.temp != null ? sv.temp + " °C" : "not reported"), fact("Up for", uptime(sv.uptime)),
        fact("Disk", `${fmtBytes(sv.disk_used)} of ${fmtBytes(sv.disk_total)}`), fact("Memory", `${fmtBytes(sv.mem_used)} of ${fmtBytes(sv.mem_total)}`), fact("Last report", ago(sv.last_seen))))),
      sv.failed?.length ? h("div", { class: "notice bad" }, "Failed services: " + sv.failed.join(", ")) : null,
      h("div", { class: "row" }, h("button", { class: "btn danger", onclick: async () => { if (confirm(`Remove ${sv.name} from the fleet? The server itself is not touched.`)) { await api("/api/servers/" + id, { method: "DELETE" }); closeDrawer(); await refresh(); } } }, "Remove from fleet")),
    ];
  }
  if (d.tab === "services") {
    const rows = sv.services || [];
    return h("section", { class: "panel" }, h("header", {}, h("h2", {}, `${rows.length} running services`)),
      rows.length ? h("div", { class: "list" }, rows.map((x) => h("div", {}, h("span", {}, x.name, h("small", {}, x.description)), h("button", { class: "btn small", onclick: () => { if (confirm(`Restart ${x.name} on ${sv.name}?`)) command(id, "service-restart", { name: x.name }, "Restarting " + x.name); } }, "Restart")))) : h("div", { class: "empty" }, "No services reported yet."));
  }
  if (d.tab === "ssh") {
    const user = sv.user || "admin", addr = sv.address || sv.name;
    const cmd = `ssh ${user}@${addr}`;
    return [
      h("section", { class: "panel" }, h("header", {}, h("h2", {}, "Open a shell")), h("div", { class: "pad", style: { display: "grid", gap: "12px" } },
        h("pre", { class: "code" }, cmd), h("div", { class: "row" }, h("button", { class: "btn primary", onclick: () => copy(cmd) }, "Copy command"), h("a", { class: "btn", href: `ssh://${user}@${addr}` }, "Open in terminal app")),
        h("p", { class: "muted", style: { margin: 0 } }, "Your own keys work as they were set when the server was installed."))),
      h("section", { class: "panel" }, h("header", {}, h("h2", {}, "Let the hub in")), h("div", { class: "pad", style: { display: "grid", gap: "12px" } },
        h("p", { class: "muted", style: { margin: 0 } }, `Adds the hub's key to ${user} on this server, so a shell can be opened from the machine that runs the hub without a password.`),
        h("pre", { class: "code" }, d.data.hub_key || "The hub has no key yet."),
        h("div", { class: "row" }, h("button", { class: "btn", onclick: () => command(id, "authorize-hub-key", {}, "Adding the hub key") }, "Add the hub's key"),
          h("button", { class: "btn", onclick: () => copy(`ssh -i /var/lib/heap-fleet-hub/hub_ed25519 ${user}@${addr}`) }, "Copy the hub's command")))),
    ];
  }
  if (d.tab === "apps") {
    const apps = sv.apps || [];
    return [h("section", { class: "panel" }, h("header", {}, h("h2", {}, "Installed here"), h("button", { class: "btn small", onclick: () => { closeDrawer(); state.view = "apps"; render(); } }, "Find more apps")),
      apps.length ? h("div", { class: "list" }, apps.map((a) => h("div", {}, h("span", {}, a.name, h("small", {}, a.state + (a.ports?.length ? ", port " + a.ports.join(", ") : ""))), h("button", { class: "btn small danger", onclick: () => { if (confirm(`Remove ${a.name} from ${sv.name}? Its data is kept.`)) command(id, "app-remove", { id: a.id }, "Removing " + a.name); } }, "Remove")))) : h("div", { class: "empty" }, h("strong", {}, "No apps yet"), "Install things like Jellyfin or Vaultwarden from the Apps section."))];
  }
  if (d.tab === "updates") {
    const u = sv.updates || {};
    return [h("section", { class: "panel" }, h("header", {}, h("h2", {}, "Status")), h("div", { class: "pad" }, h("dl", { class: "facts" }, fact("Last result", { updated: "Updates installed", current: "Already up to date", failed: "Failed", running: "Running now", never: "Never ran" }[u.result] || "Unknown"), fact("When", u.time ? ago(u.time) : "never"), fact("Restart needed", u.restart_needed ? "Yes" : "No")))),
      h("section", { class: "panel" }, h("header", {}, h("h2", {}, "Do it now")), h("div", { class: "pad", style: { display: "grid", gap: "12px" } },
        h("div", { class: "row" },
          h("button", { class: "btn", onclick: () => command(id, "update", {}, "Checking for updates") }, "Check for updates"),
          h("button", { class: "btn", onclick: () => { if (confirm(`Upgrade ${sv.name}? It brings the whole system up to date.`)) command(id, "upgrade", {}, "The upgrade"); } }, "Upgrade the system"),
          h("button", { class: "btn", onclick: () => command(id, "app-update", {}, "Updating apps") }, "Update apps"),
          h("button", { class: "btn danger", onclick: () => { if (confirm(`Restart ${sv.name} now?`)) command(id, "reboot", {}, "The restart"); } }, "Restart")),
        h("p", { class: "muted", style: { margin: 0 } }, "Check for updates only brings packages up to date. Upgrade moves the whole system to the newest release. Security fixes install by themselves in the background.")))];
  }
  const log = d.data.commands || [];
  return h("section", { class: "panel" }, h("header", {}, h("h2", {}, "What was asked of this server")), log.length ? h("div", { class: "list" }, log.map((c) => h("div", {}, h("span", {}, c.kind.replace("-", " "), h("small", {}, ago(c.created) + (c.output ? ": " + c.output.split("\n").filter(Boolean).pop() : ""))), h("span", { class: "chip " + (c.status === "done" ? "ok" : c.status === "failed" ? "bad" : "") }, { pending: "Waiting", sent: "Running", done: "Done", failed: "Failed" }[c.status])))) : h("div", { class: "empty" }, "Nothing yet."));
}
const box = (label, value, svg) => h("div", { class: "chartbox" }, h("small", {}, label, h("b", {}, value)), svg);
const fact = (k, v, mono) => [h("dt", {}, k), h("dd", { class: mono ? "mono" : "" }, v == null || v === "" ? "–" : v)];

/* ---------- apps ---------- */
function viewApps() {
  const cat = state.catalog; if (!cat) return h("div", { class: "muted" }, "Loading the catalog...");
  const servers = state.fleet.servers.filter((x) => x.online);
  const apps = cat.apps.filter((a) => state.cat === "all" || a.category === state.cat);
  return [
    h("div", { class: "head" }, h("div", {}, h("h1", {}, "Apps"), h("p", {}, "Run them on any server with one click. Each runs in its own container, so removing one leaves the rest alone."))),
    h("div", { class: "cats", role: "group", "aria-label": "Categories" }, [{ id: "all", name: "All" }, ...cat.categories].map((c) => h("button", { class: "btn small", "aria-pressed": state.cat === c.id, style: state.cat === c.id ? { borderColor: "var(--blue)", background: "var(--blue-soft)" } : null, onclick: () => { state.cat = c.id; render(); } }, c.name))),
    h("div", { class: "apps" }, apps.map((a) => appCard(a, servers))),
  ];
}
function appCard(a, servers) {
  const where = state.fleet.servers.filter((s2) => (s2.apps || []).some((x) => x.id === a.id));
  const sel = h("select", { "aria-label": "Install " + a.name + " on", disabled: servers.length === 0 }, servers.map((x) => h("option", { value: x.id }, x.name)));
  return h("article", { class: "app" }, h("h3", {}, a.name, where.length ? h("span", { class: "on" }, "on " + where.map((x) => x.name).join(", ")) : null), h("p", {}, a.summary),
    a.notes ? h("p", { class: "faint", style: { fontSize: "12.5px" } }, a.notes) : null,
    h("footer", {}, sel, h("button", { class: "btn small primary", disabled: servers.length === 0, onclick: async () => {
      try { await api(`/api/servers/${sel.value}/command`, { method: "POST", body: { kind: "app-install", args: { id: a.id } } }); toast(`Installing ${a.name}. Follow it in the server's History tab.`); } catch (e) { toast(e.message); } } }, "Install")));
}

/* ---------- updates ---------- */
function viewUpdates() {
  const servers = state.fleet.servers;
  const all = (kind, label, ask) => async () => {
    const on = servers.filter((x) => x.online);
    if (!on.length || (ask && !confirm(`${label} on ${on.length} server${on.length > 1 ? "s" : ""}?`))) return;
    await Promise.all(on.map((x) => api(`/api/servers/${x.id}/command`, { method: "POST", body: { kind } }).catch(() => null)));
    toast(`${label} is queued on ${on.length} server${on.length > 1 ? "s" : ""}.`);
  };
  return [h("div", { class: "head" }, h("div", {}, h("h1", {}, "Updates"), h("p", {}, "Security fixes install by themselves. Here you decide about the rest.")),
    h("div", { class: "row" }, h("button", { class: "btn", onclick: all("update", "Check for updates", false) }, "Check all for updates"), h("button", { class: "btn primary", onclick: all("upgrade", "Upgrade", true) }, "Upgrade everything"))),
    h("section", { class: "panel" }, servers.length ? h("table", {}, h("thead", {}, h("tr", {}, ["Server", "System", "Last update", "State", ""].map((x) => h("th", {}, x)))), h("tbody", {}, servers.map((x) => h("tr", {},
      h("td", {}, h("strong", {}, x.name)), h("td", { class: "muted" }, editionName(x.edition)), h("td", { class: "muted" }, x.updates?.time ? ago(x.updates.time) : "never"), h("td", {}, updateChip(x) || h("span", { class: "chip bad" }, "Offline")),
      h("td", { class: "actions" }, h("button", { class: "btn small", disabled: !x.online, onclick: () => openDrawer(x.id, "updates") }, "Open")))))) : h("div", { class: "empty" }, "No servers yet."))];
}

/* ---------- add a server ---------- */
function viewAdd() {
  const note = h("input", { type: "text", id: "note", placeholder: "For example: rack in the garage", "aria-label": "Note for this server" });
  const uses = h("input", { type: "number", min: 1, max: 50, value: 1, style: { width: "80px" }, "aria-label": "How many servers" });
  const out = h("div", {});
  const showCreated = () => {
    const c = state.created; out.replaceChildren();
    if (!c) return;
    const yaml = `# heap-answers.yaml: put it on a USB stick, or host it, and point the installer at it\nedition: server\ninstall:\n  disk: auto            # the only internal drive; or /dev/sda\n  confirm_erase: true   # an unattended install erases it\nhostname: new-server\nuser: admin\npassword_hash: ""     # make one with: openssl passwd -6\nssh_keys:\n  - ssh-ed25519 AAAA... you@laptop\ntimezone: UTC\n` + c.answers;
    out.append(h("section", { class: "panel", style: { marginTop: "14px" } }, h("header", {}, h("h2", {}, "Ready. This token works once and for 24 hours.")),
      h("div", { class: "pad", style: { display: "grid", gap: "14px" } },
        h("div", {}, h("p", { class: "muted", style: { margin: "0 0 6px" } }, "Server that is already running HeapOS: run this on it."), h("pre", { class: "code" }, c.command), h("div", { style: { marginTop: "8px" } }, h("button", { class: "btn small", onclick: () => copy(c.command) }, "Copy"))),
        h("div", {}, h("p", { class: "muted", style: { margin: "0 0 6px" } }, "New install: add this to its answers file and it joins by itself on first start."), h("pre", { class: "code" }, c.answers), h("div", { class: "row", style: { marginTop: "8px" } }, h("button", { class: "btn small", onclick: () => copy(c.answers) }, "Copy"), h("button", { class: "btn small", onclick: () => download("heap-answers.yaml", yaml) }, "Download a starter answers file"))))));
  };
  showCreated();
  return [h("div", { class: "head" }, h("div", {}, h("h1", {}, "Add a server"), h("p", {}, "Each new server needs a token. It proves the server was invited by you."))),
    h("section", { class: "panel" }, h("div", { class: "pad" }, h("form", { class: "row", onsubmit: async (e) => {
      e.preventDefault();
      try { state.created = await api("/api/tokens", { method: "POST", body: { note: note.value, uses: Number(uses.value) } }); showCreated(); await loadTokens(); } catch (x) { toast(x.message); } } },
      h("label", { class: "field", style: { flex: "1 1 260px" } }, "Note (optional)", note), h("label", { class: "field" }, "Servers", uses), h("button", { class: "btn primary", type: "submit" }, "Make a token")))),
    out,
    state.tokens.length ? h("section", { class: "panel" }, h("header", {}, h("h2", {}, "Unused tokens")), h("div", { class: "list" }, state.tokens.map((t) => h("div", {}, h("span", {}, t.note || "No note", h("small", {}, `${t.uses_left} use${t.uses_left > 1 ? "s" : ""} left, expires ${new Date(t.expires * 1000).toLocaleString()}`)))))) : null];
}
function download(name, text) {
  const a = h("a", { href: URL.createObjectURL(new Blob([text], { type: "text/plain" })), download: name });
  document.body.append(a); a.click(); a.remove();
}
async function loadTokens() { try { state.tokens = (await api("/api/tokens")).tokens; if (state.view === "add") render(); } catch (_) {} }

/* ---------- the hub ---------- */
function viewAccount() {
  const cur = h("input", { type: "password", autocomplete: "current-password" }), nw = h("input", { type: "password", autocomplete: "new-password" });
  return [h("div", { class: "head" }, h("div", {}, h("h1", {}, "Hub"), h("p", {}, "Version " + (state.fleet?.version || "")))),
    h("section", { class: "panel" }, h("header", {}, h("h2", {}, "Dashboard password")), h("div", { class: "pad" }, h("form", { class: "row", onsubmit: async (e) => {
      e.preventDefault();
      try { await api("/api/password", { method: "POST", body: { current: cur.value, new: nw.value } }); cur.value = nw.value = ""; toast("Password changed"); } catch (x) { toast(x.message); } } },
      h("label", { class: "field" }, "Current", cur), h("label", { class: "field" }, "New (10 characters or more)", nw), h("button", { class: "btn primary", type: "submit" }, "Change password")))),
    h("section", { class: "panel" }, h("header", {}, h("h2", {}, "Put it behind https")), h("div", { class: "pad muted" }, "The hub speaks plain http. Keep it on your own network, or reach it through Tailscale or a reverse proxy such as the Caddy app. The guide has an example."))];
}

/* ---------- rendering and polling ---------- */
function render() {
  if (!state.fleet) return;
  if (document.activeElement && document.activeElement.closest?.(".main") && ["INPUT", "SELECT"].includes(document.activeElement.tagName)) return;
  const views = { fleet: viewFleet, apps: viewApps, updates: viewUpdates, add: viewAdd, account: viewAccount };
  $app.replaceChildren(shell(views[state.view]()));
  if (state.drawer?.data) renderDrawer();
}
async function refresh() {
  try {
    const [fleet, events] = await Promise.all([api("/api/fleet?minutes=" + state.minutes), api("/api/events?limit=10")]);
    state.fleet = fleet; state.events = events.events;
    if (state.drawer) { await loadDrawer(); }
    render();
    state.first = false;
  } catch (e) { if (e.message !== "signed out") console.warn(e.message); }
}
async function boot() {
  try {
    const sess = await api("/api/session");
    if (!sess.signed_in) return showGate();
    state.catalog = await api("/api/catalog");
    await refresh(); loadTokens();
  } catch (e) { if (e.message !== "signed out") $app.replaceChildren(h("div", { class: "gate" }, h("div", { class: "notice bad" }, "The hub could not be reached. " + e.message))); }
}
document.addEventListener("keydown", (e) => { if (e.key === "Escape" && state.drawer) closeDrawer(); });
setInterval(() => { if (state.fleet && !document.hidden) refresh(); }, 8000);
boot();
