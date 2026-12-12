// Vertraege: Ausgaben und Einnahmen
let contractSide = "ausgabe";   // welcher Reiter am Handy offen ist
// Tabellenansicht: eine Zeile je Vertrag, sortier- und filterbar. Ansicht, Sortierung und Filter bleiben beim Neuladen erhalten.
const contractTable = { sort: "name", dir: 1, q: "", art: "", status: "aktiv", min: "", max: "" };
const contractView = () => { try { return remember("bm-vertraege-ansicht") === "tabelle" ? "tabelle" : "liste"; } catch { return "liste"; } };
function contractTableView(list) {
  const t = contractTable, kindOf = (c) => [ART[c.art] || "Vertrag", c.sparte_name].filter((x, i, all) => x && all.indexOf(x) === i).join(", ");
  const STATES = [["aktiv", "Laufend"], ["vorschlag", "Vorschläge der KI"], ["ende", "Gekündigt oder beendet"], ["", "Alle Verträge"]];
  const stateOf = (c) => c.status === "aktiv" || c.status === "vorschlag" ? c.status : "ende";
  const kinds = [...new Set(list.map(kindOf))].sort((a, b) => a.localeCompare(b, "de"));
  if (t.art && !kinds.includes(t.art)) t.art = "";
  const COLS = [["name", "Vertrag", (c) => c.name.toLowerCase()], ["art", "Art", (c) => kindOf(c).toLowerCase()],
    ["summe", "Summe", (c) => c.betrag_eur ?? -1], ["monat", "Im Monat", (c) => c.betrag_eur ? c.monatlich_eur : -1],
    ["frist", "Kündigen bis", (c) => c.kuendigen_bis || "9999"], ["status", "Status", (c) => stateOf(c)]];
  const search = el("input", { type: "search", placeholder: "Vertrag oder Anbieter", "aria-label": "Nach Vertrag oder Anbieter filtern", value: t.q, style: "flex:2 1 180px" });
  const kind = el("select", { "aria-label": "Nach Art filtern", style: "flex:1 1 150px" }, el("option", { value: "", text: "Alle Arten" }), ...kinds.map((k) => el("option", { value: k, text: k })));
  const state = el("select", { "aria-label": "Nach Status filtern", style: "flex:1 1 150px" }, ...STATES.map(([v, text]) => el("option", { value: v, text })));
  const money = (key, label) => el("input", { type: "number", min: "0", step: "1", inputmode: "decimal", placeholder: label, "aria-label": label + " (Euro im Monat)", value: t[key], style: "flex:0 1 140px;width:140px" });
  const min = money("min", "Ab €/Monat"), max = money("max", "Bis €/Monat");
  kind.value = t.art; state.value = t.status;
  const table = el("table", { class: "runs contract-table" }), foot = el("p", { class: "note", style: "padding:0;margin:8px 0 0" });
  const draw = () => {
    const lo = t.min === "" ? null : Number(t.min), hi = t.max === "" ? null : Number(t.max), q = t.q.trim().toLowerCase();
    const shown = list.filter((c) => (!t.status || stateOf(c) === t.status) && (!t.art || kindOf(c) === t.art)
      && (!q || `${c.name} ${c.anbieter || ""}`.toLowerCase().includes(q))
      && (lo === null || (c.betrag_eur && c.monatlich_eur >= lo)) && (hi === null || (c.betrag_eur && c.monatlich_eur <= hi)));
    const key = (COLS.find(([k]) => k === t.sort) || COLS[0])[2];
    shown.sort((a, b) => { const x = key(a), y = key(b); return (typeof x === "number" ? x - y : String(x).localeCompare(String(y), "de")) * t.dir || a.name.localeCompare(b.name, "de"); });
    const head = el("tr", {}, ...COLS.map(([k, text]) => el("th", { "aria-sort": t.sort === k ? (t.dir > 0 ? "ascending" : "descending") : "none", class: k === "summe" || k === "monat" ? "num" : "" },
      el("button", { class: "sort", text: text + (t.sort === k ? (t.dir > 0 ? " ▲" : " ▼") : ""), onclick: () => { t.dir = t.sort === k ? -t.dir : 1; t.sort = k; draw(); } }))));
    const rows = shown.map((c) => { const income = c.richtung === "einnahme";
      return el("tr", {},
        el("td", {}, el("a", { href: "#", text: c.name, onclick: (e) => { e.preventDefault(); openContract(c); } }), c.anbieter && c.anbieter !== c.name ? el("small", { text: c.anbieter }) : null),
        el("td", { text: kindOf(c) }),
        el("td", { class: "num" }, document.createTextNode(c.betrag_eur ? (income ? "+" : "") + eur(c.betrag_eur) : "–"), c.betrag_eur && c.turnus ? el("small", { text: TURNUS[c.turnus] || c.turnus }) : null),
        el("td", { class: "num", text: c.betrag_eur ? (income ? "+" : "") + eur(c.monatlich_eur) : "–" }),
        el("td", {}, document.createTextNode(c.kuendigen_bis ? de(c.kuendigen_bis) : "–"), c.endet_am ? el("small", { text: "läuft bis " + de(c.endet_am) }) : null),
        el("td", { text: c.status === "vorschlag" ? "Vorschlag" : c.status === "gekuendigt" ? "gekündigt" : c.status === "beendet" ? "beendet" : "laufend" })); });
    table.replaceChildren(el("thead", {}, head), el("tbody", {}, ...rows));
    const paid = shown.filter((c) => c.richtung !== "einnahme" && c.betrag_eur), earned = shown.filter((c) => c.richtung === "einnahme" && c.betrag_eur);
    const total = (rows) => eur(rows.reduce((n, c) => n + c.monatlich_eur, 0));
    foot.textContent = shown.length ? `${plural(shown.length, "Vertrag", "Verträge")} angezeigt` + (paid.length ? ` · zusammen ${total(paid)} im Monat` : "")
      + (earned.length ? ` · Einnahmen ${total(earned)} im Monat` : "") + (shown.length - paid.length - earned.length ? ` · ${shown.length - paid.length - earned.length} ohne bekannten Betrag` : "")
      : "Kein Vertrag passt zu den Filtern.";
  };
  search.addEventListener("input", () => { t.q = search.value; draw(); });
  kind.addEventListener("change", () => { t.art = kind.value; draw(); });
  state.addEventListener("change", () => { t.status = state.value; draw(); });
  min.addEventListener("input", () => { t.min = min.value; draw(); }); max.addEventListener("input", () => { t.max = max.value; draw(); });
  draw();
  return el("div", { class: "contract-table-view" }, el("div", { class: "row", style: "padding:0;margin:0 0 10px;gap:8px;flex-wrap:wrap" }, search, kind, state, min, max),
    el("div", { style: "overflow-x:auto" }, table), foot);
}
async function showContracts() {
  viewKey = "contracts";
  let data; loading();
  try { data = await api("/api/vertraege"); } catch (error) { return toast(error.message); }
  $("konten").replaceChildren(...[...new Set(data.vertraege.map((c) => c.konto).filter(Boolean))].map((konto) => el("option", { value: konto })));
  const sum = data.summe, link = (text, run) => el("a", { href: "#", text, onclick: async (e) => {
    e.preventDefault();
    try { await run(); showContracts(); } catch (error) { toast("Das hat nicht geklappt: " + error.message); }
  } });
  const rows = data.vertraege.map((c) => {
    const income = c.richtung === "einnahme";
    const cost = c.betrag_eur ? `${eur(c.betrag_eur)} ${TURNUS[c.turnus] || ""}`.trim() + (income ? " (Einnahme)" : "") : income ? "Einnahme, Betrag unbekannt" : "Beitrag unbekannt";
    const far = c.tage_bis_frist !== null && c.tage_bis_frist > 730;   // Ablauf in vielen Jahren: kein Tagezaehler
    const frist = c.kuendigen_bis
      ? (!c.frist_bekannt || far ? `Läuft bis ${de(c.endet_am)}` + (c.frist_bekannt ? `, kündbar bis ${de(c.kuendigen_bis)}` : "")
          : `Kündigen bis ${de(c.kuendigen_bis)} (noch ${c.tage_bis_frist} ${c.tage_bis_frist === 1 ? "Tag" : "Tage"}), läuft bis ${de(c.endet_am)}`)
      : c.status === "gekuendigt" ? (c.laufzeit_ende ? `Gekündigt, läuft bis ${de(c.laufzeit_ende)}` : "Gekündigt") : "Keine Laufzeit bekannt";
    const papers = c.unterlagen ? `${c.unterlagen} ${c.unterlagen === 1 ? "Schreiben" : "Schreiben"}` + (c.seit ? ` seit ${c.seit.slice(0, 4)}` : "") : "";
    const changed = c.letzte_aenderung ? `Zuletzt${c.letzte_aenderung.datum ? " " + de(c.letzte_aenderung.datum) : ""}: ${c.letzte_aenderung.text}` : "";
    const history = c.unterlagen ? el("a", { href: "#", text: "Verlauf", onclick: (e) => { e.preventDefault(); openHistory(c); } }) : null;
    const merge = data.vertraege.length > 1 ? el("a", { href: "#", text: "Zusammenführen", onclick: (e) => { e.preventDefault(); openMerge(c, data.vertraege); } }) : null;
    const assign = el("a", { href: "#", text: "Zuordnen und kommentieren", onclick: (e) => { e.preventDefault(); openArtifact("vertrag:" + c.id, showContracts); } });
    const toAi = kiLink("vertrag:" + c.id, c.name, "Vertrag");
    const actions = c.status === "vorschlag"
      ? [link("Übernehmen", () => post(`/api/vertraege/${c.id}`, { status: "aktiv" })), el("a", { href: "#", text: "Prüfen", onclick: (e) => { e.preventDefault(); openContract(c); } }),
         history, assign, toAi, merge, el("a", { href: "#", text: "Verwerfen", onclick: async (e) => { e.preventDefault(); const a = e.currentTarget;
           if (!c.unterlagen && a.dataset.sure !== "1") { a.dataset.sure = "1"; a.textContent = "Wirklich verwerfen? Das lässt sich nicht zurückholen."; return; }
           try { await api(`/api/vertraege/${c.id}`, { method: "DELETE" }); showContracts();
             toast("Vorschlag verworfen", c.unterlagen ? async () => { await post(`/api/vertraege/${c.id}`, { status: "vorschlag" }); toast("Der Vorschlag ist wieder da"); showContracts(); } : null); }
           catch (error) { toast("Das hat nicht geklappt: " + error.message); } } })]
      : [el("a", { href: "#", text: "Bearbeiten", onclick: (e) => { e.preventDefault(); openContract(c); } }), history, assign, toAi, merge,
         c.status === "aktiv" ? link("Als gekündigt markieren", () => post(`/api/vertraege/${c.id}`, { status: "gekuendigt" }))
                              : link("Beendet, ausblenden", () => post(`/api/vertraege/${c.id}`, { status: "beendet" }))];
    // woher der Beitrag stammt; eine offene Frage dazu; ein Tipp, zu welchem Vertrag ein Vorschlag gehoeren koennte
    const q = c.betrag_quelle, paper = (l) => [l.titel || "Schreiben", l.datum && "vom " + de(l.datum)].filter(Boolean).join(" ");
    const origin = !c.betrag_eur || !q ? null : q.art === "du" ? el("small", { class: "origin", text: (income ? "Betrag" : "Beitrag") + " von dir eingetragen" + (q.datum ? " am " + de(q.datum) : "") })
      : el("small", { class: "origin" }, document.createTextNode((income ? "Betrag" : "Beitrag") + " laut "), sourceLink(q.art, q.ref, null, paper(q)));
    const f = c.betrag_frage, answer = (take) => link(take ? "Übernehmen" : "Meinen Wert behalten", async () => {
      await post(`/api/vertraege/${c.id}/betrag`, { uebernehmen: take }); toast(take ? "Beitrag übernommen" : "Dein Wert bleibt"); });
    const ask = f ? el("div", { class: "call soft warn contract-ask" }, el("span", {},
        document.createTextNode(`Ein neueres Schreiben nennt ${eur(f.betrag_eur)} ${TURNUS[f.turnus] || ""}`.trim() + (c.betrag_eur ? ` statt deiner ${eur(c.betrag_eur)}` : "") + ". "),
        f.quelle ? sourceLink(f.quelle.art, f.quelle.ref, null, paper(f.quelle)) : null), el("span", { class: "contract-ask-do" }, answer(true), answer(false))) : null;
    const g = c.status === "vorschlag" ? c.gehoert_zu : null;
    const twin = g ? el("small", { class: "origin" }, document.createTextNode(`Gehört vielleicht zu „${g.name}“ (${g.grund}, aber keine gemeinsame Nummer). `),
      el("a", { href: "#", text: "Dort einfügen", onclick: async (e) => { e.preventDefault(); const a = e.currentTarget;
        if (a.dataset.sure !== "1") { a.dataset.sure = "1"; a.textContent = `Wirklich in „${g.name}“ aufgehen lassen?`; return; }
        try { await post(`/api/vertraege/${g.id}/zusammenfuehren`, { mit: c.id }); toast(`„${c.name}“ ist in „${g.name}“ aufgegangen.`); showContracts(); }
        catch (error) { toast("Das hat nicht geklappt: " + error.message); } } })) : null;
    const item = el("div", { class: "item" }, el("div", {},
      el("b", {}, document.createTextNode(c.name),
        el("span", { class: "chip", text: c.status === "vorschlag" ? "Vorschlag der KI" : c.status === "gekuendigt" ? "gekündigt" : ART[c.art] || "Vertrag" })),
      el("small", { text: [c.anbieter !== c.name && c.anbieter, cost, c.guthaben_eur && `${c.guthaben_art || "Guthaben"} ${eur(c.guthaben_eur)}` + (c.guthaben_stand ? ` (Stand ${de(c.guthaben_stand)})` : ""),
        c.kundennummer && "Nr. " + c.kundennummer, c.konto && "über " + c.konto, ...(c.vorgaenge || []).map((v) => "Vorgang: " + v)].filter(Boolean).join(", ") }),
      el("small", { class: c.tage_bis_frist !== null && c.tage_bis_frist <= 30 && c.status === "aktiv" ? "soon" : "", text: frist }),
      papers || changed ? el("small", { text: [papers, changed].filter(Boolean).join(" · ") }) : null,
      origin, ask, twin,
      ...actions.filter(Boolean)));
    item.style.setProperty("--act", "var(--termin)");
    return item;
  });
  const group = (title, wanted) => { const mine = rows.filter((row, n) => wanted(data.vertraege[n])); return mine.length ? [el("h3", { class: "group", text: `${title} (${mine.length})` }), ...mine] : []; };
  // Gibt es Einnahmen (z. B. Miete von deinem Mieter), stehen sie am Rechner als zweite Spalte daneben, am Handy hinter einem eigenen Reiter.
  const split = data.vertraege.some((c) => c.richtung === "einnahme"), isIncome = (c) => c.richtung === "einnahme";
  const costs = el("div", { class: "sum", style: "margin:0;padding:0" }, el("b", { text: eur(sum.monatlich_eur) + " im Monat" }),
    el("small", { text: `${eur(sum.jaehrlich_eur)} im Jahr für ${sum.ausgaben} ${sum.ausgaben === 1 ? "aktiven Vertrag" : "aktive Verträge"}`
      + (sum.ohne_betrag ? `, ${sum.ohne_betrag} ohne bekannten Betrag` : "") }),
    ...(Object.keys(sum.je_konto).length > 1 ? Object.entries(sum.je_konto).map(([konto, betrag]) =>
      el("small", { text: `${konto || "Ohne Kontoangabe"}: ${eur(betrag)} im Monat` })) : []));
  const earned = el("div", { class: "sum", style: "margin:0;padding:0" }, el("b", { text: eur(sum.einnahmen_monatlich_eur) + " im Monat" }),
    el("small", { text: `${eur(sum.einnahmen_jaehrlich_eur)} im Jahr aus ${sum.einnahmen} ${sum.einnahmen === 1 ? "aktivem Vertrag" : "aktiven Verträgen"}. Nicht mit den Ausgaben verrechnet.` }));
  const tabs = split ? el("div", { class: "seg2 contract-tabs" }, ...[["ausgabe", "Ausgaben"], ["einnahme", "Einnahmen"]].map(([side, text]) =>
    el("button", { "aria-pressed": String(contractSide === side), text, onclick: () => { contractSide = side; showContracts(); } }))) : null;
  const asTable = contractView() === "tabelle";
  const toggle = el("div", { class: "seg2 view-toggle", role: "group", "aria-label": "Ansicht" }, ...[["liste", "Liste"], ["tabelle", "Tabelle"]].map(([v, text]) =>
    el("button", { "aria-pressed": String(contractView() === v), text, onclick: () => { remember("bm-vertraege-ansicht", v); showContracts(); } })));
  const head = el("div", { class: "view-head" + (split && !asTable ? " contract-head" : "") }, split && !asTable ? tabs : costs,
    el("div", { style: "display:flex;gap:8px;flex-wrap:wrap;align-items:center" }, toggle,
      el("button", { class: "pill", style: "height:44px;padding:0 18px;font-size:14px", text: "Neu abgleichen", title: "Ordnet alle Schreiben neu zu und baut die Vorschläge neu auf. Die KI liest dafür nichts erneut. Bestätigte Verträge bleiben.", onclick: async (e) => {
        const b = e.currentTarget; b.disabled = true;
        try { const out = await post("/api/vertraege/neu-erkennen", {}); toast(`${out.schreiben} Schreiben neu zugeordnet: ${out.vertraege} ${out.vertraege === 1 ? "Vertrag" : "Verträge"}.`); showContracts(); } catch (error) { toast(error.message); b.disabled = false; } } }),
      el("button", { class: "pill", style: "height:44px;padding:0 18px;font-size:14px", text: "Vertrag eintragen", onclick: () => openContract(null) })));
  clearTimeout(showContracts.timer);
  if (data.in_pruefung) showContracts.timer = setTimeout(() => { if (current() === "contracts" && $("sheet").hidden && !document.querySelector("dialog[open]")) showContracts(); }, 15000);
  const groups = (mine) => [...group("Vorschläge der KI", (c) => mine(c) && c.status === "vorschlag"), ...group("Laufende Verträge", (c) => mine(c) && c.status === "aktiv"),
    ...group("Gekündigt oder beendet", (c) => mine(c) && c.status !== "vorschlag" && c.status !== "aktiv")];
  const column = (side, title, total, mine, empty) => { const found = groups(mine);
    return el("section", { class: "contract-col " + side }, el("h3", { class: "col-title", text: title }), total, ...(found.length ? found : [el("p", { class: "note", style: "padding:0;margin:14px 0 0", text: empty })])); };
  const body = asTable ? (rows.length ? [contractTableView(data.vertraege)] : []) : split ? [el("div", { class: "contract-cols", "data-side": contractSide },
      column("ausgabe", "Ausgaben", costs, (c) => !isIncome(c), "Keine Verträge, für die du zahlst."),
      column("einnahme", "Einnahmen", earned, isIncome, "Keine Verträge, aus denen du Geld bekommst."))]
    : panels(groups(() => true));
  $("list").replaceChildren(head, data.in_pruefung ? el("p", { class: "note soon", text: `Die lokale KI prüft noch ${data.in_pruefung} Schreiben auf Verträge. Die Liste füllt sich von selbst.` }) : "", ...body,
    ...(rows.length ? [] : [el("p", { class: "note", text: "Noch keine Verträge. Die KI schlägt welche vor, sobald sie in Briefen oder Mails einen erkennt. Du kannst sie auch im Chat aus einem Bildschirmfoto einpflegen lassen." })]));
}
const TURNUS = { monatlich: "monatlich", vierteljaehrlich: "vierteljährlich", halbjaehrlich: "halbjährlich", jaehrlich: "jährlich" };
const ART = { abo: "Abo", mitgliedschaft: "Mitgliedschaft", versicherung: "Versicherung", vertrag: "Vertrag" };
let editedContract = null;   // Vertrag, der gerade im Dialog bearbeitet wird; null = neuer Vertrag
function openContract(contract) {
  editedContract = contract || null;
  $("contract-head").textContent = contract ? contract.name : "Neuer Vertrag";
  for (const input of $("contract-form").elements) input.value = (contract && contract[input.name] != null) ? contract[input.name] : (input.tagName === "SELECT" ? input.options[0].value : "");
  $("contract").showModal();
}
$("contract-close").addEventListener("click", () => $("contract").close());
$("contract-save").addEventListener("click", async () => {
  const form = $("contract-form"), body = {};
  if (!form.reportValidity()) return;
  for (const input of form.elements) body[input.name] = input.type === "number" ? (input.value === "" ? null : Number(input.value)) : input.value.trim();
  try {
    let contractId = editedContract && editedContract.id;
    if (editedContract) await post(`/api/vertraege/${contractId}`, { ...body, status: "aktiv" }); else contractId = (await post("/api/vertraege", body)).id;
    if (body.vorgang) { await post(`/api/vertraege/${contractId}/vorgang`, { vorgang: body.vorgang }); loadThreadNames(); }
    $("contract").close(); toast("Vertrag gespeichert"); showContracts();
  } catch (error) { toast("Nicht gespeichert: " + error.message); }
});
