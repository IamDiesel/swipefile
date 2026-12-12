// ---- Quellen: jeder Eintrag fuehrt zu dem Brief oder der Mail, aus der er stammt -------------
function sourceLink(art, ref, back, text) {
  if (!ref) return null;
  if (art === "dokument") return el("a", { href: `http://${location.hostname}:8010/documents/${ref}/details`, target: "_blank", rel: "noopener", text: text || "Brief öffnen" });
  return el("a", { href: "#", text: text || "E-Mail ansehen", onclick: (e) => { e.preventDefault(); openEntry(ref, back); } });
}
async function openEntry(id, back) {   // eine E-Mail nachlesen, so wie sie lokal gespeichert ist
  let m; try { m = await api(`/api/eintrag/${id}`); } catch (error) { return toast(error.message); }
  openSheet(m.titel || "E-Mail", () => [
    back ? el("a", { href: "#", text: "‹ Zurück", onclick: (e) => { e.preventDefault(); back(); } }) : null,
    el("p", { class: "note", style: "padding:0;margin:0", text: [m.absender && "Von " + m.absender + (m.adresse ? ` <${m.adresse}>` : ""), m.empfangen && de(m.empfangen.slice(0, 10)) + ", " + m.empfangen.slice(11, 16) + " Uhr", m.konto && "Postfach " + m.konto].filter(Boolean).join(" · ") }),
    el("div", { class: "plan-links" }, link("Frag die KI dazu", () => chatAsk("mail:" + id, m.titel || "E-Mail", "E-Mail")),
      link("Zum Chat hinzufügen", () => chatAdd("mail:" + id, m.titel || "E-Mail", "E-Mail", false)),
      m.link && /^https?:/.test(m.link) ? el("a", { href: m.link, target: "_blank", rel: "noopener", text: "Im Postfach öffnen" }) : null),
    mailFiles(m, () => openEntry(id, back)),
    el("pre", { class: "mailtext", text: m.text || "Zu dieser E-Mail ist kein Text gespeichert." })]);
  $("sheet").classList.add("wide-sheet");
}
const fileSize = (bytes) => bytes >= 1048576 ? (bytes / 1048576).toLocaleString("de-DE", { maximumFractionDigits: 1 }) + " MB" : Math.max(1, Math.round(bytes / 1024)).toLocaleString("de-DE") + " KB";
const ATTACH_STATE = { offen: "geht noch an Paperless", uebergeben: "wird in Paperless eingelesen", abgelehnt: "nicht in Paperless" };
function mailFiles(m, again) {   // die Anhaenge einer Mail: oeffnen, herunterladen, zum Dokument in Paperless
  const files = m.anhaenge || [];
  if (files.length) return el("div", { class: "files" }, el("h4", { text: plural(files.length, "Anhang", "Anhänge") }), ...files.map((f) => el("div", { class: "file" },
    el("a", { class: "file-name", href: `/api/anhang/${f.id}`, target: "_blank", rel: "noopener", text: f.name, title: f.anzeigbar ? "Im Browser öffnen" : "Herunterladen" }),
    el("span", { class: "file-meta", text: [f.typ === "application/pdf" ? "PDF" : f.typ.startsWith("image/") ? "Bild" : "", fileSize(f.groesse), ATTACH_STATE[f.stand] || "", f.grund].filter(Boolean).join(" · ") }),
    el("span", { class: "file-links" }, f.anzeigbar ? el("a", { href: `/api/anhang/${f.id}?laden=true`, text: "Herunterladen" }) : null,
      f.paperless_id ? sourceLink("dokument", f.paperless_id, null, "In Paperless öffnen") : null))));
  if (!m.anhaenge_namen) return null;
  const why = m.anhaenge_stand === "keine" ? "Nichts davon wurde abgelegt: nur Signatur, Logo oder zu groß." : m.anhaenge_stand === "zu gross" ? "Die Mail ist zu groß, um sie ganz zu holen; die Anhänge liegen nur im Postfach."
    : m.anhaenge_stand ? m.anhaenge_stand : m.anhaenge_holbar ? "Sie liegen noch im Postfach." : "";
  return el("div", { class: "files" }, el("h4", { text: "Anhänge" }), el("p", { class: "file-meta", text: `Laut Mail: ${m.anhaenge_namen}. ${why}`.trim() }),
    m.anhaenge_holbar ? link("Anhänge jetzt holen", async (a) => { a.textContent = "Wird geholt …";
      try { const out = await post(`/api/eintrag/${m.id}/anhaenge`, {}); toast(out.neu ? `${plural(out.neu, "Anhang", "Anhänge")} abgelegt` : "Es kam nichts Neues dazu"); }
      finally { again(); } }) : null);
}
async function openMove(c, u) {   // ein einzelnes Schreiben aus dem Verlauf loesen: eigener Vertrag, anderer Vertrag oder keiner
  let data; try { data = await api("/api/vertraege"); } catch (error) { return toast(error.message); }
  const others = data.vertraege.filter((o) => o.id !== c.id).sort((a, b) => (b.anbieter === c.anbieter) - (a.anbieter === c.anbieter) || a.name.localeCompare(b.name));
  const go = async (ziel, done) => { try { await post("/api/vertraege/schreiben/verschieben", { art: u.art, ref: u.ref, ziel }); toast(done); showContracts();
    const still = (await api("/api/vertraege")).vertraege.find((o) => o.id === c.id); if (still && still.unterlagen) openHistory(still); else closeSheet(); } catch (error) { toast(error.message); } };
  const choice = (title, sub, label, ziel, done) => el("div", { class: "item" }, el("div", {}, el("b", { text: title }), sub ? el("small", { text: sub }) : null,
    el("a", { href: "#", text: label, onclick: (e) => { e.preventDefault(); go(ziel, done); } })));
  openSheet("Schreiben herauslösen", () => [
    el("a", { href: "#", text: "‹ Zurück", onclick: (e) => { e.preventDefault(); openHistory(c); } }),
    el("p", { class: "note", style: "padding:0;margin:0", text: `„${u.titel || u.belegart_name}“ gehört bisher zu „${c.name}“. Wohin soll es?` }),
    choice("Eigener Vertrag", "Aus diesem Schreiben entsteht ein neuer Eintrag.", "Als eigenen Vertrag führen", "neu", "Das Schreiben ist jetzt ein eigener Vertrag."),
    ...others.map((o) => choice(o.name, [o.anbieter !== o.name && o.anbieter, o.kundennummer && "Nr. " + o.kundennummer, o.unterlagen ? o.unterlagen + " Schreiben" : null].filter(Boolean).join(", "),
      "Hier anhängen", o.id, `Das Schreiben hängt jetzt an „${o.name}“.`)),
    choice("Kein Vertrag", "Das Schreiben bleibt im Archiv, taucht aber in keinem Vertrag mehr auf.", "Aus allen Verträgen herausnehmen", "kein", "Das Schreiben gehört zu keinem Vertrag mehr.")]);
}
function openMerge(c, all) {   // zwei Eintraege desselben Vertrags zusammenfuehren
  const others = all.filter((o) => o.id !== c.id).sort((a, b) => (b.anbieter === c.anbieter) - (a.anbieter === c.anbieter) || a.name.localeCompare(b.name));
  openSheet("Zusammenführen", () => [
    el("p", { class: "note", style: "padding:0;margin:0", text: `Welcher Eintrag ist derselbe Vertrag wie „${c.name}“? Seine Schreiben und sein Verlauf gehen auf „${c.name}“ über, der gewählte Eintrag verschwindet.` }),
    others.length ? null : el("p", { class: "note", style: "padding:0", text: "Es gibt keinen zweiten Vertrag." }),
    ...others.map((o) => el("div", { class: "item" }, el("div", {}, el("b", { text: o.name }),
      el("small", { text: [o.anbieter !== o.name && o.anbieter, o.kundennummer && "Nr. " + o.kundennummer, o.betrag_eur ? `${eur(o.betrag_eur)} ${TURNUS[o.turnus] || ""}`.trim() : null, o.unterlagen ? o.unterlagen + " Schreiben" : null].filter(Boolean).join(", ") }),
      el("a", { href: "#", text: "Mit diesem zusammenführen", onclick: async (e) => { e.preventDefault(); const a = e.currentTarget;
        if (a.dataset.sure !== "1") { a.dataset.sure = "1"; a.textContent = "Wirklich zusammenführen? Das lässt sich nicht rückgängig machen."; return; }
        try { await post(`/api/vertraege/${c.id}/zusammenfuehren`, { mit: o.id }); closeSheet(); toast(`„${o.name}“ ist in „${c.name}“ aufgegangen.`); showContracts(); } catch (error) { toast(error.message); } } }))))]);
}

