let importFiles = [], importSel = [], importPath = "", importTimer = null, importData = null;
const importOpt = { karte: "immer", kategorie: "", zusammen: true, auslassen: "", karten: "ab", jahr: null };
const RUN_STATE = { empfaengt: "wird übertragen", prueft: "wird geprüft", vorschau: "wartet auf dich", laeuft: "läuft", fertig: "fertig", abgebrochen: "abgebrochen" };
const size = (bytes) => bytes >= 1e6 ? (bytes / 1e6).toFixed(1).replace(".", ",") + " MB" : Math.max(1, Math.round(bytes / 1e3)) + " kB";
const plural = (n, one, many) => `${n} ${n === 1 ? one : many}`;
const usable = (file) => importData && importData.dateitypen.includes((file.name.split(".").pop() || "").toLowerCase());

function importLeftOut(r) {   // was die Pruefung nicht uebernimmt, in einem Satz
  const w = r.weggelassen || {}, kinds = Object.entries(w.andere_dateitypen || {}).map(([k, n]) => `${n}× ${k}`).join(", ");
  const parts = [r.schon_da && `${r.schon_da} schon früher übernommen`, w.doppelt && `${w.doppelt} doppelt`, w.ausgelassene_ordner && `${w.ausgelassene_ordner} in ausgelassenen Ordnern`,
    w.leer && `${w.leer} leer`, w.nicht_lesbar && `${w.nicht_lesbar} nicht lesbar`, kinds && `andere Dateitypen (${kinds})`].filter(Boolean);
  return parts.length ? " Nicht dabei: " + parts.join(", ") + "." : "";
}
function importRule(o) { return o.karte === "ab" ? `Karten im Eingang für alles ab ${o.karten_ab}, Älteres wird nur archiviert.` : o.karte === "nie" ? "Alles wird nur archiviert, ohne Karten." : "Für alles entstehen Karten im Eingang."; }

async function importDetails(id) {
  let run; try { run = await api(`/api/import/lauf/${id}`); } catch (error) { return toast(error.message); }
  const cell = (f, key) => el("td", { class: "fs" }, stepMark(f.schritte[key]), key === "karte" && f.schritte.karte_art ? el("small", { text: f.schritte.karte_art === "karte" ? "Eingang" : "Archiv" }) : null);
  openSheet(run.titel, () => [
    el("p", { class: "note", style: "padding:0;margin:0", text: "✓ erledigt · ● läuft · ○ wartet · ✕ fehlgeschlagen · – entfällt" + (run.dateien.length < run.gesamt ? `. Die ersten ${run.dateien.length} von ${run.gesamt} Dateien, Auffälliges zuerst.` : "") }),
    run.dateien.length ? el("table", { class: "files-table" }, el("thead", {}, el("tr", {}, el("th", { text: "Datei" }), ...run.schritte.map((st) => el("th", { text: st.name })))),
      el("tbody", {}, ...run.dateien.map((f) => el("tr", {}, el("td", {}, el("b", { text: f.titel || f.quelle.split(/[\\/]/).pop() }),
        f.grund ? el("small", { class: "soon", text: f.grund }) : null,
        el("small", { text: [f.titel ? f.quelle.split(/[\\/]/).slice(-2).join("/") : "", f.kategorie, f.datum && de(f.datum), f.groesse ? size(f.groesse) : ""].filter(Boolean).join(" · ") })),
        ...["uebergabe", "einlesen", "steckbrief", "karte"].map((key) => cell(f, key))))))
      : el("p", { class: "note", text: "In diesem Lauf sind keine Dateien." })]);
  $("sheet").classList.add("wide-sheet");
}

