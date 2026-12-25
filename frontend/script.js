"use strict";
const $ = (s, root = document) => root.querySelector(s);
const $$ = (s, root = document) => [...root.querySelectorAll(s)];
const esc = v => String(v ?? "").replace(/[&<>"']/g, c => `&#${c.charCodeAt(0)};`);
const icon = (name, cls = "") => `<svg class="${cls}" aria-hidden="true"><use href="/vendor/icons.svg#${name}"/></svg>`;

const CARDS = [
  ["temperature", "thermometer-simple"], ["humidity", "drop-half"], ["voltage", "battery-charging"],
  ["current", "lightning"], ["vibration", "vibrate"], ["gas_adc", "wind"],
  ["left_distance", "broadcast"], ["nearby"], ["right_distance", "broadcast"],
];
/* Smallest height of each graph's scale, in the reading's own unit. */
const FLOOR = { temperature: 4, humidity: 10, voltage: 1, current: 1, vibration: 12, gas_adc: 120, left_distance: 40, right_distance: 40 };
const DIGITS = { temperature: 1, humidity: 0, voltage: 2, current: 2, vibration: 0, gas_adc: 0, left_distance: 1, right_distance: 1 };
const STATUS_ICON = { Normal: "check-circle-fill", Warning: "warning-fill", Critical: "warning-octagon-fill" };
const LIMITS = ["low_critical", "low_warning", "high_warning", "high_critical"];
const LIMIT_NAMES = ["Critical below", "Warn below", "Warn above", "Critical above"];

let state = null, presets = null, online = true;
const sparks = {};

async function api(path, data) {
  const options = data && { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(data) };
  const response = await fetch(path, options);
  const result = await response.json().catch(() => ({}));
  if (!response.ok) throw new Error(result.error || "Something went wrong");
  return result;
}
function toast(text) {
  const box = $("#toast");
  box.textContent = text; box.hidden = false;
  clearTimeout(toast.timer); toast.timer = setTimeout(() => { box.hidden = true; }, 4000);
}
async function send(path, data) {
  try { show(await api(path, data)); return true; } catch (error) { toast(error.message); return false; }
}
const number = (field, v) => v == null ? "–" : v.toFixed(DIGITS[field]);

/* ---------- live screen ---------- */
function buildCards() {
  $("#cards").innerHTML = CARDS.map(([field, symbol]) => field === "nearby"
    ? `<div class="card nearby" id="nearby" role="img"></div>`
    : `<article class="card reading" id="card-${field}">
        <header>${icon(symbol)}<h2></h2><span class="chip"></span></header>
        <div class="value"></div><div class="spark"><canvas></canvas></div><footer><span></span><span></span></footer>
      </article>`).join("");
}

function limitsOf(field, config = state.config) {
  if (field.endsWith("distance")) return [{ value: config.obstacle_cm, name: "Obstacle" }];
  const table = config.limits[field], now = table.any || table[config.engine];
  return LIMITS.map(k => ({ value: now[k], name: k.endsWith("critical") ? "Critical" : "Warning" })).filter(l => l.value != null);
}

function chipText(p) {
  if (p.field.endsWith("distance") || p.status === "Insufficient Data") return p.note === "Missing from the last update" ? "Missing" : p.note;
  return p.status;
}
function ago(seconds) {
  if (seconds < 2) return "Now";
  return seconds < 90 ? `${Math.round(seconds)} s ago` : `${Math.round(seconds / 60)} min ago`;
}

function drawCard(field) {
  const p = state.params[field], card = $(`#card-${field}`);
  $("h2", card).textContent = p.name;
  const chip = $(".chip", card);
  chip.className = `chip is-${p.status.replace(" ", "-")}`;
  chip.innerHTML = (STATUS_ICON[p.status] ? icon(STATUS_ICON[p.status]) : "") + esc(chipText(p));
  chip.hidden = state.state === "idle" && !p.time;
  chip.title = p.raw ? `Received: ${p.raw}` : p.device_status ? `ESP32 reports: ${p.device_status}` : "";
  card.classList.toggle("old", ["Stale", "Missing from the last update"].includes(p.note));
  $(".value", card).innerHTML = `${number(field, p.value)}<small>${p.value == null ? "" : esc(p.unit)}</small>`;
  const [left, right] = $$("footer span", card);
  if (p.reference) {
    const text = field.endsWith("distance") ? `Clear ${p.reference.toLowerCase()}` : `Normal ${p.reference.replace(/^[A-Z]/, c => c.toLowerCase())}`;
    const change = p.change == null ? "" : `${p.change > 0 ? "+" : ""}${p.change}%`;
    left.textContent = change ? `${text.replace("Normal up", "Up")}, now ${change}` : text;
    left.title = change ? `${change} from the recorded baseline` : "";
  } else if (!$("button", left)) {
    left.innerHTML = `<button class="link" data-setup="${field}">${field === "humidity" ? "Add a range" : "Set range"}</button>`;
  }
  right.textContent = p.time ? ago(state.now - p.time) : "";
  sparks[field] ??= lineChart($("canvas", card), [p.name], p.unit, true);
  fillChart(sparks[field], [p.trend], limitsOf(field).filter(l => l.name !== "Critical"), FLOOR[field]);
}

/* Top view of the car's nose. The arcs move with the two measured distances. */
function drawNearby() {
  const arc = (cx, r, from, to) => {
    const at = a => `${(cx + r * Math.sin(a)).toFixed(1)} ${(150 - r * Math.cos(a)).toFixed(1)}`;
    return `M${at(from)}A${r} ${r} 0 0 1 ${at(to)}`;
  };
  const MAX = 128, reach = cm => 14 + (MAX - 14) * Math.sqrt(Math.min(cm, 200) / 200);
  const side = (field, cx, from, to) => {
    const p = state.params[field], ok = p.value != null && p.status !== "Insufficient Data";
    return `<path class="beam" d="${arc(cx, MAX, from, to)}L${cx} 150Z"/>
      <path class="zone" d="${arc(cx, reach(state.config.obstacle_cm), from, to)}"/>
      ${ok ? `<path class="echo ${p.note === "Obstacle" ? "near" : ""}" d="${arc(cx, reach(p.value), from + .06, to - .06)}"/>` : ""}`;
  };
  const say = f => `${state.params[f].name}: ${state.params[f].note}`;
  const box = $("#nearby");
  box.setAttribute("aria-label", `${say("left_distance")}. ${say("right_distance")}.`);
  box.innerHTML = `<svg viewBox="0 0 320 196" preserveAspectRatio="xMidYMax meet">
    ${side("left_distance", 132, -.78, .02)}${side("right_distance", 188, -.02, .78)}
    <path class="body" d="M112 200v-32c0-16 9-25 24-27 16-2 32-2 48 0 15 2 24 11 24 27v32z"/>
    <path class="glass" d="M124 200c1-9 4-14 10-15 17-3 35-3 52 0 6 1 9 6 10 15z"/></svg>`;
}

function drawHealth() {
  const box = $("#health"), h = state.health;
  const idle = state.state === "idle";
  box.classList.toggle("start", idle);
  if (idle) {
    if ($("[data-start]", box)) return;
    box.innerHTML = `<div><strong class="title">Connect the ESP32 to start</strong><p>Close the Arduino Serial Monitor first. Only one program can read the port.</p></div>
      <div class="actions"><button class="button" data-start="simulation">Try with simulated data</button><button class="button key" data-start="ports">Choose port</button></div>`;
    return;
  }
  const names = f => f.map(p => p.name.toLowerCase()).join(" and ").replace(/^./, c => c.toUpperCase());
  const bad = h.parts.filter(p => p.status === "Critical"), warn = h.parts.filter(p => p.status === "Warning");
  const missing = h.parts.filter(p => p.status === "Insufficient Data");
  const look = {
    GOOD: ["Good", "Normal", missing.length ? `${names(missing)} not judged` : "All judged readings are in range"],
    WARNING: ["Warning", "Warning", `${names(warn)} need${warn.length > 1 ? "" : "s"} attention`],
    CRITICAL: ["Critical", "Critical", `${names(bad)} past the critical limit`],
    "INSUFFICIENT DATA": ["Insufficient data", "none", `${h.parts.length - missing.length} of ${h.parts.length} readings can be judged`],
  }[h.overall];
  box.innerHTML = `<div class="verdict ink-${look[1]}">${icon(STATUS_ICON[look[1]] || "circle-dashed")}<div style="color:var(--ink)"><strong>${look[0]}</strong><span>${esc(look[2])}</span></div></div>
    <div><div class="score"><b>${h.score == null ? "No health score yet" : `Health score ${h.score} of 100`}</b><span>${h.coverage}% of the score has data</span></div>
    <div class="weights">${h.parts.map(p => `<div class="${p.status.split(" ")[0]}" style="flex:${p.weight}" title="${esc(p.name)}: ${esc(p.status)}, ${p.weight}% weight"><i></i><span>${esc(p.name.replace(" sensor", ""))}</span></div>`).join("")}</div></div>`;
}

let findingsKey = "";
const opened = new Map();
function drawFindings() {
  const all = Object.values(state.params), rank = { Critical: 0, Warning: 1 };
  const found = all.filter(p => p.finding).sort((a, b) => rank[a.status] - rank[b.status]);
  const judged = all.some(p => p.status === "Normal" && !p.field.endsWith("distance"));
  const silent = state.stale || state.state === "disconnected";
  const pending = state.state === "idle" || silent ? [] : all.filter(p => p.status === "Insufficient Data");
  const key = JSON.stringify([state.state === "idle", silent, judged, found.map(p => [p.field, p.status, p.finding.title]), pending.map(p => [p.field, p.note])]);
  if (key !== findingsKey) {
    findingsKey = key;
    const list = items => items.map(i => `<li>${esc(i)}</li>`).join("");
    $("#findings").innerHTML = (found.map((p, i) => `<details class="finding" data-field="${p.field}" ${opened.get(p.field) ?? i === 0 ? "open" : ""}>
        <summary>${icon(STATUS_ICON[p.status], `ink-${p.status}`)}<span>${esc(p.finding.title)}<span class="sr">, ${p.status}</span></span><b></b>${icon("caret-down", "caret")}</summary>
        <div class="more"><h3>Possible causes</h3><ul>${list(p.finding.causes)}</ul><h3>Recommended checks</h3><ul>${list(p.finding.checks)}</ul><p class="note">${esc(p.finding.limit)}</p></div></details>`).join("")
      || (state.state === "idle" ? `<div class="calm">${icon("circle-dashed", "ink-none")}Waiting for readings</div>`
        : silent ? `<div class="calm">${icon("plugs", "ink-none")}No new data. Check the ESP32 and its cable.</div>`
        : judged ? `<div class="calm">${icon("check-circle-fill", "ink-Normal")}No reading is outside its range</div>` : ""))
      + (pending.length ? `<div class="pending"><h3>Not judged yet</h3>${pending.map(p => `<div>${esc(p.name)}${p.note === "Needs a range" ? `<button class="button small" data-setup="${p.field}">Set range</button>` : `<span>${esc(p.note)}</span>`}</div>`).join("")}</div>` : "");
  }
  for (const p of found) $(`[data-field="${p.field}"] b`).textContent = `${number(p.field, p.value)} ${p.unit}`;
}
$("#findings").addEventListener("click", e => {
  const box = e.target.closest("summary")?.parentElement;
  if (box) opened.set(box.dataset.field, !box.open);
});

function drawTop() {
  const sim = state.source === "simulation";
  const [cls, text] = !online ? ["off", "Dashboard stopped"]
    : state.state === "connected" ? state.stale ? ["wait", "No new data"] : [state.last_data ? "on" : "wait", state.last_data ? (sim ? "Simulated data" : "ESP32 connected") : "Waiting for data"]
    : state.state === "connecting" ? ["wait", "Connecting"]
    : state.state === "disconnected" ? ["off", "ESP32 disconnected"] : ["", "Not connected"];
  $("#connection .dot").className = `dot ${cls}`;
  $("#connection span").textContent = text;
  $("#last").textContent = !online ? "Run start.command again" : state.message || (state.last_data ? `Last data ${time(state.last_data * 1000)}` : "");
  for (const b of $$("[data-engine]")) b.setAttribute("aria-pressed", b.dataset.engine === state.config.engine);
}

function show(next) {
  state = next; online = true;
  drawTop(); drawHealth(); drawFindings(); drawNearby();
  for (const [field] of CARDS) if (field !== "nearby") drawCard(field);
}
async function poll() {
  try { show(await api("/api/state")); }
  catch { online = false; if (state) drawTop(); }
  if ($("#serial").open) await readSerial().catch(() => {});
  setTimeout(poll, 1000);
}

/* ---------- connection menu ---------- */
const menu = $("#connection-menu");
function closeMenu() { menu.hidden = true; $("#connection").setAttribute("aria-expanded", "false"); }
async function openMenu() {
  let ports = [];
  try { ports = await api("/api/ports"); } catch (error) { return toast("The dashboard program is not running"); }
  const active = state.state !== "idle";
  menu.innerHTML = (ports.length ? ports.map(p => `<button data-port="${esc(p.port)}">${icon(active && p.port === state.port ? "check" : "plugs")}<span>${esc(p.name)}</span><small>${esc(p.chip || "")}</small></button>`).join("")
      : `<p>No USB serial device found. Plug in the ESP32 with a data cable.</p>`)
    + `<button data-start="simulation">${icon("play")}<span>Simulated data</span></button><button data-start="faults">${icon("warning")}<span>Simulated faults</span></button>`
    + (active ? `<button data-stop>${icon("x")}<span>Disconnect</span></button>` : "");
  menu.hidden = false; $("#connection").setAttribute("aria-expanded", "true");
  $("button", menu).focus({ focusVisible: false });
}
document.addEventListener("click", async e => {
  const t = e.target.closest("button");
  if (!e.target.closest(".menu-anchor") && t?.dataset.start !== "ports") closeMenu();
  if (!t) return;
  if (t.id === "connection") menu.hidden ? openMenu() : closeMenu();
  else if (t.dataset.start === "ports") openMenu();
  else if (t.dataset.start === "simulation") { closeMenu(); send("/api/connect", { source: "simulation" }); }
  else if (t.dataset.start === "faults") { closeMenu(); send("/api/connect", { source: "simulation", faults: true }); }
  else if (t.dataset.port) { closeMenu(); send("/api/connect", { port: t.dataset.port }); }
  else if ("stop" in t.dataset) { closeMenu(); send("/api/disconnect", {}); }
  else if (t.dataset.engine) send("/api/settings", { engine: t.dataset.engine });
  else if (t.dataset.setup) openSetup(t.dataset.setup);
  else if (t.dataset.screen) go(t.dataset.screen);
  else if ("close" in t.dataset) t.closest("dialog").close();
});
document.addEventListener("keydown", e => { if (e.key === "Escape" && !menu.hidden) { closeMenu(); $("#connection").focus(); } });
for (const d of $$("dialog")) d.addEventListener("click", e => { if (e.target === d) d.close(); });

/* ---------- setup ---------- */
const limitInputs = (field, st, keys, values) => keys.map(k => `<input inputmode="decimal" autocomplete="off" placeholder="None" data-limit="${field}.${st}.${k}" value="${values[k] ?? ""}" aria-label="${esc(state.params[field].name)} ${LIMIT_NAMES[LIMITS.indexOf(k)].toLowerCase()}${st === "any" ? "" : `, engine ${st}`}">`).join("");
const heads = keys => keys.map(k => `<span>${LIMIT_NAMES[LIMITS.indexOf(k)]}</span>`).join("");

function setupBlock(field) {
  const p = state.params[field], c = state.config, title = `<h3>${p.name}, ${esc(p.unit)}</h3>`;
  if (field === "vibration" || field === "gas_adc") {
    const high = LIMITS.slice(2);
    return `<div class="param" id="set-${field}"><div>${title}<button class="button small" type="button" data-baseline="${field}">Record baseline now</button></div>
      <div class="limits above"><span>Baseline</span>${heads(high)}<input inputmode="decimal" autocomplete="off" placeholder="None" data-base="${field}" value="${c.baselines[field] ?? ""}" aria-label="${p.name} baseline">${limitInputs(field, "any", high, c.limits[field].any)}</div></div>`;
  }
  const choose = presets[field] ? `<label class="select"><span class="sr">What the ${p.name.toLowerCase()} sensor measures</span><select data-source="${field}">${Object.entries(presets[field]).map(([k, v]) => `<option value="${k}" ${k === c.sources[field] ? "selected" : ""}>${esc(v.name)}</option>`).join("")}</select>${icon("caret-down")}</label>` : "";
  const states = Object.keys(c.limits[field]), single = states[0] === "any";
  return `<div class="param" id="set-${field}"><div>${title}${choose}</div>
    <div class="limits ${single ? "single" : ""}">${single ? "" : "<b></b>"}${heads(LIMITS)}${states.map(s => (single ? "" : `<span>Engine ${s}</span>`) + limitInputs(field, s, LIMITS, c.limits[field][s])).join("")}</div>
    ${field === "temperature" ? `<p class="hint" ${c.sources.temperature === "coolant" ? "" : "hidden"}>A DHT11 or DHT22 measures air. Use this only with a rated coolant sensor.</p>` : ""}</div>`;
}
async function openSetup(field) {
  try { presets ??= await api("/api/presets"); } catch (error) { return toast("The dashboard program is not running"); }
  const c = state.config;
  $("#setup-tag").hidden = state.source !== "simulation";
  $("#setup-error").textContent = "";
  $("#setup-body").innerHTML = ["voltage", "current", "temperature", "vibration", "gas_adc", "humidity"].map(setupBlock).join("")
    + `<div class="param"><div><h3>Obstacle distance, cm</h3><input class="short" inputmode="decimal" data-plain="obstacle_cm" value="${c.obstacle_cm}" aria-label="Obstacle distance in centimetres"></div></div>
       <div class="param"><div><h3>Mark data stale after, seconds</h3><input class="short" inputmode="decimal" data-plain="stale_after" value="${c.stale_after}" aria-label="Seconds until data is stale"></div></div>
       <div class="param"><details><summary>Serial labels</summary><div class="labels"><p>If a reading is not recognised, copy the exact words the ESP32 prints before its value.</p>${Object.values(state.params).map(p => `<span>${p.name}</span><input data-label="${p.field}" value="${esc(c.labels[p.field])}" maxlength="40" autocomplete="off" placeholder="Automatic" aria-label="Serial label for ${p.name}">`).join("")}</div></details></div>`;
  if (!$("#setup").open) $("#setup").showModal();
  const target = field && $(`#set-${field}`);
  if (target) { target.scrollIntoView({ block: "start" }); $("select, input", target).focus(); }
}
$("#open-setup").addEventListener("click", () => openSetup());
$("#setup-body").addEventListener("change", e => {
  const field = e.target.dataset.source;
  if (!field) return;
  for (const [st, values] of Object.entries(presets[field][e.target.value])) if (typeof values === "object")
    for (const k of LIMITS) $(`[data-limit="${field}.${st}.${k}"]`).value = values[k] ?? "";
  if (field === "temperature") $("#set-temperature .hint").hidden = e.target.value !== "coolant";
});
$("#setup-body").addEventListener("click", async e => {
  const field = e.target.closest("[data-baseline]")?.dataset.baseline;
  if (!field) return;
  try {
    show(await api("/api/baseline", { field }));
    /* Only this block changes, so unsaved edits elsewhere stay. */
    $(`#set-${field}`).outerHTML = setupBlock(field);
    $("#setup-error").textContent = "";
    toast(`${state.params[field].name} baseline saved`);
  } catch (error) { $("#setup-error").textContent = error.message; }
});
$("#setup-form").addEventListener("submit", async e => {
  e.preventDefault();
  const read = input => {
    const text = input.value.trim().replace(",", ".");
    if (!text) return null;
    if (!Number.isFinite(+text)) { input.focus(); throw new Error(`"${input.value}" is not a number`); }
    return +text;
  };
  try {
    const change = { limits: {}, sources: {}, baselines: {}, labels: {} };
    for (const i of $$("[data-limit]")) {
      const [field, st, key] = i.dataset.limit.split(".");
      ((change.limits[field] ??= {})[st] ??= {})[key] = read(i);
    }
    for (const i of $$("[data-source]")) change.sources[i.dataset.source] = i.value;
    for (const i of $$("[data-base]")) change.baselines[i.dataset.base] = read(i);
    for (const i of $$("[data-label]")) change.labels[i.dataset.label] = i.value;
    for (const i of $$("[data-plain]")) change[i.dataset.plain] = read(i);
    show(await api("/api/settings", change));
    $("#setup").close();
  } catch (error) { $("#setup-error").textContent = error.message; }
});

/* ---------- serial output ---------- */
let serialSeen = 0, serialSession = null;
async function readSerial() {
  const box = $("#console");
  if (serialSession !== state.session) { serialSession = state.session; serialSeen = 0; box.textContent = ""; }
  const lines = await api(`/api/serial?after=${serialSeen}`);
  if (!lines.length) {
    if (!box.children.length) box.innerHTML = "<p>Nothing received yet.</p>";
    return;
  }
  if ($("p", box)) box.textContent = "";
  serialSeen = lines.at(-1).n;
  const atEnd = box.scrollHeight - box.scrollTop - box.clientHeight < 40;
  box.insertAdjacentHTML("beforeend", lines.map(l => {
    const read = Object.entries(l.fields);
    return `<div class="${read.length ? "read" : ""}"><span>${esc(l.text)}</span>${read.map(([k, v]) => `<em class="${v == null ? "bad" : ""}">${esc(k)}${v == null ? ", invalid" : ""}</em>`).join("")}</div>`;
  }).join(""));
  while (box.children.length > 400) box.firstChild.remove();
  if (atEnd) box.scrollTop = box.scrollHeight;
}
$("#open-serial").addEventListener("click", () => { $("#serial").showModal(); readSerial().then(() => { $("#console").scrollTop = 1e9; }).catch(() => toast("The dashboard program is not running")); });

/* ---------- history ---------- */
const HISTORY = [["temperature"], ["voltage"], ["current"], ["vibration"], ["gas_adc"], ["left_distance", "right_distance"]];
const big = {};
let minutes = "5", sessions = [], historyTimer;

function go(screen) {
  for (const b of $$("[data-screen]")) b.dataset.screen === screen ? b.setAttribute("aria-current", "page") : b.removeAttribute("aria-current");
  $("#live").hidden = screen !== "live"; $("#history").hidden = screen !== "history";
  history.replaceState(null, "", screen === "history" ? "#history" : "#");
  clearTimeout(historyTimer);
  if (screen === "history") drawHistory();
}
function buildHistory() {
  $("#charts").innerHTML = HISTORY.map(fields => {
    const p = state.params[fields[0]], two = fields.length > 1;
    return `<article class="card chart"><header><h2>${two ? "Distance" : p.name}, ${esc(p.unit)}</h2>${two ? `<span class="key-item"><i></i>Left</span><span class="key-item two"><i></i>Right</span>` : ""}</header><div class="plot"><canvas id="big-${fields[0]}" role="img" aria-label="${two ? "Distance" : p.name} over time. The Table view lists the same readings."></canvas></div></article>`;
  }).join("");
  for (const fields of HISTORY) big[fields[0]] = lineChart($(`#big-${fields[0]}`), fields.length > 1 ? ["Left", "Right"] : [state.params[fields[0]].name], state.params[fields[0]].unit, false);
}
async function drawHistory() {
  clearTimeout(historyTimer);
  try {
    if (!state) state = await api("/api/state");
    if (!Object.keys(big).length) buildHistory();
    sessions = await api("/api/sessions");
    const none = !sessions.length;
    $("#no-history").hidden = !none; $("#history-body").hidden = none; $(".filters").hidden = none;
    if (!none) {
      const pick = $("#session"), chosen = pick.value;
      const day = t => new Date(t * 1000).toLocaleDateString([], { day: "numeric", month: "short" });
      const options = sessions.map(s => `<option value="${s.id}">${day(s.started)}, ${time(s.started * 1000, false)}${s.id === state.session ? ", live" : ""}${s.source === "simulation" ? " (simulated)" : ""}</option>`).join("");
      if (pick.dataset.key !== options) { pick.innerHTML = options; pick.dataset.key = options; }
      if (sessions.some(s => String(s.id) === chosen)) pick.value = chosen;
      const id = pick.value, session = sessions.find(s => String(s.id) === id);
      const [data, events] = await Promise.all([api(`/api/sessions/${id}/history${minutes ? `?minutes=${minutes}` : ""}`), api(`/api/sessions/${id}/diagnostics`)]);
      for (const fields of HISTORY) fillChart(big[fields[0]], fields.map(f => data.series[f]), session.source === state.source ? limitsOf(fields[0]) : [], FLOOR[fields[0]]);
      $("#csv").href = `/api/sessions/${id}/readings.csv`; $("#report").href = `/api/sessions/${id}/report`;
      drawTables(data.rows, events);
    }
  } catch (error) { toast(online ? error.message : "The dashboard program is not running"); }
  if (!$("#history").hidden) historyTimer = setTimeout(drawHistory, 3000);
}
function drawTables(rows, events) {
  const fields = Object.values(state.params);
  $("#readings table").innerHTML = `<thead><tr><th>Time</th>${fields.map(p => `<th class="num">${p.name}, ${esc(p.unit)}</th>`).join("")}</tr></thead><tbody>${rows.map(r => {
    const bad = r.invalid ? JSON.parse(r.invalid) : {};
    return `<tr><td>${time(r.timestamp * 1000)}</td>${fields.map(p => `<td class="num" ${p.field in bad ? `title="Received: ${esc(bad[p.field])}"` : ""}>${r[p.field] != null ? number(p.field, r[p.field]) : p.field in bad ? "Invalid" : "Missing"}</td>`).join("")}</tr>`;
  }).join("")}</tbody>`;
  $("#events table").innerHTML = `<thead><tr><th>Time</th><th>Parameter</th><th class="num">Reading</th><th>Status</th><th>Detail</th><th>Recommended checks</th></tr></thead><tbody>${events.slice(0, 100).map(v => `<tr><td>${time(v.timestamp * 1000)}</td><td>${esc(state.params[v.parameter].name)}</td><td class="num">${v.reading == null ? "None" : `${number(v.parameter, v.reading)} ${esc(state.params[v.parameter].unit)}`}</td><td><span class="chip is-${v.status.replace(" ", "-")}">${STATUS_ICON[v.status] ? icon(STATUS_ICON[v.status]) : ""}${esc(v.status === "Insufficient Data" ? "Insufficient data" : v.status)}</span></td><td class="wide">${esc(v.note || "In range")}</td><td class="wide">${esc((v.recommendation || "").split("; ")[0])}</td></tr>`).join("")}</tbody>`;
}
$("#session").addEventListener("change", drawHistory);
function press(group, button) { for (const b of $$("button", group)) b.setAttribute("aria-pressed", b === button); }
$("#range").addEventListener("click", e => { const b = e.target.closest("button"); if (b) { minutes = b.dataset.minutes; press($("#range"), b); drawHistory(); } });
$("#view").addEventListener("click", e => {
  const b = e.target.closest("button"); if (!b) return;
  press($("#view"), b);
  $("#charts").hidden = b.dataset.view !== "charts"; $("#readings").hidden = b.dataset.view !== "table";
});

/* Chart colours are read once, so follow a light/dark change with a reload. */
matchMedia("(prefers-color-scheme: dark)").addEventListener("change", () => location.reload());

buildCards();
document.fonts.load("14px Geist").finally(() => poll().then(() => { if (location.hash === "#history" && state) go("history"); }));
