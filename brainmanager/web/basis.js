// Grundlagen: Abruf der Schnittstelle, Bausteine fuer die Seite, Felder, Merken im Browser
const $ = (id) => document.getElementById(id);
const KIND = {
  email:   { name: "E-Mail-Entwurf", go: "E-Mail öffnen", done: "E-Mail-Entwurf geöffnet", short: "E-Mail",
             icon: '<path d="M3.5 6.5h17v11h-17z"/><path d="M4 7l8 6 8-6"/>' },
  termin:  { name: "Kalendertermin", go: "In Kalender eintragen", done: "Termin erstellt", short: "Termin",
             icon: '<rect x="3.5" y="5" width="17" height="15" rx="2.5"/><path d="M3.5 10h17M8 3v4M16 3v4"/>' },
  todo:    { name: "To-do", go: "Als To-do übernehmen", done: "To-do übernommen", short: "To-do",
             icon: '<rect x="4" y="4" width="16" height="16" rx="4"/><path d="M8.5 12.5l2.5 2.5 4.5-5.5"/>' },
  vormerken_steuer: { name: "Für die Steuererklärung", go: "Für Steuer vormerken", done: "Für die Steuer vorgemerkt", short: "Steuer",
             icon: '<path d="M6 3.5h9l3 3v14H6z"/><path d="M9 9l6 6M9.5 14.5h.01M14.5 9.5h.01"/>' },
  ablegen: { name: "Nur ablegen", go: "Ablegen, nichts zu tun", done: "Abgelegt", short: "Ablegen",
             icon: '<path d="M4 7h16v12H4z"/><path d="M4 7l2-3h12l2 3M9.5 11.5h5"/>' },
};
const COLOR = { email: "--email", termin: "--termin", todo: "--todo", vormerken_steuer: "--steuer", ablegen: "--ablegen" };
let tasks = [], pollTimer = null, lastDecision = null;
let calendars = [], calendarTarget = null;   // beschreibbare Kalender und der zuletzt gewaehlte
let senders = [], pendingSend = null;        // Konten, die senden duerfen (leer = Versand nicht freigegeben)
const defaultSender = () => { const saved = localStorageGet("absender"); return senders.some((s) => s.id === saved) ? saved : ""; };

