// ---- Chat-Fenster, Blatt, Wissen --------------------------------------------------------------
function current() { return TABS.find((key) => key !== "more" && $("tab-" + key).getAttribute("aria-pressed") === "true") || "today"; }
function refreshView() {   // die offene Ansicht neu laden, ohne sie zu wechseln
  const name = current();
  if (name === "inbox") return load();
  if (pane && pane.dataset.thread) return showThread(Number(pane.dataset.thread));
  ({ today: showToday, threads: showThreads, contracts: showContracts, mails: showMails, tax: showTax, payments: showPayments, splitwise: showSplitwise, knowledge: showKnowledge, import: showImport, accounts: () => showAccounts(), settings: () => showAccounts() })[name]?.();
}
// Die Startseite haelt sich selbst aktuell: bei der Rueckkehr zur App und alle fuenf Minuten. Nie, waehrend du tippst oder ein Blatt offen ist.
let lastFresh = Date.now();
function freshenToday(minAge) {
  if (current() !== "today" || document.hidden || !$("sheet").hidden || Date.now() - lastFresh < minAge) return;
  const at = document.activeElement; if (at && at.closest && at.closest("#list") && /^(INPUT|TEXTAREA|SELECT)$/.test(at.tagName) && (at.value || at.tagName === "SELECT")) return;
  if (document.querySelector("#list .task-more:not([hidden])")) return;   // eine aufgeklappte Aufgabe nicht zuklappen
  lastFresh = Date.now(); showToday();
}
document.addEventListener("visibilitychange", () => { if (!document.hidden) freshenToday(60000); });
setInterval(() => freshenToday(300000), 60000);
document.addEventListener("bm-meldung", () => { clearTimeout(freshenToday.soon); freshenToday.soon = setTimeout(() => freshenToday(0), 1500); });
let sheetFill = null;   // baut den Inhalt des Blatts neu, wenn sich die Karte aendert
function openSheet(title, fill) { $("sheet").classList.remove("wide-sheet"); sheetFill = fill; sheetTask = null; $("sheet-title").textContent = title; $("sheet-body").replaceChildren(...[fill()].flat().filter(Boolean)); $("sheet").hidden = false; $("sheet-back").hidden = false; }
function closeSheet() { $("sheet").classList.remove("wide-sheet"); sheetFill = null; sheetTask = null; $("sheet").hidden = true; $("sheet-back").hidden = true; }
function refillSheet() { if (sheetFill) { const y = $("sheet-body").scrollTop; $("sheet-body").replaceChildren(...[sheetFill()].flat().filter(Boolean)); $("sheet-body").scrollTop = y; } }
$("sheet-close").addEventListener("click", closeSheet); $("sheet-back").addEventListener("click", closeSheet);
{ const sheet = $("sheet"), head = sheet.querySelector("header"); let start = null;   // Handy: das Blatt an der Kopfzeile nach unten ziehen schliesst es
  head.addEventListener("pointerdown", (e) => { if (wide() || e.target.closest("button")) return; start = { y: e.clientY, at: Date.now() }; head.setPointerCapture(e.pointerId); sheet.style.transition = "none"; });
  head.addEventListener("pointermove", (e) => { if (start) sheet.style.transform = `translateY(${Math.max(0, e.clientY - start.y)}px)`; });
  const done = (e) => { if (!start) return; const moved = e.clientY - start.y, quick = Date.now() - start.at < 300; start = null; sheet.style.transform = sheet.style.transition = "";
    if (e.type !== "pointercancel" && (moved > 140 || (quick && moved > 80))) closeSheet(); };
  head.addEventListener("pointerup", done); head.addEventListener("pointercancel", done);
  head.addEventListener("contextmenu", (e) => { if (!wide()) e.preventDefault(); }); }
document.addEventListener("keydown", (e) => { if (e.key !== "Escape" || document.querySelector("dialog[open]")) return;
  if (!$("sheet").hidden) closeSheet(); else if (!$("chat-pop").hidden) closeChat(); });

