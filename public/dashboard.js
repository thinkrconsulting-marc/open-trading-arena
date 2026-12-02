"use strict";

const byId = (id) => document.getElementById(id);
const setText = (id, value) => { byId(id).textContent = value; };
const amount = new Intl.NumberFormat("nl-BE", { style: "currency", currency: "EUR" });
const quantityFormat = new Intl.NumberFormat("nl-BE", { maximumFractionDigits: 10 });
const percentFormat = new Intl.NumberFormat("nl-BE", { style: "percent", maximumFractionDigits: 2 });
const dateFormat = new Intl.DateTimeFormat("nl-BE", {
  dateStyle: "short", timeStyle: "medium", timeZone: "Europe/Brussels"
});
const shortDate = new Intl.DateTimeFormat("nl-BE", {
  day: "2-digit", month: "short", timeZone: "Europe/Brussels"
});
const eventLabels = { START: "Startkapitaal", INTENT: "Orderbeslissing", FILL: "Uitvoering",
  SKIP: "Overgeslagen", HOLD: "Aanhouden", OBSERVATION: "Marktobservatie" };
const stateLabels = { waiting: "In afwachting", active: "Actief", blocked: "Geblokkeerd" };
const pageSize = 12;
let eventsLimit = pageSize;
let snapshot = null;
let busy = false;

