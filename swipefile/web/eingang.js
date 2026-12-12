// Eingang: Karten, Wischen, Versand, Rueckfragen
const LATER = "@spaeter";   // Auswahl an einer Mail-Karte: den Entwurf erst auf die To-do-Liste legen
const EXTRA_KINDS = ["email", "termin", "todo"];   // was eine Karte neben ihrer Hauptaktion ausloesen kann
const actionsOf = (rec) => [rec.aktion, ...(rec.zusatz || []).filter((k) => EXTRA_KINDS.includes(k) && k !== rec.aktion)];
function kindFields(task, kind) {   // die Felder einer Aktion, egal ob sie Hauptaktion oder Zusatz ist
  const rec = task.empfehlung, box = el("div");
  if (kind === "email") {
    box.append(field("An", rec.email.an, (v) => rec.email.an = v, { type: "email" }),
               field("Betreff", rec.email.betreff, (v) => rec.email.betreff = v),
               field("Text", rec.email.text, (v) => rec.email.text = v, { rows: 6 }));
    // Was der Wisch nach rechts mit der Mail macht: gleich oeffnen oder senden, oder den Entwurf erst auf
    // die To-do-Liste legen, wenn du noch etwas pruefen oder ergaenzen willst. Senden nur, wenn es freigegeben ist.
    const pick = el("select", {}, el("option", { value: "", text: senders.length ? "Nicht senden, im Mailprogramm öffnen" : "Gleich im Mailprogramm öffnen" }),
      el("option", { value: LATER, text: "Erst auf meine To-do-Liste legen" }),
      ...senders.map((s) => el("option", { value: s.id, text: "Senden von " + s.name })));
    pick.value = task._later ? LATER : task._sender;
    pick.addEventListener("change", () => { task._later = pick.value === LATER;
      if (!task._later) { task._sender = pick.value; try { localStorage.setItem("absender", pick.value); } catch {} } render(); });
    box.append(el("div", {}, el("label", { text: "Beim Wisch nach rechts" }), pick));
  } else if (kind === "termin") {
    box.append(field("Titel", rec.termin.titel || rec.titel, (v) => rec.termin.titel = v),
      el("div", { class: "row2" },
        field("Datum", rec.termin.datum, (v) => { rec.termin.datum = v; syncSwipe(); }, { type: "date" }),
        field("Uhrzeit (optional)", rec.termin.uhrzeit, (v) => rec.termin.uhrzeit = v, { type: "time" })),
      field("Notiz", rec.termin.notiz, (v) => rec.termin.notiz = v, { rows: 2 }));
    if (calendars.length > 1) {   // bei mehreren Kalendern waehlen, wohin der Termin kommt
      const pick = el("select", {}, ...calendars.map((cal) => el("option", { value: cal.id, text: cal.name })));
      pick.value = calendarTarget;
      pick.addEventListener("change", () => { calendarTarget = pick.value; try { localStorage.setItem("kalender", pick.value); } catch {} });
      box.append(el("div", {}, el("label", { text: "Kalender" }), pick));
    } else if (calendars.length === 1) box.append(el("p", { class: "why", text: "Wird eingetragen in: " + calendars[0].name }));
  } else if (kind === "todo") {
    const text = (rec.todo.schritte || []).join("\n");
    box.append(field("Schritte, einer pro Zeile", text,
      (v) => rec.todo.schritte = v.split("\n").map((s) => s.trim()).filter(Boolean), { rows: Math.max(2, (rec.todo.schritte || []).length) }));
  } else if (kind === "vormerken_steuer") {
    box.append(el("div", { class: "row2" },
      field("Steuerjahr", rec.vormerken.steuerjahr, (v) => rec.vormerken.steuerjahr = parseInt(v, 10) || rec.vormerken.steuerjahr, { type: "number" }),
      el("div")), field("Wofür", rec.vormerken.hinweis, (v) => rec.vormerken.hinweis = v, { rows: 2 }));
  }
  return box;
}
function addExtra(task, kind) {   // einen weiteren Schritt zuschalten, mit sinnvollen Vorgaben aus der Karte
  const rec = task.empfehlung;
  if (kind === "termin") { rec.termin.titel ||= rec.titel; rec.termin.datum ||= rec.faellig || ""; }
  if (kind === "email") { rec.email.an ||= task.absender_adresse || ""; rec.email.betreff ||= task.quelle === "mail" && task.dokument_titel ? "Re: " + task.dokument_titel : rec.titel; }
  rec.zusatz = [...(rec.zusatz || []).filter((k) => k !== kind), kind];
  task._offen = { ...(task._offen || {}), [kind]: true };   // was du gerade hinzufuegst, willst du ausfuellen
  render();
}
function extraLine(rec, kind) {   // ein zusaetzlicher Schritt in einer Zeile
  if (kind === "email") return ["E-Mail" + (rec.email.an ? " an " + rec.email.an : ""), rec.email.betreff].filter(Boolean).join(", ");
  if (kind === "termin") return ["Termin", rec.termin.titel, rec.termin.datum && de(rec.termin.datum) + (rec.termin.uhrzeit ? " " + rec.termin.uhrzeit : "")].filter(Boolean).join(", ");
  const steps = (rec.todo.schritte || []).filter(Boolean); return "To-do" + (steps.length ? ", " + steps[0] + (steps.length > 1 ? ` und ${steps.length - 1} weitere` : "") : "");
}
function planBody(task) {
  const rec = task.empfehlung, box = el("div");
  rec.zusatz = (rec.zusatz || []).filter((k) => EXTRA_KINDS.includes(k) && k !== rec.aktion);
  box.append(kindFields(task, rec.aktion));
  if (EXTRA_KINDS.includes(rec.aktion)) {   // weitere Schritte: derselbe Wisch fuehrt sie mit aus
    task._offen = task._offen || {};   // welche Zusaetze aufgeklappt sind; frisch hinzugefuegte sind es
    for (const kind of rec.zusatz) { const open = !!task._offen[kind];
      box.append(el("section", { class: "extra" + (open ? "" : " folded") },
        el("div", { class: "plan-head" }, icon(kind), el("button", { class: "extra-toggle", "aria-expanded": String(open), onclick: () => { task._offen[kind] = !open; render(); } },
            el("span", { text: "Außerdem: " + extraLine(rec, kind) }), el("span", { class: "extra-more", text: open ? "zuklappen" : "ansehen" })),
          link("entfernen", () => { rec.zusatz = rec.zusatz.filter((k) => k !== kind); render(); })),
        open ? kindFields(task, kind) : null)); }
    const free = EXTRA_KINDS.filter((k) => k !== rec.aktion && !rec.zusatz.includes(k));
    if (free.length) box.append(el("div", { class: "alts more" }, el("span", { text: "Außerdem" }),
      ...free.map((kind) => el("button", { text: "+ " + KIND[kind].short, onclick: () => addExtra(task, kind) }))));
  }
  box.append(threadRow(task), goalRow(task));
  if (task.dokument_id && ["email", "termin", "todo"].includes(rec.aktion)) {   // Zusatz: Beleg fuer die Steuer
    const tick = el("input", { type: "checkbox" });
    tick.checked = rec.steuer_vormerken === true;
    tick.addEventListener("change", () => rec.steuer_vormerken = tick.checked);
    box.append(el("label", { class: "check" }, tick,
      el("span", { text: `Zusätzlich für die Steuer ${rec.vormerken.steuerjahr} vormerken` })));
  }
  return box;
}
// Was ein Wisch bewirkt, steht auf der Karte, unter dem Stapel und auf den Knoepfen: immer derselbe Text
const SWIPE_NO = "Nur ablegen, keine Aufgabe";
const bundleOff = new Set();   // Karten, bei denen du "nur diese" gewaehlt hast
function bundleOf(task) {   // weitere Karten desselben Absenders mit derselben Aktion: ein Wisch nach links legt sie mit ab
  if (!task || !task.absender || task.quelle === "eigen" || bundleOff.has(task.id)) return [];
  const key = (t) => (t.absender_adresse || t.absender || "").toLowerCase() + "|" + ((t.empfehlung || {}).aktion || "");
  return tasks.filter((t) => t.id !== task.id && t.quelle !== "eigen" && key(t) === key(task));
}
const swipeNo = (task) => { const n = bundleOf(task).length; return n ? `Alle ${n + 1} von ${task.absender} nur ablegen` : SWIPE_NO; };
async function settleNo(task) {
  const more = bundleOf(task);
  if (!more.length) return settle(task, "verwerfen", "Abgelegt, keine Aufgabe");
  const all = [task, ...more]; tasks = tasks.filter((t) => !all.includes(t)); render();
  let question = null, done = [];
  try { for (const t of all) { const out = await post(`/api/aufgaben/${t.id}/entscheidung`, { aktion: "verwerfen" }); done.push(t); question = out.regel_frage || question; }
    toast(`${all.length} Karten von ${task.absender} abgelegt`, async () => { for (const t of done) await post(`/api/aufgaben/${t.id}/entscheidung`, { aktion: "zuruecksetzen" }); toast("Die Karten liegen wieder im Eingang"); load(); });
    if (question) askRule(question, $("deck")); }
  catch (error) { toast(`Nur ${done.length} von ${all.length} abgelegt: ` + error.message); load(); }
}
function swipePart(task, kind, main) {
  const rec = task.empfehlung;
  if (kind === "email") return task._later ? "E-Mail auf die To-do-Liste legen" : task._sender ? (main ? "E-Mail prüfen und senden" : "E-Mail senden") : "E-Mail-Entwurf öffnen";
  if (kind === "termin") return rec.termin.datum ? `Termin am ${dayMonth(rec.termin.datum)} eintragen` : "Termin eintragen";
  if (kind === "todo") return main && rec.faellig ? `Aufgabe bis ${dayMonth(rec.faellig)} anlegen` : "Aufgabe anlegen";
  if (kind === "vormerken_steuer") return `Für Steuer ${rec.vormerken.steuerjahr} vormerken`;
  return "Ablegen, nichts zu tun";
}
function swipeYes(task) {   // alles, was der Wisch nach rechts ausloest, in einem Satz
  const parts = actionsOf(task.empfehlung).map((kind, n) => swipePart(task, kind, n === 0));
  return parts.length > 1 ? parts.slice(0, -1).join(", ") + " und " + parts[parts.length - 1] : parts[0];
}
function swipeShort(task) {   // fuer den Knopf: bei mehreren Schritten nur die Arten
  const kinds = actionsOf(task.empfehlung);
  return kinds.length > 1 ? kinds.map((k) => KIND[k].short.replace("-", "\u2011")).join(" + ") + " ausführen" : swipeYes(task);
}
function syncSwipe() {   // Beschriftungen nachziehen, ohne die Karte neu zu zeichnen (z. B. waehrend du ein Datum eintippst)
  const top = tasks[0]; if (!top) return;
  $("sw-yes").textContent = "Wischen: übernehmen →";
  const label = $("b-go").lastChild; if (label) label.textContent = swipeShort(top);
  const tint = $("stack").querySelector(".card:not(.behind) .tint.yes"); if (tint) tint.textContent = swipeYes(top);
}
async function assignCard(task, name) {   // sofort zuordnen, unabhaengig davon, was aus der Karte wird
  try { const out = await post("/api/vorgaenge/zuordnen", { aufgabe_id: task.id, vorgang: name }); if (out.regel_frage) setTimeout(() => askAssignRule(out.regel_frage, $("deck")), 50);
    task.vorgaenge = [...new Set([...(task.vorgaenge || []), name])]; if (task.empfehlung) task.empfehlung.vorgang = "";
    toast(`Dem Vorgang „${name}“ zugeordnet`); loadThreadNames(); }
  catch (error) { toast("Nicht zugeordnet: " + error.message); }
  closeSheet(); render();
}
function threadRow(task) {   // in welchen Vorgaengen die Karte steht; Vorschlag der KI; selbst waehlen oder neu anlegen
  const rec = task.empfehlung, names = task.vorgaenge || [], row = el("div", { class: "thread-row" }, el("b", { text: "Vorgang" }));
  names.forEach((name) => row.append(el("span", { class: "tag", text: name })));
  if (rec.vorgang && !names.includes(rec.vorgang)) row.append(el("button", { text: `Zu „${rec.vorgang}“`, title: "Vorschlag der KI: jetzt zuordnen", onclick: () => assignCard(task, rec.vorgang) }));
  row.append(link(names.length ? "weiterer Vorgang" : "wählen oder neu anlegen", () => openThreadPick(task)));
  return row;
}
function goalRow(task) {   // an welchem Vertrag und welchen Terminen die Karte haengt; zuordnen, ohne die Karte zu entscheiden
  const goals = task.ziele || [], row = el("div", { class: "thread-row" }, el("b", { text: "Vertrag, Termin" }));
  goals.forEach((g) => row.append(el("span", { class: "tag", title: g.art_name, text: g.titel })));
  // nach einer Aenderung im Blatt: die Ziele der Karte neu holen, ohne den Stapel neu zu laden
  const fresh = async () => { try { const now = await api("/api/adressen/" + taskAddress(task)); task.ziele = now.haengt_an.filter((g) => g.art !== "vorgang"); if (current() === "inbox") render(); } catch {} };
  row.append(link(goals.length ? "ändern oder ergänzen" : "zuordnen", () => goals.length ? openArtifact(taskAddress(task), fresh)
    : pickTarget([taskAddress(task)], task.dokument_titel || task.titel, (goal) => { if (goal) task.ziele = [...goals, goal]; render(); }, { nur: ["vertrag", "termin"], absender: task.absender })));
  return row;
}
function openThreadPick(task) {   // aus der Karte einen Vorgang machen oder sie an einen vorhandenen haengen
  const input = el("input", { placeholder: "Vorgang suchen oder neuen Namen eingeben", "aria-label": "Vorgang", enterkeyhint: "done" });
  const list = el("div", { class: "sheet-acts" });
  let names = [];
  const draw = () => { const want = input.value.trim(), low = want.toLowerCase();
    const hits = names.filter((n) => !low || n.toLowerCase().includes(low)).slice(0, 40);
    list.replaceChildren(...[
      want && !names.some((n) => n.toLowerCase() === low) ? el("button", { class: "call", onclick: () => assignCard(task, want) }, el("span", { text: `„${want}“ neu anlegen` }), el("span", { text: "und die Karte zuordnen" })) : null,
      ...hits.map((n) => el("button", { class: "call soft", onclick: () => assignCard(task, n) }, el("span", { text: n }), el("span", { text: "zuordnen" }))),
      !hits.length && !want ? el("p", { class: "note", style: "padding:0", text: "Noch kein Vorgang. Gib oben einen Namen ein, um den ersten anzulegen." }) : null].filter(Boolean)); };
  input.addEventListener("input", draw);
  input.addEventListener("keydown", (e) => { if (e.key === "Enter" && input.value.trim()) assignCard(task, input.value.trim()); });
  openSheet("Vorgang zur Karte", () => [el("p", { class: "note", style: "padding:0;margin:0", text: "Ein Vorgang ist ein Thema, das sich länger hinzieht, etwa „Steuer 2026“ oder „Hausbau“. Die Zuordnung gilt sofort und bleibt, auch wenn du die Karte nur ablegst." }), el("div", { class: "filed-tools" }, input), list]);
  loadThreadNames().then((data) => { names = data ? data.vorgaenge.filter((v) => v.status === "aktiv").map((v) => v.name).filter((n) => !(task.vorgaenge || []).includes(n)) : []; draw(); });
  draw();
}
function contractAmount(task) {   // Beitragserhoehung: den neuen Beitrag direkt in den Vertrag uebernehmen
  const box = el("div", { class: "proof contract-amount" }, el("small", { text: "Vertrag wird geladen …" }));
  api(`/api/aufgaben/${task.id}/vertragsbetrag`).then((d) => {
    const pick = el("select", { "aria-label": "Vertrag", style: "max-width:100%" }, el("option", { value: "", text: "Vertrag wählen" }),
      ...d.vertraege.map((c) => el("option", { value: String(c.id), text: c.name + (c.betrag_eur != null ? ` (bisher ${eur(c.betrag_eur)} ${c.turnus || ""})`.replace(/ \)$/, ")") : "") })));
    pick.value = d.vertrag_id ? String(d.vertrag_id) : "";
    const amount = el("input", { type: "number", step: "0.01", min: "0", inputmode: "decimal", "aria-label": "Neuer Beitrag in Euro", style: "width:7.5em", value: d.betrag_neu != null ? String(d.betrag_neu) : "" });
    const take = el("button", { text: "In den Vertrag übernehmen", onclick: async () => {
      const value = Number(amount.value), id = Number(pick.value);
      if (!id) return toast("Wähle zuerst den Vertrag.");
      if (!(value > 0)) return toast("Trag den neuen Beitrag ein.");
      try { await post(`/api/aufgaben/${task.id}/vertragsbetrag`, { vertrag_id: id, betrag_eur: value });
        toast(`Beitrag von „${pick.selectedOptions[0].text.replace(/ \(bisher.*$/, "")}“ ist jetzt ${eur(value)}.`); take.textContent = "Übernommen"; take.disabled = true;
      } catch (error) { toast(error.message); } } });
    box.replaceChildren(el("small", { text: d.vertrag_id ? "Neuer Beitrag laut Schreiben" : "Neuer Beitrag laut Schreiben. Zu welchem Vertrag gehört es?" }),
      el("div", { class: "row", style: "margin:4px 0 0;padding:0;gap:8px;flex-wrap:wrap;align-items:center" }, pick, amount, take));
  }).catch((error) => box.replaceChildren(el("small", { text: "Verträge nicht ladbar: " + error.message })));
  return box;
}
function renderCard(task, behind) {
  const rec = task.empfehlung || (task.empfehlung = { aktion: "todo", titel: task.titel, begruendung: task.grund, faellig: task.faellig || "",
    email: { an: "", betreff: "", text: "" }, termin: { titel: task.titel, datum: task.faellig || "", uhrzeit: "", notiz: "" },
    todo: { schritte: [] }, vormerken: { steuerjahr: new Date().getFullYear(), hinweis: "" }, zusatz: [], steuer_vormerken: false });
  if (task._sender === undefined) task._sender = defaultSender();
  const card = el("article", { class: "card" + (behind ? " behind" : "") });
  card.style.setProperty("--act", `var(${COLOR[rec.aktion]})`);
  const title = el("textarea", { class: "title", rows: 1, "aria-label": "Aufgabe" });
  title.value = rec.titel; title.addEventListener("input", () => { rec.titel = title.value; grow(title); });
  requestAnimationFrame(() => grow(title));
  const past = task.faellig && task.faellig < new Date().toISOString().slice(0, 10);

  const alts = el("div", { class: "alts" }, el("span", { text: "Stattdessen" }));
  for (const kind of Object.keys(KIND)) if (kind !== rec.aktion)
    alts.append(el("button", { text: KIND[kind].short, onclick: () => { rec.aktion = kind; rec.zusatz = (rec.zusatz || []).filter((k) => k !== kind); render(); } }));

  const scroll = el("div", { class: "scroll" },
    el("div", { class: "from" }, el("b", {}, document.createTextNode(task.absender || (task.herkunft === "claude" ? "Vorschlag von Claude" : task.quelle === "eigen" ? "Eigene Aufgabe" : "Unbekannter Absender")),
        task.quelle === "mail" ? el("small", { text: "E-Mail" }) : task.quelle === "vertrag" ? el("small", { text: "Vertrag" }) : null),
      el("time", { text: de(task.dokument_datum) })),
    title,
    task.faellig ? el("span", { class: "due" + (past ? " past" : ""), text: (past ? "Frist abgelaufen am " : "Fällig am ") + de(task.faellig) }) : null,
    task.quelle === "eigen" ? null : tagRow(task, task.id),
    queueNote(task),
    el("section", { class: "plan" },
      el("div", { class: "plan-head" }, icon(rec.aktion), el("span", { text: KIND[rec.aktion].name })),
      el("p", { class: "why", text: rec.begruendung || task.grund }),
      rec.beleg ? el("blockquote", { class: "proof" }, el("small", { text: "Das steht im Schreiben" }), document.createTextNode(`„${rec.beleg}“`)) : null,
      rec.hinweis ? el("p", { class: "why", text: rec.hinweis }) : null,
      rec.regel === "beitragserhoehung" ? contractAmount(task) : null,
      bundleOf(task).length ? el("p", { class: "bundle" }, document.createTextNode(`Und ${plural(bundleOf(task).length, "weitere Karte", "weitere Karten")} von ${task.absender} mit derselben Aktion. Ein Wisch nach links legt alle ab. `),
        link("Nur diese", () => { bundleOff.add(task.id); render(); })) : null,
      planBody(task), alts),
    task.quelle === "eigen" && task.notiz ? el("div", { class: "why" }, el("b", { text: task.herkunft === "claude" ? "Notiz von Claude" : "Notiz" }), noteView(task.notiz, null)) : null);

  card.append(el("div", { class: "tint yes", text: swipeYes(task) }), el("div", { class: "tint no", text: swipeNo(task) }),
              scroll, el("div", { class: "card-more" },
                el("button", { onclick: () => cardSheet("Mit der KI besprechen", talkBox) }, glyph("chat"), document.createTextNode("Mit der KI besprechen")),
                task.quelle === "eigen" ? null : el("button", { class: "small", onclick: () => cardSheet(task.quelle === "mail" ? "Die E-Mail" : "Das Schreiben", docBox) }, document.createTextNode(task.quelle === "mail" ? "E-Mail" : "Schreiben"))));
  if (!behind) enableSwipe(card, task);
  return card;
}
// Steht unten in der Karte noch etwas (am Handy oft "Stattdessen … Ablegen"), blendet der untere Rand aus: Das zeigt, dass
// es weitergeht. Beim Scrollen bis ans Ende verschwindet der Verlauf.
function moreBelow(box) {
  const check = () => box.classList.toggle("more-below", box.scrollHeight - box.clientHeight - box.scrollTop > 6);
  if (!box.dataset.more) { box.dataset.more = "1"; box.addEventListener("scroll", check, { passive: true }); }
  check();
}
function render() {
  const stack = $("stack"), top = tasks[0];
  const shown = stack.querySelector(".card:not(.behind) .scroll"), keep = shown && top && stack.dataset.top === String(top.id) ? shown.scrollTop : 0;
  stack.dataset.top = top ? top.id : "";
  if (keep) requestAnimationFrame(() => { const now = stack.querySelector(".card:not(.behind) .scroll"); if (now) now.scrollTop = keep; });
  stack.replaceChildren(...tasks.slice(0, 2).reverse().map((task, i, shown) => renderCard(task, shown.length === 2 && i === 0)));
  const fit = () => { stack.querySelectorAll("textarea").forEach(grow); stack.querySelectorAll(".card .scroll").forEach(moreBelow); };   // erst jetzt haengen sie im Dokument
  fit(); setTimeout(fit, 120);
  $("n-inbox").textContent = tasks.length || "";
  renderSide();
  const inbox = $("tab-inbox").getAttribute("aria-pressed") === "true";
  $("blank").hidden = !inbox || tasks.length > 0;
  $("bar").hidden = !inbox || !top;
  $("hint").hidden = !inbox || !top;
  if (top) {
    const kind = top.empfehlung.aktion;
    document.documentElement.style.setProperty("--act", `var(${COLOR[kind]})`);
    $("b-go").replaceChildren(icon(kind), document.createTextNode(swipeShort(top)));
    $("sw-no").textContent = bundleOf(top).length ? `← Wischen: alle ${bundleOf(top).length + 1} ablegen` : "← Wischen: nur ablegen"; $("sw-yes").textContent = "Wischen: übernehmen →";
    $("b-go").firstChild.style.cssText = "width:20px;height:20px";
  }
}
let shareTask = null;
async function openShare(task, question) {
  shareTask = task;
  const dialog = $("share"), area = $("share-text"), info = $("share-info"), send = $("share-send");
  area.value = ""; info.textContent = "Die lokale KI ersetzt gerade Namen, Adressen und Nummern …"; send.disabled = true;
  dialog.showModal();
  try {
    const out = await post(`/api/aufgaben/${task.id}/weitergabe`, { text: question || "" });
    if (out.gesperrt) { info.textContent = out.hinweis + " Dieses Schreiben bleibt auf deinem Rechner."; return; }
    area.value = out.text;
    info.textContent = `${out.ersetzt} Angaben wurden durch Platzhalter ersetzt. Lies den Text durch und streiche, was dir noch zu persönlich ist: Genau dieser Text geht raus, sonst nichts.`
      + (out.online_bereit ? "" : " Ein direkter Zugang zu Claude ist noch nicht eingerichtet; du kannst den Text kopieren und in der Claude-App einfügen.");
    send.disabled = !out.online_bereit;
  } catch (error) { info.textContent = "Vorbereitung fehlgeschlagen: " + error.message; }
}
$("share-close").addEventListener("click", () => $("share").close());
$("share-copy").addEventListener("click", () => {
  const area = $("share-text"); area.focus(); area.select();
  let ok = false;
  try { ok = document.execCommand("copy"); } catch {}   // Zwischenablage-API gibt es ohne https nicht
  toast(ok ? "Text kopiert" : "Bitte den markierten Text von Hand kopieren");
});
$("share-send").addEventListener("click", async () => {
  const task = shareTask, send = $("share-send");
  send.disabled = true; send.textContent = "Claude antwortet …";
  try {
    const out = await post(`/api/aufgaben/${task.id}/online`, { text: $("share-text").value });
    if (out.aufgabe) Object.assign(task, out.aufgabe);   // Rat ist schon als Vorschlag voreingestellt
    else (task.verlauf ||= []).push({ rolle: "du", text: "An die Online-KI gegeben (anonymisiert)" }, { rolle: "online", text: out.antwort });
    $("share").close(); render(); toast("Vorschlag nach dem Rat der Online-KI angepasst");
  } catch (error) { $("share-info").textContent = "Senden fehlgeschlagen: " + error.message; }
  send.textContent = "An Claude senden"; send.disabled = false;
});
async function go(task) {
  const rec = task.empfehlung, kinds = actionsOf(rec);
  if (kinds.includes("termin") && !rec.termin.datum) return toast("Für den Termin fehlt noch ein Datum.");
  if (kinds.includes("email") && !rec.email.text.trim()) return toast("Der E-Mail-Text ist leer.");
  const later = kinds.includes("email") && task._later;   // der Entwurf wartet auf der To-do-Liste, bis du ihn geprueft hast
  if (kinds.includes("email") && task._sender && !later) return openSend(task);   // erst ansehen und bestaetigen; der Rest folgt nach dem Senden
  tasks = tasks.filter((t) => t.id !== task.id); render();
  try {
    const out = await post(`/api/aufgaben/${task.id}/ausfuehren`, { empfehlung: rec, kalender: kinds.includes("termin") ? calendarTarget : null });
    afterRun(out, rec, kinds.includes("email") && !later);
    toast(out.hinweis || kinds.map((k) => k === "email" && later ? "E-Mail-Entwurf liegt auf deiner To-do-Liste" : KIND[k].done).join(", "), task.id);
  } catch (error) { toast("Nicht ausgeführt: " + error.message); load(); }
}
// Der Entwurf fuers Mailprogramm. Zeilenumbrueche muessen dort als CR+LF ankommen (RFC 6068);
// mit dem blossen LF des Browsers machen viele Mailprogramme aus dem Text einen einzigen Absatz.
function mailLink(mail) {
  const body = String(mail.text || "").replace(/\r\n|\r|\n/g, "\r\n");
  return `mailto:${encodeURIComponent(mail.an || "")}?subject=${encodeURIComponent(mail.betreff || "")}&body=${encodeURIComponent(body)}`;
}
function afterRun(out, rec, draft) {   // was der Browser nach dem Ausfuehren noch tun muss: Termin-Datei laden, Mailprogramm oeffnen
  if (out.ics) { const a = el("a", { href: out.ics, download: "" }); document.body.append(a); a.click(); a.remove(); }
  if (draft) setTimeout(() => { location.href = mailLink(rec.email); }, out.ics ? 600 : 0);
}
function openSend(task) {
  const rec = task.empfehlung, sender = senders.find((s) => s.id === task._sender);
  if (!sender) { task._sender = ""; return task._fromList ? toast("Dieses Konto darf nicht mehr senden.") : render(); }
  pendingSend = task;
  $("send-from").textContent = sender.name; $("send-to").textContent = rec.email.an || "(fehlt)";
  $("send-subject").textContent = rec.email.betreff || "(fehlt)"; $("send-text").textContent = rec.email.text;
  const problem = !rec.email.an.trim() ? "Es fehlt die Empfängeradresse."
    : /\[(name|dein name|ihr name|unterschrift)\]/i.test(rec.email.text) ? "Im Text steht noch ein Platzhalter wie [Name]. Bitte erst ersetzen." : "";
  $("send-warn").textContent = problem; $("send-warn").hidden = !problem; $("send-go").disabled = !!problem;
  $("send").showModal();
}
$("send-close").addEventListener("click", () => $("send").close());
$("send-go").addEventListener("click", async () => {
  const task = pendingSend, button = $("send-go");
  if (!task) return;
  button.disabled = true; button.textContent = "Sende …";
  try {
    const listed = task._fromList;   // von der To-do-Liste: Die Aufgabe ist schon angenommen, nur die Mail steht noch aus
    const out = await post(`/api/aufgaben/${task.id}/senden`, { empfehlung: task.empfehlung, konto: task._sender, nur_mail: !!listed, kalender: !listed && actionsOf(task.empfehlung).includes("termin") ? calendarTarget : null });
    $("send").close();
    if (listed) { closeSheet(); toast(out.hinweis, task.id); listed(); }
    else { tasks = tasks.filter((t) => t.id !== task.id); render(); afterRun(out, task.empfehlung, false); toast(out.hinweis); }
  } catch (error) { $("send-warn").textContent = "Nicht gesendet: " + error.message; $("send-warn").hidden = false; }
  button.textContent = "Jetzt senden"; button.disabled = false;
});
function loadSenders() {
  return api("/api/mail/absender").then((data) => { senders = data.absender; tasks.forEach((t) => { if (!senders.some((s) => s.id === t._sender)) t._sender = defaultSender(); }); }).catch(() => { senders = []; });
}
function openLater(task) {   // "Spaeter" mit Auswahl: wann die Karte wiederkommen soll
  const go = (extra, text) => () => { closeSheet(); settle(task, "spaeter", text, extra); };
  const weekday = new Date().getDay(), toMonday = ((8 - weekday) % 7) || 7;
  const day = el("input", { type: "date", min: dayPlus(1), "aria-label": "Datum der Wiedervorlage" });
  openSheet("Wann wieder zeigen?", () => [
    el("p", { class: "note", style: "padding:0;margin:0", text: `„${task.titel}“ verschwindet bis dahin aus dem Eingang und kommt dann als Karte zurück.` }),
    el("div", { class: "sheet-acts later" },
      el("button", { class: "call", onclick: go({ tage: 1 }, "Morgen wieder da") }, el("span", { text: "Morgen" })),
      el("button", { class: "call", onclick: go({ tage: toMonday }, "Am Montag wieder da") }, el("span", { text: "Am Montag" })),
      el("button", { class: "call", onclick: go({ tage: 7 }, "In 7 Tagen wieder da") }, el("span", { text: "In einer Woche" })),
      el("button", { class: "call", onclick: go({ tage: 30 }, "In 30 Tagen wieder da") }, el("span", { text: "In einem Monat" }))),
    el("div", { class: "row", style: "padding:0" }, day, el("button", { text: "An diesem Tag", onclick: () => { if (!day.value) return toast("Bitte einen Tag wählen"); go({ bis: day.value }, "Am " + de(day.value) + " wieder da")(); } }))]);
}
async function settle(task, aktion, text, extra) {
  tasks = tasks.filter((t) => t.id !== task.id); render();
  try { const out = await post(`/api/aufgaben/${task.id}/entscheidung`, { aktion, ...(extra || {}) }); toast(text, task.id); if (out.regel_frage) askRule(out.regel_frage, $("deck")); }
  catch (error) { toast("Nicht gespeichert: " + error.message); load(); }
}
function askRule(q, host) {   // eine Frage zu einem Absender, einmal gestellt: Sie steht ruhig oben, bis du antwortest oder sie schliesst
  document.querySelectorAll(".ask-rule").forEach((node) => node.remove());
  if (q.art === "zuordnung") return askAssignRule(q, host);
  const answer = (regel, done) => async () => { try { await post("/api/regeln", { absender: q.absender, name: q.name, regel }); bar.remove(); if (done) toast(done); } catch (error) { toast(error.message); } };
  const yes = q.regel === "ablegen" ? ["Ja, ohne Karte ablegen", `Schreiben von ${q.name} werden künftig ohne Karte abgelegt`]
    : q.regel === "karte" ? ["Ja, immer als Karte", `Schreiben von ${q.name} kommen künftig immer als Karte`] : ["Regel aufheben", "Die Regel ist aufgehoben"];
  const bar = el("div", { class: "ask-rule", role: "group", "aria-label": "Frage zu einem Absender" }, el("p", { text: q.text }),
    q.regel === "ablegen" ? el("small", { text: "Steht im Betreff ein Warnwort wie Mahnung oder fehlgeschlagen, liest die KI das Schreiben trotzdem. Die Regel steht danach in den Einstellungen." }) : null,
    el("div", { class: "ask-acts" }, el("button", { class: "yes", text: yes[0], onclick: answer(q.regel, yes[1]) }),
      el("button", { text: q.regel === "aufheben" ? "Behalten" : "Nein", onclick: () => bar.remove() }),
      q.regel === "aufheben" ? null : el("button", { text: "Nicht mehr fragen", onclick: answer("nicht_fragen", "") })));
  host.prepend(bar);
}
function enableSwipe(card, task) { dragSwipe(card, () => go(task), () => settleNo(task)); }
async function load() {
  try {
    const data = await api("/api/aufgaben?status=offen");
    const editing = document.activeElement && document.activeElement.closest(".card, #cardside, #sheet");
    if (!editing || tasks.length === 0) {   // bekannte Karten behalten ihren Stand; neu gezeichnet wird nur, wenn sich vorn etwas aendert
      const known = new Map(tasks.map((t) => [t.id, t])), before = tasks.slice(0, 2).map((t) => t.id).join(), top = tasks[0];
      tasks = data.aufgaben.map((t) => known.get(t.id) || t);
      if (top && tasks.includes(top) && tasks[0] !== top) tasks = [top, ...tasks.filter((t) => t !== top)];   // die Karte, die du gerade ansiehst, bleibt vorn, auch wenn eine andere zurueckkommt
      if (before !== tasks.slice(0, 2).map((t) => t.id).join() || !$("stack").childElementCount) render(); else $("n-inbox").textContent = tasks.length || "";
    }
    $("status").hidden = $("tab-inbox").getAttribute("aria-pressed") !== "true" || (!data.in_vorbereitung && !data.fehler);
    $("status-text").textContent = data.fehler ? "Vorbereitung unterbrochen: " + data.fehler
      : `Die lokale KI bereitet noch ${data.in_vorbereitung} ${data.in_vorbereitung === 1 ? "Karte" : "Karten"} vor` + waitNote(data);
    clearTimeout(pollTimer);
    if (data.in_vorbereitung) pollTimer = setTimeout(load, 5000);
    if (data.bei_der_ki && !queueTimer) queueWatch();
  } catch (error) { toast("Laden fehlgeschlagen: " + error.message); }
}