const STEP_ICON = { ok: "✓", fertig: "✓", laeuft: "●", wartet: "○", offen: "○", fehler: "✕", entfaellt: "–" };
const STEP_WORD = { ok: "erledigt", fertig: "fertig", laeuft: "läuft", wartet: "wartet", offen: "nicht abgeschlossen", fehler: "fehlgeschlagen", entfaellt: "entfällt" };
const stepMark = (state) => el("span", { class: "mark " + state, title: STEP_WORD[state], "aria-label": STEP_WORD[state], text: STEP_ICON[state] });
function importStep(step) {   // eine Zelle: Zeichen, Zahl, bei laufenden Schritten ein kleiner Balken
  const counted = step.gesamt > 0 && !["wartet", "entfaellt"].includes(step.stand);
  return el("td", { class: "step " + step.stand }, el("span", { class: "lbl", text: step.name }),
    el("div", { class: "now" }, stepMark(step.stand), el("b", { text: counted ? (step.stand === "fertig" && !step.fehler ? String(step.fertig) : `${step.fertig} von ${step.gesamt}`) : STEP_WORD[step.stand] })),
    step.stand === "laeuft" ? el("div", { class: "stage" }, el("span", { class: "done", style: `width:${(100 * step.fertig / step.gesamt).toFixed(1)}%` })) : null,
    step.fehler ? el("small", { class: "bad", text: `${step.fehler} fehlgeschlagen` }) : null,
    step.hinweis ? el("small", { text: step.hinweis }) : null);
}
function importRun(run) {
  const r = run.ergebnis || {}, again = () => importPoll(true);
  const act = (path, done) => async () => { try { await post(`/api/import/lauf/${run.id}/${path}`, {}); if (done) toast(done); again(); } catch (error) { toast(error.message); } };
  const stop = link("Abbrechen", async () => { if (stop.dataset.sure !== "1") { stop.dataset.sure = "1"; stop.textContent = "Wirklich abbrechen?"; return setTimeout(() => { stop.dataset.sure = ""; stop.textContent = "Abbrechen"; }, 4000); }
    await act("abbrechen", "Abgebrochen. Was schon bei Paperless liegt, wird noch fertig archiviert.")(); });
  let text = "", links = [link("Dateien ansehen", () => importDetails(run.id))];
  if (run.status === "prueft") { text = "Die Ordner werden durchsucht. Noch wird nichts kopiert."; links = [stop]; }
  else if (run.status === "vorschau") {
    text = `${plural(r.neu, "neue Datei", "neue Dateien")} (${String(r.mb).replace(".", ",")} MB).${importLeftOut(r)}`;
    links = [link("Übernehmen", act("start", "Der Import läuft")), ...links, link("Verwerfen", act("abbrechen"))];
  } else if (run.art === "ordner" && !run.gesamt) text = "Nichts Neues gefunden." + importLeftOut(r);
  else if (run.zahlen.abgebrochen) text = `${run.zahlen.abgebrochen} entfallen (abgebrochen).`;
  if (run.status === "laeuft" || run.status === "empfaengt") links.push(stop);
  const years = run.status === "vorschau" && Object.keys(r.jahre || {}).length > 1 ? "Nach Jahresordner: " + Object.entries(r.jahre).map(([y, c]) => `${y}: ${c}`).join(", ") + "." : "";
  const row = el("tr", { class: run.aktiv ? "active" : "" },
    el("td", { class: "what" }, el("b", {}, document.createTextNode(run.titel), el("span", { class: "chip", text: RUN_STATE[run.status] || run.status })),
      el("small", { text: [run.art_name, `${de(run.gestartet.slice(0, 10))}, ${run.gestartet.slice(11, 16)} Uhr`, plural(run.gesamt, "Datei", "Dateien"), eta(run.rest_sekunden)].filter(Boolean).join(" · ") }),
      text ? el("small", { text, style: "color:inherit" }) : null, years ? el("small", { text: years }) : null,
      ["ordner", "skript"].includes(run.art) && run.status !== "prueft" && run.gesamt && run.optionen.karte && run.optionen.karte !== "name" ? el("small", { text: importRule(run.optionen) }) : null,
      run.meldung ? el("small", { class: "soon", text: run.meldung }) : null),
    ...run.schritte.map(importStep),
    el("td", { class: "acts" }, el("div", { class: "plan-links" }, ...links)));
  return row;
}
function importTable(runs) {
  return el("table", { class: "runs" }, el("thead", {}, el("tr", {}, el("th", { text: "Lauf" }), el("th", { text: "Übergabe", title: "Die Datei ist bei Paperless angekommen" }), el("th", { text: "Einlesen", title: "Paperless hat den Text erkannt und das Dokument abgelegt" }),
    el("th", { text: "Steckbrief", title: "Die lokale KI hat Steckbrief und Suchindex erzeugt" }), el("th", { text: "Karten", title: "Karte im Eingang oder nur archiviert" }), el("th", {}))), el("tbody", {}, ...runs.map(importRun)));
}
let importAll = false;   // den ganzen Verlauf zeigen statt nur der letzten Laeufe
function importRuns(data) {
  const box = $("import-runs"), past = $("import-history"); if (!box) return;
  const open = data.unausgewertet ? el("div", { class: "item" }, el("div", {}, el("b", { text: `${plural(data.unausgewertet, "Dokument im Archiv hat", "Dokumente im Archiv haben")} noch keinen Steckbrief` }),
    el("small", { text: "Zum Beispiel frisch gescannte Briefe. Ohne Steckbrief sind sie nicht durchsuchbar und bekommen keine Karte." }),
    el("div", { class: "plan-links" }, link("Jetzt auswerten", async () => { try { const out = await post("/api/import/auswerten", {}); toast(out.id ? "Die Auswertung läuft" : "Es ist nichts offen"); importPoll(true); } catch (error) { toast(error.message); } })))) : null;
  const now = data.laeufe.filter((run) => run.aktiv || run.status === "vorschau"), done = data.laeufe.filter((run) => !now.includes(run));
  const boxes = (data.postfaecher || []).map((m) => el("div", { class: "item" }, el("div", { style: "flex:1;min-width:0" }, el("b", {}, document.createTextNode("Postfach " + m.name), el("span", { class: "chip", text: "Rückblick läuft" })),
    importBar({ gesamt: m.gesamt, eingelesen: m.geholt, erledigt: m.geholt }),
    el("small", { text: `${m.geholt.toLocaleString("de-DE")} von ${m.gesamt.toLocaleString("de-DE")} Mails übernommen, die neuesten zuerst. Ältere Mails werden nur archiviert.`, style: "color:inherit" }))));
  const mf = data.mail_anhaenge || {}, n = (x) => (x || 0).toLocaleString("de-DE");
  const files = mf.laeuft ? el("div", { class: "item" }, el("div", { style: "flex:1;min-width:0" }, el("b", {}, document.createTextNode("Anhänge älterer Mails"), el("span", { class: "chip", text: "wird geholt" })),
      el("small", { text: `${n(mf.geholt)} ${mf.geholt === 1 ? "Mail" : "Mails"} durchgesehen, ${plural(mf.anhaenge || 0, "Anhang", "Anhänge")} abgelegt, noch ${n(mf.offen)} offen.`, style: "color:inherit" }),
      el("div", { class: "plan-links" }, link("Anhalten", async () => { await post("/api/mail/anhaenge/anhalten", {}); toast("Hält nach dem laufenden Schub an"); importPoll(true); }))))
    : mf.offen ? el("div", { class: "item" }, el("div", {}, el("b", { text: `${n(mf.offen)} ältere ${mf.offen === 1 ? "Mail hat" : "Mails haben"} Anhänge, die noch im Postfach liegen` }),
      el("small", { text: "Neue Mails bringen ihre Anhänge von selbst mit. Für ältere holst du sie hier nach." + (mf.an_paperless ? " PDFs gehen dabei an Paperless und werden dort eingelesen; das kostet je PDF etwa eine Minute Rechenzeit der lokalen KI." : "") }),
      mf.meldung ? el("small", { class: "unsure", text: "Zuletzt stehen geblieben: " + mf.meldung }) : null,
      el("div", { class: "plan-links" }, link("Jetzt nachholen", async () => { await post("/api/mail/anhaenge/nachholen", {}); toast("Die Anhänge werden geholt"); importPoll(true); })))) : null;
  const running = now.length || boxes.length || mf.laeuft;
  box.replaceChildren(...[running || open || data.meldung || files ? el("h3", { class: "group", text: running ? "Läuft gerade" : "Offen" }) : null,
    data.meldung ? el("p", { class: "note soon", text: "Der Import ist stehen geblieben: " + data.meldung }) : null, now.length ? importTable(now) : null, ...boxes, files, open].filter(Boolean));
  past.replaceChildren(...[done.length ? importTable(done.slice(0, importAll ? 99 : 4)) : null,
    done.length > 4 && !importAll ? el("p", { class: "note" }, link(`Alle ${done.length} anzeigen`, () => { importAll = true; importRuns(importData); })) : null,
    done.length ? null : el("p", { class: "note", text: "Noch nichts abgeschlossen." })].filter(Boolean));
}
async function importPoll(now) {   // haelt nur den Fortschritt aktuell; Auswahl und Eingaben bleiben stehen
  clearTimeout(importTimer);
  try { importData = await api("/api/import"); } catch { importTimer = setTimeout(importPoll, 15000); return; }
  const active = importData.laeufe.some((run) => run.aktiv) || importData.arbeitet || (importData.postfaecher || []).length > 0 || (importData.mail_anhaenge || {}).laeuft, here = current() === "import";
  importGlobal(importData);
  if (here) importRuns(importData);
  if (active) importTimer = setTimeout(importPoll, now === true ? 1500 : here ? 4000 : 10000);
}

