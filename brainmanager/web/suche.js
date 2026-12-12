// Suche: Suchfeld, Suchseite, Treffer ueber alles
let lastSearch = "";   // die letzte Suche bleibt stehen, bis du sie leerst
const SEARCH_HELP = [   // Suchsprache, siehe core/suchsprache.py
  ['Kündigung WWK', "beide Wörter kommen vor (auch als Wortteil)"],
  ['"Kündigung zum"', "genau diese Wortfolge"],
  ["-Werbung", "darf nicht vorkommen"],
  ["Hausrat ODER Haftpflicht", "eines von beiden"],
  ["versich*bedingung", "* steht für beliebige Buchstaben"],
  ['absender:WWK', 'nur von diesem Absender; mit Leerzeichen: absender:"Deutsche Rente"'],
  ["jahr:2024 · jahr:2022-2024", "nur aus diesem Jahr oder Zeitraum"],
  ["kategorie:Steuer", "nur Briefe dieser Kategorie"],
  ["art:Bescheid", "nur Briefe dieser Art"],
];
function searchHelp(fill) {
  return el("details", { class: "search-help" }, el("summary", { text: "Suchtipps" }),
    el("ul", {}, ...SEARCH_HELP.map(([example, meaning]) => el("li", {},
      el("a", { href: "#", text: example.split(" · ")[0], title: "Ins Suchfeld übernehmen", onclick: (e) => { e.preventDefault(); fill(example.split(" · ")[0]); } }),
      document.createTextNode(example.includes(" · ") ? " · " + example.split(" · ")[1] : ""), el("small", { text: " " + meaning })))),
    el("p", { class: "note", text: "Filter lassen sich kombinieren, zum Beispiel: absender:WWK jahr:2024 Zulage. Bereiche, zu denen ein Filter nicht passt (kategorie: bei Mails), bleiben leer." }));
}
function searchBox(value, help = true) {
  const input = el("input", { type: "search", placeholder: "Alles durchsuchen: Briefe, Mails, Aufgaben, Verträge …", "aria-label": "Suche", enterkeyhint: "search" });
  input.value = value || "";
  const go = () => { if (input.value.trim().length < 2) return input.focus(); lastSearch = input.value.trim();
    if (current() !== "search") tab("search", true);   // die Suche hat ihre eigene Seite: Dorthin kommst du jederzeit zurueck
    showSearch(lastSearch); };
  input.addEventListener("keydown", (e) => { if (e.key === "Enter") go(); });
  const box = el("div", { class: "search" }, input, el("button", { text: "Suchen", onclick: go }));
  // Ein Beispiel aus den Suchtipps kommt ans Ende des Suchfelds (ein Filter ergaenzt die Suche)
  const fill = (text) => { input.value = (input.value.trim() + " " + text).trim(); input.focus(); };
  return help ? el("div", { class: "search-wrap" }, box, searchHelp(fill)) : box;
}
async function showSearch(query) {
  viewKey = "search:" + query;
  let data;
  try { data = await api("/api/suche?q=" + encodeURIComponent(query)); } catch (error) { return toast(error.message); }
  if (current() !== "search" || lastSearch !== query) return;   // inzwischen woanders oder neu gesucht
  const total = data.vorgaenge.length + data.dokumente.length + data.mails.length + data.aufgaben.length + data.vertraege.length + (data.notizen || []).length + (data.zahlungen || []).length;
  const clear = el("a", { href: "#", text: "Suche leeren", onclick: (e) => { e.preventDefault(); lastSearch = ""; showSearchPage(); } });
  const nodes = [el("div", { class: "view-head" }, el("div", { class: "hello" }, el("h2", { text: "Suche" }), el("p", {}, document.createTextNode(`${total} ${total === 1 ? "Treffer" : "Treffer"} zu „${data.frage}“ · `), clear))), searchBox(query)];
  if (data.hinweis) nodes.push(el("p", { class: "note", text: data.hinweis }));
  const group = (title, rows, make) => { if (rows.length) nodes.push(el("h3", { class: "group", text: `${title} (${rows.length})` }), ...rows.map(make)); };
  const item = (title, small, more) => el("div", { class: "item" }, el("div", {}, el("b", { text: title }), el("small", { text: small }), ...(more || [])));
  const assign = (address) => el("span", {}, el("a", { href: "#", class: "hit-assign", text: "Zuordnen und kommentieren", onclick: (e) => { e.preventDefault(); e.stopPropagation(); openArtifact(address, () => {}); } }),
    el("a", { href: "#", class: "hit-assign", text: "Zur KI", onclick: (e) => { e.preventDefault(); e.stopPropagation(); chatAdd(address, null, null, false); } }));
  group("Vorgänge", data.vorgaenge, (v) => { const n = item(v.name, v.kategorie); n.addEventListener("click", () => { tab("threads", true); showThread(v.id); }); return n; });
  group("Notizen", data.notizen || [], (x) => { const n = item(x.titel || NOTE_KIND[x.art] || "Notiz", [NOTE_KIND[x.art] !== "Notiz" ? NOTE_KIND[x.art] : null, de(x.datum), "im Vorgang „" + x.vorgang + "“"].filter(Boolean).join(", "),
    [el("small", { text: x.auszug }), el("a", { href: "#", class: "hit-assign", text: "Vorgang öffnen", onclick: (e) => { e.preventDefault(); e.stopPropagation(); tab("threads", true); showThread(x.vorgang_id); } })]);
    n.addEventListener("click", () => openNote(x.vorgang_id, x.id, () => showSearch(query))); return n; });
  group("Dokumente", data.dokumente, (d) => item(d.titel, [de(d.datum), d.absender, d.kategorie].filter(Boolean).join(", "), [el("small", { text: (d.auszug || "").slice(0, 220) }),
    el("a", { href: `http://${location.hostname}:8010/documents/${d.id}/details`, target: "_blank", rel: "noopener", text: "In Paperless öffnen" }),
    link("Korrigieren", () => openDocFix(d, () => showSearch(query))), assign("brief:" + d.id)]));
  const again = () => showSearch(query);
  group("Aufgaben und Karten", data.aufgaben, (a) => { const waiting = a.status === "offen";
    const n = item(a.titel, [waiting ? "Karte im Eingang" : a.status, a.absender, a.faellig && "fällig am " + de(a.faellig)].filter(Boolean).join(", "),
      [a.quelle_titel && a.quelle_titel !== a.titel ? el("small", { text: a.quelle_titel }) : null, tagRow(a, a.id),
       waiting ? el("a", { href: "#", text: "Im Eingang öffnen", onclick: (e) => { e.preventDefault(); const hit = tasks.find((t) => t.id === a.id); if (hit) tasks = [hit, ...tasks.filter((t) => t !== hit)]; tab("inbox"); } }) : null,
       a.dokument_id ? sourceLink("dokument", a.dokument_id) : null, a.eintrag_id ? sourceLink("eintrag", a.eintrag_id, again) : null, assign(taskAddress(a))]);
    return n; });
  group("E-Mails", data.mails, (m) => item(m.titel, [de(m.datum), m.absender].filter(Boolean).join(", "), [el("small", { text: m.auszug }), m.id ? sourceLink("eintrag", m.id, again) : null, m.id ? assign("mail:" + m.id) : null]));
  group("Verträge", data.vertraege, (c) => { const n = item(c.name, [c.anbieter, c.status].filter(Boolean).join(", "), [assign("vertrag:" + c.id)]); n.addEventListener("click", () => tab("contracts")); return n; });
  group("Zahlungen", data.zahlungen || [], (z) => { const items = (z.bestellung || {}).artikel || [];
    const n = item(`${z.richtung === "ab" ? "−" : "+"}${eur(z.betrag)} · ${z.titel}`, [de(z.datum), z.empfaenger, z.karte ? CARD_STATE[z.karte.stand] : ""].filter(Boolean).join(", "),
      [el("small", { text: (items.length ? items.map((i) => `${i.menge}× ${i.name}`).join(" · ") : z.zweck).slice(0, 220) }), assign(z.adresse), z.karte ? assign(z.karte.adresse) : null]);
    if (z.karte) n.querySelectorAll(".hit-assign")[1].textContent = "Splitwise-Karte zuordnen";
    n.addEventListener("click", () => openArtifact(z.adresse, again)); return n; });
  if (!total) nodes.push(el("p", { class: "note", text: `Nichts gefunden zu „${data.frage}“.` }));
  $("list").replaceChildren(...panels(nodes));
}
function showSearchPage() {
  if (lastSearch) return showSearch(lastSearch);   // zurueck auf der Suchseite: die letzte Suche steht noch da
  viewKey = "searchpage";
  $("list").replaceChildren(el("div", { class: "view-head" }, el("div", { class: "hello" }, el("h2", { text: "Suche" }), el("p", { text: "Briefe, Mails, Aufgaben, Vorgänge und Verträge. Die Suche läuft auf diesem Rechner." }))),
    el("div", { style: "max-width:720px" }, searchBox()),
    el("p", { class: "note" }, link("Alle Mails durchblättern", () => tab("mails")), document.createTextNode(" · "), link("Ohne Karte abgelegte Schreiben durchsehen", () => openFiled({ tage: "7" }))));
  $("list").querySelector("input")?.focus();
}
