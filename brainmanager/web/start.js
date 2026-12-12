// Reiter und Start der Seite. Muss als letztes Skript geladen werden.
const UNDER_MORE = ["calendar", "mails", "graph", "tax", "payments", "splitwise", "search", "knowledge", "import", "accounts", "settings"];   // am Handy hinter "Mehr"
// Gruppen der Navigation (seit 10.12.2026): In der Seitenleiste stehen "Ablage" und "Werkzeuge", ihre Teile als Unterreiter
// oben auf der Seite. Die Reiter selbst (tab("mails") usw.) bleiben, wie sie sind.
const NAV_GROUPS = {
  ablage: { button: "tab-ablage", titel: "Ablage", teile: [["mails", "Mails"], ["payments", "Zahlungen"], ["splitwise", "Splitwise"], ["tax", "Steuer"], ["knowledge", "Wissen"]] },
  werkzeuge: { button: "tab-tools", titel: "Werkzeuge", teile: [["graph", "Graph"], ["import", "Import"]] },
};
const groupOf = (name) => Object.keys(NAV_GROUPS).find((g) => NAV_GROUPS[g].teile.some(([key]) => key === name)) || "";
function subNav(name) {   // die Unterreiter einer Gruppe, oben auf ihren Seiten
  const group = groupOf(name); if (!group) return null;
  return el("nav", { class: "subnav", "aria-label": NAV_GROUPS[group].titel }, ...NAV_GROUPS[group].teile.map(([key, text]) => {
    const count = ($("n-" + key)?.textContent || "").trim();
    return el("button", { "aria-pressed": String(key === name), onclick: () => tab(key) }, document.createTextNode(text), count ? el("span", { class: "n", text: count }) : null); }));
}
for (const [group, spec] of Object.entries(NAV_GROUPS))
  $(spec.button).addEventListener("click", () => { const last = remember("bm-gruppe:" + group); tab(spec.teile.some(([key]) => key === last) ? last : spec.teile[0][0]); });
{ const sync = () => {   // die Zaehler der Teile stehen zusammen an der Gruppe
    const sum = (keys) => keys.reduce((n, key) => n + (Number(($("n-" + key)?.textContent || "").trim()) || 0), 0);
    $("n-ablage").textContent = sum(["splitwise", "knowledge"]) || ""; $("n-tools").textContent = sum(["import"]) || ""; };
  const watch = new MutationObserver(sync);
  for (const key of ["splitwise", "knowledge", "import"]) if ($("n-" + key)) watch.observe($("n-" + key), { childList: true, characterData: true, subtree: true });
  sync(); }
function tab(name, quiet) {
  for (const key of TABS) $("tab-" + key).setAttribute("aria-pressed", key === name || (key === "more" && !wide() && UNDER_MORE.includes(name)));
  for (const [group, spec] of Object.entries(NAV_GROUPS)) { const inside = groupOf(name) === group; $(spec.button).setAttribute("aria-pressed", String(inside)); if (inside) remember("bm-gruppe:" + group, name); }
  const inbox = name === "inbox";
  $("inbox").hidden = !inbox; $("list").hidden = inbox; pane = null; closeSheet();
  if (graphRun) { graphRun.stop(); graphRun = null; }   // der Graph ordnet sich nicht weiter, wenn er nicht zu sehen ist
  if (importData) importGlobal(importData);
  document.body.classList.toggle("in-inbox", inbox); dockSync(true);   // im Eingang gibt es das Gespraech zur Karte; der Chat-Knopf wuerde nur verdecken
  if (inbox) { render(); return load(); }   // sofort zeigen, was schon da ist; load() zeichnet nur bei Aenderungen neu
  $("list").replaceChildren();
  if (name !== "tax" && chatScope.startsWith("steuer:")) setChatScope("");   // das Gespraech zu den Steuerunterlagen gilt nur auf der Steuerseite
  if (quiet) return;
  ({ today: showToday, threads: showThreads, contracts: showContracts, calendar: showCalendar, mails: showMails, graph: showGraph, tax: showTax, payments: showPayments, splitwise: showSplitwise, knowledge: showKnowledge, search: showSearchPage, import: showImport,
     accounts: () => showAccounts("konten"), settings: () => showAccounts("einstellungen"), more: showMore })[name]();
}
for (const key of TABS) $("tab-" + key).addEventListener("click", () => tab(key));
$("import-bar").addEventListener("click", () => tab("import"));
$("b-go").addEventListener("click", () => tasks[0] && go(tasks[0]));
$("b-no").addEventListener("click", () => tasks[0] && settleNo(tasks[0]));
$("b-skip").addEventListener("click", async () => { const task = tasks[0]; if (!task || tasks.length < 2) return toast("Das ist die einzige Karte im Stapel");
  try { await post(`/api/aufgaben/${task.id}/ueberspringen`, {}); tasks.push(tasks.shift()); render(); } catch (error) { toast("Nicht übersprungen: " + error.message); } });