function importTake(list) {
  const ok = [...list].filter(usable), rest = list.length - ok.length;
  importFiles.push(...ok);
  if (rest) toast(`${plural(rest, "Datei", "Dateien")} nicht angenommen: nur PDF und Bilder`);
  importPending();
}
function importPending() {
  const box = $("import-pending"); if (!box) return;
  const images = importFiles.filter((f) => f.type.startsWith("image/")).length;
  const merge = el("input", { type: "checkbox", id: "import-merge" }); merge.checked = importOpt.zusammen; merge.addEventListener("change", () => importOpt.zusammen = merge.checked);
  const go = el("button", { class: "imp-go", text: `${plural(importFiles.length, "Datei", "Dateien")} übernehmen`, onclick: async () => {
    go.disabled = true; go.textContent = "Lädt hoch …";
    const form = new FormData(); for (const file of importFiles) form.append("dateien", file, file.name);
    form.append("karte", importOpt.karte); form.append("kategorie", importOpt.kategorie); form.append("zusammen", importOpt.zusammen && images > 1 ? "1" : "");
    try { const out = await api("/api/import/dateien", { method: "POST", body: form }), bad = out.dateien.filter((f) => f.status !== "uebergeben");
      toast(bad.length ? `${bad[0].name}: ${bad[0].grund}` + (bad.length > 1 ? ` (und ${bad.length - 1} weitere)` : "") : out.dateien.length === 1 ? "Übergeben. Das Einlesen läuft." : `${out.dateien.length} Dokumente übergeben. Das Einlesen läuft.`);
      importFiles = []; importPending(); importPoll(true);
    } catch (error) { toast("Nicht hochgeladen: " + error.message); go.disabled = false; go.textContent = "Noch einmal versuchen"; } } });
  box.replaceChildren(...(importFiles.length ? [
    el("div", { class: "files" }, ...importFiles.map((file, i) => el("div", {}, el("span", { text: file.name }), el("small", { text: size(file.size) }), link("Entfernen", () => { importFiles.splice(i, 1); importPending(); })))),
    images > 1 ? el("label", { class: "check", for: "import-merge" }, merge, document.createTextNode(`Die ${images} Fotos sind ein Dokument (jedes Foto eine Seite)`)) : null,
    go] : []).filter(Boolean));
}

async function importFolders(path) {
  const box = $("import-folders"); if (!box) return;
  let data; try { data = await api("/api/import/ordner?pfad=" + encodeURIComponent(path || "")); } catch (error) { return box.replaceChildren(el("p", { class: "note soon", text: error.message })); }
  importPath = data.pfad;
  const parts = data.pfad ? data.pfad.split("/") : [], chosen = (p) => importSel.some((s) => s.pfad === p);
  const choose = (p) => { if (!chosen(p)) importSel.push({ pfad: p, kategorie: "" }); importFolders(importPath); importChosen(); };
  const crumbs = el("div", { class: "crumbs" }, link("Importordner", () => importFolders("")), ...parts.flatMap((name, i) => [document.createTextNode(" / "), i === parts.length - 1 ? el("b", { text: name }) : link(name, () => importFolders(parts.slice(0, i + 1).join("/")))]));
  box.replaceChildren(crumbs,
    el("div", { class: "folders" }, ...data.ordner.map((f) => el("div", {}, link(f.name, () => importFolders(f.pfad)), chosen(f.pfad) ? el("small", { text: "ausgewählt" }) : link("Auswählen", () => choose(f.pfad)))),
      data.ordner.length ? null : el("small", { text: "Keine Unterordner." })),
    el("p", { class: "note", style: "padding:0;margin:6px 0 0", text: `Direkt hier: ${plural(data.dateien, "PDF oder Bild", "PDFs und Bilder")}.` }),
    ...(chosen(data.pfad) ? [] : [el("div", { class: "row", style: "padding:0" }, el("button", { text: data.pfad ? `„${parts[parts.length - 1]}“ mit allen Unterordnern auswählen` : "Den ganzen Importordner auswählen", onclick: () => choose(data.pfad) }))]));
}
function importChosen() {
  const box = $("import-chosen"); if (!box) return;
  if (!importSel.length) return box.replaceChildren();
  const pick = (options, value, onChange, label) => { const s = el("select", { "aria-label": label }, ...options.map(([v, t]) => el("option", { value: v, text: t }))); s.value = value; s.addEventListener("change", () => onChange(s.value)); return s; };
  const skip = el("input", { placeholder: "z. B. Privat, Entwürfe", "aria-label": "Unterordner auslassen" }); skip.value = importOpt.auslassen; skip.addEventListener("input", () => importOpt.auslassen = skip.value);
  const year = el("input", { type: "number", min: 1990, max: 2100, "aria-label": "Jahr", style: "flex:0 0 96px" }); year.value = importOpt.jahr || importData.jahr; year.addEventListener("input", () => importOpt.jahr = Number(year.value));
  year.hidden = importOpt.karten !== "ab";
  const go = el("button", { class: "imp-go", text: "Prüfen (kopiert noch nichts)", onclick: async () => { go.disabled = true;
    try { await post("/api/import/ordner", { quellen: importSel, auslassen: importOpt.auslassen.split(",").map((s) => s.trim()).filter(Boolean), karten: importOpt.karten, jahr: importOpt.karten === "ab" ? Number(year.value) : null });
      importSel = []; importChosen(); importFolders(importPath); toast("Die Ordner werden geprüft. Die Vorschau erscheint oben."); $("list").scrollTop = 0; scrollTo(0, 0); importPoll(true);
    } catch (error) { toast(error.message); go.disabled = false; } } });
  box.replaceChildren(el("h4", { text: "Ausgewählt" }),
    ...importSel.map((s, i) => el("div", { class: "row", style: "padding:0;align-items:center" }, el("b", { style: "flex:1 0 100%;overflow-wrap:anywhere", text: s.pfad || "Importordner (alles)" }),
      pick([["", "Kategorie: die KI entscheidet"], ...importData.kategorien.map((k) => [k, "Kategorie: " + k])], s.kategorie, (v) => s.kategorie = v, "Kategorie"),
      link("Entfernen", () => { importSel.splice(i, 1); importChosen(); importFolders(importPath); }))),
    el("label", { text: "Unterordner mit diesen Namen auslassen (mit Komma trennen)" }), el("div", { class: "row", style: "padding:0" }, skip),
    el("label", { text: "Karten im Eingang" }),
    el("div", { class: "row", style: "padding:0" }, pick([["ab", "Nur für Unterlagen ab dem Jahr"], ["immer", "Für alles"], ["nie", "Keine, alles nur archivieren"]], importOpt.karten, (v) => { importOpt.karten = v; year.hidden = v !== "ab"; }, "Karten im Eingang"), year),
    el("div", { class: "row", style: "padding:0" }, go));
}

