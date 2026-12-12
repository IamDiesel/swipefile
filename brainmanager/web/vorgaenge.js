// Vorgaenge: Uebersicht, Zeitleiste, Vorschlaege der KI fuer einen Vorgang, Aufraeumen
async function assignHint(hint, name) {   // einen Vorschlag einem Vorgang zuordnen (oder ablehnen, wenn name === null)
  const out = await post("/api/vorgaenge/zuordnen", name === null ? { aufgabe_id: hint.aufgabe_id, ablehnen: true } : { aufgabe_id: hint.aufgabe_id, vorgang: name });
  closeSheet(); toast(name === null ? "Bleibt ohne Vorgang." : `Zugeordnet zu „${name}“.`); await (hint.done || showThreads)();
  if (out.regel_frage) askAssignRule(out.regel_frage, $("list"));
}
// Ein Schreiben gehoert nicht zu einem Vorgang, sondern zu einem Vertrag oder Abo: aussuchen und dort ablegen.
async function pickContract(hint) {
  let data; try { data = await api("/api/vertraege"); } catch (error) { return toast("Verträge nicht geladen: " + error.message); }
  // derselbe Anbieter steht oben: ein Wort aus seinem Namen kommt im Absender vor oder umgekehrt (ohne Allerweltswoerter)
  const near = providerNear(hint.absender);
  const all = data.vertraege.filter((c) => c.status !== "verworfen").sort((a, b) => near(b) - near(a) || a.name.localeCompare(b.name, "de"));
  const search = el("input", { type: "search", placeholder: "Vertrag oder Anbieter suchen", "aria-label": "Vertrag suchen" }), list = el("div", { class: "group-list" });
  const choose = async (c) => { try { const out = await post("/api/vorgaenge/zuordnen", { aufgabe_id: hint.aufgabe_id, vertrag: c.id }); if (out.regel_frage) setTimeout(() => askAssignRule(out.regel_frage, $("list")), 50);
      closeSheet(); toast(`Liegt jetzt beim Vertrag „${out.vertrag}“.`); (hint.done || refreshView)(); }
    catch (error) { toast("Das hat nicht geklappt: " + error.message); } };
  const fill = () => { const q = search.value.trim().toLowerCase(), shown = all.filter((c) => !q || `${c.name} ${c.anbieter}`.toLowerCase().includes(q));
    list.replaceChildren(...(shown.length ? shown.map((c) => el("button", { class: "call soft stack", onclick: () => choose(c) },
      el("span", { text: c.name }), el("span", { text: [near(c) && "passt zum Absender", ART[c.art] || "Vertrag", c.anbieter !== c.name && c.anbieter, c.status === "vorschlag" && "Vorschlag"].filter(Boolean).join(", ") })))
      : [el("p", { class: "note", style: "padding:0;margin:0", text: all.length ? "Kein Vertrag passt zur Suche." : "Es gibt noch keinen Vertrag. Lege ihn unter Verträge an, dann lässt sich das Schreiben zuordnen." })])); };
  search.addEventListener("input", fill);
  // Gibt es den Vertrag noch nicht: gleich hier anlegen, das Schreiben ist seine erste Unterlage
  let creating = false;
  const name = el("input", { value: hint.absender || hint.titel || "", "aria-label": "Name des Vertrags" }), provider = el("input", { value: hint.absender || "", "aria-label": "Anbieter" });
  const kind = el("select", { "aria-label": "Art" }, ...Object.entries(ART).map(([value, text]) => el("option", { value, text })));
  const create = async (e) => {
    if (!name.value.trim()) return name.focus();
    e.target.disabled = true;
    try { const made = await post("/api/vertraege", { name: name.value.trim(), anbieter: provider.value.trim() || name.value.trim(), art: kind.value });
      const out = await post("/api/vorgaenge/zuordnen", { aufgabe_id: hint.aufgabe_id, vertrag: made.id });
      closeSheet(); toast(`Vertrag „${out.vertrag}“ angelegt, das Schreiben liegt dort. Beitrag und Laufzeit trägst du unter Verträge nach.`); (hint.done || refreshView)(); }
    catch (error) { toast("Das hat nicht geklappt: " + error.message); e.target.disabled = false; } };
  openSheet("Zu welchem Vertrag?", () => { fill();
    const lead = el("p", { class: "note", style: "padding:0;margin:0", text: `„${hint.titel}“ steht danach unter den Unterlagen des Vertrags; der Vorschlag für einen Vorgang entfällt.` });
    if (creating) return [lead, el("div", { class: "draft-form" }, el("label", { text: "Name" }), name, el("label", { text: "Anbieter" }), provider, el("label", { text: "Art" }), kind),
      el("div", { class: "sheet-acts draft-acts" }, el("button", { class: "primary", text: "Anlegen und zuordnen", onclick: create }), el("button", { text: "Zurück zur Auswahl", onclick: () => { creating = false; refillSheet(); } }))];
    return [lead, el("button", { class: "call soft stack", onclick: () => { creating = true; refillSheet(); name.focus(); } }, el("span", { text: "Neuen Vertrag anlegen" }), el("span", { text: "Den Vertrag gibt es noch nicht: Dieses Schreiben wird seine erste Unterlage." })),
      el("div", { class: "row", style: "margin:0;padding:0;max-width:none" }, search), list]; });
  if (wide()) search.focus();
}
function hintRow(hint, done) {   // eine Zeile: Art, Titel, Absender; ein Tipp oeffnet das Schreiben, der Knopf ordnet sofort zu. done: danach neu zeichnen
  hint.done = done || null;
  const act = (label, cls, run) => el("button", { class: cls, text: label, onclick: async (e) => { e.stopPropagation(); try { await run(); } catch (error) { toast("Das hat nicht geklappt: " + error.message); } } });
  const item = el("div", { class: "item sugg", tabindex: "0", role: "button", "aria-label": `${SOURCE[hint.quelle] || "Eintrag"}: ${hint.titel} ansehen` },
    el("b", { text: hint.titel }),
    el("small", { class: "meta" }, kindMark(hint.quelle), document.createTextNode([de(hint.datum), hint.absender].filter(Boolean).join(" · "))),
    el("div", { class: "acts" }, act(done ? "Gehört dazu" : `Zu „${hint.vorgang}“`, "pick", () => assignHint(hint, hint.vorgang)), act("Zu einem Vertrag", "", () => pickContract(hint)), act(done ? "Gehört nicht dazu" : "Nicht zuordnen", "", () => assignHint(hint, null))));
  item.addEventListener("click", () => openHint(hint));
  item.addEventListener("keydown", (e) => { if (e.key === "Enter" && e.target === item) openHint(hint); });
  return item;
}
function openHint(hint) {   // das Schreiben hinter einem Vorschlag: was es ist, was drinsteht, wohin damit
  const other = el("input", { list: "vorgaenge", placeholder: "Anderer Vorgang", "aria-label": "Anderer Vorgang" });
  const run = (name) => async () => { if (name() !== null && !name().trim()) return other.focus(); try { await assignHint(hint, name()); } catch (error) { toast("Das hat nicht geklappt: " + error.message); } };
  other.addEventListener("keydown", (e) => { if (e.key === "Enter") run(() => other.value)(); });
  openSheet(hint.titel, () => {
    const parts = [el("p", { class: "note", style: "padding:0;margin:0;display:flex;flex-wrap:wrap;gap:6px 12px;align-items:center" }, kindMark(hint.quelle),
      document.createTextNode([hint.dokumenttyp, de(hint.datum), hint.absender, hint.kategorie].filter(Boolean).join(" · ")), addrChip(addressOf(hint))),
      el("p", { style: "margin:0", text: hint.kurzfassung || "Keine Kurzfassung vorhanden." }), tagRow(hint, hint.aufgabe_id)];
    if (hint.dokument_id) { const thumb = el("img", { src: `http://${location.hostname}:8010/api/documents/${hint.dokument_id}/thumb/`, alt: "Vorschau der ersten Seite", loading: "lazy",
        style: "max-height:260px;max-width:100%;object-fit:contain;object-position:left top;border-radius:10px;border:1px solid var(--line);background:var(--field)" });
      thumb.addEventListener("error", () => thumb.remove());   // ohne Anmeldung bei Paperless gibt es kein Bild
      parts.push(thumb, el("div", {}, sourceLink("dokument", hint.dokument_id, null, "Brief in Paperless öffnen"))); }
    if (hint.eintrag_id) parts.push(el("div", {}, sourceLink("eintrag", hint.eintrag_id, () => openHint(hint), hint.quelle === "mail" ? "Ganze E-Mail ansehen" : "Eintrag ansehen")));
    parts.push(el("h4", { style: "margin:10px 0 0", text: "Wohin gehört es?" }), el("div", { class: "sheet-acts" },
      el("button", { class: "call", onclick: run(() => hint.vorgang) }, el("span", { text: `Zu „${hint.vorgang}“` }), el("span", { text: "Vorschlag der KI" })),
      el("div", { class: "row" }, other, el("button", { text: "Dorthin", onclick: run(() => other.value) })),
      el("button", { class: "call soft", onclick: () => pickContract(hint) }, el("span", { text: "Zu einem Vertrag oder Abo" }), el("span", { text: "auswählen" })),
      el("button", { class: "call soft", onclick: run(() => null) }, el("span", { text: "Nicht zuordnen" }), el("span", { text: "bleibt nur im Archiv" }))));
    return parts; });
}
function openTidy(small) {   // Vorgaenge, die eher Schlagworte sind: einzeln oder alle umwandeln
  let left = [...small];
  const turn = async (v) => { const out = await post(`/api/vorgaenge/${v.id}/zu-schlagwort`, {}); left = left.filter((x) => x !== v); return out; };
  openSheet("Vorgang oder Schlagwort?", () => [
    el("p", { class: "note", style: "padding:0;margin:0", text: "„Zu Schlagwort“ gibt den Schreiben des Vorgangs seinen Namen als Schlagwort und löscht den Vorgang. Die Schreiben bleiben, wo sie sind. Was du länger verfolgst, lässt du einfach stehen." }),
    ...left.map((v) => el("div", { class: "tidy-row" }, el("div", {}, el("b", { text: v.name }), el("small", { text: [v.kategorie, plural(v.eintraege, "Eintrag", "Einträge")].join(", ") })),
      el("button", { text: "Zu Schlagwort", onclick: async (e) => { e.target.disabled = true; try { const out = await turn(v); toast(`„${out.schlagwort}“ ist jetzt ein Schlagwort an ${plural(out.schreiben, "Schreiben", "Schreiben")}.`); refillSheet(); showThreads(); } catch (error) { toast(error.message); e.target.disabled = false; } } }))),
    left.length > 1 ? el("div", { class: "sheet-acts draft-acts" }, el("button", { text: `Alle ${left.length} zu Schlagworten machen`, onclick: async (e) => {
      if (e.target.dataset.sure !== "1") { e.target.dataset.sure = "1"; e.target.textContent = "Wirklich alle umwandeln?"; return; }
      e.target.disabled = true; let done = 0, kept = 0;
      for (const v of [...left]) { try { await turn(v); done++; } catch { kept++; } }
      closeSheet(); toast(`${plural(done, "Vorgang", "Vorgänge")} umgewandelt` + (kept ? `, ${kept} bleiben (eigene Notizen)` : "")); showThreads(); } })) : null,
    !left.length ? el("p", { class: "note", style: "padding:0", text: "Alles durchgesehen." }) : null]);
}
async function showThreads() {
  viewKey = "threads";
  loading();
  const data = await loadThreadNames();
  if (!data) return toast("Vorgänge konnten nicht geladen werden");
  const nodes = [];
  // Vorschlaege stehen im Vorgang, zu dem sie passen koennten. Hier oben nur das Angebot zum Aufraeumen.
  const maybe = {}; for (const hint of data.vorschlaege) maybe[hint.vorgang_id] = (maybe[hint.vorgang_id] || 0) + 1;
  if (data.alt_vorschlaege || data.klein.length) {
    const sure = (label, run) => el("button", { text: label, onclick: async (e) => { if (e.target.dataset.sure !== "1") { e.target.dataset.sure = "1"; e.target.textContent = "Wirklich?"; return; }
      e.target.disabled = true; try { await run(); } catch (error) { toast("Das hat nicht geklappt: " + error.message); } showThreads(); } });
    nodes.push(el("div", { class: "tidy" },
      data.alt_vorschlaege ? el("div", {}, el("span", {}, el("b", { text: plural(data.alt_vorschlaege, "alter Vorschlag", "alte Vorschläge") }), document.createTextNode(" für Vorgänge, die es nicht gibt. Die Schreiben bleiben abgelegt und auffindbar; nur der Vorschlag verschwindet.")),
        sure("Alle verwerfen", async () => { const out = await post("/api/vorgaenge/alt-vorschlaege/verwerfen", {}); toast(`${plural(out.verworfen, "Vorschlag", "Vorschläge")} verworfen`); })) : null,
      data.klein.length ? el("div", {}, el("span", {}, el("b", { text: plural(data.klein.length, "Vorgang", "Vorgänge") }), document.createTextNode(" mit höchstens zwei Einträgen und ohne offene Aufgabe. Das sind eher Schlagworte als Vorgänge.")),
        el("button", { text: "Durchsehen", onclick: () => openTidy(data.klein) })) : null));
  }
  nodes.push(el("h3", { class: "group", text: "Vorgänge" }));
  // gezeigt werden die aktiven; abgeschlossene nur auf Wunsch (die Wahl bleibt gemerkt)
  const closed = data.vorgaenge.filter((v) => v.status !== "aktiv").length, all = remember("bm-vorgaenge-alle") === "1";
  const shown = data.vorgaenge.filter((v) => all || v.status === "aktiv");
  for (const v of shown) {
    const item = el("div", { class: "item" }, el("div", {},
      el("b", {}, document.createTextNode(v.name), v.status === "abgeschlossen" ? el("span", { class: "chip", text: "abgeschlossen" })
        : v.kategorie && v.kategorie !== "Sonstiges" ? el("span", { class: "chip", text: v.kategorie }) : null),   // "Sonstiges" an jedem Vorgang sagt nichts
      el("small", { text: [`${v.eintraege} ${v.eintraege === 1 ? "Eintrag" : "Einträge"}`, v.offen ? `${v.offen} offen` + (v.ueberfaellig ? `, davon ${v.ueberfaellig} überfällig` : "") : null, v.von && (v.von === v.bis ? de(v.von) : `${de(v.von)} bis ${de(v.bis)}`)].filter(Boolean).join(", ") }),
      v.naechstes ? el("small", { class: "next", text: `Als Nächstes: ${de(v.naechstes.datum)}, ${v.naechstes.was}` }) : null,
      maybe[v.id] ? el("small", { class: "maybe", text: `${plural(maybe[v.id], "Schreiben könnte", "Schreiben könnten")} dazugehören` }) : null,
      v.beschreibung ? el("small", { text: v.beschreibung }) : null));
    item.style.setProperty("--act", "var(--termin)"); item.style.cursor = "pointer"; item.addEventListener("click", () => showThread(v.id)); nodes.push(item);
  }
  if (!data.vorgaenge.length) nodes.push(el("div", { class: "status", text: "Noch keine Vorgänge. Lege einen an für etwas, um das du dich länger kümmerst, zum Beispiel einen Hauskauf oder die Elternzeit." }));
  else if (!shown.length) nodes.push(el("p", { class: "note", text: "Kein aktiver Vorgang." }));
  if (closed) nodes.push(el("p", { class: "note" }, link(all ? "Abgeschlossene ausblenden" : `${closed === 1 ? "1 abgeschlossenen Vorgang" : closed + " abgeschlossene Vorgänge"} zeigen`, () => { remember("bm-vorgaenge-alle", all ? "" : "1"); showThreads(); })));
  const name = el("input", { placeholder: "Neuer Vorgang, z. B. Mietwohnung", "aria-label": "Name des Vorgangs" });
  const cat = el("select", { "aria-label": "Kategorie", style: "flex:0 0 150px" }, ...data.kategorien.map((c) => el("option", { value: c, text: c })));
  cat.value = "Sonstiges";
  nodes.push(el("div", { class: "row" }, name, cat, el("button", { text: "Anlegen", onclick: async () => {
    if (!name.value.trim()) return name.focus();
    try { const out = await post("/api/vorgaenge", { name: name.value, kategorie: cat.value }); showThread(out.id); } catch (error) { toast("Nicht angelegt: " + error.message); } } })));
  const head = el("div", { class: "view-head" }, el("div", { class: "hello" }, el("h2", { text: "Vorgänge" }),
    el("p", { text: "Woran du länger dran bist: Aufgaben, Schreiben, Termine und Ergebnisse in einer Zeitleiste. Was nur abgelegt wird, braucht keinen Vorgang; dafür gibt es Kategorie und Schlagworte." })));
  if (!wide()) { pane = null; const form = nodes.pop();   // Handy: Liste, Zeitleiste auf eigener Seite, kein Graph; Neuer Vorgang gleich oben
    return $("list").replaceChildren(head, form, ...nodes); }
  const mode = remember("bm-vorgaenge") === "liste" ? "liste" : "graph";
  const pick = (name, text) => el("button", { "aria-pressed": String(mode === name), text, onclick: () => { remember("bm-vorgaenge", name); showThreads(); } });
  head.append(el("div", { class: "seg2 view-toggle", role: "group", "aria-label": "Ansicht" }, pick("graph", "Graph"), pick("liste", "Liste")));
  const graph = mode === "graph" ? await graphNode() : null;
  const form = nodes.pop(), hints = nodes.slice(0, nodes.findIndex((n) => n.textContent === "Vorgänge" && n.matches("h3")));
  // Vorgaenge ohne datierte Eintraege hat der Graph nicht: Sie stehen darunter, damit keiner verschwindet
  const empty = shown.filter((v) => !v.von);
  const unseen = empty.length ? el("p", { class: "note" }, document.createTextNode(`Noch ohne Einträge, deshalb nicht im Graph: `),
    ...empty.flatMap((v, i) => [...(i ? [document.createTextNode(", ")] : []), link(v.name, () => showThread(v.id))])) : null;
  const body = mode === "graph" ? [graph, unseen, ...hints, el("h3", { class: "group", text: "Neuer Vorgang" }), form] : [...nodes, form];
  const aside = el("aside", { "aria-label": "Zeitleiste" }, el("p", { class: "note", text: data.vorgaenge.length ? "Lade …" : "Wähle einen Vorgang, um seine Zeitleiste zu sehen." }));
  const keep = pane && pane.dataset.thread;
  $("list").replaceChildren(head, el("div", { class: "split" }, el("div", {}, ...body.filter(Boolean)), aside));
  pane = aside;
  const first = data.vorgaenge.find((v) => String(v.id) === keep) || shown[0] || data.vorgaenge[0];
  if (first) showThread(first.id);
}
let threadOpen = null;   // { id, name }: der zuletzt gezeigte Vorgang; ob er noch zu sehen ist, sagt shownThread()
function shownThread() {
  if (!threadOpen || current() !== "threads") return null;
  return (pane && pane.isConnected && Number(pane.dataset.thread) === threadOpen.id) || viewKey === "thread:" + threadOpen.id ? threadOpen : null;
}
// Was in einem Vorgang offen ist (Wunsch des Nutzers vom 10.12.2026: offene To-dos und Fristen uebersichtlich): Aufgaben
// nach Frist gruppiert (ueberfaellig, naechste sieben Tage, spaeter, ohne Datum), anstehende Termine, dazu von Hand eine
// Aufgabe anlegen oder etwas aus dem Archiv dazuholen.
function threadOpenPart(id, data, again) {
  const today0 = dayPlus(0), week = dayPlus(7), open = data.offen || [], dates = [];
  for (const e of data.eintraege) {
    if (e.aufgabe_id && e.termin && e.termin >= today0 && !["verworfen", "abgelegt", "erledigt"].includes(e.status) && e.aktion === "termin") dates.push({ tag: e.termin, text: e.aufgabe || e.titel, adresse: e.adresse });
    if (!e.aufgabe_id && e.quelle === "termin" && e.datum >= today0) dates.push({ tag: e.datum, text: e.titel, adresse: e.adresse });
  }
  dates.sort((a, b) => a.tag.localeCompare(b.tag));
  const due = (t) => t.faellig || t.geplant || "";
  const late = open.filter((t) => t.faellig && t.faellig < today0), next = open.map((t) => t.faellig).filter((d) => d && d >= today0).sort()[0];
  const card = (t) => { const item = el("div", { class: "item" }, el("div", {},   // eine Karte, die noch im Eingang liegt: dort entscheiden
      el("b", { text: t.titel }), el("small", { class: t.faellig && t.faellig < today0 ? "soon" : "", text: ["Karte im Eingang", t.faellig ? `fällig ${de(t.faellig)}` : null, t.absender].filter(Boolean).join(" · ") }),
      link("Im Eingang entscheiden", () => { const hit = tasks.find((x) => x.id === t.id); if (hit) tasks = [hit, ...tasks.filter((x) => x !== hit)]; tab("inbox"); })));
    item.style.setProperty("--act", "var(--todo)"); return item; };
  const row = (t) => t.status === "offen" ? card(t) : taskItem(t, again);
  const groups = [["Überfällig", late], ["Nächste 7 Tage", open.filter((t) => due(t) >= today0 && due(t) <= week)],
    ["Später", open.filter((t) => due(t) > week)], ["Ohne Datum", open.filter((t) => !due(t))]];
  const nodes = [el("h3", { class: "group", text: open.length || dates.length ? "Offen" : "Offen: nichts" }),
    open.length || dates.length ? el("p", { class: "note thread-sum" }, ...[open.length ? plural(open.length, "Aufgabe", "Aufgaben") : null,
      late.length ? el("b", { class: "soon", text: `${late.length} überfällig` }) : null, next ? `nächste Frist ${de(next)}` : null,
      dates.length ? `${plural(dates.length, "Termin", "Termine")} ab ${de(dates[0].tag)}` : null].filter(Boolean).flatMap((p, i) => i ? [document.createTextNode(" · "), typeof p === "string" ? document.createTextNode(p) : p] : [typeof p === "string" ? document.createTextNode(p) : p])) : null];
  for (const [title, list] of groups) {
    const rows = title === "Überfällig" ? list : list.filter((t) => !late.includes(t));
    if (rows.length) nodes.push(el("h4", { class: "thread-sub" + (title === "Überfällig" ? " soon" : ""), text: `${title} (${rows.length})` }), ...rows.map(row)); }
  if (dates.length) nodes.push(el("h4", { class: "thread-sub", text: `Termine (${dates.length})` }), ...dates.slice(0, 8).map((d) => { const item = el("div", { class: "item" }, el("div", {},
    el("b", {}, el("span", { class: "when", text: de(d.tag) + " " }), document.createTextNode(d.text)), d.adresse ? link("Öffnen", () => openArtifact(d.adresse, again, true)) : null));
    item.style.setProperty("--act", "var(--termin)"); return item; }));
  // von Hand: eine Aufgabe mit Frist, oder etwas aus dem Archiv (Brief, Mail, Vertrag, Termin, Zahlung, Aufgabe)
  const title = el("input", { placeholder: "Neue Aufgabe, z. B. Unterlagen nachreichen", "aria-label": "Neue Aufgabe im Vorgang", style: "flex:1 1 220px" });
  const until = el("input", { type: "date", "aria-label": "Frist", title: "Frist (optional)", style: "flex:0 1 160px" });
  const note = el("textarea", { rows: 2, placeholder: "Notiz (optional); brief:412 wird zum Verweis", "aria-label": "Notiz zur Aufgabe", style: "flex:1 0 100%" });
  const add = async (e) => { if (!title.value.trim()) return title.focus(); e && e.target && (e.target.disabled = true);
    try { await post("/api/aufgaben", { titel: title.value.trim(), faellig: until.value || null, notiz: note.value, vorgang: data.name }); toast("Aufgabe angelegt"); again(); }
    catch (error) { toast("Nicht angelegt: " + error.message); if (e && e.target) e.target.disabled = false; } };
  title.addEventListener("keydown", (e) => { if (e.key === "Enter") add(); });
  const form = el("div", { class: "row thread-add", hidden: "" }, title, until, note, el("button", { class: "primary", text: "Anlegen", onclick: add }));
  nodes.push(el("div", { class: "filed-links thread-acts" },
    link("+ Aufgabe", () => { form.hidden = !form.hidden; if (!form.hidden) title.focus(); }),
    link("+ Eintrag aus dem Archiv", () => pickForThread(id, data.name, again))), form);
  return nodes;
}
// Etwas aus dem Archiv in den Vorgang holen: Suche ueber alles (wie die Suchseite, mit Suchsprache), ein Tipp haengt es an.
function pickForThread(id, name, done) {
  const search = el("input", { type: "search", placeholder: "Suchen: Brief, Mail, Vertrag, Zahlung, Aufgabe …", "aria-label": "Im Archiv suchen", enterkeyhint: "search" });
  const rows = el("div", { class: "group-list" }, el("p", { class: "note", style: "padding:0;margin:0", text: "Tippe ein paar Wörter, einen Absender oder z. B. jahr:2025." }));
  const attach = async (address, title) => { try { await post("/api/verknuepfungen", { von: address, zu: "vorgang:" + id }); closeSheet(); toast(`„${title}“ steht jetzt im Vorgang.`); done(); }
    catch (error) { toast("Das hat nicht geklappt: " + error.message); } };
  const pick = (address, title, small) => el("button", { class: "call stack soft", onclick: () => attach(address, title) }, el("span", { text: title }), el("span", { text: small }));
  let timer = null, asked = "";
  const run = async () => { const q = search.value.trim(); if (q.length < 2 || q === asked) return; asked = q;
    rows.replaceChildren(el("div", { class: "status", text: "Suche …" }));
    let d; try { d = await api("/api/suche?q=" + encodeURIComponent(q)); } catch (error) { rows.replaceChildren(el("p", { class: "note", text: error.message })); return; }
    if (search.value.trim() !== q) return;
    const found = [...d.dokumente.map((x) => pick("brief:" + x.id, x.titel || "Brief", ["Brief", de(x.datum), x.absender].filter(Boolean).join(" · "))),
      ...d.mails.map((x) => pick("mail:" + x.id, x.titel || "E-Mail", ["E-Mail", de(x.datum), x.absender].filter(Boolean).join(" · "))),
      ...d.vertraege.map((x) => pick("vertrag:" + x.id, x.name, ["Vertrag", x.anbieter].filter(Boolean).join(" · "))),
      ...d.zahlungen.map((x) => pick(x.adresse, x.empfaenger || "Zahlung", ["Zahlung", de(x.datum), x.betrag ? eur(Number(x.betrag)) : ""].filter(Boolean).join(" · "))),
      ...d.aufgaben.filter((x) => !["verworfen"].includes(x.status)).map((x) => pick("aufgabe:" + x.id, x.titel, ["Aufgabe", x.faellig ? "fällig " + de(x.faellig) : "", x.absender].filter(Boolean).join(" · ")))];
    rows.replaceChildren(...(found.length ? found : [el("p", { class: "note", style: "padding:0;margin:0", text: "Nichts gefunden." })])); };
  search.addEventListener("input", () => { clearTimeout(timer); timer = setTimeout(run, 350); });
  search.addEventListener("keydown", (e) => { if (e.key === "Enter") { clearTimeout(timer); asked = ""; run(); } });
  openSheet(`Zu „${name}“ hinzufügen`, () => [el("p", { class: "note", style: "padding:0;margin:0", text: "Was du wählst, bleibt, wo es liegt, und steht danach auch in diesem Vorgang. Termine hängst du über „Notiz schreiben“ als Termin an oder vom Termin aus." }),
    el("div", { class: "row", style: "margin:0;padding:0;max-width:none" }, search), rows]);
  if (wide()) search.focus();
}
async function showThread(id, query) {
  const target = pane && pane.isConnected ? pane : $("list"), inPane = target === pane;
  if (inPane) pane.dataset.thread = id; else viewKey = "thread:" + id;
  let data;
  try { data = await api(`/api/vorgaenge/${id}` + (query ? "?q=" + encodeURIComponent(query) : "")); } catch (error) { return toast(error.message); }
  threadOpen = { id: Number(id), name: data.name }; setTimeout(() => dispatchEvent(new Event("bm-ansicht")));   // der Chat zeigt, dass er diesen Vorgang mitbekommt
  const filter = el("input", { type: "search", placeholder: "In diesem Vorgang suchen", "aria-label": "Im Vorgang suchen" });
  filter.value = query || "";
  filter.addEventListener("keydown", (e) => { if (e.key === "Enter") showThread(id, filter.value.trim()); });
  const again = () => showThread(id, query);
  const nodes = [inPane ? el("span", {}) : el("div", { class: "back" }, link("← Alle Vorgänge", () => showThreads())),
    el("div", { class: "hello" }, el("h2", { text: data.name }), el("p", { text: [data.kategorie, data.status === "abgeschlossen" ? "abgeschlossen" : null, `${data.gesamt} ${data.gesamt === 1 ? "Eintrag" : "Einträge"}`].filter(Boolean).join(" · ") }),
      data.beschreibung ? el("p", { text: data.beschreibung }) : null),
    ...(query ? [] : threadOpenPart(id, data, again)),   // gleich unter dem Namen: was offen ist, mit Fristen; Aufgabe oder Eintrag hinzufuegen
    el("div", { class: "search" }, filter, el("button", { text: "Filtern", onclick: () => showThread(id, filter.value.trim()) })),
    ...threadTalks({ id, name: data.name }, again)];
  if (!query) {
    if ((data.vorschlaege || []).length) nodes.push(el("h3", { class: "group", text: `Könnte dazugehören (${data.vorschlaege.length})` }),
      el("p", { class: "note", text: "Abgelegte Schreiben, die nach Einschätzung der KI zu diesem Vorgang passen. Zugeordnet wird erst durch dich." }),
      ...data.vorschlaege.map((hint) => hintRow(hint, () => showThread(id, query))));
    if (data.eintraege.length) nodes.push(el("h3", { class: "group", text: "Verlauf" }));
  }
  const line = el("div", { class: "tl" });
  for (const e of data.eintraege) {
    const isNote = !!e.id && (e.adresse || "").startsWith("notiz:");   // von Hand geschrieben (nicht: eine Notiz aus einem anderen Vorgang, die hier nur haengt)
    const item = el("div", { class: "item" + (isNote ? " note-item" : "") }, el("div", {},
      el("b", {}, el("span", { class: "when", text: de(e.datum) }), document.createTextNode(" " + (e.titel || SOURCE[e.quelle] || NOTE_KIND[e.quelle] || "Notiz")), el("span", { class: "chip", text: SOURCE[e.quelle] || NOTE_KIND[e.quelle] || e.quelle })),
      el("small", {}, document.createTextNode([e.absender, e.aufgabe && e.aufgabe !== e.titel ? "Aufgabe: " + e.aufgabe : null, e.status && e.aufgabe_id ? "Stand: " + e.status : null, e.faellig ? "fällig am " + de(e.faellig) : null, e.verknuepfung_id ? "angehängt" : null].filter(Boolean).join(", ") + " "), addrChip(e.adresse)),
      isNote && e.text ? noteView(e.text, again) : e.text ? el("small", {}, ...noteInline(e.text, again)) : null,   // Adressen im Text oeffnen den Eintrag
      isNote ? link("Bearbeiten", () => openNote(id, e.id, again)) : null,
      ...e.auch_in.map((o) => link("Auch in: " + o.name, () => showThread(o.id))),
      e.dokument_id ? el("a", { href: `http://${location.hostname}:8010/documents/${e.dokument_id}/details`, target: "_blank", rel: "noopener", text: "Dokument öffnen" }) : null,
      e.dokument_id ? link("Korrigieren", () => openDocFix({ id: e.dokument_id, titel: e.titel, kategorie: null }, () => showThread(id, query))) : null,
      e.eintrag_id ? sourceLink("eintrag", e.eintrag_id, null, "E-Mail ansehen") : null,
      e.adresse ? link(e.kommentare ? `Zuordnen und kommentieren (${e.kommentare})` : "Zuordnen und kommentieren", () => openArtifact(e.adresse, again, true)) : null,
      e.adresse ? kiLink(e.adresse, e.titel) : null,
      link(isNote ? "Löschen" : "Aus dem Vorgang nehmen", async (a) => { if (a.dataset.sure !== "1") { a.dataset.sure = "1"; a.textContent = isNote ? "Wirklich löschen?" : "Wirklich herausnehmen?"; return; }
        await api(e.verknuepfung_id ? `/api/verknuepfungen/${e.verknuepfung_id}` : `/api/vorgaenge/eintrag/${e.id}`, { method: "DELETE" }); showThread(id, query); })));
    item.style.setProperty("--dot", `var(${DOT[e.quelle] || "--ablegen"})`); item.style.setProperty("--act", "var(--termin)"); line.append(item);
  }
  if (!data.eintraege.length) line.append(el("div", { class: "status", text: query ? "Kein Eintrag passt zur Suche." : "Noch keine Einträge." }));
  nodes.push(line, el("div", { class: "row" },
    el("button", { text: data.status === "aktiv" ? "Vorgang abschließen" : "Wieder öffnen", onclick: async () => { await post(`/api/vorgaenge/${id}`, { status: data.status === "aktiv" ? "abgeschlossen" : "aktiv" }); showThread(id); } }),
    el("button", { text: "Umbenennen", onclick: async () => { const input = nodes[1].querySelector("h2"); input.contentEditable = "true"; input.focus();
      input.addEventListener("blur", async () => { try { await post(`/api/vorgaenge/${id}`, { name: input.textContent }); } catch (error) { toast(error.message); } showThread(id); }, { once: true }); } })));
  const y = target.scrollTop;
  target.replaceChildren(...nodes.filter(Boolean));
  if (inPane) target.scrollTop = y;
}
async function graphNode() {   // Zeilen je Vorgang ueber der Zeit; gestrichelt: ein Eintrag in zwei Vorgaengen
  let data;
  try { data = await api("/api/vorgaenge/graph"); } catch (error) { toast(error.message); return null; }
  const lanes = data.vorgaenge, days = [...new Set(lanes.flatMap((l) => l.punkte.map((p) => p.datum)))].sort();
  const room = Math.max(320, $("list").clientWidth - 72 - 380 - 24 - 36), left = 170, rowH = 64;   // Platz neben der Zeitleiste
  const step = Math.max(46, Math.min(150, (room - left - 40) / Math.max(days.length, 1))), width = left + Math.max(days.length, 1) * step + 30, height = 40 + lanes.length * rowH;
  const NS = "http://www.w3.org/2000/svg", svg = document.createElementNS(NS, "svg");
  const add = (tag, attrs, text) => { const n = document.createElementNS(NS, tag); for (const [k, v] of Object.entries(attrs)) n.setAttribute(k, v); if (text !== undefined) n.textContent = text; svg.append(n); return n; };
  svg.setAttribute("width", width); svg.setAttribute("height", height);
  const x = (day) => left + days.indexOf(day) * step + 16, y = (i) => 44 + i * rowH, seen = {};
  days.forEach((day, i) => { if (i % 2 === 0 || days.length < 9) add("text", { x: x(day), y: 14, "text-anchor": "middle", opacity: .6 }, de(day).slice(0, 6)); });
  lanes.forEach((lane, i) => {
    add("text", { x: 4, y: y(i) + 4 }, lane.name.length > 22 ? lane.name.slice(0, 21) + "…" : lane.name);
    add("line", { class: "lane", x1: x(lane.punkte[0].datum), y1: y(i), x2: x(lane.punkte[lane.punkte.length - 1].datum), y2: y(i) });
    lane.punkte.forEach((p) => { if (p.aufgabe_id) (seen[p.aufgabe_id] ||= []).push({ i, day: p.datum }); });
  });
  for (const hits of Object.values(seen)) if (hits.length > 1)   // dieselbe Karte in mehreren Vorgaengen: die Straenge beruehren sich
    for (let k = 1; k < hits.length; k++) add("line", { class: "link", x1: x(hits[0].day), y1: y(hits[0].i), x2: x(hits[k].day), y2: y(hits[k].i) });
  lanes.forEach((lane, i) => lane.punkte.forEach((p) => {
    const dot = add("circle", { cx: x(p.datum), cy: y(i), r: p.offen ? 8 : 6, fill: `var(${DOT[p.quelle] || "--ablegen"})`, stroke: p.offen ? "currentColor" : "none", "stroke-width": 2 });
    add("title", {}, `${de(p.datum)} ${p.titel}`); dot.append(svg.lastChild);
    dot.addEventListener("click", () => showThread(lane.id)); }));
  const legend = (color, text, open) => el("span", { style: "display:inline-flex;align-items:center;gap:6px" }, el("span", { style: `width:${open ? 8 : 12}px;height:${open ? 8 : 12}px;border-radius:50%;` + (open ? "border:3px solid var(--muted)" : `background:var(${color})`) }), document.createTextNode(text));
  return el("div", { class: "graph-box" },
    lanes.length ? el("div", { class: "graph" }, svg) : el("p", { class: "note", text: "Noch keine Einträge in aktiven Vorgängen." }),
    el("p", { class: "note", style: "display:flex;flex-wrap:wrap;gap:6px 18px;margin:12px 0 0;padding-top:12px;border-top:1px solid var(--line)" },
      legend("--todo", "Brief"), legend("--email", "E-Mail"), legend("--termin", "Termin"), legend("--steuer", "Vertrag"), legend("--ablegen", "Notiz oder Aufgabe"), legend("", "offen", true),
      el("span", { style: "display:inline-flex;align-items:center;gap:6px" }, el("span", { style: "height:14px;border-left:2px dashed var(--termin)" }), document.createTextNode("Berührungspunkt: ein Eintrag in zwei Vorgängen"))));
}