$("b-later").addEventListener("click", () => tasks[0] && openLater(tasks[0]));
api("/api/kalender/kalender").then((data) => {
  calendars = data.kalender.filter((cal) => cal.schreibbar);
  const saved = localStorageGet("kalender");
  calendarTarget = calendars.some((cal) => cal.id === saved) ? saved : data.ziel;
  if (tasks.length) render();
}).catch(() => {});   // ohne Kalender gibt es Termine weiter als Datei
loadSenders().then(() => { if (tasks.length) render(); });
loadThreadNames();
load();
tab(location.hash === "#import" ? "import" : "today");   // Startseite; nach dem Teilen von Dateien gleich der Import
if (location.hash.startsWith("#teilen=")) { try { openChat(decodeURIComponent(location.hash.slice(8))); } catch {} }   // vom Handy geteilter Text
if (location.hash) history.replaceState(null, "", location.pathname);
importPoll();
if (wide() && remember("bm-chat") === "1") openChat();
// Die Vorgaenge richten sich nach der Breite neu ein (Liste neben Vorgang oder nacheinander). Nur wenn sich die Breite
// wirklich aendert: Am Handy aendern Bildschirmtastatur und Adressleiste die Hoehe, und das warf einen frueher aus dem
// offenen Vorgang zurueck auf die Uebersicht. Ein offener Vorgang bleibt offen; waehrend du tippst, passiert nichts.
let layoutWidth = innerWidth;
addEventListener("resize", () => { if (innerWidth === layoutWidth) return; layoutWidth = innerWidth;
  clearTimeout(tab.resize); tab.resize = setTimeout(async () => {
    if (current() !== "threads" || document.activeElement?.matches?.("input, textarea, select, [contenteditable=true]")) return;
    const open = pane && pane.isConnected && pane.dataset.thread ? Number(pane.dataset.thread) : viewKey.startsWith("thread:") ? Number(viewKey.slice(7)) : 0;
    await showThreads(); if (open) showThread(open); }, 250); });
addEventListener("bm-breite", () => { if (current() === "threads" && !document.querySelector("#list input:focus, #list textarea:focus")) refreshView(); });   // der Chat wurde an- oder abgedockt
new ResizeObserver(() => $("list").classList.toggle("schmal", $("list").clientWidth > 0 && $("list").clientWidth < 900)).observe($("list"));   // Breite der Ansicht, nicht des Fensters

for (const btn of document.querySelectorAll(".side button")) btn.title = btn.querySelector("span:not(.n)")?.textContent || "";   // als Symbolleiste zeigt der Tooltip den Namen
// Laeuft diese Seite noch mit einem aelteren Stand als der Dienst? Das passiert, wenn ein Reiter (vor allem am Handy) lange
// offen bleibt und zwischendurch ein Update eingespielt wurde. Ist gerade nichts in Arbeit, laedt die Seite beim
// Zurueckkommen von selbst neu; sonst erscheint ein Hinweis mit Knopf.
const pageStand = document.querySelector('meta[name="bm-stand"]')?.content || "";
async function checkStand(mayReload) {
  if (!pageStand || $("stand-bar")) return;
  let now; try { now = (await api("/api/stand")).stand; } catch { return; }
  if (!now || now === pageStand) return;
  // in Arbeit: ein offenes Blatt, ein Entwurf, eine laufende Frage, Text in einer Chatleiste oder die Schreibmarke in einem Feld
  const busy = !$("sheet").hidden || noteDraft.size > 0 || chatOpen.length > 0 || [...document.querySelectorAll(".chat textarea")].some((f) => f.value.trim())
    || !!document.activeElement?.matches?.("textarea, input, select, [contenteditable=true]");
  if (mayReload && !busy) return location.reload();
  document.body.append(el("div", { id: "stand-bar", role: "status" }, el("span", { text: "Es gibt eine neuere Fassung der App." }), el("button", { text: "Neu laden", onclick: () => location.reload() })));
}
document.addEventListener("visibilitychange", () => { if (!document.hidden) checkStand(true); });
addEventListener("pageshow", (e) => { if (e.persisted) checkStand(true); });
setInterval(() => { if (!document.hidden) checkStand(false); }, 10 * 60 * 1000);
function showMore() {
  viewKey = "more";
  const row = (name, text, hint) => { const count = ($("n-" + name)?.textContent || "").trim();
    const item = el("div", { class: "item", style: "cursor:pointer" }, el("div", {}, el("b", {}, document.createTextNode(text), count ? el("span", { class: "chip", text: count }) : null), el("small", { text: hint })));
    item.addEventListener("click", () => tab(name)); return item; };
  $("list").replaceChildren(el("div", { class: "view-head" }, el("div", { class: "hello" }, el("h2", { text: "Mehr" }))),
    el("div", {}, row("calendar", "Kalender", "Termine nach Tag, Woche oder Monat; ändern und im Kalender speichern"), row("search", "Suche", "Briefe, Mails, Aufgaben, Vorgänge, Verträge")),
    el("h3", { class: "group", text: "Ablage" }),
    el("div", {}, row("mails", "Mails", "Alle gespeicherten E-Mails durchblättern und filtern"), row("payments", "Zahlungen", "Alle Umsätze aus dem Kontoauszug: einlesen, suchen, zuordnen"), row("splitwise", "Splitwise", "Amazon-Zahlungen wischen und nach Splitwise teilen"), row("tax", "Steuer", "Belege je Steuerjahr, Summen, Export in einen Ordner"), row("knowledge", "Wissen", "Was sich die KI gemerkt hat")),
    el("h3", { class: "group", text: "Werkzeuge" }),
    el("div", {}, row("graph", "Graph", "Wie alles zusammenhängt: Vorgänge, Verträge, Absender, Schreiben"), row("import", "Import", "Hochladen, Foto aufnehmen, Ordner übernehmen")),
    el("h3", { class: "group", text: "Zugänge" }),
    el("div", {}, row("accounts", "Konten", "Mail, Kalender, Google"), row("settings", "Einstellungen", "Lokale KI, Erinnerung, Claude, Kategorien, Versand")));
}