/* Ordner auf diesem Geraet: Auswahldialog des Browsers, dann Ordner und Dateien einzeln ankreuzen */
let pick = null;   // { name, root, other, sending }
const pickCount = (node) => { let all = 0, sel = 0, bytes = 0; for (const e of node.all) { if (e.known) continue; all++; if (e.sel) { sel++; bytes += e.size; } } return { all, sel, bytes }; };
async function importPicked(files) {
  if (!files.length) return;
  const first = (files[0].webkitRelativePath || files[0].name).split("/")[0];
  const root = { name: first, path: first, depth: 0, dirs: new Map(), files: [], all: [], open: true, cat: "" }; let other = 0;
  for (const file of files) {
    if (!usable(file)) { other++; continue; }
    const path = file.webkitRelativePath || file.name, parts = path.split("/"), entry = { file, path, name: parts[parts.length - 1], size: file.size, known: false, sel: false };
    let node = root; node.all.push(entry);
    for (const part of parts.slice(1, -1)) {
      if (!node.dirs.has(part)) node.dirs.set(part, { name: part, path: node.path + "/" + part, depth: node.depth + 1, dirs: new Map(), files: [], all: [], open: false, cat: "" });
      node = node.dirs.get(part); node.all.push(entry);
    }
    node.files.push(entry);
  }
  pick = { name: first, root, other, sending: null }; importTree();
  try { const out = await post("/api/import/bekannt", { dateien: root.all.map((e) => ({ pfad: e.path, groesse: e.size })) }); for (const i of out.bekannt) root.all[i].known = true; importTree(); } catch {}
}
function importTree() {
  const box = $("import-tree"); if (!box) return;
  if (!pick) return box.replaceChildren();
  const cats = [["", "Kategorie: die KI entscheidet"], ...importData.kategorien.map((k) => [k, "Kategorie: " + k])], busy = pick.sending;
  const selectOf = (options, value, onChange, label) => { const s = el("select", { "aria-label": label }, ...options.map(([v, t]) => el("option", { value: v, text: t }))); s.value = value; s.disabled = !!busy; s.addEventListener("change", () => onChange(s.value)); return s; };
  const rows = [];
  const walk = (node) => {
    const c = pickCount(node), box = el("input", { type: "checkbox", "aria-label": node.name + " auswählen" });
    box.checked = c.all > 0 && c.sel === c.all; box.indeterminate = c.sel > 0 && c.sel < c.all; box.disabled = !c.all || !!busy;
    box.addEventListener("change", () => { for (const e of node.all) if (!e.known) e.sel = box.checked; importTree(); });
    rows.push(el("div", { class: "trow dir", style: `padding-left:${node.depth * 18}px` }, box,
      el("button", { class: "tname", "aria-expanded": String(node.open), onclick: () => { node.open = !node.open; importTree(); } }, el("span", { class: "tw", text: node.open ? "▾" : "▸" }), document.createTextNode(node.name)),
      el("small", { text: c.all ? (c.sel ? `${c.sel} von ${c.all}` : `${c.all}`) : node.all.length ? "alles schon übernommen" : "leer" }),
      node.depth <= 1 && c.sel ? selectOf(cats, node.cat, (v) => node.cat = v, "Kategorie für " + node.name) : null));
    if (!node.open) return;
    for (const dir of [...node.dirs.values()].sort((a, b) => a.name.localeCompare(b.name, "de", { numeric: true }))) walk(dir);
    for (const e of node.files) {
      const fb = el("input", { type: "checkbox", "aria-label": e.name + " auswählen" }); fb.checked = e.sel; fb.disabled = e.known || !!busy;
      fb.addEventListener("change", () => { e.sel = fb.checked; importTree(); });
      rows.push(el("label", { class: "trow file" + (e.known ? " known" : ""), style: `padding-left:${(node.depth + 1) * 18}px` }, fb, el("span", { class: "tname", text: e.name }), el("small", { text: e.known ? "schon übernommen" : size(e.size) })));
    }
  };
  walk(pick.root);
  const total = pickCount(pick.root), known = pick.root.all.length - total.all;
  const year = el("input", { type: "number", min: 1990, max: 2100, "aria-label": "Jahr", style: "flex:0 0 96px" }); year.value = importOpt.jahr || importData.jahr; year.addEventListener("input", () => importOpt.jahr = Number(year.value));
  year.hidden = importOpt.karten !== "ab"; year.disabled = !!busy;
  const keep = $("import-tree").querySelector(".tree"), y = keep ? keep.scrollTop : 0;
  box.replaceChildren(...[
    el("div", { class: "thead" }, el("b", { text: pick.name }),
      el("small", { text: [plural(pick.root.all.length, "PDF oder Bild", "PDFs und Bilder"), known && `${known} schon übernommen`, pick.other && (pick.other === 1 ? "1 andere Datei bleibt außen vor" : `${pick.other} andere Dateien bleiben außen vor`)].filter(Boolean).join(" · ") })),
    busy ? null : el("div", { class: "plan-links" }, link("Alles auswählen", () => { for (const e of pick.root.all) if (!e.known) e.sel = true; importTree(); }), link("Nichts auswählen", () => { for (const e of pick.root.all) e.sel = false; importTree(); }), link("Anderen Ordner wählen", () => $("import-dir").click())),
    el("div", { class: "tree" }, ...rows),
    el("label", { text: "Karten im Eingang" }),
    el("div", { class: "row", style: "padding:0;margin:0" }, selectOf([["ab", "Nur für Unterlagen ab dem Jahr"], ["immer", "Für alles"], ["nie", "Keine, alles nur archivieren"]], importOpt.karten, (v) => { importOpt.karten = v; year.hidden = v !== "ab"; }, "Karten im Eingang"), year),
    busy ? el("div", { class: "sending" }, el("progress", { max: busy.total, value: busy.done, "aria-label": "Übertragung" }),
        el("small", { text: `Überträgt ${busy.done} von ${busy.total}` + (busy.bad ? ` · ${busy.bad} nicht lesbar` : "") + ". Lass diese Seite offen, bis die Übertragung fertig ist." }),
        el("div", { class: "row", style: "padding:0;margin:0" }, el("button", { text: busy.stop ? "Wird angehalten …" : "Übertragung anhalten", onclick: () => { busy.stop = true; importTree(); } })))
      : el("button", { class: "imp-go", text: total.sel ? `${plural(total.sel, "Datei", "Dateien")} übernehmen (${size(total.bytes)})` : "Erst etwas auswählen", onclick: importSendFolder })].filter(Boolean));
  const go = box.querySelector("button.imp-go"); if (go) go.disabled = !total.sel;
  const tree = box.querySelector(".tree"); if (tree) tree.scrollTop = y;
}
async function importSendFolder() {
  const list = pick.root.all.filter((e) => e.sel && !e.known); if (!list.length || pick.sending) return;
  const state = pick.sending = { done: 0, total: list.length, bad: 0, stop: false, run: null }, mine = pick;
  const catOf = (e) => { const parts = e.path.split("/"), top = parts.length > 2 ? mine.root.dirs.get(parts[1]) : null; return (top && top.cat) || mine.root.cat || ""; };
  const send = async (batch) => {
    const form = new FormData(); for (const e of batch) form.append("dateien", e.file, e.name);
    form.append("pfade", JSON.stringify(batch.map((e) => e.path))); form.append("kategorien", JSON.stringify(batch.map(catOf)));
    form.append("karte", importOpt.karten); if (importOpt.karten === "ab") form.append("jahr", String(importOpt.jahr || importData.jahr));
    form.append("titel", mine.name); form.append("erwartet", String(state.total)); if (state.run) form.append("lauf", String(state.run));
    const out = await api("/api/import/dateien", { method: "POST", body: form }); state.run = out.id;
    out.dateien.forEach((f, i) => { if (f.status === "uebergeben" || f.status === "doppelt") { batch[i].known = true; batch[i].sel = false; } else state.bad++; });
  };
  const deliver = async (batch) => {
    try { await send(batch); } catch (first) {   // eine nicht lesbare Datei reisst die ganze Lieferung mit: einzeln noch einmal
      for (const e of batch) { try { await send([e]); } catch (error) { state.bad++; state.error = error.message; } }
    }
    state.done += batch.length; if (pick === mine) importTree(); importPoll(true);
  };
  const warn = (e) => { e.preventDefault(); e.returnValue = ""; }; addEventListener("beforeunload", warn);
  importTree();
  let batch = [], bytes = 0;
  for (const e of list) {
    if (state.stop) break;
    if (batch.length && (batch.length >= 12 || bytes + e.size > 40e6)) { await deliver(batch); batch = []; bytes = 0; }
    batch.push(e); bytes += e.size;
  }
  if (batch.length && !state.stop) await deliver(batch);
  removeEventListener("beforeunload", warn);
  if (state.run) { try { await post(`/api/import/lauf/${state.run}/komplett`, {}); } catch {} }
  mine.sending = null; if (pick === mine) importTree(); importPoll(true);
  toast(state.stop ? `Angehalten nach ${state.done} von ${state.total} Dateien` : state.bad ? `Übertragen. ${plural(state.bad, "Datei", "Dateien")} nicht übernommen` + (state.error ? `: ${state.error}` : ", siehe Liste im Lauf") : `${plural(state.total, "Datei", "Dateien")} übertragen. Einlesen und Auswerten laufen weiter, auch wenn du die Seite schließt.`);
}
const eta = (seconds) => { if (!seconds) return ""; const m = Math.max(1, Math.round(seconds / 60)); return "noch etwa " + (m >= 60 ? `${Math.floor(m / 60)} Std.` + (m % 60 >= 5 ? ` ${Math.round((m % 60) / 5) * 5} Min.` : "") : `${m} Min.`); };
function importBar(run) {   // zwei Stufen in einem Balken: hell = eingelesen, kraeftig = ausgewertet
  const pct = (n) => (run.gesamt ? Math.min(100, 100 * n / run.gesamt) : 0).toFixed(1) + "%";
  return el("div", { class: "stage", role: "progressbar", "aria-valuemin": 0, "aria-valuemax": run.gesamt, "aria-valuenow": run.erledigt, "aria-label": "Fortschritt" },
    el("span", { class: "read", style: "width:" + pct(run.eingelesen) }), el("span", { class: "done", style: "width:" + pct(run.erledigt) }));
}
function importGlobal(data) {   // Fortschritt ausserhalb des Import-Bereichs: Zeile ueber der Ansicht und Zahl in der Seitenleiste
  const active = data.laeufe.filter((run) => run.aktiv && run.status !== "prueft"), waiting = data.laeufe.filter((run) => run.status === "vorschau").length, bar = $("import-bar");
  const total = active.reduce((sum, run) => sum + run.gesamt, 0), read = active.reduce((sum, run) => sum + run.eingelesen, 0), done = active.reduce((sum, run) => sum + run.erledigt, 0);
  $("n-import").textContent = total ? Math.floor(50 * (read + done) / total) + " %" : waiting || "";
  const show = total > 0 && !["import", "inbox"].includes(current());
  bar.hidden = !show; if (!show) return;
  const rest = Math.max(0, ...active.map((run) => run.rest_sekunden || 0));
  bar.replaceChildren(el("b", { text: "Import läuft" }), el("span", { text: [`${read} von ${total} eingelesen`, `${done} ausgewertet`, eta(rest)].filter(Boolean).join(" · ") }), importBar({ gesamt: total, eingelesen: read, erledigt: done }));
}

