// Notizen an Vorgaengen (Editor, Verweise in beide Richtungen) und die Gespraeche mit der KI, die am Vorgang bleiben
const ADDR_KINDS = "brief|mail|eintrag|aufgabe|vertrag|vorgang|termin|wissen|zahlung|splitwise|notiz";
const NOTE_KIND = { notiz: "Notiz", ergebnis: "Ergebnis", termin: "Termin" };
const noteDraft = new Map();   // nicht gespeicherte Entwuerfe: ueberleben ein versehentlich geschlossenes Blatt, bis die Seite neu laedt

// Eine Zeile mit **fett**, *kursiv*, `Code`, Links und Adressen. Adressen werden zu Etiketten, die den Eintrag oeffnen.
function noteInline(text, back) {
  const out = [], rx = new RegExp("(\\*\\*[^*\\n]+\\*\\*)|(\\*[^*\\s][^*\\n]*\\*)|(`[^`\\n]+`)|(https?:\\/\\/[^\\s<>\"]+)|((?<![\\w:])(?:" + ADDR_KINDS + "):[1-9][0-9]{0,9}(?:[#@][1-9][0-9]{0,3})?(?![\\w:]))", "gi");
  let at = 0, m;
  while ((m = rx.exec(text))) {
    if (m.index > at) out.push(document.createTextNode(text.slice(at, m.index)));
    if (m[1]) out.push(el("b", { text: m[1].slice(2, -2) }));
    else if (m[2]) out.push(el("i", { text: m[2].slice(1, -1) }));
    else if (m[3]) out.push(el("code", { text: m[3].slice(1, -1) }));
    else if (m[4]) out.push(el("a", { href: m[4], target: "_blank", rel: "noopener noreferrer", text: m[4] }));
    else { const address = m[5].toLowerCase(), base = address.split(/[#@]/)[0];   // brief:290#4 (Abschnitt), brief:290@1 (Seite): oeffnet den Brief
      out.push(el("button", { class: "addr ref", title: "Öffnen", text: address, onclick: (e) => { e.stopPropagation(); openArtifact(base, back); } })); }
    at = m.index + m[0].length;
  }
  if (at < text.length) out.push(document.createTextNode(text.slice(at)));
  return out;
}
// Der Text einer Notiz, gesetzt: Ueberschriften (#), Listen (-, 1.), Kaestchen (- [ ]), Absaetze.
function noteView(text, back) {
  const box = el("div", { class: "note-text" }); let list = null, para = [];
  const flush = () => { if (para.length) { const p = el("p", {}); para.forEach((line, i) => { if (i) p.append(el("br", {})); p.append(...noteInline(line, back)); }); box.append(p); para = []; } };
  for (const raw of String(text || "").split("\n")) {
    const line = raw.trimEnd(), head = line.match(/^(#{1,3})\s+(.+)$/), todo = line.match(/^\s*[-*]\s+\[( |x|X)\]\s+(.*)$/), item = line.match(/^\s*[-*]\s+(.+)$/), num = line.match(/^\s*\d+[.)]\s+(.+)$/);
    if (!head && !todo && !item && !num) { list = null; if (line.trim()) para.push(line); else flush(); continue; }
    flush();
    if (head) { list = null; box.append(el(head[1].length === 1 ? "h4" : "h5", {}, ...noteInline(head[2], back))); continue; }
    const tag = num ? "ol" : "ul";
    if (!list || list.tagName.toLowerCase() !== tag) { list = el(tag, {}); box.append(list); }
    if (todo) list.append(el("li", { class: "todo" + (todo[1] === " " ? "" : " done") }, el("span", { class: "tick", "aria-hidden": "true", text: todo[1] === " " ? "☐" : "☑" }), ...noteInline(todo[2], back)));
    else list.append(el("li", {}, ...noteInline((item || num)[1], back)));
  }
  flush();
  return box;
}

// Der Editor. entryId leer: eine neue Notiz im Vorgang threadId. seed: Vorgaben fuer eine neue Notiz ({ text }).
async function openNote(threadId, entryId, back, seed) {
  let note = { id: null, vorgang_id: threadId, vorgang: "", art: "notiz", titel: "", text: (seed && seed.text) || "", datum: dayPlus(0), verweise: [], dazu: [], kommentare: 0 };
  if (entryId) { try { note = await api(`/api/notizen/${entryId}`); } catch (error) { return toast(error.message); } }
  const key = entryId ? "n" + entryId : "neu" + threadId, saved = noteDraft.get(key), again = () => openNote(threadId, entryId, back, seed);
  const title = el("input", { placeholder: "Titel", "aria-label": "Titel der Notiz", maxlength: 200 });
  const kind = el("select", { "aria-label": "Art" }, ...Object.entries(NOTE_KIND).map(([value, text]) => el("option", { value, text })));
  const day = el("input", { type: "date", "aria-label": "Datum" });
  const text = el("textarea", { class: "note-edit", rows: 14, "aria-label": "Text der Notiz", placeholder: "Schreib los. # Überschrift, - Liste, **fett**. Eine Adresse wie brief:412 wird zum Verweis." });
  title.value = saved ? saved.titel : note.titel; kind.value = saved ? saved.art : note.art; day.value = (saved ? saved.datum : note.datum) || dayPlus(0); text.value = saved ? saved.text : note.text;
  const dirty = () => title.value !== note.titel || text.value !== note.text || kind.value !== note.art || (day.value || "") !== (note.datum || "");
  const keep = () => { if (dirty()) noteDraft.set(key, { titel: title.value, text: text.value, art: kind.value, datum: day.value }); else noteDraft.delete(key); };
  for (const field of [title, kind, day, text]) field.addEventListener("input", keep);
  // Werkzeuge: wirken auf die Auswahl im Textfeld
  const change = (make) => { const a = text.selectionStart, b = text.selectionEnd, [next, from, to] = make(text.value, a, b); text.value = next; text.focus(); text.setSelectionRange(from, to); keep(); };
  const wrap = (mark) => change((v, a, b) => { const inner = v.slice(a, b) || "Text"; return [v.slice(0, a) + mark + inner + mark + v.slice(b), a + mark.length, a + mark.length + inner.length]; });
  const lines = (prefix) => change((v, a, b) => { const start = v.lastIndexOf("\n", a - 1) + 1, endAt = v.indexOf("\n", b), end = endAt < 0 ? v.length : endAt;
    const block = v.slice(start, end).split("\n").map((line) => line.startsWith(prefix) ? line.slice(prefix.length) : prefix + line.replace(/^(#{1,3} |[-*] \[[ xX]\] |[-*] )/, "")).join("\n");
    return [v.slice(0, start) + block + v.slice(end), start, start + block.length]; });
  const insert = (piece) => change((v, a, b) => { const pad = a && !/\s$/.test(v.slice(0, a)) ? " " : ""; return [v.slice(0, a) + pad + piece + " " + v.slice(b), a + pad.length + piece.length + 1, a + pad.length + piece.length + 1]; });
  // Verweis einfuegen: sucht Briefe, Mails, Aufgaben, Zahlungen; ein Tipp setzt die Adresse an die Schreibmarke
  const find = el("input", { type: "search", placeholder: "Brief, Mail, Aufgabe, Zahlung oder Notiz suchen", "aria-label": "Eintrag für den Verweis suchen", enterkeyhint: "search" });
  const hits = el("div", { class: "note-hits" }), finder = el("div", { class: "note-find", hidden: "" }, find, hits); let timer, run = 0;
  const hit = (address, name, small) => el("button", { class: "call soft stack", onclick: () => { insert(address); finder.hidden = true; find.value = ""; hits.replaceChildren(); } }, el("span", { text: name }), el("span", { text: `${small} · ${address}` }));
  find.addEventListener("input", () => { clearTimeout(timer); timer = setTimeout(async () => { const q = find.value.trim(), mine = ++run;
    if (q.length < 2) return hits.replaceChildren();
    let data; try { data = await api("/api/suche?q=" + encodeURIComponent(q)); } catch (error) { return hits.replaceChildren(el("p", { class: "note", text: error.message })); }
    if (mine !== run) return;
    const seen = new Set(), list = [], add = (address, name, small) => { if (!address || seen.has(address)) return; seen.add(address); list.push(hit(address, name, small)); };
    for (const d of data.dokumente || []) add("brief:" + d.id, d.titel, ["Brief", de(d.datum), d.absender].filter(Boolean).join(" · "));
    for (const m of data.mails || []) add("mail:" + m.id, m.titel, ["E-Mail", de(m.datum), m.absender].filter(Boolean).join(" · "));
    for (const a of data.aufgaben || []) add(taskAddress(a), a.quelle_titel || a.titel, [a.dokument_id ? "Brief" : a.eintrag_id ? "E-Mail" : "Aufgabe", a.faellig && "fällig " + de(a.faellig)].filter(Boolean).join(" · "));
    for (const z of data.zahlungen || []) add(z.adresse, `${z.richtung === "ab" ? "−" : "+"}${eur(z.betrag)} · ${z.titel}`, ["Zahlung", de(z.datum)].filter(Boolean).join(" · "));
    for (const x of data.notizen || []) if (x.id !== note.id) add(x.adresse, x.titel || "Notiz", ["Notiz", de(x.datum), "im Vorgang „" + x.vorgang + "“"].filter(Boolean).join(" · "));
    hits.replaceChildren(...(list.length ? list.slice(0, 12) : [el("p", { class: "note", text: "Nichts gefunden. Termine, Verträge und Vorgänge verweist du über ihre Adresse am Eintrag." })])); }, 300); });
  const preview = el("div", { class: "note-preview", hidden: "" });
  const tool = (label, hint, run2) => el("button", { type: "button", text: label, title: hint, "aria-label": hint, onclick: run2 });
  const showBtn = tool("Vorschau", "Vorschau zeigen", () => { const on = preview.hidden; preview.hidden = !on; text.hidden = on; showBtn.textContent = on ? "Schreiben" : "Vorschau"; showBtn.setAttribute("aria-pressed", on ? "true" : "false");
    if (on) preview.replaceChildren(text.value.trim() ? noteView(text.value, null) : el("p", { class: "note", text: "Noch kein Text." })); else text.focus(); });
  const tools = el("div", { class: "note-tools", role: "toolbar", "aria-label": "Text gestalten" },
    tool("Überschrift", "Zeile als Überschrift", () => lines("## ")), tool("Fett", "Auswahl fett", () => wrap("**")), tool("Liste", "Zeilen als Liste", () => lines("- ")), tool("Kästchen", "Zeilen zum Abhaken", () => lines("- [ ] ")),
    tool("Verweis einfügen", "Einen Brief, eine Mail, eine Aufgabe oder eine Zahlung verlinken", () => { if (!preview.hidden) showBtn.click(); finder.hidden = !finder.hidden; if (!finder.hidden) find.focus(); }), el("span", { class: "grow" }), showBtn);
  const save = async (then) => {
    if (!title.value.trim() && !text.value.trim()) { title.focus(); return toast("Titel oder Text fehlt."); }
    try { const body = { art: kind.value, titel: title.value, text: text.value, datum: day.value || null };
      const out = note.id ? await post(`/api/notizen/${note.id}`, body) : await post(`/api/vorgaenge/${threadId}/eintrag`, body);
      noteDraft.delete(key); const missing = out.unbekannt || [];
      if (then) return then(note.id || out.id);
      closeSheet(); toast(missing.length ? `Gespeichert. Diese Adressen gibt es nicht: ${missing.join(", ")}` : "Notiz gespeichert"); if (back) back(); }
    catch (error) { toast("Nicht gespeichert: " + error.message); } };
  text.addEventListener("keydown", (e) => { if ((e.ctrlKey || e.metaKey) && e.key === "s") { e.preventDefault(); save(); } });
  const row = (item, small) => el("div", { class: "item" }, el("div", {}, el("b", {}, document.createTextNode(item.titel || item.art_name), el("span", { class: "chip", text: item.art_name })),
    el("small", {}, document.createTextNode([item.absender, item.datum && de(item.datum), small].filter(Boolean).join(" · ") + " "), el("button", { class: "addr ref", text: item.adresse, title: "Öffnen",
      onclick: () => { keep(); openArtifact(item.adresse, again); } }))));
  openSheet(note.id ? "Notiz bearbeiten" : "Neue Notiz", () => [
    saved ? el("p", { class: "note quiet" }, document.createTextNode("Nicht gespeicherter Entwurf wiederhergestellt. "), link("Verwerfen", () => { noteDraft.delete(key); again(); })) : null,
    title, el("div", { class: "note-meta" }, kind, day, note.vorgang ? el("span", { class: "note", text: "im Vorgang „" + note.vorgang + "“" }) : null),
    tools, finder, text, preview,
    el("div", { class: "row note-acts" }, el("button", { class: "primary", text: "Speichern", onclick: () => save() }),
      note.id ? el("button", { text: note.kommentare ? `Zuordnen und kommentieren (${note.kommentare})` : "Zuordnen und kommentieren", title: "An einen Termin, eine Aufgabe, einen Vertrag oder einen weiteren Vorgang hängen",
        onclick: () => save((id) => openArtifact("notiz:" + id, () => openNote(threadId, id, back), true)) }) : null,
      el("button", { text: "Frag die KI dazu", title: "Speichert die Notiz und öffnet den Chat mit Bezug auf sie", onclick: () => save((id) => { if (back) back(); chatAsk("notiz:" + id, title.value.trim() || "Notiz", "Notiz"); }) })),
    note.verweise.length ? el("h3", { class: "group", text: "Verweist auf" }) : null,
    ...note.verweise.map((v) => row(v, v.aus_text ? "aus dem Text" : "von Hand zugeordnet")),
    note.dazu.length ? el("h3", { class: "group", text: "Verweist hierher" }) : null, ...note.dazu.map((v) => row(v, "")),
    note.id ? el("p", { class: "note quiet" }, link("Notiz löschen", async (a) => { if (a.dataset.sure !== "1") { a.dataset.sure = "1"; a.textContent = "Wirklich löschen? Noch einmal tippen."; return; }
      try { await api(`/api/vorgaenge/eintrag/${note.id}`, { method: "DELETE" }); noteDraft.delete(key); closeSheet(); toast("Notiz gelöscht"); if (back) back(); } catch (error) { toast(error.message); } })) : null]);
  $("sheet").classList.add("wide-sheet");
  if (wide()) (note.id || text.value ? text : title).focus();
}
// Von einem anderen Eintrag aus: eine Notiz dazu schreiben. Sie steht im Vorgang des Eintrags; haengt er an keinem, waehlst du einen.
function noteAbout(data, back) {
  const seed = { text: data.adresse + " " }, own = (data.haengt_an || []).find((t) => t.art === "vorgang");
  if (own) return openNote(Number(own.adresse.split(":")[1]), null, back, seed);
  pickTarget([data.adresse], data.titel, (goal) => { if (goal && goal.art === "vorgang") openNote(Number(goal.adresse.split(":")[1]), null, back, seed); }, { nur: ["vorgang"] });
}

// ---- Gespraeche am Vorgang -------------------------------------------------------------------
async function openTalk(thread, talkId) {   // thread: { id, name }
  let turns = [];
  if (talkId) { try { turns = (await api(`/api/gespraeche/${talkId}`)).nachrichten; } catch (error) { return toast(error.message); } }
  openChat(); chatNode.talk({ id: talkId || null, vorgang: thread.id, name: thread.name }, turns);
  $("chat-body").querySelector("textarea")?.focus();
}
// Der Abschnitt in der Ansicht des Vorgangs: neue Notiz, neues Gespraech, die gespeicherten Gespraeche
function threadTalks(thread, again) {
  const list = el("div", { class: "talk-list" });
  const fill = async () => { let data; try { data = await api(`/api/vorgaenge/${thread.id}/gespraeche`); } catch { return; }
    list.replaceChildren(...data.gespraeche.map((g) => { const item = el("div", { class: "item" }, el("div", {},
        el("b", {}, link(g.titel, () => openTalk(thread, g.id))),
        el("small", { text: [de(g.geaendert.slice(0, 10)), plural(g.nachrichten / 2, "Frage", "Fragen"), g.ort === "online" ? "online · " + g.modell : g.modell].filter(Boolean).join(" · ") }),
        el("small", {}, link("Weiterführen", () => openTalk(thread, g.id)), document.createTextNode(" · "),
          link("Umbenennen", async (a) => { const b = item.querySelector("b"), old = g.titel; b.replaceChildren(document.createTextNode(old)); b.contentEditable = "true"; b.focus(); document.getSelection().selectAllChildren(b);
            const done = async () => { b.contentEditable = "false"; const name = b.textContent.trim(); if (name && name !== old) { try { await post(`/api/gespraeche/${g.id}`, { titel: name }); if (chatTalk && chatTalk.id === g.id) chatNode.scope(false); } catch (error) { toast(error.message); } } fill(); };
            b.addEventListener("blur", done, { once: true }); b.addEventListener("keydown", (e) => { if (e.key === "Enter") { e.preventDefault(); b.blur(); } }); }), document.createTextNode(" · "),
          link("Löschen", async (a) => { if (a.dataset.sure !== "1") { a.dataset.sure = "1"; a.textContent = "Wirklich löschen?"; return; }
            try { await api(`/api/gespraeche/${g.id}`, { method: "DELETE" }); if (chatTalk && chatTalk.id === g.id) setChatScope(""); toast("Gespräch gelöscht"); } catch (error) { toast(error.message); } fill(); }))));
      item.style.setProperty("--act", "var(--email)"); return item; })); };
  fill(); list.addEventListener("neu", fill);   // eine Antwort ist angekommen: Das Gespraech steht jetzt in der Liste
  return [el("div", { class: "row thread-acts" }, el("button", { text: "Notiz schreiben", onclick: () => openNote(thread.id, null, again) }),
      el("button", { text: "Neues Gespräch mit der KI", title: "Die KI sieht die Zeitleiste und deine Notizen. Das Gespräch bleibt am Vorgang gespeichert.", onclick: () => openTalk(thread, null) })), list];
}
addEventListener("bm-gespraech", () => { for (const node of document.querySelectorAll(".talk-list")) node.dispatchEvent(new Event("neu")); });
