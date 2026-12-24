"use strict";
const $ = (id) => document.getElementById(id);
const PROFILES = { bios: "BIOS", leise: "Leise", ausgeglichen: "Ausgeglichen", leistung: "Leistung", fest: "Fest" };
const PRESETS = { Rot: "#ff0000", Orange: "#ff6a00", Gelb: "#ffd000", Grün: "#00ff40", Türkis: "#00d0ff", Blau: "#0040ff", Violett: "#a000ff", Weiß: "#ffffff" };
const EFFECTS = { "Breathing": "Atmen", "Breathing Color": "Atmen", "Rainbow": "Regenbogen", "Rainbow Wave": "Regenbogenwelle", "Rainbow Morph": "Regenbogenwechsel", "Spectrum Cycle": "Farbwechsel", "ColorCycle": "Farbkreis", "Meteor": "Meteor", "Runway": "Lauflicht", "Vortex": "Wirbel", "Crossing Over": "Kreuzung", "Colorful Starry Night": "Bunter Sternenhimmel", "Static Starry Night": "Sternenhimmel", "Big Bang": "Urknall", "Colors Morph": "Farbübergang", "Wave": "Welle", "Random": "Zufall", "Music": "Musik", "Strobe": "Blitzen", "Snow": "Schnee", "Inclined Rain": "Regen", "Reactive": "Tastendruck", "Neon": "Neon", "Pump": "Pumpe", "Color Shift": "Farbe ein und aus", "Color Pulse": "Pulsieren", "Color Wave": "Farbwelle", "Visor": "Pendeln", "Rain": "Regentropfen", "Marquee": "Laufband", "Sequential": "Nacheinander", "Water": "Wasser" };
const api = () => window.pywebview.api;
let busyUntil = 0;          // während der Bedienung nicht vom Server überschreiben
const timers = {};

function el(tag, props = {}, ...children) {
  const node = Object.assign(document.createElement(tag), props);
  node.append(...children);
  return node;
}
function later(key, fn) {
  busyUntil = Date.now() + 1500;
  clearTimeout(timers[key]);
  timers[key] = setTimeout(fn, 120);
}
function slider(label, min, onInput) {
  const out = el("span");
  const input = el("input", { type: "range", min, max: 100, ariaLabel: label });
  const box = el("label", { className: "slider" }, el("span", { textContent: label }), out, input);
  const show = () => { out.textContent = input.value + " %"; };
  input.addEventListener("input", () => { show(); onInput(); });
  return { box, input, set(v) { input.value = v; show(); } };
}

const speeds = {}, lights = {};

function buildSpeed(zone, data) {
  const seg = el("div", { className: "seg", role: "radiogroup", ariaLabel: "Profil " + data.titel });
  const row = { mode: data.modus };
  const send = () => later("s" + zone, () => api().set_speed(zone, row.mode, +row.slider.input.value));
  for (const [mode, text] of Object.entries(PROFILES)) {
    if (mode === "bios" && !data.bios) continue;
    const b = el("button", { textContent: mode === "bios" ? data.automatik ?? text : text });
    b.setAttribute("role", "radio");
    b.dataset.mode = mode;
    b.onclick = () => { row.show(mode); send(); };
    seg.append(b);
  }
  row.slider = slider("Feste Leistung", data.min, send);
  row.show = (mode) => {
    row.mode = mode;
    for (const b of seg.children) b.setAttribute("aria-checked", b.dataset.mode === mode);
    row.slider.input.disabled = mode !== "fest";
    row.slider.box.classList.toggle("off", mode !== "fest");
  };
  row.info = el("p", { className: "ms" });
  row.box = el("div", { className: "row speed" }, el("div", {}, el("h3", { textContent: data.titel }), row.info), seg, row.slider.box);
  $("speeds").append(row.box);
  return row;
}