// ---- Scanlauf: Stapel aus dem Einzug scannen, trennen, ins Archiv -------------------------------
const scanOpt = { beidseitig: true, karte: "immer" };
let scanTimer = null, scanReviewed = 0;
function scanBox() {
  const both = el("input", { type: "checkbox" }); both.checked = scanOpt.beidseitig; both.addEventListener("change", () => { scanOpt.beidseitig = both.checked; });
  const cards = el("select", { "aria-label": "Was danach passiert" }, el("option", { value: "immer", text: "Als neuen Eingang behandeln (Karte)" }), el("option", { value: "nie", text: "Nur archivieren" }));
  cards.value = scanOpt.karte; cards.addEventListener("change", () => { scanOpt.karte = cards.value; });
  const file = el("input", { type: "file", accept: ".pdf,application/pdf", hidden: "" });
  file.addEventListener("change", async () => { const pdf = file.files[0]; file.value = ""; if (!pdf) return;
    const form = new FormData(); form.append("datei", pdf); form.append("beidseitig", scanOpt.beidseitig ? "1" : "0"); form.append("karte", scanOpt.karte);
    try { await api("/api/scan/datei", { method: "POST", body: form }); toast("Der Stapel wird gelesen und getrennt"); } catch (error) { toast(error.message); }
    scanPoll(true); });
  return el("div", { class: "drop scanbox" }, file,
    el("p", { id: "scan-state", class: "scan-state", text: "Suche den Scanner …" }),
    el("div", { class: "row", style: "padding:0;margin:0" },
      el("button", { id: "scan-go", class: "scan-go", disabled: "", text: "Stapel scannen", onclick: async (e) => { e.target.disabled = true;
        try { await post("/api/scan/start", scanOpt); toast("Der Scan läuft"); } catch (error) { toast(error.message); }
        scanPoll(true); } }),
      el("button", { text: "Stapel-PDF auswählen", title: "Ein schon gescanntes PDF mit mehreren Dokumenten trennen", onclick: () => file.click() })),
    el("div", { class: "row", style: "padding:0;margin:0" }, el("label", { class: "check" }, both, el("span", { text: "Beidseitig bedruckt" })), cards),
    el("div", { id: "scan-runs" }));
}
function scanRun(run) {
  const docs = run.dokumente.length, pages = `${run.seiten} ${run.seiten === 1 ? "Seite" : "Seiten"}`;
  const text = { scannt: "Scannt den Stapel …", liest: `Liest den Text: Seite ${run.gelesen} von ${run.seiten}`, trennt: "Die KI sucht die Grenzen zwischen den Dokumenten …",
    pruefen: `${pages}, die KI schlägt ${plural(docs, "Dokument", "Dokumente")} vor` + (run.fragen.length ? ` und ist an ${plural(run.fragen.length, "Stelle", "Stellen")} unsicher` : "") + ". Bitte die Trennung prüfen; erst danach wird abgelegt.", uebergibt: `Übergibt ${plural(docs, "Dokument", "Dokumente")} ans Archiv …`,
    fertig: `${plural(docs, "Dokument", "Dokumente")} aus ${pages} ans Archiv übergeben${run.leerseiten.length ? `, ${plural(run.leerseiten.length, "Leerseite", "Leerseiten")} entfernt` : ""}. Der Fortschritt steht oben im Verlauf.`,
    fehler: run.fehler || "Der Lauf ist fehlgeschlagen." }[run.status] || run.status;
  const when = new Date(run.erstellt), head = `${run.quelle === "scanner" ? "Scan" : "Stapel-PDF"} von ${String(when.getHours()).padStart(2, "0")}:${String(when.getMinutes()).padStart(2, "0")} Uhr`;
  const again = async (path, body, done) => { try { await post(path, body); if (done) toast(done); } catch (error) { toast(error.message); } scanPoll(true); };
  return el("div", { class: "item scanrun" + (run.status === "fehler" ? " bad" : "") },
    el("b", {}, document.createTextNode(head), run.aktiv ? el("span", { class: "chip", text: "läuft" }) : null),
    el("small", { text }),
    run.umbau && run.umbau.status === "wartet" ? el("small", { class: "soon", text: "Wird neu getrennt: Die neuen Dokumente werden eingelesen, danach verschwinden die ersetzten." + (run.umbau.meldung ? " " + run.umbau.meldung : "") }) : null,
    run.umbau && run.umbau.status === "fehler" ? el("small", { class: "soon", text: "Neu trennen hat nicht geklappt: " + run.umbau.meldung }) : null,
    run.status === "liest" && run.seiten ? importBar({ gesamt: run.seiten, eingelesen: run.gelesen, erledigt: run.gelesen }) : null,
    el("div", { class: "filed-links" },
      run.status === "pruefen" ? link("Trennung prüfen", () => openScanReview(run)) : null,
      run.stapel_da && !(run.umbau && run.umbau.status === "wartet") ? link("Trennung ändern", () => openScanRecut(run)) : null,
      run.status === "fehler" && docs ? link("Noch einmal übergeben", () => again(`/api/scan/${run.id}/entscheiden`, { antworten: {} })) : null,
      !run.aktiv ? link(run.status === "fertig" ? "Aus der Liste nehmen" : "Verwerfen", (a) => { if (run.status !== "fertig" && a.dataset.sure !== "1") { a.dataset.sure = "1"; a.textContent = "Wirklich verwerfen? Die gescannten Seiten sind dann weg."; return; }
        return again(`/api/scan/${run.id}/verwerfen`, {}); }) : null));
}
async function scanPoll(now) {   // haelt Scanner-Zustand und Laeufe aktuell, solange der Import offen ist
  clearTimeout(scanTimer);
  if (current() !== "import" || !$("scan-runs")) return;
  let data; try { data = await api("/api/scan"); } catch { scanTimer = setTimeout(scanPoll, 8000); return; }
  if (!$("scan-runs")) return;
  const busy = data.laeufe.some((run) => run.aktiv), sc = data.scanner;
  $("scan-state").textContent = busy ? "Ein Lauf arbeitet gerade." : !sc.erreichbar ? "Der Scanner ist nicht erreichbar. Ist er eingeschaltet?" : sc.papier ? "Der Scanner ist bereit, im Einzug liegt Papier." : "Der Scanner ist bereit. Im Einzug liegt noch kein Papier.";
  $("scan-state").classList.toggle("ready", !busy && sc.erreichbar && sc.papier);
  $("scan-go").disabled = busy || !sc.erreichbar || !sc.papier;
  $("scan-runs").replaceChildren(...data.laeufe.map(scanRun));
  const waiting = data.laeufe.find((run) => run.status === "pruefen");
  if (waiting && scanReviewed !== waiting.id && $("sheet").hidden) { scanReviewed = waiting.id; openScanReview(waiting); }   // einmal von selbst zeigen
  if (data.laeufe.some((run) => run.status === "uebergibt" || run.status === "fertig")) importPoll(true);
  scanTimer = setTimeout(scanPoll, busy ? 2000 : 6000);
}
function openScanReview(run) {   // vor dem Ablegen: die Trennung der KI ansehen und aendern
  scanSheet({ runId: run.id, pages: run.trennung.map((p) => ({ ...p, warLeer: p.leer })), title: "Trennung prüfen", sendLabel: "So ablegen",
    intro: "So würde die KI den Stapel teilen. Gehören zwei Dokumente zusammen, tippe auf „Mit dem davor verbinden“. Die Schere zwischen zwei Seiten trennt dort. Abgelegt wird erst, wenn du unten bestätigst.",
    send: async (payload) => { const out = await post(`/api/scan/${run.id}/trennung`, payload);
      toast(out.status === "fehler" ? out.fehler : `${plural(out.dokumente.length, "Dokument", "Dokumente")} ans Archiv übergeben`); closeSheet(); scanPoll(true); } });
}
async function openScanRecut(run) {   // ein schon abgelegter Scan: nachtraeglich verbinden, trennen, Seiten weglassen
  let data; try { data = await api(`/api/scan/${run.id}/ablage`); } catch (error) { return toast(error.message); }
  if (!data.aenderbar) return toast(data.grund);
  const pages = data.trennung.map((p) => ({ ...p, warLeer: p.leer }));
  const edit = () => scanSheet({ runId: run.id, pages, docs: data.dokumente, title: "Trennung ändern", sendLabel: "Weiter",
    intro: "Diese Dokumente liegen aus dem Scan im Archiv. Verbinde, trenne oder lass Seiten weg. Im nächsten Schritt siehst du, was ersetzt wird und was mit Karten, Aufgaben und Vorgängen passiert; erst dann wird etwas geändert.",
    send: async (payload) => { const plan = await post(`/api/scan/${run.id}/umbau`, payload);
      if (!plan.aendert) return toast("An der Trennung hat sich nichts geändert.");
      scanRecutConfirm(run, payload, plan, edit); } });
  edit();
}
const quoted = (names) => names.map((n) => `„${n}“`).join(", ");
const pageRange = (pages) => pages.length === 1 ? `Seite ${pages[0]}` : `Seiten ${pages[0]} bis ${pages[pages.length - 1]}`;
function scanChips(d) {   // was in BrainManager an einem Dokument haengt, in kurzen Marken
  const t = d.aufgabe, task = !t ? null : t.status === "offen" ? "Karte im Eingang" : t.status === "angenommen" ? `Aufgabe: ${t.titel}` : t.status === "spaeter" ? `Auf später: ${t.titel}` : t.status === "erledigt" ? `Erledigt: ${t.titel}` : null;
  return [task, ...(d.vorgaenge || []).map((v) => "Vorgang: " + v), d.vertrag && "Vertrag: " + d.vertrag, ...(d.steuer || []).map((y) => "Steuer " + y),
    ...(d.schlagworte || []).filter((s) => !/^Steuer \d{4}$/.test(s)).map((s) => "#" + s)].filter(Boolean);
}
function scanRecutConfirm(run, payload, plan, back) {   // was die neue Trennung bewirkt; erst nach diesem Schritt aendert sich etwas
  const go = el("button", { class: "call" }, el("span", { text: "Jetzt neu trennen" }), el("span", { text: `${plural(plan.entfernt.length, "Dokument wird", "Dokumente werden")} ersetzt` }));
  go.addEventListener("click", async () => { go.disabled = true;
    try { const out = await post(`/api/scan/${run.id}/umbau`, { ...payload, bestaetigt: true });
      toast(out.neu ? `${plural(out.neu, "neues Dokument wird", "neue Dokumente werden")} eingelesen, danach verschwinden die ersetzten` : "Die Dokumente werden aus dem Archiv genommen"); closeSheet(); }
    catch (error) { toast(error.message); go.disabled = false; }
    scanPoll(true); importPoll(true); });
  const used = new Set(plan.neu.flatMap((n) => n.aus)), orphans = plan.entfernt.filter((e) => !used.has(e.titel));
  openSheet("Das passiert", () => [
    el("p", { class: "note", style: "padding:0;margin:0", text: (plan.bleibt ? `${plural(plan.bleibt, "Dokument bleibt", "Dokumente bleiben")}, wie ${plan.bleibt === 1 ? "es ist" : "sie sind"}. ` : "")
      + "Die ersetzten Dokumente verschwinden erst, wenn die neuen im Archiv angekommen sind. Paperless legt sie in seinen Papierkorb." }),
    ...plan.neu.map((n) => { const takes = [n.aufgabe && `die Aufgabe „${n.aufgabe.titel}“`, n.schlagworte.length && "Schlagworte " + n.schlagworte.join(", "), n.vorgaenge.length && (n.vorgaenge.length === 1 ? "den Vorgang " : "die Vorgänge ") + quoted(n.vorgaenge), n.vertrag && `den Vertrag „${n.vertrag}“`].filter(Boolean);
      return el("div", { class: "item recut" }, el("div", {}, el("b", { text: `${pageRange(n.seiten)}: ein neues Dokument` }),
        n.aus.length ? el("small", { text: "Ersetzt " + quoted(n.aus) }) : null,
        takes.length ? el("small", { text: "Übernimmt " + takes.join(", ") + "." }) : null,
        n.neue_karte ? el("small", { text: "Die KI liest es neu und legt eine Karte dazu an oder legt es ab." }) : el("small", { text: "Es bekommt keine neue Karte: Deine Aufgabe hängt danach an diesem Dokument." }))); }),
    orphans.length ? el("div", { class: "item recut" }, el("div", {}, el("b", { text: `${plural(orphans.length, "Dokument wird", "Dokumente werden")} aus dem Archiv genommen` }), el("small", { text: quoted(orphans.map((e) => e.titel)) + ": Keine Seite davon bleibt in einem Dokument." }))) : null,
    plan.karten_weg.length ? el("p", { class: "note quiet", text: `${plan.karten_weg.length === 1 ? "Diese unentschiedene Karte verschwindet" : "Diese unentschiedenen Karten verschwinden"} aus dem Eingang: ${quoted(plan.karten_weg)}.` }) : null,
    plan.eigene_aufgaben.length ? el("p", { class: "note quiet", text: "Außerdem: " + plan.eigene_aufgaben.map((a) => a.startsWith("Schlagworte") ? a : `Die Aufgabe „${a}“ bleibt als eigene Aufgabe stehen.`).join(" ") }) : null,
    el("div", { class: "plan-links" }, link("Zurück zur Trennung", () => back())), go]);
  $("sheet").classList.add("wide-sheet");
}
function scanSheet(opt) {   // Dokumente als Reihen von Seiten: verbinden, trennen, Seiten weglassen; opt.docs: was schon im Archiv liegt
  const pages = opt.pages, body = el("div", { class: "scan-review" }), known = opt.docs || [];
  const send = el("button", { class: "call scan-send" }, el("span", { text: opt.sendLabel }), el("span", { text: "" }));
  const docsOf = () => { const docs = []; for (const p of pages) { if (p.leer) continue; if (p.neu || !docs.length) docs.push([]); docs[docs.length - 1].push(p); } return docs; };
  const img = (p) => { const node = el("img", { src: `/api/scan/${opt.runId}/seite/${p.seite}`, alt: `Seite ${p.seite}`, loading: "lazy", title: "Antippen zum Vergrößern" });
    node.addEventListener("error", () => node.replaceWith(el("div", { class: "nopage", text: "keine Vorschau" })));
    node.addEventListener("click", () => node.parentNode.classList.toggle("big")); return node; };
  const act = (text, run2, title) => el("a", { href: "#", text, title: title || "", onclick: (e) => { e.preventDefault(); run2(); draw(); } });
  const chipRow = (label, chips) => chips.length ? el("div", { class: "scan-chips" }, label ? el("small", { text: label }) : null, ...chips.map((c) => el("span", { class: "chip", text: c }))) : null;
  const draw = () => {
    const docs = docsOf(), blank = pages.filter((p) => p.leer), stay = pages.filter((p) => !p.leer && !p.weg).length, real = docs.filter((d) => d.some((p) => !p.weg)).length;
    body.replaceChildren(...[...docs.map((doc, n) => { const first = doc[0], live = doc.filter((p) => !p.weg), numbers = live.map((p) => p.seite);
      const range = !live.length ? "wird nicht abgelegt" : live.length === 1 ? `Seite ${live[0].seite}` : `${live.length} Seiten (${live[0].seite} bis ${live[live.length - 1].seite})`;
      const unsure = first.ki && first.ki.sicherheit < 0.75;
      const same = known.find((d) => d.seiten.join() === numbers.join()), from = same ? [] : known.filter((d) => d.seiten.some((s) => numbers.includes(s)));
      const name = same ? (same.titel || `Dokument ${n + 1}`) : known.length ? `Neues Dokument` : `Dokument ${n + 1}`;
      return el("section", { class: "scan-doc" + (live.length ? "" : " gone") + (known.length && !same && live.length ? " fresh" : "") },
        el("div", { class: "scan-doc-head" }, el("b", { text: name }), el("small", { text: range }),
          n ? el("button", { class: "scan-join", text: "Mit dem davor verbinden", title: "Gehört noch zum Dokument davor", onclick: () => { first.neu = false; draw(); } }) : null),
        same ? chipRow("", scanChips(same)) : null,
        from.length ? el("small", { class: "scan-why", text: "Entsteht aus " + quoted(from.map((d) => d.titel || pageRange(d.seiten))) + "." }) : null,
        from.length ? chipRow("Übernimmt:", [...new Set(from.flatMap(scanChips).filter((c) => c !== "Karte im Eingang"))]) : null,
        !known.length && n && first.ki && first.ki.grund ? el("small", { class: "scan-why" + (unsure ? " unsure" : ""), text: (unsure ? "Die KI war hier unsicher: " : "Warum hier getrennt: ") + first.ki.grund }) : null,
        el("div", { class: "scan-strip" }, ...doc.flatMap((p, k) => [
          k ? el("button", { class: "scan-cut" + (p.ki && p.ki.sicherheit < 0.75 ? " unsure" : ""), text: "✂", "aria-label": `Vor Seite ${p.seite} trennen`,
            title: `Hier trennen: Seite ${p.seite} beginnt ein neues Dokument` + (p.ki && p.ki.sicherheit < 0.75 ? ". Die KI war hier unsicher." : ""), onclick: () => { p.neu = true; draw(); } }) : null,
          el("figure", { class: "scan-page" + (p.weg ? " weg" : "") }, img(p),
            el("figcaption", { text: `Seite ${p.seite}` + (p.rueckseite ? ", Rückseite" : "") }),
            p.unlesbar && !p.weg ? el("small", { class: "scan-flag", text: "Kaum Text erkannt" }) : null,
            p.weg ? act("Doch behalten", () => { p.weg = false; }) : act("Weglassen", () => { p.weg = true; }, "Diese Seite kommt nicht ins Archiv"),
            p.warLeer ? act("Wieder als leer", () => { p.leer = true; p.weg = false; p.neu = false; }) : null)].filter(Boolean)))); }),
      blank.length ? el("section", { class: "scan-doc blank" }, el("div", { class: "scan-doc-head" }, el("b", { text: plural(blank.length, "Leerseite", "Leerseiten") }), el("small", { text: known.length ? "nicht im Archiv" : "werden entfernt" })),
        el("div", { class: "scan-strip" }, ...blank.map((p) => el("figure", { class: "scan-page weg" }, img(p), el("figcaption", { text: `Seite ${p.seite}` }),
          act("Doch behalten", () => { p.leer = false; p.neu = false; }, "Die Seite gehört zum Dokument davor"))))) : null].filter(Boolean));
    send.disabled = !stay; send.lastChild.textContent = stay ? `${plural(real, "Dokument", "Dokumente")} aus ${plural(stay, "Seite", "Seiten")}` : "keine Seite übrig";
  };
  send.addEventListener("click", async () => { send.disabled = true;
    const flow = pages.filter((p) => !p.leer);
    try { await opt.send({ schnitte: flow.filter((p, n) => n && p.neu).map((p) => p.seite), weglassen: flow.filter((p) => p.weg).map((p) => p.seite), behalten: flow.filter((p) => p.warLeer).map((p) => p.seite) }); }
    catch (error) { toast(error.message); }
    send.disabled = false; });
  draw();
  openSheet(opt.title, () => [el("p", { class: "note", style: "padding:0;margin:0", text: opt.intro }), body, send]);
  $("sheet").classList.add("wide-sheet");
}
async function showImport() {
  viewKey = "import"; loading();
  try { importData = await api("/api/import"); } catch (error) { return toast(error.message); }
  const pick = (options, value, onChange, label) => { const s = el("select", { "aria-label": label }, ...options.map(([v, t]) => el("option", { value: v, text: t }))); s.value = value; s.addEventListener("change", () => onChange(s.value)); return s; };
  const chooser = (attrs) => { const input = el("input", { type: "file", hidden: "", ...attrs }); input.addEventListener("change", () => { importTake(input.files); input.value = ""; }); return input; };
  const anyFile = chooser({ multiple: "", accept: ".pdf,image/*" }), camera = chooser({ accept: "image/*", capture: "environment" });
  const dirInput = el("input", { type: "file", id: "import-dir", hidden: "", webkitdirectory: "", multiple: "" });
  dirInput.addEventListener("change", () => { const files = [...dirInput.files]; dirInput.value = ""; if (pick && pick.sending) return toast("Erst die laufende Übertragung abwarten"); importPicked(files); });
  const drop = el("div", { class: "drop" }, anyFile, camera,
    el("b", { class: "wide-only", text: "Dateien hierher ziehen oder mit Strg+V einfügen" }),
    el("div", { class: "row", style: "padding:0;margin:0" }, el("button", { text: "Dateien auswählen", onclick: () => anyFile.click() }), el("button", { class: "narrow-only", text: "Foto aufnehmen", onclick: () => camera.click() })),
    el("div", { class: "row", style: "padding:0;margin:0" },
      pick([["immer", "Als neuen Eingang behandeln (Karte)"], ["nie", "Nur archivieren"]], importOpt.karte, (v) => importOpt.karte = v, "Was danach passiert"),
      pick([["", "Kategorie: die KI entscheidet"], ...importData.kategorien.map((k) => [k, "Kategorie: " + k])], importOpt.kategorie, (v) => importOpt.kategorie = v, "Kategorie")),
    el("div", { id: "import-pending", class: "pending" }));
  drop.addEventListener("dragover", (e) => { e.preventDefault(); drop.classList.add("over"); });
  drop.addEventListener("dragleave", () => drop.classList.remove("over"));
  drop.addEventListener("drop", (e) => { e.preventDefault(); drop.classList.remove("over"); importTake(e.dataTransfer.files); });
  const secure = window.isSecureContext && location.hostname !== "localhost" && location.hostname !== "127.0.0.1";
  $("list").replaceChildren(
    el("div", { class: "view-head" }, el("div", { class: "hello" }, el("h2", { text: "Import" }), el("p", { text: "Unterlagen ins Archiv bringen. Die Originale bleiben, wo sie sind." }))),
    el("div", { id: "import-runs" }),
    ...panels([
      el("h3", { class: "group", text: "Stapel scannen" }),
      el("p", { class: "note", text: "Leg die Briefe in den Einzug. BrainManager scannt den Stapel, trennt ihn in einzelne Dokumente und legt sie ins Archiv. Wo unklar ist, ob ein neues Dokument beginnt, fragt es dich." }),
      scanBox(),
      el("h3", { class: "group", text: "Hochladen" }),
      el("p", { class: "note", text: "PDFs und Fotos, auch direkt vom Handy. Mehrseitige Briefe: Seite für Seite fotografieren und zusammen übernehmen." }),
      drop,
      el("h3", { class: "group", text: "Ordner übernehmen" }),
      el("p", { class: "note", text: "Wähle einen Ordner auf diesem Gerät. Danach kreuzt du an, welche Unterordner und Dateien ins Archiv sollen. Übertragen wird nur die Auswahl, jede Datei nur einmal." }),
      el("div", { class: "pickbox" }, dirInput,
        el("div", { class: "row", style: "padding:0;margin:0" }, el("button", { text: "Ordner auswählen …", onclick: () => dirInput.click() })),
        el("div", { id: "import-tree", class: "chosen" })),
      ...(importData.ordner_bereit ? [
        el("h3", { class: "group", text: "Ablageordner auf dem Server" }),
        el("p", { class: "note", text: "Was im eingebundenen Importordner des Servers liegt, übernimmt der Dienst selbst, auch ohne offene Seite." }),
        el("div", { class: "pickbox" }, el("div", { id: "import-folders" }), el("div", { id: "import-chosen", class: "chosen" }))] : []),
      el("h3", { class: "group", text: "Vom Handy teilen" }),
      el("p", { class: "note", text: "Am Handy im Browser: Mehr → Import → „Foto aufnehmen“ oder „Dateien auswählen“." }),
      el("p", { class: "note", text: secure ? "Als App: Im Browser-Menü „App installieren“ wählen. Auf Android erscheint BrainManager danach im Teilen-Menü anderer Apps; PDFs und Fotos landen hier, Text und Links im Chat."
        : "Direkt aus anderen Apps teilen (Teilen-Menü) geht erst, wenn BrainManager über eine verschlüsselte Adresse (https) läuft und als App installiert ist. Im Moment läuft die Seite ohne https." })]),
    el("h3", { class: "group", style: "margin-top:26px", text: "Verlauf" }), el("div", { id: "import-history" }));
  importPending(); importRuns(importData); importChosen(); importTree(); scanPoll(true);
  if (importData.ordner_bereit) importFolders(importPath);
  importPoll();
}
document.addEventListener("paste", (e) => {   // Bild oder PDF aus der Zwischenablage, solange der Import offen ist
  if (current() !== "import" || e.target.closest?.("textarea, input, #chat-pop")) return;
  const files = [...(e.clipboardData?.files || [])]; if (!files.length) return;
  e.preventDefault(); importTake(files.map((f, i) => f.name && f.name !== "image.png" ? f : new File([f], `Eingefuegt ${new Date().toISOString().slice(0, 19).replace(/[T:]/g, "-")}${i ? "-" + i : ""}.${(f.type.split("/")[1] || "png").replace("jpeg", "jpg")}`, { type: f.type })));
});