const PLACE = { lokal: "nur lokal", online: "auch online" };
const ORIGIN = { nutzer: "von dir", ki: "von der lokalen KI vorgeschlagen", claude: "von Claude vorgeschlagen" };
async function showKnowledge(query) {
  viewKey = "knowledge";
  let data; loading();
  try { data = await api("/api/wissen" + (query ? "?q=" + encodeURIComponent(query) : "")); } catch (error) { return toast(error.message); }
  const z = data.zahlen, again = () => showKnowledge(query), mode = data.modus, split = mode !== "lokal";   // split: es gibt einen Online-Speicher
  const MODES = { lokal: ["Nur lokal", "Es gibt nur den lokalen Speicher. Claude bekommt kein Wissen."],
    online: ["Online-Speicher für Claude", "Einträge, die du einzeln freigibst, bilden den Online-Speicher. Claude liest nur diesen. Jeder Online-Eintrag steht auch im lokalen Speicher."],
    alles: ["Claude liest alles", "Claude liest zusätzlich den lokalen Speicher, geschwärzt."] };
  const setMode = async (name, button) => {
    if (name === "alles" && button.dataset.sure !== "1") { button.dataset.sure = "1"; button.textContent = "Wirklich alles für Claude?"; return setTimeout(() => { button.dataset.sure = ""; button.textContent = MODES.alles[0]; }, 4000); }
    try { await post("/api/wissen/modus", { modus: name }); toast("Stufe: " + MODES[name][0]); again(); } catch (error) { toast("Nicht gespeichert: " + error.message); } };
  const modeBox = el("div", { class: "know-mode" },
    el("div", { class: "seg2", role: "group", "aria-label": "Was Claude vom Wissen bekommt" }, ...Object.entries(MODES).map(([name, [label]]) =>
      el("button", { "aria-pressed": String(mode === name), text: label, onclick: (e) => { if (mode !== name) setMode(name, e.currentTarget); } }))),
    el("p", { class: "note", text: MODES[mode][1] + (split && !data.claude_liest ? " Im Moment ist der Onlinezugriff für Claude abgeschaltet." : "") }));
  $("n-knowledge").textContent = z.vorschlaege + z.pruefen || "";
  const change = (id, body, done) => async () => { try { await post(`/api/wissen/${id}`, body); if (done) toast(done); again(); } catch (error) { toast("Nicht gespeichert: " + error.message); } };
  const filter = el("input", { type: "search", placeholder: "Im Wissen suchen", "aria-label": "Im Wissen suchen" }); filter.value = query || "";
  filter.addEventListener("keydown", (e) => { if (e.key === "Enter") showKnowledge(filter.value.trim()); });
  const topic = el("input", { placeholder: "Stichwort, z. B. Vermieter", "aria-label": "Stichwort", style: "flex:1 1 160px" });
  const text = el("textarea", { rows: 2, placeholder: "Was soll sich die KI merken? Ein vollständiger Satz, der für sich allein verständlich ist.", "aria-label": "Eintrag", style: "flex:1 0 100%" });
  const place = el("select", { "aria-label": "In welchen Speicher", style: "flex:1 1 150px" }, el("option", { value: "lokal", text: "Nur lokaler Speicher" }), el("option", { value: "online", text: "Auch Online-Speicher" }));
  place.hidden = !split;
  const pin = el("input", { type: "checkbox", id: "know-pin" });
  const add = async () => { if (text.value.trim().length < 3) return text.focus();
    try { await post("/api/wissen", { thema: topic.value, text: text.value, ort: place.value, wichtig: pin.checked }); toast("Gemerkt"); again(); } catch (error) { toast("Nicht gespeichert: " + error.message); } };
  const entry = (e) => {
    const edit = () => { const t = el("input", { "aria-label": "Stichwort" }), x = el("textarea", { rows: 3, "aria-label": "Eintrag", style: "flex:1 0 100%" }), until = el("input", { type: "date", "aria-label": "Gültig bis", title: "Gültig bis (optional)" });
      t.value = e.thema; x.value = e.text; until.value = e.gueltig_bis || "";
      body.replaceChildren(el("div", { class: "row", style: "margin:0;padding:0" }, t, until, x,
        el("button", { text: "Speichern" }), el("button", { text: "Abbrechen", onclick: again })));
      body.querySelector("button").onclick = async () => { try { await post(`/api/wissen/${e.id}`, { thema: t.value, text: x.value, gueltig_bis: until.value }); toast("Gespeichert"); again(); } catch (error) { toast("Nicht gespeichert: " + error.message); } }; };
    const links = e.status === "vorschlag"
      ? [link("Merken", change(e.id, { status: "aktiv" }, e.ersetzt ? "Gemerkt, der alte Eintrag ist abgelegt" : "Gemerkt")), link("Ändern", edit), link("Verwerfen", async () => { await api(`/api/wissen/${e.id}`, { method: "DELETE" }); again(); })]
      : e.status === "veraltet" ? [link("Wieder gültig machen", change(e.id, { status: "aktiv" })), link("Löschen", async (a) => { if (a.dataset.sure !== "1") { a.dataset.sure = "1"; a.textContent = "Wirklich löschen?"; return; } await api(`/api/wissen/${e.id}`, { method: "DELETE" }); again(); })]
      : [e.pruefen ? link("Stimmt noch", change(e.id, {}, "Als geprüft vermerkt")) : null, link("Ändern", edit),
         split ? link(e.ort === "lokal" ? "In den Online-Speicher" : "Aus dem Online-Speicher nehmen", change(e.id, { ort: e.ort === "lokal" ? "online" : "lokal" }, e.ort === "lokal" ? "Steht jetzt auch im Online-Speicher" : "Steht nur noch im lokalen Speicher")) : null,
         link(e.wichtig ? "Nicht mehr immer mitgeben" : "Immer mitgeben", change(e.id, { wichtig: !e.wichtig })), link("Ablegen", change(e.id, { status: "veraltet" }, "Abgelegt"))];
    const body = el("div", {}, el("b", {}, document.createTextNode(e.thema), split ? el("span", { class: "chip", text: PLACE[e.ort] }) : null, e.wichtig ? el("span", { class: "chip", text: "immer dabei" }) : null),
      el("small", { text: e.text, style: "color:inherit" }),
      e.status === "vorschlag" && e.ersetzt_thema ? el("small", { class: "soon", text: `Ersetzt beim Merken den bisherigen Eintrag „${e.ersetzt_thema}“.` }) : null,
      e.pruefen ? el("small", { class: "soon", text: e.pruefen }) : null,
      el("small", { text: [ORIGIN[e.quelle], "geändert " + de(e.aktualisiert.slice(0, 10)), e.gueltig_bis && "gültig bis " + de(e.gueltig_bis), e.nutzungen ? `${e.nutzungen}-mal genutzt` : "noch nicht genutzt"].filter(Boolean).join(" · ") }),
      el("div", { class: "plan-links" }, ...links.filter(Boolean), e.status === "aktiv" ? link("Zuordnen und kommentieren", () => openArtifact("wissen:" + e.id, again)) : null, addrChip("wissen:" + e.id)));
    const item = el("div", { class: "item" }, body);
    item.style.setProperty("--act", e.ort === "online" ? "var(--steuer)" : "var(--todo)"); return item; };
  const group = (title, rows, note) => rows.length ? [el("h3", { class: "group", text: `${title} (${rows.length})` }), note ? el("p", { class: "note", text: note }) : null, ...rows.map(entry)] : [];
  const all = data.eintraege, active = all.filter((e) => e.status === "aktiv");
  $("list").replaceChildren(
    el("div", { class: "view-head" }, el("div", { class: "hello" }, el("h2", { text: "Wissen" }),
      el("p", { text: `Lokaler Speicher: ${z.aktiv} ${z.aktiv === 1 ? "Eintrag" : "Einträge"}.` + (split ? ` Online-Speicher: ${z.online} davon.` : "") })),
      el("div", { class: "search", style: "flex:0 1 360px;margin:0" }, filter, el("button", { text: "Suchen", onclick: () => showKnowledge(filter.value.trim()) }))),
    modeBox,
    ...panels([
      ...group("Vorschläge", all.filter((e) => e.status === "vorschlag"), "Gilt erst, wenn du es merken lässt."),
      ...group("Bitte prüfen", active.filter((e) => e.pruefen)),
      el("h3", { class: "group", text: "Neuer Eintrag" }),
      el("p", { class: "note", text: "Du kannst der KI auch im Chat sagen: „Merk dir …“. Alles landet im lokalen Speicher." + (split ? " In den Online-Speicher kommt nur, was du einzeln dorthin gibst." : "") }),
      el("div", { class: "row" }, topic, place, text, el("label", { style: "display:flex;gap:8px;align-items:center;flex:1 1 200px", for: "know-pin" }, pin, document.createTextNode("Immer mitgeben")), el("button", { text: "Merken", onclick: add })),
      ...group("Gemerkt", active.filter((e) => !e.pruefen)),
      ...group("Abgelegt", all.filter((e) => e.status === "veraltet"), "Von neueren Einträgen ersetzt oder von dir abgelegt. Die KI nutzt sie nicht mehr.")]),
    ...(all.length ? [] : [el("p", { class: "note", text: query ? "Kein Eintrag passt zur Suche." : "Noch nichts gemerkt." })]));
}

/* ---- Import: hochladen, Ordner uebernehmen, vom Handy teilen ---- */
