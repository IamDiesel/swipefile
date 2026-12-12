// ---- Zahlungen: Kontoauszug einlesen, wischen, nach Splitwise teilen ---------------------------------
let payView = { result: null };
const payDay = (iso) => { const [y, m, d] = iso.split("-"); return `${d}.${m}.${y}`; };
const longDay = (iso) => dayDate(iso).toLocaleDateString("de-DE", { weekday: "long", day: "numeric", month: "long", year: "numeric" });
const PAY_STATE = { geteilt: "in Splitwise", schon_drin: "war schon in Splitwise", nicht_teilen: "nicht geteilt", vorgemerkt: "zum Teilen vorgemerkt" };
let payFilter = { q: "", richtung: "", monat: "", splitwise: "", limit: 100 };
const WHO_OFFERED = { ich: "dir", lokale_ki: "der lokalen KI", online_ki: "der Online-KI im Chat", claude: "Claude" };
const WHO_DECIDED = { ich: "von dir", automatisch: "automatisch", lokale_ki: "von der lokalen KI", online_ki: "von der Online-KI", claude: "von Claude" };
const CARD_STATE = { offen: "Splitwise: offen", vorgemerkt: "Splitwise: vorgemerkt", geteilt: "in Splitwise geteilt", schon_drin: "war schon in Splitwise", nicht_teilen: "Splitwise: nicht geteilt" };
async function showPayments() {   // alle Umsaetze aus dem Kontoauszug: einlesen, suchen, zuordnen
  viewKey = "payments"; loading();
  const params = new URLSearchParams({ q: payFilter.q, richtung: payFilter.richtung, monat: payFilter.monat, splitwise: payFilter.splitwise, limit: String(payFilter.limit) });
  let data; try { data = await api("/api/zahlungen?" + params); } catch (error) { return toast(error.message); }
  if (viewKey !== "payments") return;
  const again = () => showPayments();
  const file = el("input", { type: "file", accept: ".csv,.txt,text/csv", hidden: "" });
  file.addEventListener("change", async () => {
    const chosen = file.files[0]; file.value = ""; if (!chosen) return;
    payUpload(chosen, false, again);
  });
  let result = null;
  if (payView.result) {
    const r = payView.result, a = r.abgleich || {}, amazon = (r.quellen || {}).amazon || 0;
    const parts = [(r.neu ? plural(r.neu, "neue Zahlung", "neue Zahlungen") : "Keine neue Zahlung") + (r.von ? ` vom ${payDay(r.von)} bis ${payDay(r.bis)}` : ""),
      r.eingaenge ? `davon ${plural(r.eingaenge, "Eingang", "Eingänge")}` : "", amazon ? `${amazon} von Amazon` : "",
      r.karten ? `${plural(r.karten, "neue Splitwise-Karte", "neue Splitwise-Karten")}` : "", a.sicher ? `${a.sicher} davon schon in Splitwise` : "",
      r.doppelt ? `${r.doppelt} schon bekannt` : "", r.vermutlich_doppelt ? `${r.vermutlich_doppelt} vermutlich doppelt, nicht eingelesen` : "", r.vorgemerkt ? (r.vorgemerkt === 1 ? "1 noch nicht gebuchte kommt mit dem nächsten Auszug" : `${r.vorgemerkt} noch nicht gebuchte kommen mit dem nächsten Auszug`) : "",
      r.unlesbar ? `${r.unlesbar} Zeilen nicht lesbar` : "", r.abgleich_fehler ? `Abgleich mit Splitwise nicht möglich: ${r.abgleich_fehler}` : ""].filter(Boolean);
    result = el("div", { class: "pay-result" }, el("span", { text: parts.join(" · ") + ". " }),
      r.karten ? link("Zu den Splitwise-Karten", () => tab("splitwise")) : null,
      r.vermutlich_doppelt ? el("p", { style: "margin:8px 0 0" }, document.createTextNode(`Vermutlich doppelt heißt: Am selben Tag liegt schon eine Buchung mit gleichem Betrag und Empfänger in der Ablage, nur Verwendungszweck oder Referenz lauten anders. Das passiert, wenn du ein anderes Exportformat lädst. Zum Beispiel: ${r.vermutlich_beispiele.map((x) => `${payDay(x.datum)} ${x.richtung === "ab" ? "−" : "+"}${eur(x.betrag)} ${x.empfaenger}`).join("; ")}. `),
        payView.file ? (() => { const a = link("Trotzdem einlesen", () => { if (a.dataset.sure) return payUpload(payView.file, true, again); a.dataset.sure = "1"; a.textContent = `Wirklich ${r.vermutlich_doppelt} zusätzlich einlesen? Noch einmal tippen`; }); return a; })() : null) : null);
  }
  const search = el("input", { type: "search", placeholder: "Empfänger, Verwendungszweck, Produkt, Betrag", value: payFilter.q, "aria-label": "Zahlungen durchsuchen", enterkeyhint: "search" });
  search.addEventListener("input", () => { clearTimeout(search.t); search.t = setTimeout(() => { payFilter.q = search.value; payFilter.limit = 100; const at = search.selectionStart;
    showPayments().then(() => { const box = document.querySelector(".pay-tools input[type=search]"); if (box) { box.focus(); box.setSelectionRange(at, at); } }); }, 300); });
  const pick = (key, options, label) => { const node = el("select", { "aria-label": label }, ...options.map(([value, text]) => el("option", { value, text })));
    node.value = payFilter[key]; node.addEventListener("change", () => { payFilter[key] = node.value; payFilter.limit = 100; again(); }); return node; };
  const monthName = (m) => new Date(m + "-15T12:00:00").toLocaleDateString("de-DE", { month: "long", year: "numeric" });
  const tools = el("div", { class: "pay-tools" }, search, pick("richtung", [["", "Alle"], ["ab", "Abbuchungen"], ["ein", "Eingänge"]], "Richtung"),
    pick("monat", [["", "Alle Monate"], ...data.monate.map((m) => [m, monthName(m)])], "Monat"),
    pick("splitwise", [["", "Splitwise: alle"], ["drin", "In Splitwise"], ["offen", "Splitwise: offen"], ["nicht", "Nicht geteilt"], ["ohne", "Ohne Splitwise-Karte"]], "Splitwise"));
  const row = (z) => { const sign = z.richtung === "ab" ? "−" : "+", items = (z.bestellung || {}).artikel || [];
    const item = el("div", { class: "pay-row pay-item", role: "button", tabindex: "0", title: "Ansehen, zuordnen und kommentieren" },
      el("div", {}, el("b", { text: z.titel }),
        el("small", { text: [payDay(z.datum), z.empfaenger !== z.titel ? z.empfaenger : "", items.length ? "" : z.zweck.slice(0, 90)].filter(Boolean).join(" · ") }),
        items.length ? el("small", { text: items.map((i) => `${i.menge}× ${i.name}`).join(" · ").slice(0, 200) }) : null,
        z.karte || z.haengt_an.length || z.quelle === "manuell" ? el("div", { class: "pay-chips" }, z.quelle === "manuell" ? el("span", { class: "chip", text: "von Hand eingetragen" }) : null, z.karte ? el("span", { class: "chip", text: CARD_STATE[z.karte.stand] || "Splitwise" }) : null,
          ...z.haengt_an.map((t) => el("span", { class: "chip", text: `${t.art_name}: ${t.titel}` }))) : null),
      el("div", { class: "side-val" }, el("b", { class: z.richtung === "ab" ? "out" : "in", text: `${sign}${eur(z.betrag)}` })));
    const go = () => openArtifact(z.adresse, again); item.addEventListener("click", go); item.addEventListener("keydown", (e) => { if (e.key === "Enter") go(); });
    return item; };
  const nodes = [el("div", { class: "view-head" }, el("div", { class: "hello" }, el("h2", { text: "Zahlungen" }),
      el("p", { text: "Alle gebuchten Umsätze aus deinem Kontoauszug. Jede Zahlung lässt sich an Vorgänge, Verträge, Termine und Aufgaben hängen und als Splitwise-Karte vorlegen." }))),
    el("div", { class: "pay-top" }, file, el("button", { class: "pill", text: "Kontoauszug (CSV) hochladen", onclick: () => file.click() }), link("Zahlung von Hand eintragen", () => payManual(again)), link("Zu den Splitwise-Karten", () => tab("splitwise"))),
    result, tools,
    el("p", { class: "pay-count", text: data.anzahl ? `${plural(data.anzahl, "Zahlung", "Zahlungen")} · Abbuchungen ${eur(data.summe_ab)} · Eingänge ${eur(data.summe_ein)}` : "" }),
    data.zahlungen.length ? el("div", { class: "pay-list" }, ...data.zahlungen.map(row))
      : el("p", { class: "note", text: payFilter.q || payFilter.richtung || payFilter.monat || payFilter.splitwise ? "Keine Zahlung passt zu Suche und Filter." : "Noch keine Zahlungen. Lade im Online-Banking deine Umsätze als CSV herunter (bei Sparkassen und der BW-Bank „Excel (CSV-CAMT V2)“) und hier hoch." }),
    data.anzahl > data.zahlungen.length ? el("div", { class: "pay-top" }, el("button", { class: "pill", text: "Weitere laden", onclick: () => { payFilter.limit += 200; again(); } })) : null];
  if (data.importe.length) nodes.push(el("h3", { class: "group", text: "Letzte Importe" }), el("div", { class: "pay-list" }, ...data.importe.map((i) =>
    el("div", { class: "pay-row" }, el("div", {}, el("b", { text: i.datei }), el("small", { text: `${new Date(i.zeit).toLocaleString("de-DE", { dateStyle: "medium", timeStyle: "short" })} · ${plural(i.neu, "Zahlung", "Zahlungen")}` })),
      el("div", { class: "side-val" }, link("Rückgängig", async (a) => { if (a.dataset.sure !== "1") { a.dataset.sure = "1"; a.textContent = "Wirklich entfernen?"; return; }
        try { const out = await post(`/api/zahlungen/import/${i.id}/rueckgaengig`, {}); payView.result = null; toast(`${plural(out.entfernt, "Zahlung", "Zahlungen")} entfernt.` + (out.behalten ? ` ${out.behalten} bleiben, weil du sie entschieden, vorgelegt, zugeordnet oder kommentiert hast.` : "")); again(); } catch (error) { toast(error.message); } }))))));
  $("list").replaceChildren(...nodes.filter(Boolean));
}
async function showSplitwise() {
  viewKey = "splitwise"; loading();
  let data; try { data = await api("/api/splitwise"); } catch (error) { return toast(error.message); }
  if (viewKey !== "splitwise") return;
  $("n-splitwise").textContent = data.offen.length || "";
  const sw = data.splitwise, again = () => showSplitwise(); payState = sw; sw.mails = data.mails || {};
  // Splitwise: wohin geteilt wird
  const state = el("div", { class: "pay-state" });
  if (!sw.eingerichtet) { state.classList.add("warn"); state.append(el("span", { text: "Splitwise ist noch nicht verbunden. Was du teilst, wird vorgemerkt." }), link("API-Schlüssel unter „Konten“ eintragen", () => tab("accounts"))); }
  else {
    const current = sw.ziel ? `${sw.ziel.art}:${sw.ziel.id}` : "";
    const pick = el("select", { "aria-label": "Teilen in" }, el("option", { value: current, text: sw.ziel ? sw.ziel.name : "Bitte wählen …" }));
    state.append(el("span", { text: "Teilen in" }), pick);
    let loaded = false;
    const fill = async () => { if (loaded) return; loaded = true;
      try { const out = await api("/api/splitwise/ziele");
        pick.replaceChildren(el("option", { value: "", text: "Bitte wählen …" }),
          out.gruppen.length ? el("optgroup", { label: "Gruppen" }, ...out.gruppen.map((g) => el("option", { value: `gruppe:${g.id}`, text: `${g.name} (${g.mitglieder.length})` }))) : null,
          out.freunde.length ? el("optgroup", { label: "Nur mit einer Person" }, ...out.freunde.map((f) => el("option", { value: `freund:${f.id}`, text: f.name }))) : null);
        pick.value = current; }
      catch (error) { toast(error.message); loaded = false; } };
    pick.addEventListener("focus", fill); pick.addEventListener("pointerdown", fill);
    if (!sw.ziel) fill();
    pick.addEventListener("change", async () => { const [art, id] = pick.value.split(":");
      try { const out = await post("/api/splitwise/ziel", { art: art || "", id: Number(id || 0) }); toast(out.ziel ? `Geteilt wird in „${out.ziel.name}“` : "Nichts zum Teilen gewählt"); again(); } catch (error) { toast(error.message); } });
    if (sw.ziel) state.append(el("span", { text: sw.mitglieder.map((m) => m.id === sw.ich ? "du" : m.name).join(", ") }),
      link("Jetzt mit Splitwise abgleichen", async () => { try { const out = await post("/api/splitwise/abgleichen", {});
        toast(out.offen === 0 ? "Keine offenen Karten: Es gibt nichts abzugleichen." : [out.sicher ? `${out.sicher} schon in Splitwise` : "", out.unsicher ? `${out.unsicher} vielleicht` : "", `${out.keiner} nicht gefunden`].filter(Boolean).join(", ")); again(); } catch (error) { toast(error.message); } }));
    if (data.abgleich_fehler) state.append(el("span", { class: "warn", text: "Abgleich mit Splitwise nicht möglich: " + data.abgleich_fehler }));
    if (!sw.uebertragen) { state.classList.add("warn"); state.append(el("span", { text: "Übertragen ist aus: Geteiltes wird nur vorgemerkt." }), link("In den Einstellungen einschalten", () => toSetting("splitwise.uebertragen"))); }
  }
  // die Karte
  const skipped = (payView.skipped || []).filter((id) => data.offen.some((p) => p.id === id));
  const open = [...data.offen.filter((p) => !skipped.includes(p.id)), ...skipped.map((id) => data.offen.find((p) => p.id === id))], now = open[0];
  // ab wann es Karten gibt
  const since = el("input", { type: "date", value: data.stichtag, "aria-label": "Karten ab", style: "font:inherit;padding:5px 8px;border-radius:10px;border:1px solid var(--line);background:var(--surface);color:inherit" });
  since.addEventListener("change", async () => { if (!since.value) return;
    try { const out = await post("/api/splitwise/stichtag", { tag: since.value }); toast([`Karten ab ${payDay(out.stichtag)}`, out.entfernt ? `${out.entfernt} ältere entfernt` : "", out.neu ? `${out.neu} neue` : ""].filter(Boolean).join(", ")); again(); }
    catch (error) { toast(error.message); } });
  const cut = el("div", { class: "pay-state" }, el("span", { text: "Karten für Amazon-Zahlungen ab" }), since, link("Kontoauszug hochladen", () => tab("payments")));
  if (sw.mails.laeuft) { cut.append(el("span", { text: "Ältere Bestellmails von Amazon werden aus deinem Postfach geholt …" })); payMailWatch(); }
  else if (sw.mails.fehler) cut.append(el("span", { class: "warn", text: "Amazon-Mails nachholen: " + sw.mails.fehler }));
  const nodes = [el("div", { class: "view-head" }, el("div", { class: "hello" }, el("h2", { text: "Splitwise" }),
    el("p", { text: "Zahlungen, die noch nicht in Splitwise stehen: Amazon kommt automatisch, jede andere Abbuchung legst du in der Zahlung vor. Nach rechts teilen, nach links nicht." }))), state, cut];
  if (now) nodes.push(el("p", { class: "pay-count", text: open.length === 1 ? "Letzte offene Zahlung" : `1 von ${open.length} offenen Karten, älteste zuerst` }), payCard(now, sw, open.length, open[1]));
  else nodes.push(el("p", { class: "note", text: data.entschieden.length || data.vorgemerkt.length ? "Alle Karten sind entschieden." : "Noch keine Karten. Lade unter „Zahlungen“ deinen Kontoauszug als CSV hoch; zu Amazon-Zahlungen ab dem Stichtag entstehen hier Karten." }));
  // vorgemerkt
  if (data.vorgemerkt.length) {
    const ready = sw.eingerichtet && sw.uebertragen && sw.ziel;
    nodes.push(el("h3", { class: "group", text: "Zum Teilen vorgemerkt" }),
      ready ? el("div", { class: "pay-top" }, el("button", { class: "pill", text: `${plural(data.vorgemerkt.length, "Karte", "Karten")} jetzt übertragen`, onclick: async (e) => { e.target.disabled = true;
        try { const out = await post("/api/splitwise/uebertragen", {}); toast([out.uebertragen ? `${plural(out.uebertragen, "Ausgabe", "Ausgaben")} in Splitwise angelegt` : "", out.fehler && out.ok ? out.fehler : "", out.doppelt.length ? `${out.doppelt.length} mit gleicher Ausgabe in Splitwise bleiben vorgemerkt` : "", out.fehler || ""].filter(Boolean).join(". ") || "Nichts übertragen"); }
        catch (error) { toast(error.message); } again(); } })) : el("p", { class: "note" }, document.createTextNode(!sw.eingerichtet ? "Zum Übertragen fehlt der API-Schlüssel von Splitwise. "
          : !sw.ziel ? "Zum Übertragen fehlt die Gruppe oder Person, mit der du teilst (oben bei „Teilen in“). "
          : "Zum Übertragen fehlt nur noch der Schalter „Zahlungen an Splitwise übertragen“. Danach steht hier ein Knopf, der alle vorgemerkten Karten überträgt. "),
          !sw.eingerichtet ? link("Unter „Konten“ eintragen", () => tab("accounts")) : sw.ziel ? link("Schalter einschalten", () => toSetting("splitwise.uebertragen")) : null),
      payList(data.vorgemerkt, again));
  }
  if (data.erkannt.length) nodes.push(el("h3", { class: "group", text: `Schon in Splitwise (${data.erkannt.length}, automatisch erkannt)` }),
    el("p", { class: "note", text: "In Splitwise steht eine Ausgabe mit demselben Betrag, höchstens 3 Wochen von der Buchung entfernt, und sie gehört zu keiner anderen Zahlung. Stimmt das nicht, hol die Zahlung zurück zum Wischen." }),
    el("div", { class: "pay-list" }, ...data.erkannt.map((p) => { const t = (p.abgleich.treffer || [])[0] || {};
      return el("div", { class: "pay-row" }, el("div", {}, el("b", { text: p.beschreibung || p.empfaenger }),
          el("small", { text: `${payDay(p.datum)} · in Splitwise: „${t.beschreibung || "?"}“ am ${t.datum ? payDay(t.datum) : "?"}` })),
        el("div", { class: "side-val" }, el("b", { text: eur(p.betrag) }), el("small", {}, link("Doch nicht drin", async () => { try { await post(`/api/splitwise/${p.id}/entscheidung`, { aktion: "zurueck" }); toast("Liegt wieder im Stapel"); again(); } catch (error) { toast(error.message); } })))); })));
  if (data.entschieden.length) nodes.push(el("h3", { class: "group", text: "Zuletzt entschieden" }), payList(data.entschieden, again));
  $("list").replaceChildren(...nodes.filter(Boolean));
}
function payManual(again) {   // eine Zahlung, die nicht im Kontoauszug steht, z. B. bar bezahlt
  openSheet("Zahlung von Hand eintragen", () => {
    const day = el("input", { type: "date", value: new Date().toLocaleDateString("sv"), "aria-label": "Datum" }), amount = el("input", { type: "text", inputmode: "decimal", placeholder: "z. B. 2,00", "aria-label": "Betrag in Euro" });
    const who = el("input", { type: "text", maxlength: "140", placeholder: "z. B. Bäckerei Schmidt", "aria-label": "Bei wem" }), what = el("input", { type: "text", maxlength: "400", placeholder: "z. B. Brötchen", "aria-label": "Wofür" });
    const card = el("input", { type: "checkbox", id: "pay-manual-card" });
    const go = el("button", { class: "primary", text: "Eintragen", onclick: async () => { go.disabled = true;
      try { const out = await post("/api/zahlungen", { datum: day.value, betrag: amount.value, empfaenger: who.value, zweck: what.value, splitwise: card.checked });
        closeSheet(); toast(out.karte ? (out.karte.stand === "schon_drin" ? "Eingetragen. Steht schon in Splitwise." : "Eingetragen und in den Splitwise-Stapel gelegt") : "Zahlung eingetragen"); again(); }
      catch (error) { go.disabled = false; toast(error.message); } } });
    return [el("p", { class: "note", style: "padding:0;margin:0", text: "Für Zahlungen, die nicht im Kontoauszug stehen, z. B. bar bezahlt. Taucht dieselbe Zahlung später doch im Kontoauszug auf (gleicher Tag, Betrag und Empfänger), meldet der Import sie als vermutlich doppelt." }),
      el("div", { class: "draft-form" }, el("label", {}, document.createTextNode("Datum"), day), el("label", {}, document.createTextNode("Betrag in Euro"), amount),
        el("label", {}, document.createTextNode("Bei wem"), who), el("label", {}, document.createTextNode("Wofür"), what),
        el("label", { class: "check", for: card.id, style: "display:flex;gap:8px;align-items:center" }, card, document.createTextNode("Gleich als Splitwise-Karte in den Stapel legen"))),
      el("div", { class: "sheet-acts draft-acts" }, go)]; });
}
async function payUpload(chosen, force, again) {   // Kontoauszug einlesen; force: vermutlich doppelte Buchungen trotzdem
  const form = new FormData(); form.append("datei", chosen); if (force) form.append("doppelte", "einlesen");
  toast("Lese den Kontoauszug …");
  try { payView.result = await api("/api/zahlungen/import", { method: "POST", body: form }); payView.file = payView.result.vermutlich_doppelt ? chosen : null; $("toast").hidden = true; again(); }
  catch (error) { toast("Nicht eingelesen: " + error.message); }
}
let payMailTimer = 0;
function payMailWatch() {   // waehrend aeltere Amazon-Mails geholt werden: nachsehen, bis es fertig ist
  if (payMailTimer) return;
  payMailTimer = setTimeout(async function poll() {
    payMailTimer = 0;
    if (viewKey !== "splitwise") return;
    let m; try { m = await api("/api/splitwise/mails"); } catch (error) { return; }
    if (m.laeuft) { payMailTimer = setTimeout(poll, 4000); return; }
    const said = m.fehler ? "Amazon-Mails nachholen: " + m.fehler : m.gefunden ? `${plural(m.gefunden, "Zahlung", "Zahlungen")} jetzt mit Produkt` : m.neu ? `${plural(m.neu, "ältere Amazon-Mail", "ältere Amazon-Mails")} geholt` : "";
    if (said) toast(said);
    const typing = document.activeElement && document.activeElement.closest && document.activeElement.closest(".pay-card input, .pay-card textarea");
    if (!typing && viewKey === "splitwise") showSplitwise();
  }, 4000);
}
function payList(rows, again) {
  return el("div", { class: "pay-list" }, ...rows.map((p) => el("div", { class: "pay-row" },
    el("div", {}, el("b", { text: p.beschreibung || p.empfaenger }), el("small", { text: [payDay(p.datum), p.empfaenger !== p.beschreibung ? p.empfaenger : "", PAY_STATE[p.stand],
      p.entschieden_von && p.entschieden_von !== "ich" ? WHO_DECIDED[p.entschieden_von] : "", p.teilbetrag ? `geteilt ${eur(p.teilbetrag)}` : "", shareText(p)].filter(Boolean).join(" · ") }),
      p.notiz ? el("small", { text: p.notiz }) : null,
      el("small", { class: "pay-row-acts" }, link("Ansehen", () => openArtifact(p.adresse, again)),
        p.stand !== "geteilt" ? link("Zurück zum Wischen", async () => { try { await post(`/api/splitwise/${p.id}/entscheidung`, { aktion: "zurueck" }); again(); } catch (error) { toast(error.message); } }) : null)),
    el("div", { class: "side-val" }, el("b", { text: eur(p.betrag) })))));
}
function shareText(p) {   // z. B. "Anne hat bezahlt, du schuldest 11,95 €"
  if (!p.anteile) return p.aufteilung && p.aufteilung.modus === "gleich" && !p.aufteilung.zahler ? "du hast bezahlt, gleichmäßig" : "";
  const me = (payState.ich || 0), who = (x) => x.id === me ? "du" : x.name;
  const payer = p.anteile.find((x) => Number(x.bezahlt) > 0), others = p.anteile.filter((x) => x !== payer && Number(x.schuldet) > 0);
  const owe = others.map((x) => `${who(x)} ${x.id === me ? "schuldest" : "schuldet"} ${eur(x.schuldet)}`).join(", ");
  return [payer ? `${who(payer) === "du" ? "du hast" : payer.name + " hat"} bezahlt` : "", owe].filter(Boolean).join(", ");
}
let payState = {};
function payCard(p, sw, total, next) {
  const again = () => showSplitwise();
  const amount = Number(p.betrag);
  let part = Number(p.betrag_splitwise || p.betrag);   // was geteilt wird: der Teilbetrag oder alles
  const desc = el("input", { type: "text", value: p.beschreibung, maxlength: "200", "aria-label": "Beschreibung in Splitwise" });
  const note = el("input", { type: "text", value: p.notiz || "", maxlength: "1000", placeholder: "z. B. Wocheneinkauf, Tanken im Urlaub", "aria-label": "Was war es?" });
  note.addEventListener("change", () => post(`/api/splitwise/${p.id}/felder`, { notiz: note.value }).then(() => { p.notiz = note.value; }).catch((e) => toast("Notiz nicht gespeichert: " + e.message)));
  const comma = (x) => x ? String(x).replace(".", ",") : "";
  const partField = el("input", { type: "text", inputmode: "decimal", value: comma(p.teilbetrag), placeholder: `${eur(p.betrag)} (alles)`, "aria-label": "Betrag in Splitwise" });
  const partNote = el("small", { class: "pay-meta" });
  const showPart = () => { partNote.textContent = p.teilbetrag ? `Geteilt werden ${eur(p.teilbetrag)} von ${eur(p.betrag)}.` : "Leer lassen, um den ganzen Betrag zu teilen."; };
  partField.addEventListener("change", async () => {
    try { const out = await post(`/api/splitwise/${p.id}/felder`, { teilbetrag: partField.value.trim() });
      p.teilbetrag = out.karte.teilbetrag; part = Number(out.karte.betrag_splitwise); partField.value = comma(p.teilbetrag); showPart(); drawSeg(); }
    catch (error) { toast(error.message); partField.value = comma(p.teilbetrag); } });
  showPart();
  // wer bezahlt hat und wie geteilt wird; ohne gewaehlte Gruppe nur "ich, gleichmaessig"
  const members = sw.ziel ? sw.mitglieder : [], me = sw.ich;
  const label = (m) => m.id === me ? "Ich" : m.name;
  if (!payView.how || payView.how.card !== p.id) payView.how = { card: p.id, zahler: me, modus: "gleich", voll: null, prozent: {} };
  const how = payView.how;
  if (!members.some((m) => m.id === how.zahler)) how.zahler = me;   // z. B. erst jetzt eine Gruppe gewaehlt
  const payer = el("select", { "aria-label": "Bezahlt von" }, ...members.map((m) => el("option", { value: String(m.id), text: label(m) })));
  payer.value = String(how.zahler || me || "");
  const seg = el("div", { class: "pay-split", role: "group", "aria-label": "Aufteilung" });
  const pct = el("div", { class: "pay-pct", hidden: "" });
  const cents = (x) => eur(Math.round(x * 100) / 100);
  const drawPct = () => { pct.replaceChildren(...members.map((m) => { const field = el("input", { type: "text", inputmode: "decimal", value: how.prozent[m.id] ?? "", "aria-label": `Prozent ${label(m)}` });
      const money = el("small", { text: "" }); const show = () => { const v = Number(String(field.value).replace(",", ".")); money.textContent = field.value && v >= 0 ? cents(part * v / 100) : ""; };
      field.addEventListener("input", () => { how.prozent[m.id] = field.value; show(); sumNote(); }); show();
      return el("label", { class: "pay-pct-row" }, el("span", { text: label(m) }), field, el("span", { text: "%" }), money); }), total100); sumNote(); };
  const total100 = el("small", { class: "pay-pct-sum" });
  const sumNote = () => { const sum = members.reduce((t, m) => t + (Number(String(how.prozent[m.id] || 0).replace(",", ".")) || 0), 0); total100.textContent = Math.abs(sum - 100) < 0.01 ? "" : `Zusammen ${String(Math.round(sum * 100) / 100).replace(".", ",")} %, nötig sind 100 %`; };
  const drawSeg = () => {
    const each = members.length ? part / members.length : part / 2;
    const options = [["gleich", null, `Gleichmäßig (je ${cents(each)})`]];
    for (const m of members) if (m.id !== how.zahler) options.push(["voll", m.id, m.id === me ? "Ich schulde den vollen Betrag" : `${m.name} schuldet den vollen Betrag`]);
    if (members.length) options.push(["prozent", null, "Prozentual"]);
    if (how.modus === "voll" && (how.voll === how.zahler || !members.some((m) => m.id === how.voll))) { how.modus = "gleich"; how.voll = null; }
    seg.replaceChildren(...options.map(([mode, who, text]) => el("button", { type: "button", "aria-pressed": String(how.modus === mode && (mode !== "voll" || how.voll === who)), text,
      onclick: () => { how.modus = mode; how.voll = who; if (mode === "prozent" && !members.some((m) => how.prozent[m.id])) members.forEach((m) => { how.prozent[m.id] = String(Math.round(10000 / members.length) / 100).replace(".", ","); }); drawSeg(); } })));
    pct.hidden = how.modus !== "prozent"; if (!pct.hidden) drawPct();
  };
  payer.addEventListener("change", () => { how.zahler = Number(payer.value); drawSeg(); });
  drawSeg();
  const compare = el("div", { hidden: "" });
  const hints = [];
  if (p.hinweise.klarna) hints.push(el("div", { class: "pay-hint warn", text: "Abbuchung von Klarna: Welche Käufe darin stecken, steht nicht im Kontoauszug, sondern in deinen Klarna-Mails." }));
  if (p.hinweise.amazon !== undefined) {
    const order = p.bestellung || {}, nr = p.hinweise.amazon, items = order.artikel || [], mails = sw.mails || {};
    const url = nr ? `https://www.amazon.de/gp/your-account/order-details?orderID=${encodeURIComponent(nr)}` : "https://www.amazon.de/gp/css/order-history";
    const open = el("a", { href: url, target: "_blank", rel: "noopener noreferrer", text: nr ? "Bestellung bei Amazon ansehen" : "Bestellungen bei Amazon ansehen" });
    hints.push(el("div", { class: "pay-order" },
      items.length ? el("ul", {}, ...items.map((i) => el("li", {}, el("span", { class: "qty", text: `${i.menge}×` }), el("span", { text: i.name }), i.preis ? el("b", { text: eur(i.preis) }) : null))) : null,
      el("small", { text: items.length ? [order.bestellt_am ? `Bestellt am ${payDay(order.bestellt_am)}` : "", order.teil ? "abgebucht für diese Sendung" : (order.summe && Number(order.summe) !== amount ? `Bestellung insgesamt ${eur(order.summe)}` : ""), nr].filter(Boolean).join(" · ")
        : !nr ? "Im Verwendungszweck steht keine Bestellnummer."
        : mails.laeuft ? `Die Mail zur Bestellung ${nr} wird gerade in deinem Postfach gesucht …`
        : mails.gesucht_ab && mails.gesucht_ab <= p.datum ? `Auch in deinem Postfach (ab ${payDay(mails.gesucht_ab)}) liegt keine Mail von Amazon zur Bestellung ${nr}.`
        : `Zur Bestellung ${nr} liegt keine Mail von Amazon vor.` }),
      !items.length && nr && !mails.laeuft ? link("Im Postfach suchen", async () => { try { await post("/api/splitwise/mails", { erneut: true }); toast("Suche im Postfach läuft"); showSplitwise(); } catch (error) { toast(error.message); } }) : null, open));
  }
  const check = p.abgleich || null;
  const ready = sw.eingerichtet && sw.uebertragen && sw.ziel;
  const card = el("div", { class: "pay-card", tabindex: "-1" });
  const wrap = el("div", { class: "pay-wrap" });
  const busy = (on) => wrap.querySelectorAll("button").forEach((b) => { b.disabled = on; });
  const back = () => { card.style.transition = "transform .22s ease-out"; card.style.transform = ""; card.querySelectorAll(".tint").forEach((t) => { t.style.opacity = 0; }); };   // zurueck in die Mitte
  const share = async (force) => {
    busy(true);
    try {
      const out = await post(`/api/splitwise/${p.id}/entscheidung`, { aktion: "teilen", beschreibung: desc.value, zahler: how.zahler && how.zahler !== me ? how.zahler : null, modus: how.modus,
        voll: how.modus === "voll" ? how.voll : null, prozent: how.modus === "prozent" ? Object.fromEntries(members.map((m) => [String(m.id), String(how.prozent[m.id] || "0")])) : null, trotzdem: !!force,
        notiz: note.value, teilbetrag: partField.value.trim() });
      if (out.ok === false && out.doppelt) { busy(false); back(); return showDouble(out.doppelt, true); }
      if (out.uebertragen) toast(`In Splitwise eingetragen: ${out.karte.beschreibung}`);   // in Splitwise Angelegtes nimmt man dort zurueck
      else toast(`Vorgemerkt. ${out.grund || ""}`.trim(), async () => { await post(`/api/splitwise/${p.id}/entscheidung`, { aktion: "zurueck" }).catch((e) => toast(e.message)); again(); });
      again();
    } catch (error) { busy(false); back(); toast("Nicht geteilt: " + error.message); }
  };
  const decide = async (aktion, text) => { busy(true);
    try { await post(`/api/splitwise/${p.id}/entscheidung`, { aktion, notiz: note.value }); toast(text, async () => { await post(`/api/splitwise/${p.id}/entscheidung`, { aktion: "zurueck" }).catch((e) => toast(e.message)); again(); }); again(); }
    catch (error) { busy(false); back(); toast(error.message); } };
  const showDouble = (found, sure) => { compare.hidden = false; compare.replaceChildren(el("div", { class: "pay-hint warn" },
    el("b", { text: sure ? (found.length === 1 ? "Splitwise hat schon eine Ausgabe mit diesem Betrag:" : "Splitwise hat schon Ausgaben mit diesem Betrag:") : "Vielleicht schon in Splitwise:" }),
    ...found.map((f) => el("div", { class: "pay-cand" }, el("span", { text: `„${f.beschreibung}“ ${eur(f.betrag)} am ${payDay(f.datum)}` }),
      link("Das ist es", () => decideWith(f.id)))),
    sure ? el("div", { class: "pay-links", style: "margin-top:8px" }, link("Trotzdem eintragen", () => share(true))) : null)); };
  const decideWith = async (sid) => { busy(true);
    try { await post(`/api/splitwise/${p.id}/entscheidung`, { aktion: "schon_drin", splitwise_id: sid }); toast("Als schon in Splitwise markiert", async () => { await post(`/api/splitwise/${p.id}/entscheidung`, { aktion: "zurueck" }).catch((e) => toast(e.message)); again(); }); again(); }
    catch (error) { busy(false); toast(error.message); } };
  const yesText = ready ? "Teilen" : "Zum Teilen vormerken";
  card.append(...[el("div", { class: "tint yes", text: ready ? "Teilen" : "Vormerken" }), el("div", { class: "tint no", text: "Nicht teilen" }),
    el("div", { class: "pay-head" }, el("div", {}, el("div", { class: "pay-date", text: longDay(p.datum) }), el("b", { text: p.hinweise.amazon !== undefined ? "Amazon" : (p.empfaenger || p.buchungstext || "Ohne Empfänger") })),
      el("span", { class: "pay-amount", text: eur(p.betrag) })),
    el("div", { class: "pay-meta", text: [p.empfaenger, p.buchungstext, p.hinweise.amazon === undefined && p.zweck ? p.zweck.slice(0, 120) : ""].filter(Boolean).join(" · ") }),
    WHO_OFFERED[p.vorgelegt_von] ? el("div", { class: "pay-meta", text: `Vorgelegt von ${WHO_OFFERED[p.vorgelegt_von]}` }) : null,
    ...hints, compare,
    check && check.stand === "keiner" ? el("div", { class: "pay-meta", text: "In Splitwise steht nichts mit diesem Betrag (4 Tage vor bis 3 Monate nach der Buchung)." }) : null,
    el("label", {}, document.createTextNode("Beschreibung in Splitwise"), desc),
    el("label", {}, document.createTextNode("Was war es?"), note),
    el("div", { class: "pay-receipts" }, ...(p.belege || []).map((b) => el("div", { class: "pay-cand" }, link(`${b.art_name}: ${b.titel || b.adresse}`, () => openArtifact(b.adresse, again)),
        el("small", { text: [de(b.datum), b.absender].filter(Boolean).join(" · ") }))),
      link((p.belege || []).length ? "Weiteren Beleg anhängen" : "Beleg anhängen (Brief oder Mail)", () => pickSource(p.adresse, p.beschreibung || "Splitwise-Karte", (p.empfaenger || "").split(/[^A-Za-zÄÖÜäöüß0-9]+/)[0] || "", again))),
    el("label", {}, document.createTextNode("Betrag in Splitwise"), partField, partNote),
    members.length ? el("label", { class: "pay-payer" }, document.createTextNode("Bezahlt von"), payer) : null,
    seg, pct].filter(Boolean));   // native append schreibt sonst "null" hin
  const svgOf = (path) => { const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg"); svg.setAttribute("viewBox", "0 0 24 24"); svg.setAttribute("fill", "none"); svg.setAttribute("stroke", "currentColor");
    svg.setAttribute("stroke-width", "2.2"); svg.setAttribute("stroke-linecap", "round"); svg.setAttribute("stroke-linejoin", "round"); svg.innerHTML = path; return svg; };   // feste Symbole wie im Eingang
  const behind = next ? el("div", { class: "pay-card behind", "aria-hidden": "true" }, el("div", { class: "pay-head" }, el("b", { text: next.empfaenger || next.buchungstext || "" }), el("span", { class: "pay-amount", text: eur(next.betrag) }))) : null;
  wrap.append(el("div", { class: "pay-deck" }, behind, card),
    el("div", { class: "swipe-legend narrow-only" }, el("span", { text: "← Nicht teilen" }), el("span", { text: (ready ? "Teilen" : "Vormerken") + " →" })),
    el("div", { class: "bar pay-bar" },
      el("button", { class: "round no", "aria-label": "Nicht teilen", title: "Nicht teilen (Pfeil links)", onclick: () => decide("nicht", "Nicht geteilt") }, svgOf('<path d="M6 6l12 12M18 6L6 18"/>'), el("span", { text: "Nicht teilen" })),
      total > 1 ? el("button", { class: "round", "aria-label": "Überspringen", title: "Überspringen: ans Ende (Leertaste)", onclick: () => skipPayment(p.id) }, svgOf('<path d="M5 6l7 6-7 6M13 6l7 6-7 6"/>'), el("span", { text: "Überspringen" })) : null,
      el("button", { class: "go", title: "Teilen (Pfeil rechts)", onclick: () => share(false) }, document.createTextNode(yesText))),
    el("div", { class: "pay-links" },
      link("Zuordnen und kommentieren", () => openArtifact(p.adresse, again)), kiLink(p.adresse), link("Zahlung ansehen", () => openArtifact(p.zahlung.adresse, again)),
      el("span", { class: "pay-meta wide-only", text: "Tasten: ← nicht teilen · → teilen · Leertaste überspringen" })));
  dragSwipe(card, () => share(false), () => decide("nicht", "Nicht geteilt"));
  if (check && check.treffer && check.treffer.length) showDouble(check.treffer, false);
  else if (!check && sw.eingerichtet && sw.ziel) api(`/api/splitwise/${p.id}/abgleich`).then((out) => { if (out.treffer && out.treffer.length && compare.hidden && card.isConnected) showDouble(out.treffer, true); }).catch(() => {});
  return wrap;
}
function skipPayment(id) {   // nur in dieser Ansicht: ans Ende, ohne etwas zu speichern
  payView.skipped = [...(payView.skipped || []).filter((x) => x !== id), id];
  showSplitwise();
}
document.addEventListener("keydown", (e) => {   // Pfeiltasten auf der Seite Zahlungen
  if (viewKey !== "splitwise" || current() !== "splitwise" || e.ctrlKey || e.metaKey || e.altKey || !$("sheet").hidden || document.querySelector("dialog[open]")) return;
  if (e.target.closest && e.target.closest("input, textarea, select, [contenteditable=true], #chat-pop")) return;
  const bar = document.querySelector("#list .pay-bar"); if (!bar) return;
  const key = { ArrowRight: ".go", ArrowLeft: ".round.no", " ": ".round:not(.no)" }[e.key];
  if (key && bar.querySelector(key)) { e.preventDefault(); bar.querySelector(key).click(); }
});

