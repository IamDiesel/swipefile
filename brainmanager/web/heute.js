// Startseite und Mails
const loading = (text) => { if (!$("list").childElementCount) $("list").replaceChildren(el("div", { class: "status", text: text || "Lade …" })); };
let taskFilter = "";   // der Filter ueber den Aufgaben bleibt beim Neuzeichnen stehen
async function showToday() {
  viewKey = "today"; lastFresh = Date.now();
  let data; loading();
  try { data = await api("/api/heute"); } catch (error) { return toast(error.message); }
  const hour = new Date().getHours(), open = data.ueberfaellig.length + data.heute.length;
  const head = el("div", { class: "view-head" },
    el("div", { class: "hello" }, el("h2", { text: hour < 11 ? "Guten Morgen" : hour < 18 ? "Guten Tag" : "Guten Abend" }),
      el("p", { text: `${shortDay(data.datum)} · ${open ? open + (open === 1 ? " Aufgabe" : " Aufgaben") + " für heute" : "für heute steht nichts an"}${data.eingang ? `, ${data.eingang} ${data.eingang === 1 ? "Karte" : "Karten"} im Eingang` : ""}` })),
    el("div", { class: "wide-only", style: "flex:0 1 420px" }, searchBox("", false)),
    el("button", { class: "icon-btn narrow-only", "aria-label": "Suchen", onclick: () => tab("search") }, glyph("suche")));

  // Spalte 1: was auf eine Entscheidung wartet
  const inbox = el("section", {}, el("h3", { class: "col-title", text: "Eingang" }));
  if (data.eingang) {
    inbox.append(el("button", { class: "call", onclick: () => tab("inbox") },
      el("span", { text: data.eingang === 1 ? "1 Karte wartet" : `${data.eingang} Karten warten` }), el("span", { text: "Jetzt entscheiden →" })));
    const first = tasks.slice(0, 3);
    if (first.length) inbox.append(el("div", { class: "preview wide-only" }, ...first.map((t) => el("button", { onclick: () => { tasks = [t, ...tasks.filter((o) => o !== t)]; tab("inbox"); } },
      el("b", { text: t.titel }), el("small", { text: [t.absender || (t.herkunft === "claude" ? "Vorschlag von Claude" : ""), t.faellig && "fällig " + de(t.faellig)].filter(Boolean).join(" · ") })))));
  } else inbox.append(el("p", { class: "note", text: "Alles entschieden. Neue Karten erscheinen, sobald du Briefe scannst oder Mails eintreffen." }));
  if (data.in_vorbereitung) { inbox.append(el("p", { class: "note", text: `Die lokale KI bereitet noch ${data.in_vorbereitung} ${data.in_vorbereitung === 1 ? "Karte" : "Karten"} vor${waitNote(data)}. Die Seite aktualisiert sich von selbst.` }));
    clearTimeout(showToday.timer); showToday.timer = setTimeout(() => { if ($("tab-today").getAttribute("aria-pressed") === "true" && !document.activeElement.closest("#list")) showToday(); }, 15000); }
  if (data.fehler) { inbox.append(el("p", { class: "note", text: data.fehler })); if (showToday.lastError !== data.fehler) noteProblem(data.fehler, "Hintergrund"); }
  showToday.lastError = data.fehler || "";
  if (problems.length) inbox.append(el("button", { class: "call soft", onclick: openProblems }, el("span", { text: plural(problems.length, "Meldung", "Meldungen") + ", zuletzt: " + problems[0].text.slice(0, 60) }), el("span", { text: "Ansehen →" })));
  const soft = (count, text, target, go) => { if (count) inbox.append(el("button", { class: "call soft", onclick: () => tab(target) }, el("span", { text }), el("span", { text: go + " →" }))); };
  // Vorschlaege fuer Vorgaenge stehen im Vorgang selbst, nicht hier: Die Startseite ist fuer das, was heute zu tun ist.
  if (data.abgelegt_unsicher) inbox.append(el("button", { class: "call soft warn", onclick: () => openFiled({ tage: "0" }) },
    el("span", { text: data.abgelegt_unsicher === 1 ? "Bei 1 abgelegten Schreiben war die KI unsicher" : `Bei ${data.abgelegt_unsicher} abgelegten Schreiben war die KI unsicher` }), el("span", { text: "Prüfen →" })));
  if (data.abgelegt_heute) inbox.append(el("p", { class: "note quiet" }, link(data.abgelegt_heute === 1 ? "Heute 1 Schreiben ohne Karte abgelegt" : `Heute ${data.abgelegt_heute} Schreiben ohne Karte abgelegt`, () => openFiled({ tage: "0" })),
    document.createTextNode(data.abgelegt_unsicher ? "" : " Nichts davon braucht dich.")));
  soft(data.vertrags_vorschlaege, data.vertrags_vorschlaege === 1 ? "1 neuer Vertrags-Vorschlag" : `${data.vertrags_vorschlaege} neue Vertrags-Vorschläge`, "contracts", "Ansehen");
  const know = data.wissen || {};
  soft(know.vorschlaege, `${know.vorschlaege} ${know.vorschlaege === 1 ? "Wissens-Vorschlag wartet" : "Wissens-Vorschläge warten"}`, "knowledge", "Ansehen");
  soft(know.pruefen, `${know.pruefen} ${know.pruefen === 1 ? "Wissenseintrag" : "Wissenseinträge"} zum Prüfen`, "knowledge", "Prüfen");
  $("n-knowledge").textContent = (know.vorschlaege || 0) + (know.pruefen || 0) || "";
  soft(data.splitwise, data.splitwise === 1 ? "1 Splitwise-Karte wartet" : `${data.splitwise} Splitwise-Karten warten`, "splitwise", "Wischen");
  $("n-splitwise").textContent = data.splitwise || "";

  // Spalte 2: angenommene Aufgaben
  const work = el("section", {}, el("h3", { class: "col-title", text: "Aufgaben" }));
  const all = [...data.ueberfaellig, ...data.heute, ...data.woche, ...data.spaeter, ...data.ohne_tag];
  const filter = el("input", { type: "search", placeholder: "Aufgaben filtern", "aria-label": "Aufgaben filtern", enterkeyhint: "search" }); filter.value = taskFilter;
  const none = el("p", { class: "note", hidden: "", text: "Keine Aufgabe passt zum Filter." });
  const applyFilter = () => { taskFilter = filter.value; const words = taskFilter.toLowerCase().split(/\s+/).filter(Boolean); let shown = 0;
    for (const head of work.querySelectorAll("h3.group")) { let any = false;
      for (let n = head.nextElementSibling; n && n.matches(".item"); n = n.nextElementSibling) { const hit = words.every((w) => n.textContent.toLowerCase().includes(w)); n.hidden = !hit; any = any || hit; shown += hit; }
      head.hidden = !any; }
    none.hidden = !words.length || shown > 0; };
  filter.addEventListener("input", applyFilter);
  if (all.length > 3 || taskFilter) work.append(el("div", { class: "filter" }, filter));   // bei einer Handvoll Aufgaben braucht es keinen Filter
  const section = (title, rows) => { if (rows.length) work.append(el("h3", { class: "group", text: `${title} (${rows.length})` }), ...rows.map((t) => taskItem(t, showToday))); };
  section("Überfällig", data.ueberfaellig); section("Heute", data.heute); section("Diese Woche", data.woche); section("Später", data.spaeter); section("Ohne Tag", data.ohne_tag);
  if (!open && !data.woche.length && !data.spaeter.length && !data.ohne_tag.length) work.append(el("p", { class: "note", text: "Keine offenen Aufgaben." }));
  work.append(none); applyFilter();
  const title = el("input", { placeholder: "Neue Aufgabe, z. B. Handwerker anrufen", "aria-label": "Neue Aufgabe", style: "flex:1 0 100%" });
  const when = el("input", { type: "date", "aria-label": "Geplant für", style: "flex:1 1 130px" });
  const repeat = el("select", { "aria-label": "Wiederholung", style: "flex:1 1 120px" }, el("option", { value: "", text: "einmalig" }), ...Object.entries(REPEAT).map(([k, v]) => el("option", { value: k, text: v })));
  const thread = el("input", { list: "vorgaenge", placeholder: "Vorgang (optional)", "aria-label": "Vorgang", style: "flex:1 1 140px" });
  const more = el("div", { class: "row task-more", hidden: "", style: "margin:0;flex:1 0 100%" }, when, repeat, thread);
  const add = async () => { if (!title.value.trim()) return title.focus();
    try { await post("/api/aufgaben", { titel: title.value, geplant: when.value || null, wiederholung: repeat.value, vorgang: thread.value }); if (thread.value.trim()) loadThreadNames(); toast("Aufgabe angelegt"); showToday(); } catch (error) { toast("Nicht angelegt: " + error.message); } };
  title.addEventListener("keydown", (e) => { if (e.key === "Enter") add(); });
  title.addEventListener("focus", () => { more.hidden = false; });
  work.append(el("div", { class: "row" }, title, more, el("button", { text: "Anlegen", onclick: add })));

  // Spalte 3: Termine und Fristen
  let datesMode = remember("bm-heute-termine") === "kalender" ? "kalender" : "liste";
  const modeSeg = el("div", { class: "cal-seg", role: "group", "aria-label": "Termine als Liste oder Kalender" }, ...[["liste", "Liste"], ["kalender", "Kalender"]].map(([key, label]) =>
    el("button", { "data-mode": key, text: label, onclick: () => { datesMode = key; remember("bm-heute-termine", key); showDates(); } })));
  const dates = el("section", {}, el("div", { class: "col-head" }, el("h3", { class: "col-title", text: "Termine und Fristen" }), modeSeg));
  const events = el("div", {}, el("p", { class: "note", text: "Termine werden geladen …" }));   // kommen nach, damit ein langsamer Kalender die Seite nicht aufhaelt
  const dueBox = el("div", {});
  dates.append(events, dueBox);
  if ((data.brief_fristen || []).length) dueBox.append(el("h3", { class: "group", text: "Fristen aus abgelegten Briefen" }), ...data.brief_fristen.map((f) => {
    const late = f.tag < data.datum, left = Math.round((dayDate(f.tag) - dayDate(data.datum)) / 86400000);
    const item = el("div", { class: "item", tabindex: "0", role: "button" }, el("div", {}, el("b", { text: f.titel }),
      el("small", { class: late ? "late-due" : "soon", text: late ? `Frist war am ${de(f.tag)}` : left === 0 ? "Frist heute" : `Frist am ${de(f.tag)} (noch ${plural(left, "Tag", "Tage")})` }), el("small", { text: f.info })),
      el("button", { class: "pill", style: "align-self:center", title: "Erledigt, Frist abhaken", "aria-label": "Frist abhaken: " + f.titel, text: "Abhaken", onclick: (e) => { e.stopPropagation(); settleDeadline(f, showToday); } }));
    item.style.setProperty("--act", "var(--warn)"); item.style.cursor = "pointer"; item.addEventListener("click", () => openDeadline(f, showToday));
    item.addEventListener("keydown", (e) => { if (e.key === "Enter" && e.target === item) openDeadline(f, showToday); }); return item; }));
  if (data.fristen.length) dueBox.append(el("h3", { class: "group", text: "Kündigungsfristen in 30 Tagen" }), ...data.fristen.map((c) => {
    const item = el("div", { class: "item" }, el("div", {}, el("b", { text: c.name }),
      el("small", { class: "soon", text: `Kündigen bis ${de(c.kuendigen_bis)} (noch ${c.tage_bis_frist} ${c.tage_bis_frist === 1 ? "Tag" : "Tage"})` })));
    item.style.setProperty("--act", "var(--steuer)"); item.style.cursor = "pointer"; item.addEventListener("click", () => tab("contracts")); return item; }));

  $("list").replaceChildren(head, el("div", { class: "cols3" }, inbox, work, dates));
  // Kalender auf der Startseite: ein Monat mit Punkten; der gewaehlte Tag steht darunter als Liste
  const cal = { monat: data.datum.slice(0, 7), tag: data.datum };
  const showMonth = async () => {
    const first = cal.monat + "-01", end = (() => { const d = dayDate(first); d.setMonth(d.getMonth() + 1); return dayIso(d); })();
    let got; try { got = await api(`/api/kalender?von=${first}&bis=${end}`); } catch (error) { return events.replaceChildren(el("p", { class: "note", text: error.message })); }
    if (viewKey !== "today" || datesMode !== "kalender") return;
    const turn = (dir) => { const d = dayDate(cal.monat + "-15"); d.setMonth(d.getMonth() + dir); cal.monat = dayIso(d).slice(0, 7); cal.tag = cal.monat === data.datum.slice(0, 7) ? data.datum : cal.monat + "-01"; showMonth(); };
    const day = cal.tag, here = got.termine.filter((ev) => ev.beginn.slice(0, 10) <= day && evEnd(ev).slice(0, 10) >= day), due = (got.fristen || []).filter((f) => f.tag === day);
    const line = (title, small, color, run) => { const item = el("div", { class: "item", tabindex: "0", role: "button" }, el("div", {}, el("b", { text: title }), el("small", { text: small }))); item.style.setProperty("--act", color); item.style.cursor = "pointer";
      item.addEventListener("click", run); item.addEventListener("keydown", (e) => { if (e.key === "Enter") run(); }); return item; };
    events.replaceChildren(el("div", { class: "today-cal" },
      el("div", { class: "today-cal-head" }, el("button", { "aria-label": "Voriger Monat", text: "‹", onclick: () => turn(-1) }), el("b", { text: dayDate(first).toLocaleDateString("de-DE", { month: "long", year: "numeric" }) }),
        cal.monat !== data.datum.slice(0, 7) ? el("button", { text: "Heute", onclick: () => { cal.monat = data.datum.slice(0, 7); cal.tag = data.datum; showMonth(); } }) : null, el("button", { "aria-label": "Nächster Monat", text: "›", onclick: () => turn(1) })),
      calMiniMonth(cal.monat, calMarks(got.termine, got.fristen || []), { today: data.datum, selected: cal.tag, onDay: (picked) => { cal.tag = picked; showMonth(); } }),
      el("h3", { class: "group", style: "margin:4px 0 0", text: day === data.datum ? "Heute" : dayDate(day).toLocaleDateString("de-DE", { weekday: "long", day: "numeric", month: "long" }) }),
      ...here.map((ev) => line(ev.titel, [ev.ganztaegig ? (ev.ende && ev.ende !== ev.beginn ? `ganztägig, ${de(ev.beginn)} bis ${de(ev.ende)}` : "ganztägig") : ev.beginn.slice(0, 10) === day ? ev.beginn.slice(11, 16) + (ev.ende && ev.ende.slice(0, 10) === day ? " bis " + ev.ende.slice(11, 16) : "") + " Uhr" : "seit " + de(ev.beginn.slice(0, 10)), ev.ort, ev.kalender].filter(Boolean).join(" · "),
        "var(--termin)", () => openEvent(ev, showMonth, got.stand.kalender, got.stand.aendern_erlaubt))),
      ...due.map((f) => line(dueLabel(f), f.info, f.art === "geplant" ? "var(--todo)" : "var(--warn)", () => openDeadline(f, showMonth))),
      !here.length && !due.length ? el("p", { class: "note", style: "padding:0;margin:0", text: got.stand.verbunden ? "An diesem Tag steht nichts an." : "Kein Kalender verbunden. Fristen erscheinen trotzdem." }) : null,
      el("p", { class: "note", style: "padding:0;margin:0" }, link("Zum Kalender", () => { calView.tag = cal.tag; calView.art = "monat"; tab("calendar"); }))));
  };
  const showDates = () => { modeSeg.querySelectorAll("button").forEach((b) => b.setAttribute("aria-pressed", String(b.dataset.mode === datesMode))); dueBox.hidden = datesMode === "kalender";
    if (datesMode === "kalender") showMonth(); else listDates(); };
  const listDates = () => api("/api/kalender/termine?tage=7").then((cal) => { if (datesMode !== "liste") return;
    if (!cal.termine.length) return events.replaceChildren(el("p", { class: "note", text: "Keine Termine in den nächsten 7 Tagen." }));
    events.replaceChildren(...cal.termine.slice(0, 12).map((ev) => {
      const item = el("div", { class: "item" }, el("div", {}, el("b", {}, el("span", { class: "when", text: shortDay(ev.beginn) + (ev.ganztaegig ? "" : " " + ev.beginn.slice(11, 16)) }), document.createTextNode(" " + ev.titel)),
        el("small", { text: [ev.kalender, ev.ort].filter(Boolean).join(", ") }),
        (ev.vorgaenge || []).length || (ev.vertraege || []).length || ev.eintraege || ev.kommentare ? el("small", { class: "maybe", text: [(ev.vorgaenge || []).length && "Vorgang: " + ev.vorgaenge.join(", "), (ev.vertraege || []).length && "Vertrag: " + ev.vertraege.join(", "),
          ev.eintraege && plural(ev.eintraege, "Eintrag hängt daran", "Einträge hängen daran"), ev.kommentare && plural(ev.kommentare, "Kommentar", "Kommentare")].filter(Boolean).join(" · ") }) : null));
      item.style.setProperty("--act", "var(--termin)");
      if (ev.adresse) { item.style.cursor = "pointer"; item.tabIndex = 0; item.setAttribute("role", "button"); item.title = "Zuordnen und kommentieren";
        item.addEventListener("click", () => openArtifact(ev.adresse, () => { if (viewKey === "today") showToday(); })); }   // Termin kommentieren, an einen Vorgang haengen
      return item; })); }).catch(() => { if (datesMode === "liste") events.replaceChildren(el("p", { class: "note", text: "Kein Kalender verbunden. Unter Konten lässt sich einer einrichten." })); });
  showDates();
}
const mailView = { frage: "", tage: "", stand: "", art: "persoenlich", konto: "", schlagwort: "" };
async function showMails() {   // alle gespeicherten Mails: blaettern und filtern, ohne erst suchen zu muessen
  viewKey = "mails";
  const PAGE = 50, list = el("div", { class: "group-list mail-list" }), count = el("p", { class: "note mail-count" }), more = el("button", { class: "mail-more", text: "Weitere laden", hidden: "" });
  const pick = (label, key, options) => { const box = el("select", { "aria-label": label }, ...options.map(([value, text]) => el("option", { value, text }))); box.value = mailView[key];
    box.addEventListener("change", () => { mailView[key] = box.value; fill(true); }); return box; };
  const days = pick("Zeitraum", "tage", [["", "Jeder Zeitraum"], ["7", "Letzte 7 Tage"], ["30", "Letzte 30 Tage"], ["365", "Letzte 12 Monate"]]);
  const kind = pick("Art der Mails", "art", [["persoenlich", "Ohne Massenmails"], ["", "Alle Mails"], ["massenmail", "Nur Massenmails"], ["anhang", "Mit Anhang"]]);
  const state = pick("Was aus der Mail wurde", "stand", [["", "Jeder Stand"]]), account = pick("Postfach", "konto", [["", "Alle Postfächer"]]), tag = pick("Schlagwort", "schlagwort", [["", "Alle Schlagworte"]]);
  const words = el("input", { type: "search", placeholder: "Betreff, Absender oder Text", "aria-label": "Mails durchsuchen", enterkeyhint: "search" }); words.value = mailView.frage;
  let timer; words.addEventListener("input", () => { clearTimeout(timer); timer = setTimeout(() => { mailView.frage = words.value.trim(); fill(true); }, 300); });
  let shown = 0, total = 0, run = 0;
  const options = (box, key, first, rows) => { box.replaceChildren(el("option", { value: "", text: first }), ...rows.map(([value, text]) => el("option", { value, text })));
    if (mailView[key] && !rows.some(([value]) => value === mailView[key])) box.append(el("option", { value: mailView[key], text: mailView[key] })); box.value = mailView[key]; };
  const row = (m) => { const when = m.empfangen ? de(m.empfangen.slice(0, 10)) + ", " + m.empfangen.slice(11, 16) + " Uhr" : "";
    const item = el("div", { class: "item mrow", tabindex: "0", role: "button", "aria-label": "E-Mail ansehen: " + m.titel },
      el("b", { text: m.titel }),
      el("small", { class: "meta", text: [when, m.absender, account.options.length > 2 ? m.konto : ""].filter(Boolean).join(" · ") }),
      m.auszug ? el("span", { class: "excerpt", text: m.auszug }) : null,
      el("div", { class: "mail-marks" }, el("span", { class: "chip state-" + m.stand, text: m.stand_name + (m.aufgabe_titel && m.aufgabe_titel !== m.titel ? ": " + m.aufgabe_titel : "") }),
        m.massenmail ? el("span", { class: "chip", text: "Massenmail" }) : null,
        m.anhaenge.length ? el("span", { class: "chip", title: m.anhaenge.join(", "), text: plural(m.anhaenge.length, "Anhang", "Anhänge") }) : null,
        ...m.vorgaenge.map((name) => el("span", { class: "chip", text: "Vorgang: " + name })), ...(m.ziele || []).map((g) => el("span", { class: "chip", text: g.art_name + ": " + g.titel })), ...m.schlagworte.map((name) => el("span", { class: "chip", text: name })), addrChip(m.adresse)),
      el("div", { class: "filed-links" }, link(m.kommentare ? `Zuordnen und kommentieren (${m.kommentare})` : "Zuordnen und kommentieren", () => openArtifact(m.adresse, () => fill(true))),
        m.stand === "eingang" ? link("Im Eingang öffnen", () => { const hit = tasks.find((t) => t.id === m.aufgabe_id); if (!hit) return toast("Die Karte liegt gerade nicht oben im Eingang. Sie kommt dort wieder."); tasks = [hit, ...tasks.filter((t) => t !== hit)]; tab("inbox"); }) : null));
    const open = (e) => { if (e.target.closest("a, button")) return; openEntry(m.id); };
    item.addEventListener("click", open); item.addEventListener("keydown", (e) => { if (e.key === "Enter" && e.target === item) openEntry(m.id); });
    return item; };
  const fill = async (fresh) => {
    const mine = ++run; if (fresh) shown = 0;
    const query = new URLSearchParams({ anzahl: String(PAGE), ab: String(shown) });
    for (const key of ["frage", "tage", "stand", "art", "konto", "schlagwort"]) if (mailView[key]) query.set(key, mailView[key]);
    let data; try { data = await api("/api/mails?" + query); } catch (error) { if (mine === run) toast(error.message); return; }
    if (mine !== run || viewKey !== "mails") return;   // inzwischen wurde neu gefiltert oder die Seite gewechselt
    if (data.filter) { const f = data.filter;
      options(state, "stand", "Jeder Stand", f.staende.filter((s) => s.anzahl).map((s) => [s.wert, `${s.name} (${s.anzahl.toLocaleString("de-DE")})`]));
      options(account, "konto", "Alle Postfächer", f.konten.map((k) => [k.name, `${k.name} (${k.anzahl.toLocaleString("de-DE")})`])); account.hidden = f.konten.length < 2;
      count.dataset.all = f.gesamt; }
    const nodes = data.mails.map(row);
    if (fresh) list.replaceChildren(...nodes); else list.append(...nodes);
    shown += data.mails.length; total = data.gesamt;
    const all = Number(count.dataset.all || 0), n = (x) => x.toLocaleString("de-DE");
    count.textContent = !all ? "Noch keine Mails gespeichert. Sie kommen, sobald unter Konten ein Postfach eingerichtet ist."
      : !total ? "Keine Mail passt zu dieser Auswahl."
      : `${shown < total ? `${n(shown)} von ${n(total)}` : n(total)} ${total === 1 ? "Mail" : "Mails"}` + (total < all ? ` aus ${n(all)} gespeicherten` : "") + ", neueste zuerst.";
    more.hidden = shown >= total; more.disabled = false;
  };
  more.addEventListener("click", () => { more.disabled = true; fill(false); });
  $("list").replaceChildren(el("div", { class: "view-head" }, el("div", { class: "hello" }, el("h2", { text: "Mails" }), el("p", { text: "Alles, was BrainManager aus deinen Postfächern gespeichert hat. Ein Tipp öffnet die Mail." }))),
    el("div", { class: "filed-tools mail-tools" }, words, days, kind, state, account, tag), count, list, more);
  try { const all = await api("/api/schlagworte"); options(tag, "schlagwort", "Alle Schlagworte", all.map((t) => [t.name, t.name])); } catch {}
  await fill(true);
}