function buildLight(key, data) {
  const row = {};
  const send = (extra = {}) => later("l" + key, () => api().set_light(key, {
    an: row.on.checked, farbe: row.color.value, effekt: row.effect.value,
    helligkeit: +row.bright.input.value, tempo: +row.speed.input.value, ...extra }));
  row.info = el("p", { className: "ms" });
  row.on = el("input", { type: "checkbox", ariaLabel: data.titel + " an" });
  row.on.onchange = () => send();
  row.color = el("input", { type: "color", ariaLabel: "Eigene Farbe " + data.titel });
  row.color.oninput = () => send();
  const colors = el("div", { className: "colors" }, row.color);
  for (const [name, hex] of Object.entries(PRESETS)) {
    const b = el("button", { title: name, ariaLabel: name }, el("i"));
    b.style.setProperty("--c", hex);
    b.onclick = () => { row.color.value = hex; send(); };
    colors.append(b);
  }
  row.effect = el("select", { ariaLabel: "Effekt " + data.titel });
  row.effect.onchange = () => send();
  row.bright = slider("Helligkeit", 0, send);
  row.speed = slider("Tempo", 0, send);
  row.box = el("div", { className: "row light" },
    el("div", { className: "name" }, el("h3", { textContent: data.titel }), row.info),
    el("label", { className: "switch" }, row.on, el("i")), colors, row.effect, row.bright.box, row.speed.box);
  $("lights").append(row.box);
  return row;
}

const once = {};
function changed(key, value) {        // nur neu zeichnen, wenn sich etwas geändert hat
  const text = JSON.stringify(value);
  if (once[key] === text) return false;
  once[key] = text;
  return true;
}
function fold(closed) {
  $("fold").setAttribute("aria-expanded", !closed);
  $("hw-body").hidden = closed;
  $("hw-short").hidden = !closed;
}
$("fold").onclick = () => {
  const closed = $("fold").getAttribute("aria-expanded") === "true";
  busyUntil = Date.now() + 1500;
  fold(closed);
  api().set_folded(closed);
};
function showHardware(rows, programs) {
  $("hw-short").textContent = rows.length ? `${rows.length} Einträge, ${rows.filter((h) => h.kann.length).length} steuerbar` : "Hardware wird gesucht";
  if (rows.length && changed("hw", rows)) $("hardware").replaceChildren(...rows.map((h) => el("div", { className: "row hw" },
    el("p", { className: "art", textContent: h.art }),
    el("div", {}, el("h3", { textContent: h.name }), el("p", { className: "ms", textContent: h.info })),
    el("p", { className: h.kann.length ? "can" : "can none", textContent: h.kann.length ? h.kann.join(" und ") + " steuerbar" : "Nur Anzeige" }))));
  if (changed("prog", programs)) $("programs").textContent = "Mitgelieferte Programme: " + programs.map((p) => p.name + (p.ok ? "" : " fehlt")).join(", ");
}

function metric(id, value, unit) {
  const node = $("m-" + id);
  node.textContent = value == null ? "–" : Math.round(value).toLocaleString("de-DE");
  if (value != null) node.append(el("small", { textContent: unit }));
}