function numeric(value) {
  return (typeof value === "number" || (typeof value === "string" && value.trim() !== "")) &&
    Number.isFinite(Number(value));
}
function money(cents) { return numeric(cents) ? amount.format(Number(cents) / 100) : "—"; }
function dateLabel(raw) {
  const parsed = Date.parse(raw);
  return Number.isFinite(parsed) ? dateFormat.format(parsed) : "—";
}
function node(tag, value, className) {
  const result = document.createElement(tag);
  if (value !== undefined) result.textContent = value;
  if (className) result.className = className;
  return result;
}
function tableRow(values, rightAligned) {
  const row = node("tr");
  values.forEach((value, index) => row.append(node("td", value, rightAligned.includes(index) ? "num" : "")));
  return row;
}
function emptyMessage(id, show, text) {
  const element = byId(id);
  element.textContent = text;
  element.hidden = !show;
}
function drawAccount(status) {
  const equity = status.equity_cents;
  const capital = status.starting_cash_cents;
  const result = numeric(equity) && numeric(capital) ? equity - capital : null;
  const cash = status.cash_cents;
  const valuesKnown = numeric(cash) && numeric(equity);
  setText("equity", money(equity));
  setText("cash", money(cash));
  setText("invested", money(valuesKnown ? equity - cash : null));
  setText("capital", money(capital));
  setText("profit", money(result));
  setText("fees", money(status.fees_cents));
  setText("trade-count", numeric(status.trade_count) ? String(status.trade_count) : "—");
  setText("return-line", result !== null && capital > 0
    ? percentFormat.format(result / capital) + " sinds de start"
    : "Volledige waardering nog niet beschikbaar");
  const fraction = valuesKnown && equity > 0 ? Math.max(0, Math.min(1, cash / equity)) : 0;
  byId("allocation-bar").style.width = (fraction * 100) + "%";
}
function drawSession(status) {
  const stale = Number.isFinite(Date.parse(status.as_of)) && Date.now() - Date.parse(status.as_of) > 45 * 60 * 1000;
  setText("engine-state", stale ? "Geen cyclus sinds meer dan 45 min." : stateLabels[status.state] || "Onbekend");
  setText("engine-message", status.message || "");
  setText("cycle", dateLabel(status.as_of));
  byId("light").className = "state-light " + (stale ? "blocked" : Object.hasOwn(stateLabels, status.state) ? status.state : "");
  const link = byId("repo-link");
  try {
    const url = new URL(status.repo_url);
    if (url.protocol !== "https:" || url.hostname !== "github.com") throw new Error("Onbekende bron");
    link.href = url.href;
    link.hidden = false;
  } catch { link.removeAttribute("href"); link.hidden = true; }
}
function svg(tag, attributes, value) {
  const el = document.createElementNS("http://www.w3.org/2000/svg", tag);
  for (const [key, val] of Object.entries(attributes)) el.setAttribute(key, String(val));
  if (value !== undefined) el.textContent = value;
  return el;
}
function plotSeries(frame, points, width) {
  const left = 5, right = width - 94, top = 14, bottom = 127;
  const times = points.map(p => p.time);
  const values = points.map(p => p.value);
  const low = values.reduce((a, b) => Math.min(a, b)), high = values.reduce((a, b) => Math.max(a, b));
  const padding = Math.max(100, (high - low) * .18, Math.abs(high) * .001);
  const yBottom = low - padding, yTop = high + padding;
  const x = t => times.at(-1) === times[0] ? left + 6 : left + (t - times[0]) / (times.at(-1) - times[0]) * (right - left);
  const y = v => bottom - (v - yBottom) / (yTop - yBottom) * (bottom - top);
  for (const fraction of [0, .5, 1]) {
    const level = yBottom + (yTop - yBottom) * fraction;
    frame.append(svg("line", { x1:left, y1:y(level), x2:right, y2:y(level), stroke:"#d9dfd2", "stroke-dasharray":"3 4" }));
    frame.append(svg("text", { x:width-2, y:y(level)+4, fill:"#53645b", "font-size":11, "text-anchor":"end" }, money(Math.round(level))));
  }
  const coords = points.map(p => [x(p.time), y(p.value)]);
  if (points.length > 1) {
    const line = coords.map(([px, py], i) => (i ? "L" : "M") + px + " " + py).join(" ");
    frame.append(svg("path", { d:line + " L" + coords.at(-1)[0] + " " + bottom + " L" + coords[0][0] + " " + bottom + " Z", fill:"#b8d7a4", "fill-opacity":.28 }));
    frame.append(svg("path", { d:line, fill:"none", stroke:"#397348", "stroke-width":2.3 }));
  }
  const [lastX, lastY] = coords.at(-1);
  frame.append(svg("circle", { cx:lastX, cy:lastY, r:4, fill:"#397348" }));
  frame.append(svg("text",{ x:left, y:151, fill:"#53645b", "font-size":11 },shortDate.format(times[0])));
  if (shortDate.format(times[0]) !== shortDate.format(times.at(-1))) {
    frame.append(svg("text",{ x:right, y:151, fill:"#53645b", "font-size":11, "text-anchor":"end" },shortDate.format(times.at(-1))));
  }
}
function drawChart(history) {
  const target = byId("chart");
  const points = history.filter(p => numeric(p.equity_cents) && Number.isFinite(Date.parse(p.at)))
    .map(p => ({ time: Date.parse(p.at), value: Number(p.equity_cents) })).sort((a,b) => a.time-b.time);
  if (!points.length) {
    target.replaceChildren(node("p", "Wachten op de eerste vastgelegde waardering.", "graph-empty"));
    setText("chart-note", "");
    return;
  }
  const width = Math.max(245, Math.round(target.clientWidth));
  const frame = svg("svg", { viewBox:"0 0 " + width + " 160", role:"img",
    "aria-label":"Portefeuillewaarde van " + money(points[0].value) + " tot " + money(points.at(-1).value) });
  plotSeries(frame, points, width);
  target.replaceChildren(frame);
  setText("chart-note", points.length === 1 ? "Eerste vastgelegde waardering." : "Laatste waardering op " + dateLabel(new Date(points.at(-1).time).toISOString()));
}
function drawPositions(positions) {
  byId("positions-body").replaceChildren(...positions.map(p => tableRow([
    p.symbol, numeric(p.quantity) ? quantityFormat.format(p.quantity) : "—", money(p.value_cents)
  ], [1,2])));
  setText("positions-count", String(positions.length));
  emptyMessage("positions-empty", !positions.length, "De portefeuille bevat momenteel geen open posities.");
}
function drawTrades() {
  if (!snapshot) return;
  const search = byId("trade-search").value.trim().toLowerCase();
  const side = byId("side-filter").value;
  const rows = snapshot.trades.filter(t => String(t.symbol).toLowerCase().includes(search) &&
    (!side || String(t.side).toLowerCase() === side)).slice().reverse();
  byId("trades-body").replaceChildren(...rows.map(t => tableRow([
    dateLabel(t.at), t.symbol, ({ BUY:"Aankoop", SELL:"Verkoop" })[t.side] || t.side,
    numeric(t.quantity) ? quantityFormat.format(t.quantity) : "—",
    numeric(t.price) ? amount.format(t.price) : "—", money(t.fee_cents)
  ], [3,4,5])));
  emptyMessage("trades-empty", !rows.length, snapshot.trades.length
    ? "Geen transacties voor deze zoekopdracht." : "Er zijn nog geen virtuele orders uitgevoerd.");
}
function drawEvents() {
  const list = byId("events-list");
  const prior = new Set([...list.querySelectorAll("details[open]")].map(el => el.dataset.hash));
  const visible = snapshot.events.slice(-eventsLimit).reverse();
  list.replaceChildren(...visible.map(event => {
    const detail = node("details", undefined, "event");
    detail.dataset.hash = event.hash || String(event.seq);
    detail.open = prior.has(detail.dataset.hash);
    const summary = node("summary");
    const time = node("time", dateLabel(event.at));
    time.dateTime = event.at;
    summary.append(node("span", eventLabels[event.type] || event.type), time, node("code", String(event.hash || "").slice(0, 10)));
    detail.append(summary);
    const reveal = () => {
      if (detail.open && !detail.querySelector("pre")) detail.append(node("pre", JSON.stringify(event, null, 2)));
    };
    detail.addEventListener("toggle", reveal);
    reveal();
    return detail;
  }));
  byId("more-events").hidden = visible.length >= snapshot.events.length;
  emptyMessage("events-empty", !visible.length, "Er zijn nog geen gebeurtenissen gepubliceerd.");
}
async function getJSON(path) {
  const response = await fetch(path, { cache: "no-store", signal: AbortSignal.timeout(20000) });
  if (!response.ok) throw new Error("HTTP " + response.status);
  return response.json();
}
async function refresh() {
  if (busy) return;
  busy = true;
  byId("refresh").disabled = true;
  try {
    const [status, trades, events] = await Promise.all(["/api/status","/api/trades","/api/events"].map(getJSON));
    if (!Array.isArray(status.positions) || !Array.isArray(status.history) ||
        !Array.isArray(trades.trades) || !Array.isArray(events.events)) throw new Error("Ongeldig API-antwoord");
    if ((status.latest_hash && events.events.at(-1)?.hash !== status.latest_hash) ||
        status.trade_count !== trades.trades.length) throw new Error("Het journaal wordt bijgewerkt.");
    snapshot = { status, trades: trades.trades, events: events.events.slice(-60) };
    drawAccount(status); drawSession(status); drawChart(status.history);
    drawPositions(status.positions); drawTrades(); drawEvents(); drawQuotes(status.quotes); drawNews(snapshot.events);
    byId("error").hidden = true;
  } catch {
    emptyMessage("error", true, snapshot
      ? "Vernieuwen mislukt. Je ziet de laatst opgehaalde gegevens. Probeer het opnieuw."
      : "Portefeuillegegevens zijn momenteel onbereikbaar. Probeer te vernieuwen.");
    if (!snapshot) {
      setText("engine-state", "Onbereikbaar");
      for (const id of ["positions-empty","trades-empty","events-empty","quotes-empty","news-empty"]) setText(id, "Gegevens niet beschikbaar.");
      byId("chart").replaceChildren(node("p", "Koersverloop niet beschikbaar.", "graph-empty"));
    }
  } finally { byId("refresh").disabled = false; busy = false; }
}
const links = [...document.querySelectorAll("nav a")];
function updateNavigation() {
  const sections = links.map(link => document.querySelector(link.hash));
  const active = sections.filter(section => section.getBoundingClientRect().top <= 90).at(-1) || sections[0];
  for (const link of links) {
    if (link.hash === "#" + active.id) link.setAttribute("aria-current", "location");
    else link.removeAttribute("aria-current");
  }
}
byId("refresh").addEventListener("click", refresh);
byId("trade-search").addEventListener("input", drawTrades);
byId("side-filter").addEventListener("change", drawTrades);
byId("more-events").addEventListener("click", () => { eventsLimit += pageSize; drawEvents(); });
window.addEventListener("scroll", updateNavigation, { passive:true });
const chartObserver = new ResizeObserver(() => { if (snapshot) drawChart(snapshot.status.history); });
chartObserver.observe(byId("chart"));
updateNavigation();
byId("archive-day").value = new Date().toISOString().slice(0, 10);
refresh();
window.setInterval(() => { if (!document.hidden) refresh(); }, 60000);