const EVENT_MARK = { neu: "●", beitrag: "€", stand: "∑", kondition: "✎", kuendigung: "✕", hinweis: "○", zusammen: "⇄" };
async function openHistory(c) {   // Verlauf eines Vertrags: Aenderungen und alle Schreiben dazu
  let data; try { data = await api(`/api/vertraege/${c.id}/verlauf`); } catch (error) { return toast(error.message); }
  const when = (e) => e.datum ? (e.geschaetzt ? e.datum.slice(0, 4) : de(e.datum)) : "ohne Datum";
  openSheet(c.name, () => [
    el("p", { class: "note", style: "padding:0;margin:0" }, document.createTextNode([c.anbieter, c.kundennummer && "Nr. " + c.kundennummer].filter(Boolean).join(" · ") + " "), addrChip("vertrag:" + c.id)),
    el("h4", { style: "margin:6px 0 0", text: "Verlauf" }),
    data.ereignisse.length ? el("div", { class: "hist" }, ...data.ereignisse.map((e) => el("div", { class: "hrow " + e.art }, el("span", { class: "hmark", text: EVENT_MARK[e.art] || "•" }),
      el("div", {}, el("b", { text: e.text }), el("small", { text: [when(e), e.titel].filter(Boolean).join(" · ") }),
        e.quelle && e.quelle.includes("/") ? sourceLink(e.quelle.split("/")[0], Number(e.quelle.split("/")[1]), () => openHistory(c)) : null))))
      : el("p", { class: "note", style: "padding:0", text: "Noch keine Änderungen festgehalten." }),
    el("h4", { style: "margin:10px 0 0", text: `Schreiben (${data.unterlagen.length})` }),
    el("table", { class: "papers" }, el("thead", {}, el("tr", {}, el("th", { text: "Schreiben" }), el("th", { text: "Datum" }), el("th", { text: "Beitrag" }))),
      el("tbody", {}, ...data.unterlagen.map((u) => el("tr", {}, el("td", {}, el("b", { text: u.titel || u.belegart_name }), el("small", { text: u.belegart_name + (u.guthaben_eur ? ` · ${u.guthaben_art} ${eur(u.guthaben_eur)}` : "") }),
          u.beitrag_beleg ? el("small", { class: "proof", text: "„" + u.beitrag_beleg + "“" }) : null,
          sourceLink(u.art, u.ref, () => openHistory(c)),
          el("a", { href: "#", style: "margin-left:14px", text: "Herauslösen", onclick: (e) => { e.preventDefault(); openMove(c, u); } }),
          el("a", { href: "#", style: "margin-left:14px", text: "Zuordnen und kommentieren", onclick: (e) => { e.preventDefault(); openArtifact(u.adresse, () => openHistory(c)); } }),
          el("div", { style: "margin-top:4px" }, addrChip(u.adresse))),
        el("td", { style: "white-space:nowrap", text: when(u) }), el("td", { style: "white-space:nowrap", text: u.betrag_eur ? `${eur(u.betrag_eur)} ${TURNUS[u.turnus] || ""}`.trim() : "–" }))))),
    (data.verknuepft || []).length ? el("h4", { style: "margin:10px 0 0", text: `Außerdem zugeordnet (${data.verknuepft.length})` }) : null,
    ...(data.verknuepft || []).map((x) => el("div", { class: "tidy-row" }, el("div", {}, el("b", { text: x.titel }), el("small", {}, kindMark(x.art), document.createTextNode(" " + de(x.datum)))),
      el("button", { text: "Öffnen", onclick: () => openArtifact(x.adresse, () => openHistory(c)) }))),
    el("p", { class: "note", style: "padding:0;margin:6px 0 0;display:flex;flex-wrap:wrap;gap:6px 18px" }, link("Brief, Mail oder Aufgabe hinzufügen", () => pickSource("vertrag:" + c.id, c.name, c.anbieter, () => openHistory(c))),
      link("Termin zuordnen oder kommentieren", () => openArtifact("vertrag:" + c.id, () => openHistory(c))))]);
  $("sheet").classList.add("wide-sheet");
}

let editedAccount = null, accountSpec = null;   // Konto im Dialog (null = neu) und sein Kontotyp

function openAccount(spec, account) {
  accountSpec = spec; editedAccount = account || null;
  $("account-head").textContent = account ? account.name : spec.titel;
  const form = $("account-form"), hint = $("account-hint");
  hint.textContent = spec.hinweis || "";
  form.replaceChildren();
  if (!account && spec.vorlagen.length) {   // Vorlage fuellt bekannte Werte eines Anbieters vor
    const pick = el("select", {}, ...spec.vorlagen.map((v, i) => el("option", { value: i, text: v.name })));
    const apply = () => { const v = spec.vorlagen[pick.value];
      for (const input of form.querySelectorAll("[name]")) if (v.werte[input.name] !== undefined) input.value = v.werte[input.name];
      hint.textContent = [spec.hinweis, v.hinweis].filter(Boolean).join(" "); };
    pick.addEventListener("change", apply);
    form.append(el("label", { class: "wide" }, document.createTextNode("Anbieter"), pick));
    requestAnimationFrame(apply);
  }
  for (const f of spec.felder) {
    const secret = f.art === "password", kept = account && account.gesetzt.includes(f.name);
    const input = el("input", { name: f.name, type: secret ? "password" : f.art === "number" ? "number" : "text",
      autocomplete: secret ? "new-password" : "off", placeholder: kept ? "gespeichert, leer lassen zum Behalten" : f.hinweis || "" });
    input.value = account && !secret ? (account.werte[f.name] ?? f.standard ?? "") : (account ? "" : f.standard || "");
    if (f.pflicht && !kept) input.required = true;
    form.append(el("label", { class: secret || f.art === "url" ? "wide" : "" }, document.createTextNode(f.label), input));
  }
  if (spec.typ === "kalender.google") {   // Google gibt die Zugangsdaten als JSON-Datei heraus: hier einlesen statt abtippen
    const file = el("input", { type: "file", accept: ".json,application/json", hidden: "" });
    const state = el("small", { text: "Die Datei wird nur hier im Browser gelesen; gespeichert werden die beiden Werte." });
    file.addEventListener("change", async () => {
      try {
        const data = JSON.parse(await file.files[0].text()), part = data.web || data.installed || data;
        if (!part.client_id || !part.client_secret) throw new Error("In der Datei stehen keine Client-ID und kein Clientschlüssel.");
        form.querySelector("[name=client_id]").value = part.client_id; form.querySelector("[name=client_secret]").value = part.client_secret;
        const uris = part.redirect_uris || [], want = "http://localhost:8020/api/google/callback";
        state.textContent = "Übernommen. " + (uris.length && !uris.includes(want) ? `Achtung: Als Weiterleitungs-URI ist bei Google nicht ${want} eingetragen.` : "Jetzt speichern.");
      } catch (error) { state.textContent = "Nicht lesbar: " + error.message; }
      file.value = "";
    });
    form.append(el("div", { class: "wide", style: "display:grid;gap:6px;justify-items:start" }, file,
      el("button", { type: "button", class: "pill", text: "JSON-Datei von Google einlesen …", onclick: () => file.click() }), state));
  }
  $("account").showModal();
}
$("account-close").addEventListener("click", () => $("account").close());
$("account-save").addEventListener("click", async () => {
  const form = $("account-form"), werte = {};
  if (!form.reportValidity()) return;
  for (const input of form.querySelectorAll("[name]")) werte[input.name] = input.value;
  const button = $("account-save"); button.disabled = true;
  try {
    const saved = await post(editedAccount ? `/api/konten/${editedAccount.id}` : "/api/konten", { typ: accountSpec.typ, werte });
    $("account").close(); showAccounts();
    if (!accountSpec.pruefbar) toast("Gespeichert");
    else {
      toast("Gespeichert. Verbindung wird geprüft …");
      const out = await post(`/api/konten/${saved.id}/test`, {});
      toast(out.ok === false ? "Gespeichert, aber die Prüfung schlug fehl: " + out.meldung : out.meldung);
    }
  } catch (error) { toast("Nicht gespeichert: " + error.message); }
  button.disabled = false;
});

