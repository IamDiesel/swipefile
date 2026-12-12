// Artefakte: das Blatt zu jedem Eintrag mit Adresse, Zuordnen in beide Richtungen, Schlagworte, Steckbrief korrigieren
let tagNames = null;   // alle vergebenen Schlagworte, fuer Vorschlaege beim Aendern
function tagRow(item, id, after) {   // Schlagworte eines Schreibens: ansehen und aendern
  const row = el("div", { class: "tags" });
  const draw = () => row.replaceChildren(...(item.schlagworte || []).map((t) => el("span", { class: "tag", text: t })),
    link((item.schlagworte || []).length ? "ändern" : "Schlagworte vergeben", edit));
  const edit = async () => {
    const input = el("input", { placeholder: "z. B. Bestellung, Amazon", "aria-label": "Schlagworte, mit Komma getrennt", enterkeyhint: "done" });
    input.value = (item.schlagworte || []).join(", ");
    const list = () => input.value.split(",").map((t) => t.trim()).filter(Boolean);
    const save = async () => {
      try { item.schlagworte = (await post(`/api/aufgaben/${id}/schlagworte`, { schlagworte: list() })).schlagworte; tagNames = null;
        toast(item.absender ? `Schlagworte gespeichert. Sie gelten auch für neue Schreiben von ${item.absender}.` : "Schlagworte gespeichert"); if (after) after(); }
      catch (error) { toast("Nicht gespeichert: " + error.message); }
      draw(); };
    input.addEventListener("keydown", (e) => { if (e.key === "Enter") { e.preventDefault(); save(); } if (e.key === "Escape") draw(); });
    const known = el("div", { class: "known" });
    row.replaceChildren(input, el("button", { class: "keep", text: "Speichern", onclick: save }), el("button", { text: "Abbrechen", onclick: draw }), known);
    input.focus();
    try { tagNames = tagNames || (await api("/api/schlagworte")).map((t) => t.name); } catch { tagNames = []; }
    known.replaceChildren(...tagNames.filter((t) => !list().some((x) => x.toLowerCase() === t.toLowerCase())).slice(0, 10)
      .map((t) => el("button", { text: "+ " + t, onclick: (e) => { input.value = [...list(), t].join(", "); e.target.remove(); input.focus(); } })));
  };
  draw(); return row;
}
// Nach der dritten Zuordnung von Schreiben desselben Absenders zum selben Ziel: einmal fragen, ob das kuenftig von selbst passieren soll
function askAssignRule(q, host) {
  const answer = (regel, vorhandene, done) => async () => { try { const out = await post("/api/zuordnungsregeln", { absender: q.absender, name: q.name, ziel: q.ziel, regel, vorhandene });
      bar.remove(); if (done) toast(done + (out.zugeordnet ? ` ${plural(out.zugeordnet, "weiteres Schreiben ist", "weitere Schreiben sind")} jetzt zugeordnet.` : "")); if (vorhandene) refreshView(); } catch (error) { toast(error.message); } };
  const bar = el("div", { class: "ask-rule", role: "group", "aria-label": "Frage zu einer Zuordnungsregel" }, el("p", { text: q.text }),
    el("small", { text: "Gilt für Schreiben, die ab jetzt eintreffen. Die Regel steht danach in den Einstellungen, dort siehst du auch, was sie zugeordnet hat." }),
    el("div", { class: "ask-acts" }, el("button", { class: "yes", text: "Ja, künftig von selbst", onclick: answer("aktiv", false, `Neue Schreiben von ${q.name} gehen künftig zu „${q.ziel_titel}“.`) }),
      q.uebrige ? el("button", { text: `Ja, und die ${q.uebrige} bisherigen auch`, onclick: answer("aktiv", true, `Neue Schreiben von ${q.name} gehen künftig zu „${q.ziel_titel}“.`) }) : null,
      el("button", { text: "Nein", onclick: () => bar.remove() }), el("button", { text: "Nicht mehr fragen", onclick: answer("nicht_fragen", false, "") })));
  (host || $("list")).prepend(bar);
}
let fixDoc = null, fixDone = null;
async function openDocFix(doc, done) {
  fixDoc = doc; fixDone = done;
  const form = $("docfix-form"), [cats, kinds] = await Promise.all([api("/api/kategorien"), api(`/api/dokument/${doc.id}/korrektur`).catch(() => null)]);
  form.elements.kategorie.replaceChildren(...cats.map((c) => el("option", { value: c.name, text: c.name })));
  form.elements.titel.value = doc.titel || ""; form.elements.kategorie.value = doc.kategorie || "Sonstiges";
  // Art aus der festen Auswahl (core/arten.py); die genaue Bezeichnung bleibt daneben stehen
  form.elements.art.replaceChildren(...(kinds ? kinds.arten : []).map((a) => el("option", { value: a.name, text: a.name, title: a.erklaerung })));
  form.elements.art.value = kinds ? kinds.art : ""; form.elements.art.closest("label").hidden = !kinds;
  $("docfix-art").textContent = kinds && kinds.art_frei ? `Genaue Bezeichnung: ${kinds.art_frei}` : "";
  $("docfix").showModal();
}
$("docfix-close").addEventListener("click", () => $("docfix").close());
$("docfix-save").addEventListener("click", async () => {
  const form = $("docfix-form");
  if (!form.reportValidity()) return;
  try { const out = await post(`/api/dokument/${fixDoc.id}`, { titel: form.elements.titel.value, kategorie: form.elements.kategorie.value, art: form.elements.art.value || null });
    $("docfix").close(); toast(out.hinweis || "Korrigiert"); if (fixDone) fixDone(); } catch (error) { toast("Nicht gespeichert: " + error.message); }
});
async function loadThreadNames() {
  threadList = null;   // die Auswahl unten fragt beim naechsten Oeffnen neu
  try { const data = await api("/api/vorgaenge");
    $("vorgaenge").replaceChildren(...data.vorgaenge.filter((v) => v.status === "aktiv").map((v) => el("option", { value: v.name }))); return data; } catch { return null; }
}
// Das Blatt zu irgendeinem Artefakt: was es ist, woran es haengt, deine Kommentare. Von hier aus haengst du es an einen
// Vorgang. Gilt fuer alles mit Adresse: Termine, Briefe, Mails, Aufgaben, Vertraege.
async function openArtifact(address, back, raw) {   // raw: auch eine Notiz als Blatt zeigen (zum Zuordnen und Kommentieren) statt im Editor
  if (!raw && address.startsWith("notiz:")) return openNote(null, Number(address.slice(6)), back);
  let data; try { data = await api("/api/adressen/" + address); } catch (error) { return toast(error.message); }
  const again = () => openArtifact(address, back, raw), changed = () => { if (back) back(); again(); };
  const note = el("textarea", { rows: 3, style: "min-height:84px", placeholder: "Kommentar, z. B. was mitzubringen ist oder was besprochen wurde", "aria-label": "Kommentar" });
  const add = async () => { if (!note.value.trim()) return note.focus();
    try { await post(`/api/adressen/${address}/kommentare`, { text: note.value }); changed(); } catch (error) { toast("Nicht gespeichert: " + error.message); } };
  const when = data.art === "termin" ? [de(data.datum), data.ganztaegig ? "ganztägig" : (data.beginn || "").slice(11, 16) + " Uhr", data.ort, data.kalender].filter(Boolean).join(" · ")
    : [de(data.datum), data.absender].filter(Boolean).join(" · ");
  // loesen: je nachdem, wie es haengt (Verknuepfung, Eintrag im Vorgang, Unterlage eines Vertrags)
  const loose = (t) => async () => { try {
      if (t.verknuepfung_id) await api(`/api/verknuepfungen/${t.verknuepfung_id}`, { method: "DELETE" });
      else if (t.eintrag) await api(`/api/vorgaenge/eintrag/${t.eintrag}`, { method: "DELETE" });
      else if (t.unterlage) await post("/api/vertraege/schreiben/verschieben", { ...t.unterlage, ziel: "kein" });
      toast(`Von „${t.titel}“ gelöst.`); changed(); } catch (error) { toast(error.message); } };
  const visit = (t) => t.art === "vorgang" ? () => { closeSheet(); tab("threads", true); showThread(Number(t.adresse.split(":")[1])); } : () => openArtifact(t.adresse, back);
  const line = (t, small) => el("div", { class: "tidy-row" }, el("div", {}, el("a", { href: "#", class: "goal", text: t.titel || t.art_name, onclick: (e) => { e.preventDefault(); visit(t)(); } }), el("small", { text: small })),
    t.verknuepfung_id || t.eintrag || t.unterlage ? el("button", { text: "Lösen", onclick: loose(t) }) : null);
  openSheet(data.titel || data.art_name, () => [
    el("p", { class: "note", style: "padding:0;margin:0;display:flex;flex-wrap:wrap;gap:6px 10px;align-items:center" }, kindMark(data.art), document.createTextNode(when), addrChip(data.adresse)),
    data.betrag ? el("p", { style: "margin:0;font-size:20px;font-weight:700", text: data.betrag.replace(".", ",").replace(/ EUR$/, " €") }) : null,
    data.art === "zahlung" && data.auszug ? el("p", { class: "note", style: "padding:0;margin:0", text: "Verwendungszweck: " + data.auszug }) : null,
    ...(data.art === "zahlung" || data.art === "splitwise" ? cardSection(data, again, changed, back) : []),
    data.art === "zahlung" && data.von_hand ? el("div", {}, document.createTextNode("Von Hand eingetragen · "), (() => { const a = link("Zahlung löschen", async () => {
      if (!a.dataset.sure) { a.dataset.sure = "1"; a.textContent = "Wirklich löschen? Noch einmal tippen"; return; }
      try { await api(`/api/zahlungen/${data.nummer}`, { method: "DELETE" }); closeSheet(); toast("Zahlung gelöscht"); if (back) back(); } catch (error) { toast(error.message); } }); return a; })()) : null,
    data.uuid ? el("p", { class: "note", style: "padding:0;margin:0;font-size:12px" }, document.createTextNode("UUID "), el("code", { text: data.uuid })) : null,
    data.dokument_id ? el("div", {}, sourceLink("dokument", data.dokument_id, null, "Brief in Paperless öffnen")) : null,
    data.eintrag_id ? el("div", {}, sourceLink("eintrag", data.eintrag_id, again, "Ganze E-Mail ansehen")) : null,
    el("div", { class: "plan-links" }, link("Frag die KI dazu", () => chatAsk(data.adresse, data.titel || data.art_name, data.art_name)), link("Zum Chat hinzufügen", () => { chatAdd(data.adresse, data.titel || data.art_name, data.art_name, false); }), link("Im Graphen zeigen", () => { closeSheet(); openGraphAt(data.adresse); }),
      data.art === "notiz" ? link("Notiz bearbeiten", () => openNote(null, data.nummer, back)) : data.art === "vorgang" || data.art === "splitwise" ? null : link("Notiz dazu schreiben", () => noteAbout(data, again))),
    el("h4", { style: "margin:8px 0 0", text: "Hängt an" }),
    ...(data.haengt_an.length ? data.haengt_an.map((t) => line(t, t.art_name + (t.unterlage ? ", als Unterlage" : "")))
      : [el("p", { class: "note", style: "padding:0;margin:0", text: "Noch nichts zugeordnet." })]),
    data.art === "vorgang" ? null : el("div", { class: "sheet-acts draft-acts" }, el("button", { text: data.art === "vertrag" ? "Einem Vorgang, Termin oder einer Aufgabe zuordnen" : data.art === "termin" ? "Einem Vorgang, Vertrag oder einer Aufgabe zuordnen" : data.art === "aufgabe" ? "Einem Vorgang, Vertrag oder Termin zuordnen" : "Einem Vorgang, Vertrag, Termin oder einer Aufgabe zuordnen",
      onclick: () => pickTarget([data.adresse], data.titel || data.art_name, changed, { absender: data.absender }) }),
      data.art === "termin" || data.art === "vertrag" || data.art === "aufgabe" ? el("button", { text: "Brief, Mail, Aufgabe, Zahlung oder Notiz hinzufügen", onclick: () => pickSource(data.adresse, data.titel || data.art_name, data.art === "vertrag" ? data.absender : "", changed) }) : null),
    (data.dazu || []).length ? el("h4", { style: "margin:8px 0 0", text: `Dazu gehört (${data.dazu.length})` }) : null,
    ...(data.dazu || []).map((x) => line(x, [x.art_name, de(x.datum), x.absender].filter(Boolean).join(" · "))),
    el("h4", { style: "margin:8px 0 0", text: `Kommentare (${data.kommentare.length})` }),
    ...data.kommentare.map((k) => el("div", { class: "tidy-row" }, el("div", {}, el("span", { style: "white-space:pre-wrap", text: k.text }), el("small", { text: de(k.erstellt.slice(0, 10)) })),
      el("button", { text: "Löschen", onclick: async (e) => { if (e.target.dataset.sure !== "1") { e.target.dataset.sure = "1"; e.target.textContent = "Wirklich?"; return; }
        try { await api(`/api/kommentare/${k.id}`, { method: "DELETE" }); changed(); } catch (error) { toast(error.message); } } }))),
    el("div", { class: "draft-form" }, note), el("div", { class: "sheet-acts draft-acts" }, el("button", { class: "primary", text: "Kommentieren", onclick: add })),
    el("p", { class: "talk-help", text: "Kommentare bleiben auf diesem Rechner. Die lokale KI sieht sie, wenn du die Adresse im Chat nennst; eine Online-KI sieht sie nie." })]);
}
// Die andere Richtung: vom Termin oder Vertrag aus ein Schreiben oder eine Aufgabe heraussuchen und daran haengen.
// Ein Brief oder eine Mail wird beim Vertrag zu seiner Unterlage; alles andere haengt ueber eine Verknuepfung.
function pickSource(target, title, start, done) {
  const receipt = target.startsWith("splitwise:");   // an eine Splitwise-Karte haengen nur Briefe und Mails, als Beleg
  const search = el("input", { type: "search", placeholder: receipt ? "Brief oder Mail suchen, z. B. Rechnung oder Betrag" : "Brief, Mail, Aufgabe, Zahlung oder Notiz suchen", "aria-label": "Eintrag suchen", enterkeyhint: "search" }), rows = el("div", { class: "group-list" });
  search.value = start || ""; let timer, run = 0;
  const attach = async (address, name) => { try { const out = await post("/api/verknuepfungen", { von: address, zu: target });
      closeSheet(); toast(out.weg === "unterlage" ? `„${name}“ liegt jetzt beim Vertrag „${title}“.` + (out.umgehaengt ? " Vorher lag es bei einem anderen Vertrag." : "") : out.weg === "beleg" ? `„${name}“ ist jetzt Beleg der Splitwise-Karte.` : `„${name}“ hängt jetzt an „${title}“.`);
      if (out.regel_frage) setTimeout(() => askAssignRule(out.regel_frage, $("list")), 50); if (done) done(); }
    catch (error) { toast("Das hat nicht geklappt: " + error.message); } };
  const pick = (address, name, small) => el("button", { class: "call soft stack", onclick: () => attach(address, name) }, el("span", { text: name }), el("span", { text: small }));
  const fill = async () => { const q = search.value.trim(), mine = ++run;
    if (q.length < 2) return rows.replaceChildren(el("p", { class: "note", style: "padding:0;margin:0", text: "Mindestens zwei Zeichen: Titel, Absender oder ein Wort aus dem Text." }));
    let data; try { data = await api("/api/suche?q=" + encodeURIComponent(q)); } catch (error) { return rows.replaceChildren(el("p", { class: "note", style: "padding:0;margin:0", text: error.message })); }
    if (mine !== run) return;
    const seen = new Set(), list = [];
    for (const d of data.dokumente) if (!seen.has("brief:" + d.id)) { seen.add("brief:" + d.id); list.push(pick("brief:" + d.id, d.titel, ["Brief", de(d.datum), d.absender].filter(Boolean).join(" · "))); }
    for (const m of data.mails) if (!seen.has("mail:" + m.id)) { seen.add("mail:" + m.id); list.push(pick("mail:" + m.id, m.titel, ["E-Mail", de(m.datum), m.absender].filter(Boolean).join(" · "))); }
    for (const a of receipt ? [] : data.aufgaben) { const address = taskAddress(a); if (seen.has(address)) continue; seen.add(address);
      list.push(pick(address, a.quelle_titel || a.titel, [a.dokument_id ? "Brief" : a.eintrag_id ? "E-Mail" : "Aufgabe", a.faellig && "fällig " + de(a.faellig), a.absender].filter(Boolean).join(" · "))); }
    for (const z of receipt ? [] : data.zahlungen || []) { if (seen.has(z.adresse)) continue; seen.add(z.adresse);
      list.push(pick(z.adresse, `${z.richtung === "ab" ? "−" : "+"}${eur(z.betrag)} · ${z.titel}`, ["Zahlung", de(z.datum), z.empfaenger].filter(Boolean).join(" · ")));
      if (z.karte) list.push(pick(z.karte.adresse, z.titel, ["Splitwise-Karte", de(z.datum), CARD_STATE[z.karte.stand]].filter(Boolean).join(" · "))); }
    for (const x of receipt ? [] : data.notizen || []) { if (seen.has(x.adresse)) continue; seen.add(x.adresse);
      list.push(pick(x.adresse, x.titel || "Notiz", ["Notiz", de(x.datum), "im Vorgang „" + x.vorgang + "“"].filter(Boolean).join(" · "))); }
    rows.replaceChildren(...(list.length ? list.slice(0, 30) : [el("p", { class: "note", style: "padding:0;margin:0", text: "Nichts gefunden." })])); };
  search.addEventListener("input", () => { clearTimeout(timer); timer = setTimeout(fill, 300); });
  openSheet(receipt ? `Beleg für „${title}“` : `Zu „${title}“ hinzufügen`, () => [el("p", { class: "note", style: "padding:0;margin:0", text: receipt ? "Der Brief oder die Mail hängt danach als Beleg an der Splitwise-Karte. Wo es sonst liegt, ändert sich nicht." : target.startsWith("vertrag:") ? "Ein Brief oder eine Mail wird Unterlage des Vertrags und steht in seinem Verlauf. Eine Aufgabe hängt am Vertrag." : "Was du wählst, hängt danach an diesem Termin. Wo es sonst liegt, ändert sich nicht." }),
    el("div", { class: "row", style: "margin:0;padding:0;max-width:none" }, search), rows]);
  fill(); if (wide()) search.focus();
}
// Ein Wort aus dem Namen des Anbieters kommt im Absender vor oder umgekehrt (ohne Allerweltswoerter): Der Vertrag passt vermutlich.
function providerNear(sender) {
  const common = /^(versicherung(en)?|lebensversicherung|krankenversicherung|krankenkasse|bank|gmbh|service|kundenservice|deutschland|info|noreply|mail|und|der|die|das)$/;
  const split = (text) => (text || "").toLowerCase().split(/[^a-zäöüß0-9]+/).filter((w) => w.length >= 3 && !common.test(w));
  const from = split(sender);
  return (c) => { const who = split(c.anbieter); return who.some((w) => from.includes(w)) || from.some((w) => who.includes(w)); };
}
// Wohin etwas gehoert: zu einem Vorgang, einem Vertrag oder einem Termin. addresses: eine Adresse oder mehrere (Sammelzuordnung).
// opts.nur begrenzt die Ziele, opts.absender sortiert passende Vertraege nach oben. done(ziel) laeuft nach dem Zuordnen.
async function pickTarget(addresses, title, done, opts) {
  opts = opts || {};
  const many = addresses.length > 1, own = new Set(addresses.map((a) => a.split(":")[0]));
  const kinds = ["vorgang", "vertrag", "termin", "aufgabe"].filter((k) => !own.has(k) && (!opts.nur || opts.nur.includes(k)));
  if (!kinds.length || !addresses.length) return toast("Hierfür gibt es kein Ziel zum Zuordnen.");
  const NAME = { vorgang: "Vorgang", vertrag: "Vertrag", termin: "Termin", aufgabe: "Aufgabe" }, PLACE = { vorgang: "Vorgang suchen oder neuen Namen eingeben", vertrag: "Vertrag oder Anbieter suchen", termin: "Termin suchen", aufgabe: "Aufgabe suchen" };
  let mode = kinds[0], creating = false; const loaded = {};
  const search = el("input", { type: "search", "aria-label": "Ziel suchen", enterkeyhint: "search" }), rows = el("div", { class: "group-list" });
  const tabs = el("div", { class: "seg2 pick-seg", role: "group", "aria-label": "Art des Ziels" }, ...kinds.map((k) => el("button", { "data-kind": k, text: NAME[k], onclick: () => { mode = k; creating = false; search.value = ""; draw(); if (wide()) search.focus(); } })));
  const attach = async (target, name) => {
    try { let text, goal, question = null;
      if (many) { const out = await post("/api/verknuepfungen/sammel", { von: addresses, zu: target }); goal = out.ziel; question = out.regel_frage;
        text = `${out.zugeordnet} von ${addresses.length} dem ${NAME[mode]} „${name}“ zugeordnet.` + (out.fehler.length ? ` Nicht zugeordnet: ${out.fehler.length} (${out.fehler[0].grund})` : ""); }
      else { const out = await post("/api/verknuepfungen", { von: addresses[0], zu: target }); goal = out.ziel; question = out.regel_frage;
        text = out.weg === "unterlage" ? `Liegt jetzt beim Vertrag „${name}“.` + (out.umgehaengt ? " Vorher lag es bei einem anderen Vertrag." : "") : `Hängt jetzt am ${NAME[mode]} „${name}“.`; }
      closeSheet(); toast(text); if (mode === "vorgang") loadThreadNames(); if (question) setTimeout(() => askAssignRule(question, current() === "inbox" ? $("deck") : $("list")), 50);
      if (done) done(goal ? { adresse: goal.adresse, art: goal.art, art_name: goal.art_name, titel: goal.titel } : null); }
    catch (error) { toast("Das hat nicht geklappt: " + error.message); } };
  const pick = (target, name, small, cls) => el("button", { class: "call stack " + (cls || "soft"), onclick: () => attach(target, name) }, el("span", { text: name }), el("span", { text: small }));
  const empty = (text) => el("p", { class: "note", style: "padding:0;margin:0", text });
  const cName = el("input", { "aria-label": "Name des Vertrags" }), cProvider = el("input", { "aria-label": "Anbieter" }), cKind = el("select", { "aria-label": "Art" }, ...Object.entries(ART).map(([value, text]) => el("option", { value, text })));
  const make = { vorgang: async () => { const name = search.value.trim(); if (!name) return search.focus();
      try { const out = await post("/api/vorgaenge", { name }); delete loaded.vorgang; await attach("vorgang:" + out.id, name); } catch (error) { toast("Nicht angelegt: " + error.message); } },
    vertrag: async (e) => { if (!cName.value.trim()) return cName.focus(); e.target.disabled = true;
      try { const out = await post("/api/vertraege", { name: cName.value.trim(), anbieter: cProvider.value.trim() || cName.value.trim(), art: cKind.value }); delete loaded.vertrag; await attach("vertrag:" + out.id, cName.value.trim()); }
      catch (error) { toast("Nicht angelegt: " + error.message); e.target.disabled = false; } } };
  const lists = {
    vorgang: (q) => { const all = (loaded.vorgang.vorgaenge || []).filter((v) => v.status === "aktiv"), hits = all.filter((v) => !q || v.name.toLowerCase().includes(q));
      return [search.value.trim() && !all.some((v) => v.name.toLowerCase() === q) ? el("button", { class: "call soft stack create", onclick: make.vorgang }, el("span", { text: `„${search.value.trim()}“ neu anlegen` }), el("span", { text: "und gleich zuordnen" })) : null,
        ...hits.map((v) => pick("vorgang:" + v.id, v.name, [v.kategorie, plural(v.eintraege, "Eintrag", "Einträge"), v.offen ? `${v.offen} offen` : null].filter(Boolean).join(", "))),
        !hits.length && !q ? empty("Es gibt noch keinen laufenden Vorgang. Gib oben einen Namen ein, um ihn anzulegen.") : null]; },
    vertrag: (q) => { const near = providerNear(opts.absender);
      const all = (loaded.vertrag.vertraege || []).filter((c) => c.status !== "verworfen").sort((a, b) => near(b) - near(a) || a.name.localeCompare(b.name, "de"));
      const hits = all.filter((c) => !q || `${c.name} ${c.anbieter}`.toLowerCase().includes(q));
      if (creating) return [el("div", { class: "draft-form" }, el("label", { text: "Name" }), cName, el("label", { text: "Anbieter" }), cProvider, el("label", { text: "Art" }), cKind),
        el("div", { class: "sheet-acts draft-acts" }, el("button", { class: "primary", text: "Anlegen und zuordnen", onclick: make.vertrag }), el("button", { text: "Zurück zur Auswahl", onclick: () => { creating = false; draw(); } }))];
      return [el("button", { class: "call soft stack create", onclick: () => { creating = true; cName.value = search.value.trim() || opts.absender || ""; cProvider.value = opts.absender || ""; draw(); cName.focus(); } },
          el("span", { text: "Neuen Vertrag anlegen" }), el("span", { text: "Den Vertrag gibt es noch nicht." })),
        ...hits.map((c) => pick("vertrag:" + c.id, c.name, [near(c) && "passt zum Absender", ART[c.art] || "Vertrag", c.anbieter !== c.name && c.anbieter, c.status === "vorschlag" && "Vorschlag"].filter(Boolean).join(", "))),
        !hits.length ? empty(all.length ? "Kein Vertrag passt zur Suche." : "Es gibt noch keinen Vertrag.") : null]; },
    termin: (q) => { const all = loaded.termin.termine || [], today = new Date().toISOString().slice(0, 10), hits = all.filter((ev) => !q || `${ev.titel} ${ev.ort}`.toLowerCase().includes(q));
      const upcoming = hits.filter((ev) => ev.datum >= today), past = hits.filter((ev) => ev.datum < today).reverse();
      const row = (ev) => pick(ev.adresse, ev.titel || "(ohne Titel)", [de(ev.datum) + (ev.ganztaegig ? "" : ", " + ev.beginn.slice(11, 16) + " Uhr"), ev.ort, ev.kalender].filter(Boolean).join(" · "));
      return [...upcoming.map(row), past.length ? el("h4", { style: "margin:8px 0 0", text: "Vergangene 30 Tage" }) : null, ...past.map(row),
        !hits.length ? empty(all.length ? "Kein Termin passt zur Suche." : loaded.termin.kalender ? "In den letzten 30 und den nächsten 90 Tagen steht kein Termin im Kalender." : "Kein Kalender verbunden. Unter Konten lässt sich einer einrichten.") : null,
        (loaded.termin.fehler || []).length ? empty("Nicht alle Kalender waren erreichbar: " + loaded.termin.fehler[0]) : null]; },
    aufgabe: (q) => { const all = loaded.aufgabe.aufgaben || [], hits = all.filter((t) => !q || `${t.titel} ${t.absender || ""}`.toLowerCase().includes(q));
      return [...hits.slice(0, 60).map((t) => pick("aufgabe:" + t.id, t.titel, [t.geplant || t.faellig ? "bis " + de(t.geplant || t.faellig) : "", t.absender].filter(Boolean).join(" · "))),
        !hits.length ? empty(all.length ? "Keine Aufgabe passt zur Suche." : "Es gibt keine angenommene Aufgabe.") : null]; } };
  const SOURCE_URL = { vorgang: "/api/vorgaenge", vertrag: "/api/vertraege", termin: "/api/termine", aufgabe: "/api/aufgaben?status=angenommen" };
  const draw = async () => {
    tabs.querySelectorAll("button").forEach((b) => b.setAttribute("aria-pressed", String(b.dataset.kind === mode))); tabs.style.display = kinds.length < 2 ? "none" : "";
    search.placeholder = PLACE[mode]; if (search.parentElement) search.parentElement.style.display = creating ? "none" : "";
    const now = mode;
    if (!loaded[now]) { rows.replaceChildren(el("div", { class: "status", text: now === "termin" ? "Lese den Kalender …" : "Lade …" }));
      try { loaded[now] = await api(SOURCE_URL[now]); } catch (error) { if (mode === now) rows.replaceChildren(empty("Nicht geladen: " + error.message)); return; }
      if (mode !== now) return; }
    rows.replaceChildren(...lists[now](search.value.trim().toLowerCase()).filter(Boolean)); };
  search.addEventListener("input", () => { if (!creating) draw(); });
  search.addEventListener("keydown", (e) => { if (e.key === "Enter" && mode === "vorgang" && search.value.trim() && !rows.querySelector("button.call:not(.create)")) make.vorgang(); });
  openSheet(many ? `${addresses.length} Einträge zuordnen` : "Wohin gehört es?", () => [
    el("p", { class: "note", style: "padding:0;margin:0" }, document.createTextNode(many ? `${title}: Sie bleiben, wo sie liegen, und hängen danach zusätzlich am gewählten Ziel.` : `„${title}“ `), many ? null : addrChip(addresses[0]),
      many ? null : document.createTextNode(" bleibt, wo es liegt, und hängt danach zusätzlich am gewählten Ziel.")),
    tabs, el("div", { class: "row", style: "margin:0;padding:0;max-width:none" }, search), rows]);
  draw(); if (wide()) search.focus();
}