function openReceipt(b, year, kinds, again) {   // ein Beleg: einordnen, Betrag und Notiz ergaenzen, zum Schreiben springen
  const save = async (body, done) => { try { await post(`/api/steuer/beleg/${b.id}`, body); if (done) toast(done); again(); } catch (error) { toast(error.message); } };
  openSheet(b.titel, () => {
    const kind = el("select", { "aria-label": "Belegart" }, ...kinds.map((k) => el("option", { value: k, text: k }))); kind.value = b.art;
    kind.addEventListener("change", () => { b.art = kind.value; save({ art: kind.value }, "Belegart geändert"); });
    const money = el("input", { type: "text", inputmode: "decimal", placeholder: "z. B. 120,00", value: b.betrag_eur === null ? "" : b.betrag_eur.toFixed(2).replace(".", ","), "aria-label": "Betrag in Euro" });
    const note = el("input", { type: "text", placeholder: "Notiz für die Erklärung", value: b.notiz, maxlength: "500", "aria-label": "Notiz" });
    const keep = () => { const raw = money.value.trim().replace(/\s|€/g, "").replace(/\.(?=\d{3}(\D|$))/g, "").replace(",", "."); const value = raw === "" ? null : Number(raw);
      if (value !== null && !(value >= 0)) return toast("Bitte einen Betrag wie 120,00 eingeben");
      b.betrag_eur = value; b.notiz = note.value.trim(); save(value === null ? { betrag_loeschen: true, notiz: b.notiz } : { betrag_eur: value, notiz: b.notiz }, "Gespeichert"); };
    return [el("p", { class: "note", style: "padding:0;margin:0", text: [de(b.datum), b.absender, b.kategorie].filter(Boolean).join(" · ") }),
      b.hinweis ? el("p", { style: "margin:0", text: "Hinweis der KI: " + b.hinweis }) : null,
      b.kurzfassung ? el("p", { style: "margin:0;color:var(--muted)", text: b.kurzfassung }) : null,
      el("div", {}, b.dokument_id ? sourceLink("dokument", b.dokument_id, null, "Brief in Paperless öffnen") : b.eintrag_id ? sourceLink("eintrag", b.eintrag_id, () => openReceipt(b, year, kinds, again), b.anhaenge ? `E-Mail und ${plural(b.anhaenge, "Anhang", "Anhänge")} ansehen` : "E-Mail ansehen") : null),
      el("div", {}, link("Zuordnen und kommentieren", () => openArtifact(taskAddress({ id: b.id, dokument_id: b.dokument_id, eintrag_id: b.eintrag_id }), () => openReceipt(b, year, kinds, again)))),
      el("label", { class: "tax-field" }, el("span", { text: "Belegart" + (b.art_von_dir ? "" : " (automatisch erkannt)") }), kind),
      el("label", { class: "tax-field" }, el("span", { text: "Betrag in Euro" + (b.betrag_von_dir ? " (von dir)" : b.betrag_eur !== null ? " (aus dem Steckbrief)" : "") }), money),
      el("label", { class: "tax-field" }, el("span", { text: "Notiz" }), note),
      el("div", { class: "sheet-acts" }, el("button", { class: "call", onclick: keep }, el("span", { text: "Betrag und Notiz speichern" }))),
      el("p", { class: "note", style: "padding:0" }, link(`Aus der Steuer ${year} herausnehmen`, async () => { await api(`/api/steuer/${year}/beleg/${b.id}`, { method: "DELETE" }); closeSheet();
        toast(`Nicht mehr für ${year} vorgemerkt`, null); again(); }), document.createTextNode(" Das Schreiben bleibt im Archiv."))];
  });
}
function openTaxExport(data) {   // das Steuerjahr als Ordner: in den Export-Ordner der App oder in einen Ordner, den du hier waehlst
  const year = data.jahr, canPick = !!window.showDirectoryPicker && window.isSecureContext, state = el("p", { class: "note", style: "padding:0", "aria-live": "polite" });
  const report = (out) => { state.textContent = `${plural(out.dateien, "Datei", "Dateien")} und die Belegliste geschrieben nach „${out.ordner}“.` + (out.fehler.length ? ` Nicht geholt: ${out.fehler.map((f) => f.name).join(", ")}.` : ""); };
  const toApp = async (button) => { button.disabled = true; state.textContent = "Schreibe …";
    try { report(await post(`/api/steuer/${year}/export`, {})); } catch (error) { state.textContent = "Das hat nicht geklappt: " + error.message; } button.disabled = false; };
  const toPicked = async (button) => {
    let dir; try { dir = await window.showDirectoryPicker({ mode: "readwrite" }); } catch { return; }   // Auswahl abgebrochen
    button.disabled = true; const failed = []; let done = 0;
    try {
      const plan = await api(`/api/steuer/${year}/export`), base = await dir.getDirectoryHandle(plan.ordner, { create: true });
      const put = async (folder, name, url) => { const reply = await fetch(url, { credentials: "same-origin" }); if (!reply.ok) throw new Error(name);
        const handle = await folder.getFileHandle(name, { create: true }), out = await handle.createWritable(); await out.write(await reply.blob()); await out.close(); };
      for (const f of plan.dateien) { state.textContent = `Schreibe ${done + 1} von ${plan.dateien.length} …`;
        try { await put(await base.getDirectoryHandle(f.ordner, { create: true }), f.name, `/api/steuer/${year}/export/${f.nr}`); done++; } catch { failed.push({ name: f.name }); } }
      await put(base, plan.liste, `/api/steuer/${year}/export/liste`);
      report({ dateien: done, fehler: failed, ordner: `${dir.name}/${plan.ordner}` });
    } catch (error) { state.textContent = "Das hat nicht geklappt: " + error.message; }
    button.disabled = false; };
  openSheet(`Steuer ${year} exportieren`, () => [
    el("p", { class: "note", style: "padding:0;margin:0", text: `Es entsteht ein Ordner „Steuer ${year}“ mit einem Unterordner je Belegart. Briefe kommen als PDF, E-Mails als Text mit ihren Anhängen, dazu die Belegliste als CSV für Excel. Ein zweiter Export ersetzt nur gleichnamige Dateien.` }),
    el("div", { class: "sheet-acts" },
      canPick ? el("button", { class: "call", onclick: (e) => toPicked(e.currentTarget) }, el("span", { text: "Ordner auf diesem Gerät wählen" }), el("span", { text: "Der Browser fragt, wohin" })) : null,
      data.export.bereit ? el("button", { class: "call", onclick: (e) => toApp(e.currentTarget) }, el("span", { text: "In den Export-Ordner schreiben" }), el("span", { text: data.export.ordner })) : null),
    data.export.bereit ? null : el("p", { class: "note", style: "padding:0", text: "Der Export-Ordner der App ist noch nicht eingebunden: In der .env BM_EXPORT_DIR auf den Ordner deiner Wahl setzen und BrainManager mit „docker compose up -d“ neu starten." }),
    canPick ? null : el("p", { class: "note", style: "padding:0", text: "Einen Ordner direkt im Browser wählen geht nur in Chrome oder Edge am Rechner und nur über localhost oder https." }),
    state]);
}
// Was mit Splitwise ist, in der Zahlung und in der Karte: Stand, wer wann entschieden hat, Aufteilung, Notiz, Belege.
// Ohne Karte: eine Abbuchung als Splitwise-Karte vorlegen, mit Notiz und Teilbetrag.
function cardSection(data, again, changed, back) {
  const k = data.karte, line = (label, text) => text ? el("p", { class: "note", style: "padding:0;margin:0" }, el("b", { text: label + ": " }), document.createTextNode(text)) : null;
  const out = [el("h4", { style: "margin:8px 0 0", text: "Splitwise" })];
  if (!k) {
    if (data.art !== "zahlung" || data.richtung !== "ab") return [...out, el("p", { class: "note", style: "padding:0;margin:0", text: "Eingänge lassen sich nicht teilen." })];
    const desc = el("input", { type: "text", value: data.titel || "", maxlength: "200", "aria-label": "Beschreibung in Splitwise" });
    const note = el("input", { type: "text", maxlength: "1000", placeholder: "z. B. Wocheneinkauf, Tanken im Urlaub", "aria-label": "Was war es?" });
    const part = el("input", { type: "text", inputmode: "decimal", placeholder: `${(data.betrag || "").replace(/^[−+]/, "").replace(".", ",").replace(/ EUR$/, " €")} (alles)`, "aria-label": "Betrag in Splitwise" });
    const form = el("div", { class: "draft-form", hidden: "" }, el("label", {}, document.createTextNode("Beschreibung in Splitwise"), desc), el("label", {}, document.createTextNode("Was war es?"), note),
      el("label", {}, document.createTextNode("Betrag in Splitwise (leer: alles)"), part),
      el("div", { class: "sheet-acts draft-acts" }, el("button", { class: "primary", text: "In den Splitwise-Stapel legen", onclick: async (e) => { e.target.disabled = true;
        try { const res = await post(`/api/zahlungen/${data.adresse.split(":")[1]}/splitwise`, { beschreibung: desc.value, notiz: note.value, teilbetrag: part.value.trim() });
          toast(res.karte.stand === "schon_drin" ? "Steht schon in Splitwise: als erledigt markiert" : "Liegt jetzt im Splitwise-Stapel"); changed(); }
        catch (error) { e.target.disabled = false; toast(error.message); } } })));
    const open = el("button", { text: "Als Splitwise-Karte vorlegen", onclick: () => { form.hidden = false; open.hidden = true; desc.focus(); } });
    return [...out, el("p", { class: "note", style: "padding:0;margin:0", text: "Noch keine Splitwise-Karte. Leg die Zahlung in den Stapel, dann entscheidest du dort, ob und wie geteilt wird." }),
      el("div", { class: "sheet-acts draft-acts" }, open), form];
  }
  const when = [WHO_DECIDED[k.entschieden_von] || "", k.entschieden ? "am " + de(k.entschieden.slice(0, 10)) : ""].filter(Boolean).join(" ");
  const match = ((k.abgleich || {}).treffer || []).find((t) => t.id === k.splitwise_id);
  const shares = shareText(k);   // z. B. "du hast bezahlt, Anne schuldet 10,00 €"
  const unshare = async () => { try { await post(`/api/splitwise/${k.id}/entscheidung`, { aktion: "zurueck" }); toast("Liegt wieder im Splitwise-Stapel"); changed(); } catch (error) { toast(error.message); } };
  return [...out,
    el("p", { class: "note", style: "padding:0;margin:0" }, el("b", { text: (CARD_STATE[k.stand] || k.stand).replace(/^Splitwise: /, "") }), document.createTextNode(when ? " · entschieden " + when : "")),
    data.art === "zahlung" ? line("Beschreibung", k.beschreibung) : null,
    line("Betrag in Splitwise", k.teilbetrag ? `${eur(k.teilbetrag)} von ${eur(k.betrag)}` : eur(k.betrag)),
    line("Aufteilung", shares),
    line("Notiz", k.notiz),
    k.stand === "schon_drin" ? line("In Splitwise", match ? `„${match.beschreibung}“ ${eur(match.betrag)} am ${de(match.datum)}` : k.splitwise_id ? `Ausgabe Nr. ${k.splitwise_id}` : "") : null,
    k.stand === "geteilt" && k.splitwise_id ? line("In Splitwise", `Ausgabe Nr. ${k.splitwise_id}`) : null,
    WHO_OFFERED[k.vorgelegt_von] ? line("Vorgelegt von", WHO_OFFERED[k.vorgelegt_von]) : null,
    ...(k.belege.length ? [el("p", { class: "note", style: "padding:0;margin:0" }, el("b", { text: "Belege: " }))] : []),
    ...k.belege.map((b) => el("div", { class: "tidy-row" }, el("div", {}, el("a", { href: "#", class: "goal", text: b.titel || b.art_name, onclick: (e) => { e.preventDefault(); openArtifact(b.adresse, back); } }),
      el("small", { text: [b.art_name, de(b.datum), b.absender].filter(Boolean).join(" · ") })),
      k.stand !== "geteilt" ? el("button", { text: "Lösen", onclick: async () => { try { await api(`/api/verknuepfungen/${b.verknuepfung_id}`, { method: "DELETE" }); changed(); } catch (error) { toast(error.message); } } }) : null)),
    el("div", {}, ...[k.stand === "offen" ? link("Im Stapel entscheiden", () => { closeSheet(); tab("splitwise"); }) : null,
      ["vorgemerkt", "nicht_teilen", "schon_drin"].includes(k.stand) ? link("Zurück in den Stapel", unshare) : null,
      k.stand !== "geteilt" ? link("Beleg anhängen", () => pickSource(k.adresse, k.beschreibung || "Splitwise-Karte", (data.absender || "").split(/[^A-Za-zÄÖÜäöüß0-9]+/)[0] || "", changed)) : null,
      data.art === "zahlung" ? link("Karte ansehen", () => openArtifact(k.adresse, back)) : link("Zahlung ansehen", () => openArtifact(data.zahlung, back))]
      .filter(Boolean).flatMap((x, i) => i ? [document.createTextNode(" · "), x] : [x]))];
}