function render(s) {
  metric("cpu", s.temps.cpu, "°C");
  metric("gpu", s.temps.gpu, "°C");
  $("status").textContent = s.status;
  $("dot").className = "dot " + (s.verbunden ? "ok" : "warn");
  $("warnings").replaceChildren(...s.warnungen.map((t) =>
    el("p", { className: "warning" }, el("i", { className: "dot warn" }), t)));
  for (const [zone, d] of Object.entries(s.drehzahl)) {
    if (!d.bios) {
      if (!$("m-" + zone)) $("metrics").append(el("div", {}, el("h2", { textContent: d.titel }), el("p", { className: "mv", id: "m-" + zone }), el("p", { className: "ms", id: "s-" + zone })));
      metric(zone, d.rpm, "U/min");
      $("s-" + zone).textContent = d.soll == null ? "" : `Leistung ${d.soll} %`;
    }
    const r = speeds[zone] ??= buildSpeed(zone, d);
    r.info.textContent = d.bios ? `${d.ort}${d.rpm == null ? "" : `, ${Math.round(d.rpm).toLocaleString("de-DE")} U/min`}${!d.automatik && !["bios", "fest"].includes(d.modus) ? ". Profil nur bei offenem Programm, danach BIOS" : ""}` : d.ort;
  }
  for (const [zone, r] of Object.entries(speeds)) r.box.hidden = !(zone in s.drehzahl);
  $("hub").hidden = !s.hub;
  showHardware(s.hardware, s.programme);
  if (s.anschluesse.length) $("ports").textContent = `Für die Beleuchtung am Lian Li Hub. Lüfter drehen an Anschluss ${s.anschluesse.join(", ")}.`;
  for (const [key, d] of Object.entries(s.licht)) {
    const r = lights[key] ??= buildLight(key, d);
    r.info.textContent = r.info.title = d.gefunden && !d.gesetzt ? "Noch nicht eingestellt, bleibt unverändert" : d.info;
    r.box.classList.toggle("off", !d.gefunden && s.verbunden);
    r.box.hidden = !d.gefunden && !d.gesetzt;
  }
  if (Date.now() < busyUntil) return;
  fold(s.eingeklappt);
  for (const [zone, d] of Object.entries(s.drehzahl)) {
    const r = speeds[zone];
    r.show(d.modus);
    r.slider.set(d.fest);
  }
  for (const [key, d] of Object.entries(s.licht)) {
    const r = lights[key];
    const list = d.effekte.includes(d.effekt) ? d.effekte : [...d.effekte, d.effekt];
    if (r.list !== list.join()) {
      r.list = list.join();
      r.effect.replaceChildren(...list.map((e) => el("option", { value: e, textContent: EFFECTS[e] ?? e })));
    }
    r.on.checked = d.an;
    r.color.value = d.farbe.toLowerCase();
    r.effect.value = d.effekt;
    r.bright.set(d.helligkeit);
    r.speed.set(d.tempo);
  }
  s.luefter_anzahl.forEach((n, i) => { if (document.activeElement !== fanInputs[i]) fanInputs[i].value = n; });
}

const fanInputs = [1, 2, 3, 4].map((n) => {
  const input = el("input", { type: "number", min: 0, max: 6, value: 0 });
  input.onchange = () => later("fans", () => api().set_fans(fanInputs.map((f) => +f.value || 0)));
  $("fans").append(el("label", {}, "Nr. " + n, input));
  return input;
});

async function all(values) {
  await api().set_light("alle", values);
  busyUntil = 0;
  render(await api().state());
}
$("all-color").oninput = (e) => later("all", () => all({ an: true, farbe: e.target.value, effekt: "Eine Farbe" }));
$("all-on").onclick = () => all({ an: true });
$("all-off").onclick = () => all({ an: false });
$("connect").onclick = $("scan").onclick = () => api().connect();
$("autostart").onchange = async (e) => { e.target.checked = await api().set_autostart(e.target.checked); };

let updateFound = false;
$("update").onclick = async () => {
  const b = $("update"), info = $("update-info");
  b.disabled = true;
  info.textContent = updateFound ? "Update wird geladen" : "Suche nach Updates";
  const r = updateFound ? await api().install_update() : await api().check_update();
  updateFound = Boolean(r.neu);
  info.textContent = r.fehler ?? (r.neu ? `Version ${r.neu} ist verfügbar` : r.startet ? "Update wird installiert, das Programm startet neu" : "Du hast die neueste Version");
  b.textContent = r.neu ? "Jetzt installieren" : "Nach Updates suchen";
  b.disabled = Boolean(r.startet);
};

async function poll() {
  try { render(await api().state()); } catch (e) { $("status").textContent = "Fehler: " + e.message; }
  setTimeout(poll, 1000);
}
window.addEventListener("pywebviewready", async () => {
  poll();
  $("update-info").textContent = "Installiert ist Version " + await api().version();
  $("autostart").checked = await api().autostart();
});