// Vorgang waehlen (Wunsch des Nutzers vom 10.12.2026): Jedes Feld fuer einen Vorgang (list="vorgaenge") zeigt beim
// Antippen alle laufenden Vorgaenge, Tippen grenzt ein, ein neuer Name laesst sich gleich anlegen. Die Vorschlagsliste des
// Browsers zeigte am Handy erst nach dem ersten Buchstaben etwas und keine Angaben zum Vorgang. Gilt ueberall, ohne dass
// jedes Formular etwas tun muss: Die Felder werden beim ersten Fokus umgestellt.
let threadList = null;   // { zeit, vorgaenge } fuer eine Minute
async function threadChoices() {
  if (!threadList || Date.now() - threadList.zeit > 60000) {
    const data = await api("/api/vorgaenge"); threadList = { zeit: Date.now(), vorgaenge: data.vorgaenge.filter((v) => v.status === "aktiv") }; }
  return threadList.vorgaenge;
}
const combo = { box: null, input: null, items: [], active: -1 };
function comboClose() {
  if (combo.box) combo.box.remove();
  if (combo.input) combo.input.setAttribute("aria-expanded", "false");
  combo.box = combo.input = null; combo.items = []; combo.active = -1;
}
function comboPlace() {
  if (!combo.box || !combo.input) return;
  const r = combo.input.getBoundingClientRect(), below = innerHeight - r.bottom, up = below < 220 && r.top > below;
  Object.assign(combo.box.style, { left: r.left + "px", width: Math.max(r.width, 240) + "px", top: up ? "" : r.bottom + 4 + "px", bottom: up ? innerHeight - r.top + 4 + "px" : "",
    maxHeight: Math.max(160, Math.min(320, (up ? r.top : below) - 16)) + "px" });
}
function comboChoose(n) {
  const item = combo.items[n], input = combo.input; if (!item || item.none || !input) return;
  input.value = item.name; comboClose();
  input.dispatchEvent(new Event("input", { bubbles: true })); input.dispatchEvent(new Event("change", { bubbles: true }));
}
function comboMark(n) {
  combo.active = n;
  combo.box?.querySelectorAll("[role=option]").forEach((o, i) => { o.setAttribute("aria-selected", String(i === n)); if (i === n) o.scrollIntoView({ block: "nearest" }); });
}
async function comboOpen(input) {
  let all = [];
  try { all = await threadChoices(); } catch { return; }
  if (document.activeElement !== input) return;
  const raw = input.value.trim(), q = raw.toLowerCase(), words = q.split(/\s+/).filter(Boolean);
  const hits = all.filter((v) => words.every((w) => v.name.toLowerCase().includes(w)))
    .sort((a, b) => Number(b.name.toLowerCase().startsWith(q)) - Number(a.name.toLowerCase().startsWith(q)));
  const items = hits.slice(0, 12).map((v) => ({ name: v.name, small: [v.ueberfaellig ? `${v.ueberfaellig} überfällig` : "", v.offen ? `${v.offen} offen` : "",
    v.naechstes ? "als Nächstes " + de(v.naechstes.datum) : "", v.kategorie && v.kategorie !== "Sonstiges" ? v.kategorie : ""].filter(Boolean).join(" · ") }));
  if (raw && !all.some((v) => v.name.toLowerCase() === q)) items.push({ name: raw, small: "als neuen Vorgang anlegen", fresh: true });
  if (!items.length) items.push({ none: true, name: all.length ? "Kein Vorgang passt." : "Noch kein laufender Vorgang. Tippe einen Namen, um einen anzulegen." });
  if (combo.input !== input) comboClose();
  combo.input = input; combo.items = items;
  if (!combo.box) { combo.box = el("div", { class: "combo-list", role: "listbox", id: "combo-list" }); (input.closest("dialog") || document.body).append(combo.box); }
  combo.box.replaceChildren(...items.map((item, n) => item.none ? el("div", { class: "combo-none", text: item.name })
    : el("div", { role: "option", class: item.fresh ? "fresh" : "", "aria-selected": "false", onpointerdown: (e) => { e.preventDefault(); comboChoose(n); } },
      el("span", { text: item.fresh ? `„${item.name}“` : item.name }), item.small ? el("small", { text: item.small }) : null)));
  input.setAttribute("aria-expanded", "true"); input.setAttribute("aria-controls", "combo-list");
  comboMark(raw && items.length && !items[0].none ? 0 : -1); comboPlace();
}
document.addEventListener("focusin", (e) => {
  const t = e.target; if (!(t instanceof HTMLInputElement) || !(t.getAttribute("list") === "vorgaenge" || t.dataset.vorgaenge)) return;
  if (!t.dataset.vorgaenge) { t.dataset.vorgaenge = "1"; t.removeAttribute("list"); t.setAttribute("autocomplete", "off"); t.setAttribute("role", "combobox"); t.setAttribute("aria-autocomplete", "list"); }
  comboOpen(t);
});
document.addEventListener("input", (e) => { if (e.target instanceof HTMLInputElement && e.target.dataset.vorgaenge && e.isTrusted) comboOpen(e.target); });
document.addEventListener("focusout", (e) => { if (e.target === combo.input) setTimeout(() => { if (document.activeElement !== e.target) comboClose(); }, 120); });
document.addEventListener("keydown", (e) => {   // vor den Formularen: Enter waehlt den markierten Vorgang, statt gleich abzuschicken
  if (!combo.box || e.target !== combo.input) return;
  const options = combo.items.filter((i) => !i.none).length;
  if (e.key === "ArrowDown" || e.key === "ArrowUp") { e.preventDefault(); if (options) comboMark(e.key === "ArrowDown" ? (combo.active + 1) % options : combo.active <= 0 ? options - 1 : combo.active - 1); }
  else if (e.key === "Enter" && combo.active >= 0) { e.preventDefault(); e.stopPropagation(); comboChoose(combo.active); }
  else if (e.key === "Escape") { e.stopPropagation(); comboClose(); }
}, true);
addEventListener("resize", comboPlace);
document.addEventListener("scroll", comboPlace, true);