// Was schiefging, bleibt stehen: Die Liste liegt im Speicher dieses Browsers und laesst sich auf der Startseite ansehen.
let problems = []; try { problems = JSON.parse(sessionStorage.getItem("bm-meldungen") || "[]"); } catch {}
function noteProblem(text, where) {
  text = String(text || "").slice(0, 240); if (!text) return;
  const last = problems[0], now = Date.now();
  if (last && last.text === text && now - last.zeit < 600000) { last.zeit = now; last.mal = (last.mal || 1) + 1; }
  else problems.unshift({ text, wo: where || "", zeit: now, mal: 1 });
  problems = problems.slice(0, 30); try { sessionStorage.setItem("bm-meldungen", JSON.stringify(problems)); } catch {}
  document.dispatchEvent(new Event("bm-meldung"));
}
const PLACES = [["/api/mail", "Mail-Abruf"], ["/api/scan", "Scan"], ["/api/import", "Import"], ["/api/chat", "Gespräch"], ["/api/kalender", "Kalender"], ["/api/steuer", "Steuer"], ["/api/vertraege", "Verträge"], ["/api/vorgaenge", "Vorgänge"], ["/api/aufgaben", "Aufgaben"], ["/api/konten", "Konten"], ["/api/wissen", "Wissen"]];
async function api(path, options) {
  let reply;
  try { reply = await fetch(path, { credentials: "same-origin", ...options }); }
  catch (error) { noteProblem("BrainManager ist nicht erreichbar.", "Verbindung"); throw new Error("BrainManager ist nicht erreichbar. Läuft der Dienst?"); }
  if (reply.status === 404 && path.startsWith("/api/") && !/\/\d+/.test(path)) throw new Error("Der Dienst läuft noch mit einem älteren Stand und kennt diese Funktion nicht. Bitte BrainManager neu starten.");
  if (!reply.ok) { const raw = await reply.text(); let detail = raw; try { detail = JSON.parse(raw).detail || raw; } catch {}
    if (typeof detail !== "string") detail = Array.isArray(detail) ? detail.map((d) => d.msg || "").filter(Boolean).join("; ") || "Die Eingabe passt nicht." : JSON.stringify(detail);
    if (reply.status >= 500) noteProblem(detail, (PLACES.find(([prefix]) => path.startsWith(prefix)) || [])[1]);
    throw new Error(String(detail).slice(0, 200)); }
  return reply.json();
}
const post = (path, body) => api(path, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
const de = (iso) => iso ? iso.split("-").reverse().join(".") : "";

function el(tag, attrs = {}, ...children) {   // Inhalte stammen aus Briefen: nie innerHTML damit
  const node = document.createElement(tag);
  for (const [key, value] of Object.entries(attrs)) {
    if (key === "class") node.className = value;
    else if (key === "text") node.textContent = value;
    else if (key.startsWith("on")) node.addEventListener(key.slice(2), value);
    else if (value !== null && value !== undefined) node.setAttribute(key, value);
  }
  node.append(...children.filter(Boolean));
  return node;
}
const GLYPH = { suche: '<circle cx="11" cy="11" r="7"/><path d="M20 20l-3.5-3.5"/>', chat: '<path d="M4 5h16v11H9l-5 4z"/>', brief: '<path d="M7 3h7l4 4v14H7z"/><path d="M10 12h5M10 16h5"/>', pfeil: '<path d="M6 9l6 6 6-6"/>' };
function glyph(name) {
  const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
  svg.setAttribute("viewBox", "0 0 24 24"); svg.setAttribute("aria-hidden", "true"); svg.innerHTML = GLYPH[name];   // feste Symbole aus diesem Skript
  return svg;
}
function icon(kind) {
  const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
  svg.setAttribute("viewBox", "0 0 24 24"); svg.setAttribute("fill", "none"); svg.setAttribute("stroke", "currentColor");
  svg.setAttribute("stroke-width", "1.8"); svg.setAttribute("stroke-linecap", "round"); svg.setAttribute("stroke-linejoin", "round");
  svg.innerHTML = KIND[kind].icon;            // feste Symbole aus diesem Skript
  return svg;
}
function localStorageGet(key) { try { return localStorage.getItem(key); } catch { return null; } }
function localStorageSet(key) { try { localStorage.setItem(key, "1"); } catch {} }
const NATIVE_GROW = CSS.supports("field-sizing", "content");   // sonst Hoehe von Hand nachfuehren
function grow(area) { if (NATIVE_GROW) return; area.style.height = "auto"; area.style.height = (area.scrollHeight + 2) + "px"; }
function field(label, value, onInput, { rows, type = "text" } = {}) {
  const input = rows ? el("textarea", { rows }) : el("input", { type });
  input.value = value || "";
  input.addEventListener("input", () => { onInput(input.value); if (rows) grow(input); });
  if (rows) requestAnimationFrame(() => grow(input));
  return el("div", {}, el("label", { text: label }), input);
}

const remember = (key, value) => { try { if (value === undefined) return localStorage.getItem(key); localStorage.setItem(key, value); } catch { return null; } };
const dayMonth = (iso) => iso ? `${iso.slice(8, 10)}.${iso.slice(5, 7)}.` : "";
const taskAddress = (task) => task.dokument_id ? "brief:" + task.dokument_id : task.eintrag_id ? (task.quelle && task.quelle !== "mail" ? "eintrag:" : "mail:") + task.eintrag_id : "aufgabe:" + (task.aufgabe_id || task.id);
function toast(text, undo, label) {   // label: was der Knopf tut, wenn es kein Rueckgaengig ist (z. B. "Ansehen")
  $("toast-text").textContent = text; $("toast").hidden = false; $("toast-undo").hidden = !undo; $("toast-undo").textContent = label || "Rückgängig";
  lastDecision = undo || null;
  clearTimeout(toast.timer); toast.timer = setTimeout(() => $("toast").hidden = true, 7000);
}
$("toast-undo").addEventListener("click", async () => {
  if (!lastDecision) return;
  if (typeof lastDecision === "function") { const run = lastDecision; lastDecision = null; $("toast").hidden = true; try { await run(); } catch (error) { toast("Das hat nicht geklappt: " + error.message); } return; }
  const undone = await post(`/api/aufgaben/${lastDecision}/entscheidung`, { aktion: "zuruecksetzen" });
  $("toast").hidden = true; load();
  const note = [undone.zurueck_nach === "heute" ? "Steht wieder in „Heute“." : "", undone.hinweis].filter(Boolean).join(" ");
  if (note) setTimeout(() => toast(note), 50);
  if (viewKey === "today") showToday();   // die Aufgabe steht wieder in der Liste
});
function dragSwipe(card, onYes, onNo) {   // Karte mit Maus oder Finger ziehen: rechts ja, links nein (Eingang und Zahlungen)
  let x0 = 0, y0 = 0, dx = 0, mode = null;
  const yes = card.querySelector(".tint.yes"), no = card.querySelector(".tint.no");
  card.addEventListener("pointerdown", (e) => {
    // Wischen geht ueberall auf der Karte, auch ueber Feldern. Nur das Feld, in dem
    // gerade getippt wird, bleibt ausgenommen, damit sich dort Text markieren laesst.
    const fieldEl = e.target.closest("input, textarea");
    if (fieldEl && fieldEl === document.activeElement) return;
    x0 = e.clientX; y0 = e.clientY; dx = 0; mode = "pending";
  });
  card.addEventListener("pointermove", (e) => {
    if (!mode) return;
    dx = e.clientX - x0; const dy = e.clientY - y0;
    if (mode === "pending") {
      if (Math.abs(dy) > 12 && Math.abs(dy) > Math.abs(dx)) { mode = null; return; }   // senkrecht = scrollen
      if (Math.abs(dx) < 12) return;
      mode = "drag"; card.setPointerCapture(e.pointerId); card.style.transition = "none";
      if (document.activeElement && document.activeElement.blur) document.activeElement.blur();   // Tastatur schliessen
    }
    card.style.transform = `translateX(${dx}px) rotate(${dx / 28}deg)`;
    yes.style.opacity = Math.max(0, Math.min(.92, dx / 160)); no.style.opacity = Math.max(0, Math.min(.92, -dx / 160));
  });
  const end = () => {
    if (mode !== "drag") { mode = null; return; }
    mode = null; card.style.transition = "transform .22s ease-out";
    // der Fingerabheber nach dem Wischen soll kein Feld und keinen Knopf ausloesen
    card.addEventListener("click", (ev) => { ev.stopPropagation(); ev.preventDefault(); }, { capture: true, once: true });
    if (Math.abs(dx) > 120) localStorageSet("gewischt");
    if (dx > 120) { card.style.transform = "translateX(130%) rotate(14deg)"; setTimeout(onYes, 180); }
    else if (dx < -120) { card.style.transform = "translateX(-130%) rotate(-14deg)"; setTimeout(onNo, 180); }
    else { card.style.transform = ""; yes.style.opacity = no.style.opacity = 0; }
  };
  card.addEventListener("pointerup", end); card.addEventListener("pointercancel", end);
}
const iso = (d) => new Date(d.getTime() - d.getTimezoneOffset() * 60000).toISOString().slice(0, 10);
const dayPlus = (n) => { const d = new Date(); d.setDate(d.getDate() + n); return iso(d); };
const WEEKDAY = ["So", "Mo", "Di", "Mi", "Do", "Fr", "Sa"];
const shortDay = (value) => { const d = new Date(value.slice(0, 10) + "T12:00"); return `${WEEKDAY[d.getDay()]} ${d.getDate()}.${d.getMonth() + 1}.`; };
const SOURCE = { brief: "Brief", mail: "E-Mail", eintrag: "Eintrag", vorgang: "Vorgang", vertrag: "Vertrag", aufgabe: "Aufgabe", eigen: "Eigene Aufgabe", notiz: "Notiz", ergebnis: "Ergebnis", termin: "Termin", wissen: "Wissen", zahlung: "Zahlung", splitwise: "Splitwise-Karte" };
const DOT = { brief: "--todo", mail: "--email", eintrag: "--email", vorgang: "--termin", vertrag: "--steuer", termin: "--termin", ergebnis: "--todo", notiz: "--ablegen", aufgabe: "--ablegen", wissen: "--todo", zahlung: "--steuer", splitwise: "--todo" };
const link = (text, run) => el("a", { href: "#", text, onclick: async (e) => { e.preventDefault();
  try { await run(e.target); } catch (error) { toast("Das hat nicht geklappt: " + error.message); } } });
function panels(nodes) {   // Abschnitte (Ueberschrift + Inhalt) nebeneinander, sobald der Platz reicht
  const head = [], out = []; let current = null;
  for (const node of nodes.filter(Boolean)) {
    if (node.matches && node.matches("h3.group")) { current = el("section", { class: "panel" }, node); out.push(current); }
    else if (current) current.append(node); else head.push(node);
  }
  return [...head, el("div", { class: "panels" }, ...out)];
}
const wide = () => matchMedia("(min-width: 1000px)").matches;
const kindMark = (kind) => { const mark = el("span", { class: "kind" }, el("i"), document.createTextNode(SOURCE[kind] || "Eintrag")); mark.style.setProperty("--kc", `var(${DOT[kind] || "--ablegen"})`); return mark; };
// Jedes Artefakt hat eine Adresse aus Art und Nummer (brief:412, mail:88, vertrag:7, vorgang:3). Antippen kopiert sie,
// z. B. um sie der KI zu nennen.
const addressOf = (o) => o.adresse || (o.dokument_id ? "brief:" + o.dokument_id : o.eintrag_id ? "mail:" + o.eintrag_id : o.aufgabe_id ? "aufgabe:" + o.aufgabe_id : "");
// Hintergrundarbeit wartet, solange das Modell deines Gespraechs bereitsteht (Einstellungen, Lokale KI)
const waitNote = (data) => !data.wartet_sekunden ? "" : `; sie wartet noch ${data.wartet_sekunden >= 90 ? Math.round(data.wartet_sekunden / 60) + " Minuten" : data.wartet_sekunden + " Sekunden"}, weil das Modell deines Gesprächs bereitsteht`;
function addrChip(address) {
  if (!address) return null;
  return el("button", { class: "addr", title: "Adresse dieses Eintrags. Antippen kopiert sie.", text: address, onclick: async (e) => { e.stopPropagation();
    try { await navigator.clipboard.writeText(address); toast(`${address} kopiert`); } catch { toast(address); } } });
}
const eur = (value) => Number(value).toLocaleString("de-DE", { style: "currency", currency: "EUR" });