async function showAccounts(part) {
  part = showAccounts.part = part || showAccounts.part || "konten";
  viewKey = part;
  let data, settings; loading();
  try { data = await api("/api/konten"); settings = await api("/api/einstellungen"); } catch (error) { return toast(error.message); }
  const local = ["localhost", "127.0.0.1"].includes(location.hostname), nodes = [];
  // Claude als ein Block: Hauptschalter oben, darunter die Freigaben in Gruppen. Uebrige Schalter folgen als eigene Abschnitte.
  const save = async (key, value, box) => {
    try { await post("/api/einstellungen", { schluessel: key, wert: value }); await loadSenders();
      toast(key === "claude.gesperrt" ? (value ? "Onlinezugriff für Claude abgeschaltet" : "Onlinezugriff für Claude erlaubt") : value ? "Eingeschaltet" : "Ausgeschaltet"); showAccounts(); }
    catch (error) { if (box) box.checked = !box.checked; toast("Nicht gespeichert: " + error.message); } };
  const switchRow = (item, color) => {
    const box = el("input", { type: "checkbox", "aria-label": item.titel }); box.checked = item.wert;
    box.addEventListener("change", () => save(item.schluessel, box.checked, box));
    const row = el("div", { class: "item switch-row" + (item.ueberstimmt ? " muted" : ""), "data-key": item.schluessel }, box, el("div", {}, el("b", { text: item.titel }), item.hinweis ? el("small", { text: item.hinweis }) : null,
      item.ueberstimmt ? el("small", { class: "soon", text: item.ueberstimmt }) : null));
    row.style.setProperty("--act", color || "var(--termin)"); return row; };
  const claude = settings.filter((item) => item.bereich === "claude"), master = claude.find((item) => item.schluessel === "claude.gesperrt");
  if (master) {
    const below = claude.filter((item) => item !== master), allowed = !master.wert, on = below.filter((item) => item.wert).length;
    const sw = el("input", { type: "checkbox", id: "claude-master", "aria-label": "Onlinezugriff für Claude" }); sw.checked = allowed;
    sw.addEventListener("change", () => save("claude.gesperrt", !sw.checked, null));   // gespeichert wird "gesperrt", gezeigt wird "erlaubt"
    const all = async (value, button) => {
      if (value && button.dataset.sure !== "1") { button.dataset.sure = "1"; button.textContent = "Wirklich alles freigeben?"; return setTimeout(() => { button.dataset.sure = ""; button.textContent = "Alle anhaken"; }, 4000); }
      try { await post("/api/einstellungen/claude", { wert: value }); toast(value ? "Alle Freigaben eingeschaltet" : "Alle Freigaben ausgeschaltet"); showAccounts(); } catch (error) { toast("Nicht gespeichert: " + error.message); } };
    const groups = []; let group = null, body = null;
    for (const item of below) { if (item.gruppe !== group) { group = item.gruppe; body = el("section", { class: "panel" }, el("h3", { class: "group", text: group })); groups.push(body); } body.append(switchRow(allowed ? item : { ...item, ueberstimmt: "" })); }
    const box = el("section", { class: "claude-box" + (allowed ? "" : " off") },
      el("div", { class: "claude-master" }, sw, el("label", { for: "claude-master" }, el("b", { text: "Onlinezugriff für Claude" }),
        el("small", { text: allowed ? "Erlaubt. Es gilt deine Auswahl darunter." : "Abgeschaltet. Nichts geht an Anthropic; deine Auswahl darunter bleibt gespeichert und gilt wieder, sobald du den Zugriff erlaubst." }))),
      el("div", { class: "claude-all" }, el("span", { text: `${on} von ${below.length} Freigaben sind angehakt` }),
        el("button", { class: "pill", text: "Alle anhaken", onclick: (e) => all(true, e.currentTarget) }), el("button", { class: "pill", text: "Alle abhaken", onclick: (e) => all(false, e.currentTarget) })),
      el("div", { class: "panels" }, ...groups));
    nodes.push(el("h3", { class: "group", text: "Claude (Online-KI)" }), box);
  }
  let group = null;
  for (const item of settings.filter((item) => item.bereich !== "claude")) {
    if (item.gruppe !== group) { group = item.gruppe; nodes.push(el("h3", { class: "group", text: group })); }
    nodes.push(switchRow(item));
  }
  if (!local && location.protocol !== "https:")
    nodes.push(el("p", { class: "note", text: "Diese Verbindung im Heimnetz ist unverschlüsselt. Passwörter trägst du am sichersten direkt am Rechner ein, unter http://localhost:8020." }));
  const act = (text, run) => el("a", { href: "#", text, onclick: async (e) => { e.preventDefault();
    try { await run(e.target); } catch (error) { toast("Das hat nicht geklappt: " + error.message); } } });
  {   // welches lokale Modell welche Aufgabe uebernimmt
    let wahl = null;
    try { wahl = await api("/api/einstellungen/modelle"); } catch {}
    const read = wahl;
    if (wahl && wahl.modelle.length) {
      const known = (id) => wahl.modelle.find((m) => m.id === id) || {};
      nodes.push(el("h3", { class: "group", text: "Lokale KI" }), el("p", { class: "note", text: "Welches Modell auf diesem Rechner welche Aufgabe übernimmt, und ob es dabei erst nachdenkt. „Voreinstellung“ nimmt das Modell, das in der Messung für die Aufgabe am besten abschnitt, soweit es hier bereitsteht. Auf der Grafikkarte rechnet immer nur ein Modell: Wechselt eine Aufgabe das Modell, braucht die erste Antwort bis zu einer Minute länger. Nachdenken macht jede Antwort langsamer; im Gespräch wählst du es direkt neben dem Modell." }));
      for (const task of wahl.aufgaben) {
        const pick = el("select", { "aria-label": "Modell für " + task.titel, style: "max-width:100%" },
          el("option", { value: "", text: `Voreinstellung (${known(task.vorgabe).name || task.vorgabe})` }), ...wahl.modelle.map((m) => el("option", { value: m.id, text: m.name })));
        pick.value = task.wert;
        const note = el("small", {}), tell = () => { note.textContent = known(pick.value || task.vorgabe).hinweis || ""; };
        // Nachdenken fuer diese Hintergrundaufgabe: nur, wenn das Modell, das sie gerade uebernimmt, Stufen kennt. Im Gespraech steht die Wahl an der Eingabe.
        const think = el("select", { "aria-label": "Nachdenken für " + task.titel, hidden: "" });
        const levels = (t) => { think.replaceChildren(...t.denkstufen.map((l) => el("option", { value: l.wert, text: l.name }))); think.hidden = !t.denkstufen.length; if (t.denkstufen.length) think.value = t.denken; };
        const mine = (out) => out.aufgaben.find((t) => t.schluessel === task.schluessel);
        pick.addEventListener("change", async () => { tell(); try { levels(mine(await post("/api/einstellungen/modelle", { aufgabe: task.schluessel, wert: pick.value }))); toast(task.schluessel === "chat" ? "Gilt ab dem nächsten Gespräch." : "Gilt ab dem nächsten Schreiben."); } catch (error) { toast(error.message); showAccounts(); } });
        think.addEventListener("change", async () => { try { await post("/api/einstellungen/modelle", { aufgabe: task.schluessel, denken: think.value }); toast(think.value === "aus" ? "Gilt ab dem nächsten Schreiben." : "Gilt ab dem nächsten Schreiben. Jedes dauert damit spürbar länger."); } catch (error) { toast(error.message); showAccounts(); } });
        tell(); levels(task);
        nodes.push(el("div", { class: "item" }, el("div", {}, el("b", { text: task.titel }), el("small", { text: task.text }),
          el("div", { class: "row", style: "margin:8px 0 4px;padding:0;gap:8px;flex-wrap:wrap" }, pick, think), note,
          task.gespeichert && !task.wert ? el("small", { class: "soon", text: "Das zuletzt gewählte Modell ist gerade nicht erreichbar; bis dahin gilt die Voreinstellung." }) : null)));
      }
      if (wahl.fehlt.length) nodes.push(el("p", { class: "note", text: "Gerade nicht erreichbar: " + wahl.fehlt.map((g) => g.name).join("; ") + ". Der Modell-Server auf diesem Rechner läuft nicht." }));
    }
    let local = null;
    try { local = await api("/api/einstellungen/lokal"); } catch {}
    // Verdichten: Vorgaben fuer Chat und Karte (an der Eingabe jederzeit umstellbar) und Kurzfassungen langer Briefe
    const denseSettings = (local) => { const d = local.verdichten, k = local.kurzfassungen;
      const pickText = (key, value, options, label, name, help) => { const node = el("select", { "aria-label": label },
          ...options.map((o) => el("option", { value: o.wert, text: name(o), title: o.erklaerung || "" })));
        node.value = value; node.title = (options.find((o) => o.wert === value) || {}).erklaerung || "";
        node.addEventListener("change", async () => { try { await post("/api/einstellungen/lokal", { [key]: node.value }); toast("Gilt ab der nächsten Frage."); showAccounts(); }
          catch (error) { toast(error.message); showAccounts(); } }); return node; };
      const level = (o) => o.name.replace("Verdichten: ", "");
      const helpBox = el("div", { class: "chat-help", hidden: "" }, el("ul", {}, ...d.stufen.map((o) => el("li", {}, el("span", { class: "name", text: level(o) + ": " }), document.createTextNode(o.erklaerung)))),
        el("small", { text: d.hinweis }));
      const info = el("button", { class: "chat-info", type: "button", text: "i", title: "Was bedeuten die Stufen?", "aria-label": "Erklärung der Verdichtungsstufen", "aria-expanded": "false",
        onclick: () => { helpBox.hidden = !helpBox.hidden; info.setAttribute("aria-expanded", String(!helpBox.hidden)); } });
      return el("div", { class: "item" }, el("div", { style: "flex:1;min-width:0" }, el("b", { text: "Verdichten" }),
        el("small", { text: "Wie stark die App zu lange Briefe und Gespräche für ein Modell auf diesem Rechner verdichtet, statt sie abzuschneiden. Gilt für alle lokalen Modelle; an der Eingabe im Chat und an der Karte lässt es sich je Frage umstellen." }),
        el("div", { class: "row", style: "margin:8px 0 4px;padding:0;gap:8px;flex-wrap:wrap;align-items:center" },
          el("label", { class: "inline" }, document.createTextNode("Chat "), pickText("verdichten_chat", d.chat, d.stufen, "Verdichten im Chat", level)),
          el("label", { class: "inline" }, document.createTextNode("Karte "), pickText("verdichten_karte", d.karte, d.stufen, "Verdichten an der Karte", level)), info),
        helpBox,
        el("div", { class: "row", style: "margin:10px 0 4px;padding:0;gap:8px;flex-wrap:wrap;align-items:center" },
          el("label", { class: "inline" }, document.createTextNode("Kurzfassungen langer Briefe "),
            pickText("kurzfassungen", k.wert, k.wahl, "Kurzfassungen langer Briefe", (o) => ({ leerlauf: "im Leerlauf", nachts: "nur nachts", aus: "aus" })[o.wert] || o.wert))),
        el("small", { text: ((k.wahl.find((o) => o.wert === k.wert) || {}).erklaerung || "") + (k.offen === null || k.offen === undefined ? ""
          : k.offen ? ` Noch offen: ${plural(k.offen, "Abschnitt", "Abschnitte")} sehr langer Briefe.` : " Alle Abschnitte sehr langer Briefe haben eine Kurzfassung.") })));
    };
    if (local) {
      if (!(read && read.modelle.length)) nodes.push(el("h3", { class: "group", text: "Lokale KI" }));
      const choose = (key, options, label, text) => { const node = el("select", { "aria-label": label }, ...options.map((v) => el("option", { value: String(v), text: text(v) })));
        node.value = String(local[key]); node.addEventListener("change", async () => { try { await post("/api/einstellungen/lokal", { [key]: Number(node.value) }); toast("Gilt ab der nächsten Anfrage."); } catch (error) { toast(error.message); showAccounts(); } }); return node; };
      const minutes = (v) => v >= 60 ? `${v / 60} Std.` : `${v} Minuten`;
      nodes.push(el("div", { class: "item" }, el("div", {}, el("b", { text: "Gespräch hat Vorrang" }),
          el("small", { text: "So lange bleibt das Modell deines Gesprächs nach einer Antwort geladen, damit die nächste Frage nicht erst laden muss. Hintergrundarbeit, die ein anderes Modell braucht (Mails lesen, Verträge erkennen), wartet so lange. Danach geben die großen Modelle Grafikkarte und Arbeitsspeicher wieder frei." }),
          el("div", { class: "row", style: "margin:8px 0 4px;padding:0" }, choose("bereit", local.bereit_wahl, "Bereitzeit nach einer Antwort", (v) => v ? `${v} Minuten` : "Nicht warten")))),
        denseSettings(local),
        el("div", { class: "item" }, el("div", {}, el("b", { text: "Modell geladen lassen" }),
          el("small", { text: "So lange bleibt das Modell in Ollama nach der letzten Anfrage auf der Grafikkarte. Länger heißt: Der nächste Brief wartet nicht aufs Nachladen. Braucht ein anderes Modell die Karte, gibt BrainManager sie trotzdem sofort frei." }),
          el("div", { class: "row", style: "margin:8px 0 4px;padding:0" }, choose("haltezeit", local.haltezeit_wahl, "Haltezeit", minutes)))),
        el("div", { class: "item" }, el("div", {}, el("b", { text: "Kontextgröße" }),
          el("small", { text: `Wie viel Text ein Modell in Ollama auf einmal sieht: Schreiben, Verlauf und Antwort zusammen. Vorgabe ${local.kontext_vorgabe.toLocaleString("de-DE")} Token (ein mehrseitiger Brief). Größer hilft bei Fragen über einen ganzen Vorgang, braucht aber mehr Grafikspeicher; passt das Modell dann nicht mehr ganz auf die Karte, wird es langsamer. Die Messung unten zeigt, ob es knapp wird. Für Bonsai legt das Startskript die Größe fest (-Kontext).` }),
          el("div", { class: "row", style: "margin:8px 0 4px;padding:0" }, choose("kontext", local.kontext_wahl, "Kontextgröße", (v) => `${v.toLocaleString("de-DE")} Token${v === local.kontext_vorgabe ? " (Vorgabe)" : ""}`)))));
      const rows = local.messung.map((m) => { const item = el("div", { class: "item" }, el("div", { style: "flex:1;min-width:0" }, el("b", { text: m.modell || m.anbieter }),
        el("small", { text: [plural(m.anfragen, "Anfrage", "Anfragen"), `im Mittel ${m.sekunden_mittel.toLocaleString("de-DE")} s`,
          `Einlesen ${m.einlesen_mittel.toLocaleString("de-DE")} s` + (m.einlesen_tempo ? ` (${m.einlesen_tempo.toLocaleString("de-DE")} Token/s)` : ""),
          `Schreiben ${m.schreiben_mittel.toLocaleString("de-DE")} s` + (m.schreiben_tempo ? ` (${m.schreiben_tempo.toLocaleString("de-DE")} Token/s)` : ""),
          m.neu_geladen ? `${m.neu_geladen}× neu geladen (je ${(m.laden_mittel * m.anfragen / m.neu_geladen).toLocaleString("de-DE", { maximumFractionDigits: 1 })} s)` : ""].filter(Boolean).join(" · ") }),
        el("small", { text: [`Prompt im Mittel ${m.prompt_mittel.toLocaleString("de-DE")} Token, größter ${m.prompt_max.toLocaleString("de-DE")}` + (m.kontext ? ` von ${m.kontext.toLocaleString("de-DE")}` : ""),
          m.aus_cache_anteil ? `${Math.round(m.aus_cache_anteil * 100)} % aus dem Zwischenspeicher` : ""].filter(Boolean).join(" · ") }),
        m.knapp ? el("small", { class: "soon", text: `${plural(m.knapp, "Anfrage war", "Anfragen waren")} nah an der Kontextgrenze. Eine größere Kontextgröße hilft.` }) : null)); return item; });
      nodes.push(el("div", { class: "item" }, el("div", { style: "flex:1;min-width:0" }, el("b", { text: "Zeitmessung" }),
        el("small", { text: "Was die Modellserver zu den letzten Anfragen melden, seit dem letzten Start von BrainManager. Nur Mengen und Zeiten, keine Inhalte." }),
        rows.length ? el("div", { class: "filed-links" }, link("Messung leeren", async () => { try { await post("/api/einstellungen/lokal", { messung_leeren: true }); showAccounts(); } catch (error) { toast(error.message); } })) : el("small", { text: "Noch keine Anfrage gemessen." }))), ...rows);
    }
  }
  {   // Erinnerung per Mail an dich selbst (core/erinnerung.py): aus, bis du sie einschaltest
    let r = null;
    try { r = await api("/api/einstellungen/erinnerung"); } catch {}
    if (r) {
      const on = el("input", { type: "checkbox", "aria-label": "Erinnerung per Mail" }); on.checked = r.an;
      const from = el("select", { "aria-label": "Konto, über das gesendet wird" }, el("option", { value: "", text: r.absender.length ? "Konto wählen" : "Kein Konto kann senden" }),
        ...r.absender.map((a) => el("option", { value: a.id, text: a.name })));
      from.value = r.absender.some((a) => a.id === r.konto) ? r.konto : "";
      const to = el("input", { type: "email", placeholder: "deine Adresse", value: r.adresse, "aria-label": "Adresse für die Erinnerung", style: "flex:1;min-width:200px" });
      if (!to.value && r.absender.length === 1 && r.absender[0].adresse) to.value = r.absender[0].adresse;
      const store = async () => { try { await post("/api/einstellungen/erinnerung", { an: on.checked, konto: from.value, adresse: to.value.trim() }); toast(on.checked ? `Eingeschaltet: täglich ab ${r.uhrzeit} Uhr.` : "Gespeichert."); showAccounts(); }
        catch (error) { on.checked = false; toast("Nicht gespeichert: " + error.message); } };
      on.addEventListener("change", store); from.addEventListener("change", () => { if (on.checked) store(); });
      to.addEventListener("change", () => { if (on.checked) store(); });
      const probe = r.an ? link("Jetzt zur Probe senden", async () => { try { await post("/api/einstellungen/erinnerung/probe", {}); toast("Probe gesendet."); } catch (error) { toast(error.message); } }) : null;
      nodes.push(el("h3", { class: "group", text: "Erinnerung per Mail" }),
        el("p", { class: "note", text: `Einmal am Tag ab ${r.uhrzeit} Uhr, sobald BrainManager läuft: wie viele Karten im Eingang warten, wie viele Fristen in den nächsten sieben Tagen liegen und wann die nächste ist, was überfällig und für heute geplant ist. Nur Zahlen und Daten, keine Titel oder Inhalte von Schreiben. Ist nichts offen, kommt keine Mail.` }),
        el("div", { class: "item switch-row", "data-key": "erinnerung.mail" }, on, el("div", { style: "flex:1;min-width:0" }, el("b", { text: "Tägliche Erinnerung an dich senden" }),
          el("div", { class: "row", style: "margin:8px 0 4px;padding:0;gap:8px;flex-wrap:wrap" }, from, to),
          !r.versand_erlaubt ? el("small", { class: "soon" }, document.createTextNode("Braucht die Freigabe „E-Mails aus BrainManager versenden“. "), link("Dorthin", () => toSetting("mail.senden"))) : null,
          r.fehler ? el("small", { class: "soon", text: r.fehler }) : null,
          r.zuletzt ? el("small", { text: `Zuletzt: ${de(r.zuletzt)}` }) : null,
          r.vorschau ? el("small", { text: `So sähe der Betreff heute aus: „${r.vorschau.betreff}“` }) : el("small", { text: "Heute ist nichts offen; es käme keine Mail." }),
          probe ? el("div", { class: "filed-links" }, probe) : null)));
    }
  }
  {   // Sicherung: alles, was BrainManager selbst weiss, in eine Datei und zurueck
    let b = null;
    try { b = await api("/api/sicherung"); } catch {}
    if (b) {
      const size = (bytes) => bytes >= 1048576 ? (bytes / 1048576).toLocaleString("de-DE", { maximumFractionDigits: 1 }) + " MB" : Math.max(1, Math.round(bytes / 1024)) + " KB";
      const when = (iso) => iso ? `${de(iso.slice(0, 10))}, ${iso.slice(11, 16)} Uhr` : "unbekannt";
      const KIND = { auto: "täglich", vorher: "vor einer Wiederherstellung", hand: "von Hand" };
      const keys = el("input", { type: "checkbox", id: "sich-zugaenge" }), files = el("input", { type: "checkbox", id: "sich-anhaenge" }); files.checked = true;
      const daily = el("input", { type: "checkbox", id: "sich-taeglich" }); daily.checked = b.taeglich;
      daily.addEventListener("change", async () => { try { await post("/api/sicherung/taeglich", { wert: daily.checked }); toast(daily.checked ? "Es wird täglich gesichert." : "Tägliche Sicherung ausgeschaltet."); } catch (error) { toast(error.message); } });
      const make = el("button", { class: "pill", style: "height:40px;padding:0 16px;font-size:14px", text: "Jetzt sichern", onclick: async () => { make.disabled = true; make.textContent = "Sichere …";
        try { const out = await post("/api/sicherung", { zugaenge: keys.checked, anhaenge: files.checked }); toast(`Gesichert: ${out.name} (${size(out.groesse)})`); showAccounts(); } catch (error) { toast(error.message); make.disabled = false; make.textContent = "Jetzt sichern"; } } });
      const back = (s) => openSheet("Sicherung einspielen", () => { const sure = el("input", { type: "checkbox", id: "sich-sicher" }), withKeys = el("input", { type: "checkbox", id: "sich-zugaenge-zurueck" });
        const go = el("button", { class: "primary", text: "Wiederherstellen", onclick: async () => { if (!sure.checked) return toast("Bitte erst bestätigen, dass der jetzige Stand ersetzt wird."); go.disabled = true; go.textContent = "Stelle wieder her …";
          try { const out = await post("/api/sicherung/wiederherstellen", { name: s.name, zugaenge: withKeys.checked, bestaetigt: true }); closeSheet();
            toast(`Stand vom ${when(out.erstellt)} wiederhergestellt. Der Stand davor liegt als ${out.vorher}.` + ((out.uebersprungen || []).length ? ` Nicht übernommen (unbekannt): ${out.uebersprungen.join(", ")}.` : ""));
            setTimeout(() => location.reload(), (out.uebersprungen || []).length ? 6000 : 1800); }
          catch (error) { toast(error.message); go.disabled = false; go.textContent = "Wiederherstellen"; } } });
        return [el("p", { style: "margin:0", text: `Stand vom ${when(s.erstellt)} (${KIND[s.art] || s.art}, ${size(s.groesse)}): ${s.zeilen.toLocaleString("de-DE")} Einträge in ${s.tabellen} Tabellen` + (s.anhaenge ? `, ${s.anhaenge} Anhänge` : "") + (s.zugaenge ? ", mit Zugängen." : ".") }),
          el("p", { class: "note", style: "padding:0;margin:0", text: "Das ersetzt alles, was BrainManager jetzt weiß: Karten, Vorgänge, Verträge, Zuordnungen, Kommentare, Termine, Wissen, Regeln, Zahlungen, Splitwise-Karten und Einstellungen. Was seit dieser Sicherung dazukam, ist danach weg. Vorher sichert die App den jetzigen Stand, damit du zurück kannst. Die Dokumente in Paperless bleiben unberührt." }),
          s.zugaenge ? el("label", { class: "check", for: withKeys.id, style: "display:flex;gap:8px;align-items:center" }, withKeys, document.createTextNode("Auch die Zugänge zurückholen (Postfächer, Kalender, Google, Splitwise)")) : null,
          el("label", { class: "check", for: sure.id, style: "display:flex;gap:8px;align-items:center;font-weight:650" }, sure, document.createTextNode("Ich weiß, dass der jetzige Stand ersetzt wird.")),
          el("div", { class: "sheet-acts draft-acts" }, go)]; });
      nodes.push(el("h3", { class: "group", text: "Sicherung" }), el("p", { class: "note", text: `Sichert, was BrainManager selbst weiß (Karten, Vorgänge, Verträge, Termine, Wissen, Zahlungen, Splitwise-Karten, Einstellungen), in den Ordner ${b.ordner}. Die Dokumente selbst liegen in Paperless und sind davon nicht betroffen. Liegt der Ordner auf derselben Platte wie die Daten, schützt er nicht vor einem Plattenschaden; der Ordner lässt sich in der .env mit BM_SICHERUNG_DIR verlegen.` }),
        el("div", { class: "item switch-row" }, daily, el("div", {}, el("b", { text: "Täglich sichern" }), el("small", { text: `Einmal am Tag, ohne Zugänge, mit Anhängen. Die letzten ${b.behalten} täglichen Sicherungen bleiben liegen, ältere werden gelöscht; von Hand angelegte bleiben immer.` }))),
        el("div", { class: "item" }, el("div", { style: "flex:1;min-width:0;display:grid;gap:8px" }, el("b", { text: "Jetzt sichern" }),
          el("label", { for: files.id, style: "display:flex;gap:8px;align-items:center;font-size:14px" }, files, document.createTextNode("Mail-Anhänge mitsichern")),
          el("label", { for: keys.id, style: "display:flex;gap:8px;align-items:center;font-size:14px" }, keys, document.createTextNode("Auch die Zugänge (Passwörter der Postfächer und Kalender, Google-Token, Splitwise-Schlüssel). Nur, wenn der Sicherungsordner geschützt ist.")),
          el("div", {}, make))),
        b.fehler ? el("p", { class: "note", style: "color:var(--reject);font-weight:650", text: b.fehler }) : null,
        ...(b.sicherungen.length ? b.sicherungen.slice(0, 20).map((s) => { const item = el("div", { class: "item" }, el("div", { style: "flex:1;min-width:0" }, el("b", { text: when(s.erstellt) }),
            el("small", { text: [KIND[s.art] || s.art, size(s.groesse), `${s.zeilen.toLocaleString("de-DE")} Einträge`, s.zahlungen ? plural(s.zahlungen, "Zahlung", "Zahlungen") : null,
              s.karten ? plural(s.karten, "Splitwise-Karte", "Splitwise-Karten") : null, s.anhaenge ? plural(s.anhaenge, "Anhang", "Anhänge") : null, s.zugaenge ? "mit Zugängen" : null].filter(Boolean).join(" · ") }),
            el("div", { class: "filed-links" }, el("a", { href: `/api/sicherung/${encodeURIComponent(s.name)}`, text: "Herunterladen" }), s.lesbar ? link("Wiederherstellen", () => back(s)) : el("small", { text: "nicht lesbar" }))));
            item.style.setProperty("--act", s.art === "auto" ? "var(--ablegen)" : "var(--todo)"); return item; })
          : [el("p", { class: "note", text: "Noch keine Sicherung." })]));
    }
  }
  {   // wie viel der Graph auf einmal zeigt
    let caps = null;
    try { caps = (await api("/api/einstellungen/graph")).grenzen; } catch {}
    if (caps) {
      nodes.push(el("h3", { class: "group", text: "Graph" }), el("p", { class: "note", text: "Wie viele Knoten und Nachbarn der Graph auf einmal zeigt. Nach oben ist jeder Wert erlaubt, auch „keine Grenze“. Ab einigen hundert Knoten wird die Ansicht unübersichtlich und ordnet sich langsamer an, am Handy früher als am Rechner." }));
      for (const cap of caps) {
        const box = el("input", { type: "number", min: String(cap.min), step: "1", inputmode: "numeric", "aria-label": cap.titel, style: "width:110px;border:1px solid var(--line);background:var(--field);color:inherit;font:inherit;border-radius:10px;padding:8px 10px" });
        const free = el("input", { type: "checkbox", id: "graph-frei-" + cap.schluessel }), state = el("small", {});
        const show = () => { free.checked = cap.wert === 0; box.disabled = free.checked; box.value = free.checked ? "" : String(cap.wert); box.placeholder = free.checked ? "–" : "";
          state.textContent = `Standard ${cap.standard}` + (cap.wert === 0 ? ", gerade ohne Grenze" : ""); reset.hidden = cap.wert === cap.standard; };
        const save = async (value) => { if (!Number.isFinite(value)) return show();
          try { const out = await post("/api/einstellungen/graph", { schluessel: cap.schluessel, wert: Math.round(value) }); cap.wert = out.wert;
            toast(out.wert === 0 ? `${cap.titel}: keine Grenze` : out.wert === Math.round(value) ? `${cap.titel}: ${out.wert}` : `${cap.titel}: ${out.wert} (kleinster sinnvoller Wert)`); }
          catch (error) { toast("Nicht gespeichert: " + error.message); }
          show(); };
        box.addEventListener("change", () => box.value.trim() === "" ? show() : save(Number(box.value)));
        free.addEventListener("change", () => save(free.checked ? 0 : cap.standard));
        const reset = el("a", { href: "#", text: "Standard", onclick: (e) => { e.preventDefault(); save(cap.standard); } });
        show();
        nodes.push(el("div", { class: "item" }, el("div", { style: "flex:1;min-width:0" }, el("b", { text: cap.titel }), el("small", { text: cap.hinweis }),
          el("div", { style: "display:flex;flex-wrap:wrap;gap:8px 14px;align-items:center;margin-top:8px" }, box,
            el("label", { for: free.id, style: "display:inline-flex;gap:8px;align-items:center;font-size:14px" }, free, document.createTextNode("Keine Grenze")), state, reset))));
      }
    }
  }
  {   // eigene Kategorien: Name und Beschreibung gehen woertlich in die Anweisung an die KI
    let changes = [];
    try { changes = await api("/api/aenderungen"); } catch {}
    nodes.push(el("h3", { class: "group", text: "Sammeländerungen" }), el("p", { class: "note", text: changes.length ? "Was Claude oder der Chat auf einmal geordnet haben. Zurücknehmen setzt Schlagworte und Vorgänge der betroffenen Schreiben auf den Stand davor." : "Noch keine. Ordnet Claude oder der Chat mehrere Schreiben auf einmal, steht das hier und lässt sich zurücknehmen." }));
    for (const c of changes.slice(0, 12)) {
      const when = `${de(c.zeit.slice(0, 10))}, ${c.zeit.slice(11, 16)} Uhr`;
      const item = el("div", { class: "item" }, el("div", {}, el("b", { text: c.was }), el("small", { text: `${when} · ${c.quelle}` + (c.zurueckgenommen ? " · zurückgenommen" : "") }),
        c.zurueckgenommen ? null : act("Zurücknehmen", async (a) => { if (a.dataset.sure !== "1") { a.dataset.sure = "1"; a.textContent = "Wirklich zurücknehmen?"; return; }
          const out = await post(`/api/aenderungen/${c.id}/zuruecknehmen`, {}); toast(`${out.zurueckgesetzt} Schreiben auf den Stand davor gesetzt`); showAccounts(); })));
      item.style.setProperty("--act", c.zurueckgenommen ? "var(--ablegen)" : "var(--termin)"); nodes.push(item);
    }
    let quality = [];
    try { quality = await api("/api/einstellungen/kartenqualitaet"); } catch {}
    nodes.push(el("h3", { class: "group", text: "Wie gut treffen die Karten?" }), el("p", { class: "note", text: quality.length ? "Je Lesemodell: was aus seinen Vorschlägen wurde. Die Quote ist der Anteil der Karten, die du ausgeführt hast, an allen, die du entschieden hast." : "Noch keine Zahlen. Gezählt wird ab jetzt, je Lesemodell: wie oft du eine Karte ausführst, änderst oder nur ablegst." }));
    for (const q of quality) {
      const item = el("div", { class: "item" }, el("div", {}, el("b", { text: q.modell + (q.quote === null ? "" : ` · ${q.quote} % ausgeführt`) }),
        el("small", { text: [`${plural(q.ausgefuehrt, "Karte", "Karten")} ausgeführt` + (q.davon_geaendert ? ` (${q.davon_geaendert} nach Änderung)` : ""), `${q.nur_abgelegt} nur abgelegt`, q.offen ? `${q.offen} noch offen` : null].filter(Boolean).join(" · ") }),
        el("small", { text: `Ohne Karte: ${q.zur_kenntnis} zur Kenntnis abgelegt, ${q.ohne_beleg} abgelegt, weil der Beleg fehlte.` })));
      item.style.setProperty("--act", "var(--todo)"); nodes.push(item);
    }
    let rules = [];
    try { rules = await api("/api/regeln"); } catch {}
    const RULE_TEXT = { ablegen: "Schreiben werden ohne Karte abgelegt", karte: "Schreiben kommen immer als Karte", nicht_fragen: "Keine Frage mehr zu diesem Absender" };
    nodes.push(el("h3", { class: "group", text: "Regeln für Absender" }), el("p", { class: "note", text: rules.length ? "Diese Regeln sind aus deinen Antworten entstanden. Entfernst du eine, entscheidet wieder die App je Schreiben." : "Noch keine. Wischst du dreimal hintereinander Karten desselben Absenders nach links, fragt die App, ob sie dessen Schreiben künftig ohne Karte ablegen soll." }));
    for (const r of rules) {
      const item = el("div", { class: "item" }, el("div", {}, el("b", { text: r.name }), el("small", { text: `${RULE_TEXT[r.regel] || r.regel} · seit ${de(r.seit)}${r.name !== r.absender ? " · " + r.absender : ""}` }),
        act("Entfernen", async () => { await post("/api/regeln", { absender: r.absender, regel: "aufheben" }); toast("Regel entfernt"); showAccounts(); })));
      item.style.setProperty("--act", "var(--ablegen)"); nodes.push(item);
    }
    let assign = [];
    try { assign = await api("/api/zuordnungsregeln"); } catch {}
    nodes.push(el("h3", { class: "group", text: "Zuordnungsregeln" }), el("p", { class: "note", text: assign.length ? "Schreiben dieser Absender gehen von selbst zum genannten Vorgang oder Vertrag. Entfernst du eine Regel, bleibt, was sie schon zugeordnet hat." : "Noch keine. Ordnest du dreimal Schreiben desselben Absenders demselben Vorgang oder Vertrag zu, fragt die App, ob das künftig von selbst passieren soll." }));
    for (const r of assign) {
      const item = el("div", { class: "item" }, el("div", {}, el("b", { text: r.regel === "aktiv" ? `${r.name} → ${r.ziel_titel}` : r.name }),
        el("small", { text: r.regel === "aktiv" ? `${r.ziel_art === "vorgang" ? "Vorgang" : "Vertrag"} · seit ${de(r.seit)} · ${plural(r.zugeordnet, "Schreiben", "Schreiben")} von der Regel zugeordnet` : `Keine Frage mehr zu „${r.ziel_titel}“` }),
        act("Entfernen", async () => { await post("/api/zuordnungsregeln", { absender: r.absender, ziel: r.ziel, regel: "aufheben" }); toast("Regel entfernt"); showAccounts(); })));
      item.style.setProperty("--act", "var(--termin)"); nodes.push(item);
    }
    let cats = [];
    try { cats = await api("/api/kategorien"); } catch {}
    nodes.push(el("h3", { class: "group", text: "Eigene Kategorien" }), el("p", { class: "note", text: "Mitgeliefert: " + cats.filter((c) => !c.eigen).map((c) => c.name).join(", ") + ". Die Beschreibung einer eigenen Kategorie sagt der KI, welche Schreiben dorthin gehören. Neue Kategorien sind für Claude gesperrt, bis du sie oben freigibst." }));
    for (const c of cats.filter((c) => c.eigen)) {
      const item = el("div", { class: "item" }, el("div", {}, el("b", { text: c.name }), el("small", { text: c.beschreibung || "ohne Beschreibung" }),
        act("Entfernen", async (a) => { if (a.dataset.sure !== "1") { a.dataset.sure = "1"; a.textContent = "Wirklich entfernen?"; return; }
          await api("/api/kategorien/" + encodeURIComponent(c.name), { method: "DELETE" }); toast("Kategorie entfernt"); showAccounts(); })));
      item.style.setProperty("--act", "var(--termin)"); nodes.push(item);
    }
    const name = el("input", { placeholder: "Name, z. B. Garten", "aria-label": "Name der Kategorie", style: "flex:0 1 170px" });
    const text = el("input", { placeholder: "Was gehört hinein? z. B. Pacht, Kleingartenverein", "aria-label": "Beschreibung" });
    nodes.push(el("div", { class: "row" }, name, text, el("button", { text: "Hinzufügen", onclick: async () => {
      if (!name.value.trim()) return name.focus();
      try { await post("/api/kategorien", { name: name.value, beschreibung: text.value }); toast("Kategorie angelegt"); showAccounts(); } catch (error) { toast("Nicht angelegt: " + error.message); } } })));
  }
  const cutAt = nodes.length;   // davor: Einstellungen und Kategorien, danach: Konten
  if (data.schutz && (data.schutz.datei || data.schutz.schluessel)) {   // wie die Zugangsdaten auf der Platte liegen
    const g = data.schutz, text = g.gesperrt ? "Die Zugangsdaten sind verschlüsselt, aber der Schlüssel fehlt oder passt nicht (BM_KONTEN_SCHLUESSEL in der .env). Bis das stimmt, sind die Zugänge nicht nutzbar und werden nicht überschrieben."
      : g.verschluesselt ? "Die Zugangsdaten liegen verschlüsselt auf der Platte. Der Schlüssel steht in der .env, nicht im Datenordner."
      : g.schluessel && !g.bibliothek ? "In der .env steht ein Schlüssel, aber die Verschlüsselung ist noch nicht installiert. Ein Neustart des Dienstes holt das nach."
      : g.schluessel_zu_kurz ? "Der Schlüssel in der .env ist zu kurz und wird nicht benutzt. scripts\\konten_schluessel.ps1 legt einen passenden an."
      : "Die Zugangsdaten liegen unverschlüsselt im Datenordner. Mit einem Schlüssel in der .env (scripts\\konten_schluessel.ps1) werden sie verschlüsselt abgelegt.";
    nodes.push(el("p", { class: "note" + (g.gesperrt ? "" : " quiet"), text }));
  }
  for (const spec of data.typen) {
    const mine = data.konten.filter((k) => k.typ === spec.typ);
    nodes.push(el("h3", { class: "group", text: spec.titel }), spec.hinweis ? el("p", { class: "note", text: spec.hinweis }) : null);
    for (const k of mine) {
      const info = k.quelle === "env" ? k.info : [k.werte.user, k.werte.host || k.werte.url].filter(Boolean).join(" auf ");
      const item = el("div", { class: "item" }, el("div", {},
        el("b", {}, document.createTextNode(k.name), k.quelle === "env" ? el("span", { class: "chip", text: "aus der .env" }) : null),
        el("small", { text: info || "" }),
        ...(k.quelle === "env" ? [el("small", { text: "Nur in der Datei .env änderbar." })] : [
          act("Bearbeiten", () => openAccount(spec, k)),
          spec.pruefbar ? act("Prüfen", async (link) => { link.textContent = "Prüfe …"; const out = await post(`/api/konten/${k.id}/test`, {}); link.textContent = "Prüfen"; toast(out.meldung); }) : null,
          act("Entfernen", async (link) => {
            if (link.dataset.sure !== "1") { link.dataset.sure = "1"; link.textContent = "Wirklich entfernen? Die Zugangsdaten sind dann gelöscht."; return; }
            await api(`/api/konten/${k.id}`, { method: "DELETE" }); toast("Konto entfernt"); showAccounts(); })])));
      item.style.setProperty("--act", "var(--termin)");
      nodes.push(item);
    }
    if (!(spec.einmalig && mine.length)) nodes.push(el("button", { class: "add", text: spec.titel + " hinzufügen", onclick: () => openAccount(spec, null) }));
    if (spec.anmeldung && mine.length) {   // Anmeldung im Browser, z. B. Google-Konten
      const login = spec.anmeldung;
      nodes.push(el("h3", { class: "group", text: login.titel }), el("p", { class: "note", text: login.hinweis }));
      for (const linked of spec.verbunden) {
        const item = el("div", { class: "item" }, el("div", {}, el("b", { text: linked.name }), el("small", { text: linked.info || "" }),
          act("Trennen", async (link) => {
            if (link.dataset.sure !== "1") { link.dataset.sure = "1"; link.textContent = "Wirklich trennen?"; return; }
            await api(login.trennen + encodeURIComponent(linked.name), { method: "POST" }); toast("Getrennt"); showAccounts(); })));
        item.style.setProperty("--act", "var(--termin)");
        nodes.push(item);
      }
      const name = el("input", { placeholder: "Name für das Konto, z. B. Privat", "aria-label": "Name des Kontos" });
      const ticks = (login.optionen || []).map((o) => { const box = el("input", { type: "checkbox", value: o.wert }); box.checked = !!o.an;
        return el("label", {}, box, el("span", { text: o.label })); });
      if (ticks.length) nodes.push(el("div", { class: "choose" }, ...ticks));
      nodes.push(el("div", { class: "connect" }, name, el("button", { text: "Verbinden", onclick: () => {
        const chosen = ticks.map((t) => t.firstChild).filter((b) => b.checked).map((b) => b.value);
        if (!name.value.trim()) return name.focus();
        if (ticks.length && !chosen.length) return toast("Bitte mindestens einen Dienst ankreuzen.");
        if (!local) return toast("Bitte am Rechner selbst öffnen: http://localhost:8020");
        location.href = login.start + encodeURIComponent(name.value.trim()) + (chosen.length ? "&dienste=" + chosen.join(",") : ""); } })));
    }
  }
  let mine = part === "einstellungen" ? nodes.slice(0, cutAt) : nodes.slice(cutAt);
  const claudeBlock = part === "einstellungen" && mine[1] && mine[1].classList.contains("claude-box") ? mine.splice(0, 2) : [];
  let jump = null;
  if (part === "einstellungen") {   // was du oft brauchst, steht oben; Claude (viele Freigaben, selten geaendert) am Ende. Sprungmarken oben.
    const sections = []; for (const node of mine.filter(Boolean)) { if (node.matches && node.matches("h3.group")) sections.push([node]); else if (sections.length) sections[sections.length - 1].push(node); else sections.push([node]); }
    const FIRST = ["Lokale KI", "Erinnerung per Mail"], name = (s) => s[0].matches && s[0].matches("h3.group") ? s[0].textContent : "";
    sections.sort((a, b) => (FIRST.includes(name(a)) ? FIRST.indexOf(name(a)) : FIRST.length) - (FIRST.includes(name(b)) ? FIRST.indexOf(name(b)) : FIRST.length));
    mine = sections.flat();
    const heads = [...sections.map((s) => s[0]).filter((n) => n.matches && n.matches("h3.group")), ...claudeBlock.slice(0, 1)];
    jump = el("nav", { class: "jump", "aria-label": "Abschnitte" }, ...heads.map((h) => el("a", { href: "#", text: h.textContent, onclick: (e) => { e.preventDefault(); h.scrollIntoView({ block: "start", behavior: "smooth" }); } })));
  }
  $("list").replaceChildren(el("div", { class: "view-head" }, el("div", { class: "hello" }, el("h2", { text: part === "einstellungen" ? "Einstellungen" : "Konten" }),
    el("p", { text: part === "einstellungen" ? "Was nach außen wirkt, ist aus, bis du es einschaltest." : "Zugänge zu Mail und Kalender. Passwörter bleiben auf diesem Rechner." }))), ...(jump ? [jump] : []), ...panels(mine), ...claudeBlock);
  if (part === "einstellungen") api("/api/stand").then((v) => { if (current() !== "settings") return;   // welcher Stand laeuft: hilft, wenn nach einem Update etwas anders ist als erwartet
    $("list").append(el("p", { class: "note quiet", id: "stand-zeile", text: ["Stand der App: " + (v.version || "unbekannt"), v.version_vom && "vom " + de(v.version_vom.slice(0, 10)), v.seit && "Dienst läuft seit " + de(v.seit.slice(0, 10)) + " " + v.seit.slice(11, 16) + " Uhr"].filter(Boolean).join(" · ") })); }).catch(() => {});
  if (settingsFocus) {   // von woanders hierher geschickt: den Schalter zeigen
    const row = document.querySelector(`#list [data-key="${CSS.escape(settingsFocus)}"]`); settingsFocus = "";
    if (row) { row.scrollIntoView({ block: "center" }); row.classList.add("focus-row"); setTimeout(() => row.classList.remove("focus-row"), 2500); }
  }
}
let settingsFocus = "";
function toSetting(key) { settingsFocus = key; tab("settings"); }

const TABS = ["today", "inbox", "threads", "contracts", "calendar", "mails", "graph", "tax", "payments", "splitwise", "knowledge", "search", "import", "accounts", "settings", "more"];
let pane = null;   // Desktop: Spalte, in der die Zeitleiste eines Vorgangs neben dem Graphen steht
let viewKey = "";   // welche Ansicht gerade in der Liste steht
{ const list = $("list"), replace = list.replaceChildren.bind(list); let shownKey = null;
  list.replaceChildren = (...nodes) => { const real = nodes.length > 1 || (nodes.length === 1 && !nodes[0].classList?.contains("status"));
    if (real && typeof subNav === "function" && !nodes.some((n) => n?.classList?.contains("subnav"))) { const sub = subNav(current()); if (sub) nodes = [sub, ...nodes]; }   // Unterreiter von Ablage und Werkzeuge
    const y = list.scrollTop, same = shownKey === viewKey && real;
    replace(...nodes); if (real) shownKey = viewKey; else if (!nodes.length) shownKey = null;
    list.scrollTop = same ? y : (real ? 0 : list.scrollTop);
    if (real) setTimeout(() => dispatchEvent(new Event("bm-ansicht"))); }; }
