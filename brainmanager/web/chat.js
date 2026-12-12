// Der KI-Chat: Chatleiste (auch an der Karte), Warten auf die Antwort, Gespraech, Vorschlaege, das Chatfenster
let chatScope = "";   // "steuer:2026": Das Gespraech sieht nur die Unterlagen dieses Steuerjahrs
function setChatScope(value) { if (value === chatScope) return; chatScope = value; if (!value.startsWith("vorgang:")) chatTalk = null; if (chatNode) chatNode.scope(true); }
let chatTalk = null;   // { id, vorgang, name }: ein Gespraech, das am Vorgang gespeichert bleibt (Bereich "vorgang:7")
// Worauf sich die naechste Nachricht bezieht: der Sammelkorb (Eintraege, die du der KI mitgibst) und der Vorgang, der gerade offen ist.
// Die Zeile ueber dem Eingabefeld zeigt beides; ein einzelner Eintrag ist "das hier".
let chatBasket = [];     // [{ adresse, titel, art }]: ueber "Frag die KI dazu" oder "Zur KI"; bleiben, bis du sie entfernst
const BASKET_MAX = 6;
let chatAboutOff = "";   // Adresse des offenen Vorgangs, den du nicht mitgeben willst, solange er offen ist
function chatOpenThread() {
  const open = chatScope ? null : shownThread();   // der Vorgang, der gerade in der Ansicht steht
  return open && "vorgang:" + open.id !== chatAboutOff ? { adresse: "vorgang:" + open.id, titel: open.name, art: "Vorgang", offen: true } : null;
}
function chatSeen() {   // was mit der naechsten Nachricht mitgeht
  const items = chatBasket.filter((a) => a.adresse !== chatScope), open = chatOpenThread();
  return { items, open: open && !items.some((a) => a.adresse === open.adresse) ? open : null };
}
function chatAdd(address, title, kind, show) {   // einen Eintrag in den Sammelkorb; show: den Chat gleich oeffnen
  if (!chatBasket.some((a) => a.adresse === address)) {
    if (chatBasket.length >= BASKET_MAX) return toast(`Höchstens ${BASKET_MAX} Einträge auf einmal. Entferne zuerst einen.`);
    const item = { adresse: address, titel: title || address, art: kind || "" };
    chatBasket.push(item);
    if (!title || !kind) api("/api/adressen/" + address).then((d) => { item.titel = title || d.titel || d.art_name || address; item.art = kind || d.art_name || ""; if (chatNode) chatNode.about(); }).catch(() => {});
  }
  if (show) { closeSheet(); openChat(); $("chat-body").querySelector("textarea").focus(); }
  else toast(`Für die KI vorgemerkt: ${plural(chatBasket.length, "Eintrag", "Einträge")}. Öffne den Chat und stell deine Frage.`);
  if (chatNode) chatNode.about();
}
function chatAsk(address, title, kind) { chatAdd(address, title, kind, true); }   // aus einem Blatt heraus: in den Korb und Chat oeffnen
const kiLink = (address, title, kind) => link("Zur KI", () => chatAdd(address, title, kind, false));   // in Listen: nur vormerken
addEventListener("bm-ansicht", () => { const open = shownThread();
  if (chatAboutOff && !(open && "vorgang:" + open.id === chatAboutOff)) chatAboutOff = "";   // der Vorgang ist zu: Beim naechsten Oeffnen gilt er wieder
  if (chatNode) chatNode.about(); });
let chatNode = null;   // bleibt bestehen, wenn die Startseite sich neu aufbaut; das Gespraech liegt nur im Speicher dieser Seite
let chatOpen = [];     // Nachrichten dieses Gespraechs, deren Antwort noch in der Schlange der KI steht
// Die Zeile in einer Sprechblase, solange die Antwort aussteht. q: der Auftrag, wie ihn die Schlange meldet
function waitLine(node, q, cancel) {
  const text = !q ? "Wartet auf die KI" : q.status === "laeuft" ? (q.stand ? `${AI_PHASE[q.stand.phase] || "Das Modell wird gestartet"} … ${q.stand.sekunden} s` : "Wird gestartet …")
    : q.davor ? `Wartet auf die KI, ${plural(q.davor, "Auftrag", "Aufträge")} davor` : "Wartet auf die KI";
  const thought = q && q.stand && q.stand.phase === "denkt" && q.stand.denken;
  node.classList.add("wait");
  node.replaceChildren(...[el("span", { class: "wait-line", text }), thought ? el("small", { class: "wait-thought", text: "… " + thought }) : null,
    cancel ? el("a", { href: "#", class: "wait-stop", text: "Abbrechen", onclick: cancel }) : null].filter(Boolean));
}
const chatTurns = [];
// Aeltere Runden fasst die KI nach einer Antwort im Hintergrund zusammen (nur lokale Modelle): Danach gehen nur die
// Runden ab "bis" im Wortlaut mit, davor die Zusammenfassung. chatGen zaehlt neue Gespraeche, damit eine spaete
// Zusammenfassung nicht in ein neues Gespraech geraet.
let chatSummary = { text: "", bis: 0 }, chatGen = 0, chatCompressing = false;
let chatQuotes = [];   // [{ rolle, text, node }]: Nachrichten, die du zitierst; gehen immer im Wortlaut mit, hoechstens sechs
document.addEventListener("click", () => document.querySelectorAll(".chat-menu").forEach((m) => { m.hidden = true; }));
// Die Chatleiste, ueberall dieselbe: Anhaengen, Modell, Denkaufwand, Senden. Was ein Modell kann, meldet der Server.
// actions: Knoepfe rechts ({ text, primary, run(nachricht) }); Enter loest den ersten mit primary aus.
// Was die App fuer eine Antwort verdichtet hat, als eine Zeile ("Verdichtet (Stufe 2, automatisch): brief:418, 140 von 520 Saetzen")
function denseNote(v) {
  if (!v || !(v.verdichtet || []).length) return "";
  const how = v.gewaehlt === "auto" ? `Stufe ${v.stufe}, automatisch` : v.stufe === "aus" ? "aus" : `Stufe ${v.stufe}`;
  const last = new Map(v.verdichtet.map((n) => [n.adresse, n]));   // derselbe Brief, mehrmals verdichtet (Fokus): der letzte Stand zaehlt
  return `Verdichtet (${how}): ` + [...last.values()].map((n) => `${n.adresse}, ${n.behalten} von ${n.gesamt} Sätzen` + (n.nach ? `, nach „${n.nach}“` : "")).join("; ");
}
// Vorwaermen: Gehst du ins Eingabefeld, laedt ein grosses lokales Modell schon, waehrend du tippst (api_chat.chat_warm).
const warmedAt = new Map();   // Modell -> wann zuletzt gefragt (hoechstens alle drei Minuten)
async function warmModel(model) {
  if (!model || model.ort !== "lokal" || !model.id.startsWith("llamacpp:") || Date.now() - (warmedAt.get(model.id) || 0) < 180000) return;
  warmedAt.set(model.id, Date.now());
  try { const out = await post("/api/chat/vorwaermen", { modell: model.id });
    if (out.status === "laedt" && out.name) toast(`${out.name} wird schon geladen, während du schreibst (dauert ein bis vier Minuten).`); } catch { /* nur ein Vorgriff */ }
}
function composer({ store, placeholder, localOnly, actions, onModel, where = "chat" }) {   // where: "chat" oder "karte" (Vorgabe der Verdichtungsstufe)
  const input = el("textarea", { rows: 1, placeholder, "aria-label": "Nachricht an die KI", enterkeyhint: "send" });
  const file = el("input", { type: "file", accept: "image/png,image/jpeg,image/webp,image/gif", multiple: "", hidden: "" });
  const preview = el("div", { class: "chat-preview" }), about = el("p", { class: "chat-hint" });
  const pick = el("select", { "aria-label": "Modell" });
  const level = el("select", { "aria-label": "Denkaufwand", hidden: "" });   // nur sichtbar, wenn das Modell Stufen anbietet
  // Verdichten: wie stark zu lange Unterlagen fuer ein lokales Modell verdichtet werden (core/verdichtung.py); fuer alle lokalen Modelle
  const dense = el("select", { "aria-label": "Verdichten", hidden: "" });
  const help = el("div", { class: "chat-help", hidden: "" });   // ⓘ: was die Stufen bedeuten
  const info = el("button", { class: "chat-info", type: "button", text: "i", title: "Was bedeuten Nachdenken und Verdichten?", "aria-label": "Erklärung zu Nachdenken und Verdichten",
    "aria-expanded": "false", hidden: "", onclick: () => { help.hidden = !help.hidden; info.setAttribute("aria-expanded", String(!help.hidden)); showHelp(); } });
  let denseInfo = null;   // { stufen, hinweis, vorgabe } aus /api/chat/modelle
  const choice = el("span", { class: "chat-choice", hidden: "" }, pick, level, dense, info);
  // Kurz statt drei Auswahlfelder und fuenf Zeilen Modellbeschreibung (Wunsch des Nutzers vom 10.12.2026: zu viel Platz
  // fuer Dinge, die man nicht jedes Mal braucht). Ein Tipp klappt die Auswahl auf; offen oder zu merkt sich der Browser.
  const summary = el("button", { type: "button", class: "chat-summary", "aria-expanded": "false", title: "Modell, Nachdenken und Verdichten wählen",
    onclick: () => { const open = choice.hidden; choice.hidden = !open; summary.setAttribute("aria-expanded", String(open)); remember("bm-wahl-offen:" + where, open ? "1" : "");
      if (!open) { help.hidden = true; info.setAttribute("aria-expanded", "false"); } } });
  const summarize = () => { const parts = [model ? model.name : "Kein Modell"];
    if (!level.hidden && level.selectedOptions[0]) parts.push(level.selectedOptions[0].textContent.replace(/^(Aufwand|Denken|Nachdenken): /, ""));
    if (!dense.hidden && dense.value !== "auto") parts.push("Verdichten " + dense.value);
    summary.replaceChildren(el("span", { text: parts.join(" · ") }), el("span", { class: "chev", "aria-hidden": "true", text: "⌄" })); };
  if (remember("bm-wahl-offen:" + where)) { choice.hidden = false; summary.setAttribute("aria-expanded", "true"); }
  const DENSE_SHORT = { auto: "auto", aus: "aus", 1: "1", 2: "2", 3: "3" };
  const explain = (select, list) => { const now = (list || []).find((l) => l.wert === select.value); select.title = now ? now.erklaerung || now.name : ""; };
  const showHelp = () => { if (help.hidden) return; const c = can(), parts = [];
    const block = (title, list, value, note) => { parts.push(el("b", { text: title }), el("ul", {}, ...list.map((l) => el("li", { class: l.wert === value ? "now" : "" },
      el("span", { class: "name", text: (l.wert === value ? "✓ " : "") + l.name.replace(/^(Aufwand|Denken|Verdichten): /, "") + ": " }), document.createTextNode(l.erklaerung || "")))),
      note ? el("small", { text: note }) : null); };
    if (model?.hinweis) parts.push(el("b", { text: model.name }), el("p", { text: model.hinweis }));   // stand frueher immer unter dem Eingabefeld
    if (!level.hidden) block("Nachdenken", c.aufwand || [], level.value);
    if (!dense.hidden && denseInfo) block("Verdichten", denseInfo.stufen, dense.value, denseInfo.hinweis);
    help.replaceChildren(...parts.filter(Boolean)); };
  const addImage = el("button", { role: "menuitem", text: "Bild anhängen", onclick: () => { menu.hidden = true; file.click(); } });
  const menu = el("div", { class: "chat-menu", role: "menu", hidden: "" }, addImage);   // weitere Anhaenge kommen hier als Eintraege dazu
  const plus = el("button", { class: "chat-plus", text: "+", title: "Anhängen", "aria-label": "Anhängen", "aria-haspopup": "menu", onclick: (e) => { e.stopPropagation(); const open = menu.hidden; document.querySelectorAll(".chat-menu").forEach((m) => { m.hidden = true; }); menu.hidden = !open; } });
  let images = [], kept = false, busy = false, models = [], model = null;
  const can = () => model?.faehigkeiten || { bilder: 0, bilder_art: "" };
  const fire = (action) => { const text = input.value.trim(), pictures = images.filter(Boolean);
    if (busy || !model || (!text && (!pictures.length || kept))) return input.focus();
    action.run({ text, bilder: pictures, wieder: kept, modell: model.id, aufwand: level.hidden ? "" : level.value, verdichten: dense.hidden ? "" : dense.value }); };
  const buttons = actions.map((a) => el("button", { class: a.primary ? "primary" : "", text: a.text, title: a.title || "", onclick: () => fire(a) }));
  const showPreview = () => { preview.replaceChildren(...images.map((src, n) => el("span", {}, el("img", { src, alt: `Bild ${n + 1}` }), el("button", { text: "Entfernen", "aria-label": `Bild ${n + 1} entfernen`, onclick: () => { images.splice(n, 1); if (!images.length) kept = false; showPreview(); } }))),
    ...(kept && images.length ? [el("small", { text: "Bleibt für Rückfragen angehängt" })] : [])); };
  const show = () => { const c = can();
    const levels = c.aufwand || [], keep = model ? remember("bm-aufwand:" + model.id) : "";
    level.hidden = !levels.length;
    level.replaceChildren(...levels.map((l) => el("option", { value: l.wert, text: l.name, title: l.erklaerung || "" })));
    if (levels.length) level.value = levels.some((l) => l.wert === keep) ? keep : levels[0].wert;
    explain(level, levels);
    dense.hidden = !denseInfo || !model || model.ort !== "lokal";   // Online-Modelle bekommen keine vollen Briefe: dort gibt es nichts zu verdichten
    explain(dense, denseInfo?.stufen); info.hidden = !model; if (info.hidden) help.hidden = true; showHelp(); summarize();
    choice.classList.toggle("full", !dense.hidden);   // drei Auswahlfelder: eigene Zeile unter dem Eingabefeld, damit nichts abgeschnitten wird
    // Unter dem Eingabefeld steht nur noch, was man wissen muss: dass ein Online-Modell gewaehlt ist (die Beschreibung steht im i)
    about.textContent = model?.ort === "online" ? "Online: Die Frage geht an Claude bei Anthropic." : ""; about.classList.toggle("online", model?.ort === "online");
    addImage.disabled = !c.bilder; addImage.textContent = !c.bilder ? "Bild anhängen (kann dieses Modell nicht)" : c.bilder > 1 ? `Bilder anhängen (bis ${c.bilder})` : "Bild anhängen";
    input.placeholder = c.bilder ? placeholder + " (Bild: + oder Strg+V)" : placeholder;
    if (images.length > c.bilder) { images = images.slice(0, c.bilder); if (!images.length) kept = false; showPreview(); }
    pick.disabled = level.disabled = dense.disabled = summary.disabled = busy; buttons.forEach((b) => { b.disabled = busy || !model; }); };
  const choose = (id) => { const before = model; model = models.find((m) => m.id === id) || models[0] || null; if (model) { pick.value = model.id; remember(store, model.id); }
    if (onModel) onModel(model, before); show(); };
  const refresh = async () => { let data; try { data = await api("/api/chat/modelle"); } catch (error) { about.textContent = "Modelle nicht ladbar: " + error.message; return; }
    models = data.modelle.filter((m) => !localOnly || m.ort === "lokal");
    denseInfo = data.verdichten || null;
    if (denseInfo) {   // deine letzte Wahl gilt, solange die Vorgabe aus den Einstellungen dieselbe ist
      const vorgabe = denseInfo.vorgabe[where] || "auto";
      if (remember(`bm-verdichten-vorgabe:${where}`) !== vorgabe) remember(`bm-verdichten:${where}`, "");   // neue Vorgabe: deine alte Wahl gilt nicht mehr
      const mine = remember(`bm-verdichten:${where}`);
      dense.replaceChildren(...denseInfo.stufen.map((l) => el("option", { value: l.wert, text: "Verdichten: " + (DENSE_SHORT[l.wert] || l.wert), title: l.erklaerung })));
      dense.value = denseInfo.stufen.some((l) => l.wert === mine) ? mine : vorgabe; remember(`bm-verdichten-vorgabe:${where}`, vorgabe); }
    pick.replaceChildren(...["lokal", "online"].map((ort) => { const rows = models.filter((m) => m.ort === ort); return rows.length ? el("optgroup", { label: ort === "lokal" ? "Auf diesem Rechner" : "Online" }, ...rows.map((m) => el("option", { value: m.id, text: m.name }))) : null; }).filter(Boolean));
    for (const g of data.gesperrt || []) if (!localOnly || g.ort !== "online") pick.append(el("option", { disabled: "", text: `${g.name} (${g.grund})` }));
    // Deine letzte Wahl gilt, solange die Vorgabe aus den Einstellungen dieselbe ist; aenderst du sie dort, gilt die neue.
    const kept = remember(store + "-vorgabe") === data.standard ? remember(store) : "";
    choose(model?.id || kept || data.standard); remember(store + "-vorgabe", data.standard);
    pick.hidden = !models.length;   // ohne erreichbares Modell bliebe von der Auswahl nur ein leerer Pfeil
    if (!models.length) about.textContent = data.fehler || "Kein Modell verfügbar. Läuft Ollama?"; };
  const attach = (blobs) => { const c = can(); blobs = blobs.filter(Boolean); if (!blobs.length) return;
    if (!c.bilder) return toast(model ? model.hinweis : "Kein Modell gewählt");
    if (kept) { images = []; kept = false; }
    for (const blob of blobs) {
      if (images.length >= c.bilder) { toast(`${model.name} nimmt höchstens ${c.bilder} Bilder je Nachricht`); break; }
      if (blob.size > 8 * 1024 * 1024) { toast("Ein Bild ist größer als 8 MB"); continue; }
      const slot = images.push("") - 1, r = new FileReader(); r.onerror = () => toast("Bild nicht lesbar");
      r.onload = () => { images[slot] = r.result; showPreview(); }; r.readAsDataURL(blob); }
    input.focus(); };
  const fit = () => { input.style.height = "auto"; input.style.height = Math.min(input.scrollHeight, 160) + "px"; };
  input.addEventListener("input", fit);
  input.addEventListener("keydown", (e) => { if (e.key === "Enter" && !e.shiftKey && !e.isComposing) { e.preventDefault(); fire(actions.find((a) => a.primary) || actions[0]); } });
  input.addEventListener("paste", (e) => { const found = [...(e.clipboardData?.items || [])].filter((i) => i.kind === "file" && i.type.startsWith("image/"));
    if (found.length) { e.preventDefault(); attach(found.map((i) => i.getAsFile())); } });
  pick.addEventListener("change", () => choose(pick.value));
  input.addEventListener("focus", () => warmModel(model));
  pick.addEventListener("change", () => warmModel(model));
  level.addEventListener("change", () => { if (model) remember("bm-aufwand:" + model.id, level.value); explain(level, can().aufwand); showHelp(); summarize(); });
  dense.addEventListener("change", () => { remember(`bm-verdichten:${where}`, dense.value); explain(dense, denseInfo?.stufen); showHelp(); summarize(); });
  file.addEventListener("change", () => { attach([...file.files]); file.value = ""; });
  const node = el("div", { class: "chat-field" }, preview, input, file,
    el("div", { class: "chat-bar" }, el("span", { class: "chat-attach" }, plus, menu), summary, el("span", { class: "chat-acts" }, ...buttons), choice), help);
  node.addEventListener("dragover", (e) => e.preventDefault());
  node.addEventListener("drop", (e) => { const found = [...(e.dataTransfer?.files || [])].filter((x) => x.type.startsWith("image/")); if (found.length) { e.preventDefault(); attach(found); } });
  show(); refresh();
  return { node, about, input, refresh, attach, can, fit, model: () => model,
    busy: (on) => { busy = on; show(); },
    text: (value) => { if (value !== undefined) { input.value = value; fit(); } return input.value; },
    sent: (keep) => { kept = !!keep && images.length > 0; if (!kept) images = []; showPreview(); },   // nach dem Senden: ein sehendes Modell braucht das Bild fuer Rueckfragen noch einmal
    reset: () => { images = []; kept = false; showPreview(); } };
}
// Warten auf die KI, in allen Chatfenstern gleich: was das Modell gerade tut, die Sekunden, die letzten Gedanken, Abbrechen.
const AI_PHASE = { liest: "Das Modell liest", denkt: "Das Modell denkt nach", schreibt: "Das Modell schreibt die Antwort", nochmal: "Das Modell formuliert die Antwort",
  laedt: "Das große Modell lädt und liest (das kann eine Minute dauern)", rechnet: "Das große Modell rechnet", online: "Claude antwortet",
  schlaegt: "Das Modell schlägt in deinen Unterlagen nach" };
function aiWait(model, label) {   // label: was dasteht, bis der Dienst den ersten Stand meldet
  const token = "f" + Array.from(crypto.getRandomValues(new Uint8Array(12)), (b) => b.toString(16).padStart(2, "0")).join("");
  const key = "bm-dauer-" + (model || "standard"), usual = Number(remember(key)) || 0, t0 = Date.now();
  let state = null, over = false, stopping = false;
  const line = el("span", { class: "wait-line" }), thought = el("small", { class: "wait-thought", hidden: "" });
  const stop = el("a", { href: "#", class: "wait-stop", text: "Abbrechen", onclick: async (e) => { e.preventDefault(); if (stopping) return; stopping = true; show();
    try { await post(`/api/ki/fortschritt/${token}/abbrechen`, {}); } catch {} } });
  const read = async () => { try { const r = await fetch(`/api/ki/fortschritt/${token}`, { credentials: "same-origin" }); return r.ok ? await r.json() : null; } catch { return null; } };
  const show = () => { const s = Math.round((Date.now() - t0) / 1000), phase = stopping ? "Wird abgebrochen" : (state && AI_PHASE[state.phase]) || label;
    line.textContent = `${phase} … ${s} s` + (!stopping && usual >= 8 ? (s <= usual ? `, zuletzt etwa ${usual} s` : `, länger als zuletzt (${usual} s)`) : "");
    const thinking = !stopping && state && state.phase === "denkt" && state.denken;
    thought.hidden = !thinking; if (thinking) thought.textContent = "… " + state.denken; stop.hidden = stopping; };
  const tick = setInterval(show, 1000), poll = setInterval(async () => { if (!over) { state = (await read()) || state; show(); } }, 1500);
  show();
  return { token, t0,
    mount(node) { node.classList.add("wait"); node.replaceChildren(line, thought, stop); show(); return node; },   // nach einem Neuzeichnen einfach wieder einhaengen
    async stop(ok) { over = true; clearInterval(tick); clearInterval(poll); const s = Math.round((Date.now() - t0) / 1000);
      if (ok && s >= 1) remember(key, String(usual ? Math.round((usual * 2 + s) / 3) : s));
      const last = ok ? await read() : null; return (last && last.hinweis) || ""; } };   // z. B. "Ohne Nachdenken beantwortet ..."
}
const aiError = (error) => /Abgebrochen\.?$/.test(error.message) ? "Abgebrochen." : "Das hat nicht geklappt: " + error.message;
function chatBox() {   // Gespraech mit einem Modell deiner Wahl, auch online
  if (chatNode) { chatNode.refresh(); return chatNode; }
  const log = el("div", { class: "chat-log", "aria-live": "polite" });
  const speak = el("button", { class: "chat-new", "aria-pressed": "false", onclick: () => { speaking = !speaking; remember("bm-vorlesen", speaking ? "1" : ""); if (!speaking) speechSynthesis.cancel(); showSpeak(); } });
  let speaking = remember("bm-vorlesen") === "1";
  // Vorlesen nur mit Stimmen, die auf diesem Geraet rechnen: Online-Stimmen des Browsers wuerden den Text verschicken
  const voice = () => (window.speechSynthesis?.getVoices() || []).filter((v) => v.localService && v.lang.toLowerCase().startsWith("de"))[0];
  const showSpeak = () => { speak.hidden = !voice(); speak.textContent = speaking ? "Vorlesen: an" : "Vorlesen: aus"; speak.setAttribute("aria-pressed", String(speaking)); };
  const readOut = (text) => { const v = voice(); if (!speaking || !v) return; speechSynthesis.cancel(); const u = new SpeechSynthesisUtterance(text); u.voice = v; u.lang = v.lang; speechSynthesis.speak(u); };
  window.speechSynthesis?.addEventListener?.("voiceschanged", showSpeak);
  const empty = () => { if (!log.childElementCount) log.append(el("p", { class: "chat-hint", text: "Stell eine Frage oder gib einen Auftrag, zum Beispiel „Pflege diese Mitgliedschaften ein“ zu einem Bildschirmfoto oder „Merk dir, dass …“. Meinst du einen bestimmten Eintrag, nenn seine Adresse, etwa „Was steht in brief:412?“; die Adresse steht als kleines Etikett an jedem Eintrag. Was die KI eintragen oder sich merken will, schlägt sie vor; du bestätigst." })); };
  const snip = (t, n = 160) => { const s = String(t || "").replace(/\s+/g, " ").trim(); return s.length > n ? s.slice(0, n - 1) + "…" : s; };
  const bubble = (who, text, pictures, quotes) => {
    const node = el("div", { class: "bubble " + who }, ...(quotes || []).map((q) => el("blockquote", { class: "chat-quote", text: snip(q.text) })),
      ...(pictures || []).map((src) => el("img", { src, alt: "Angehängtes Bild" })), text ? document.createTextNode(text) : null);
    if (text) node.append(el("button", { class: "quote-pick", type: "button", title: "Zitieren", "aria-label": "Diese Nachricht zitieren", "aria-pressed": "false", text: "❝",
      onclick: () => pickQuote(node, who, text) }));
    return node; };
  // Zitieren: Nachrichten antippen (❝), mehrere moeglich; sie stehen ueber dem Eingabefeld und gehen mit der naechsten Frage mit
  const quoteLine = el("p", { class: "chat-quotes", hidden: "" });
  const showQuotes = () => { quoteLine.hidden = !chatQuotes.length;
    quoteLine.replaceChildren(...(chatQuotes.length ? [document.createTextNode(chatQuotes.length === 1 ? "Zitiert: " : `Zitiert (${chatQuotes.length}): `),
      ...chatQuotes.flatMap((q, n) => [document.createTextNode((n ? " · " : "") + "„" + snip(q.text, 48) + "“"),
        el("button", { class: "chat-chip-x", type: "button", title: "Nicht mehr zitieren", "aria-label": "Zitat entfernen", text: "×", onclick: () => pickQuote(q.node, q.rolle, q.text) })]),
      ...(chatQuotes.length > 1 ? [document.createTextNode(" "), link("Alle entfernen", () => clearQuotes())] : [])] : [])); };
  const pickQuote = (node, rolle, text) => { const at = chatQuotes.findIndex((q) => q.node === node);
    if (at >= 0) chatQuotes.splice(at, 1);
    else { if (chatQuotes.length >= 6) return toast("Höchstens sechs Nachrichten auf einmal zitieren."); chatQuotes.push({ rolle, text, node }); }
    node.classList.toggle("picked", at < 0); node.querySelector(".quote-pick")?.setAttribute("aria-pressed", String(at < 0)); showQuotes(); bar.input.focus(); };
  const clearQuotes = () => { for (const q of chatQuotes) { q.node.classList.remove("picked"); q.node.querySelector(".quote-pick")?.setAttribute("aria-pressed", "false"); }
    chatQuotes = []; showQuotes(); };
  const resetTalk = () => { chatSummary = { text: "", bis: 0 }; chatGen++; clearQuotes(); };
  // Nach einer Antwort: aeltere Runden zusammenfassen, solange das Modell noch geladen ist. Die letzten zwei Runden bleiben im Wortlaut.
  const compress = async (stufe) => { const model = bar.model(), upto = chatTurns.length - 4;
    if (chatCompressing || !model || model.ort !== "lokal" || upto <= chatSummary.bis || stufe === "aus" || stufe === "1") return;
    const span = chatTurns.slice(chatSummary.bis, upto), early = stufe === "3";   // Stufe 3: frueher zusammenfassen, damit Unterlagen Platz haben
    if (span.reduce((n, t) => n + String(t.text || "").length, 0) < (early ? 1200 : 2500) && span.length < (early ? 4 : 6)) return;
    chatCompressing = true; const gen = chatGen;
    try { const out = await post("/api/chat/zusammenfassen", { verlauf: span, bisher: chatSummary.text, modell: model.id });
      if (gen === chatGen && out.text) { const first = !chatSummary.text; chatSummary = { text: out.text, bis: upto };
        if (first) log.append(el("p", { class: "chat-hint", text: "Ältere Nachrichten gehen für die KI jetzt zusammengefasst mit. Zitierst du eine (❝), geht sie wieder im Wortlaut mit." })); } }
    catch {}   // ohne Zusammenfassung geht es weiter wie bisher: Die aeltesten Runden fallen weg, wenn der Platz nicht reicht
    chatCompressing = false; };
  const fresh = (note) => {   // ein neues Gespraech; was vom alten noch in der Schlange steht, wird zurueckgezogen
    for (const job of chatOpen) if (job.id) post(`/api/ki/auftraege/${job.id}/abbrechen`, {}).catch(() => {});
    chatOpen = []; chatTurns.length = 0; resetTalk(); bar.reset(); log.replaceChildren(); if (note) log.append(el("p", { class: "chat-hint", text: note })); else empty(); window.speechSynthesis?.cancel();
    if (chatTalk) { chatTalk.id = null; box.scope(false); } };   // im Vorgang: Die naechste Nachricht beginnt ein neues gespeichertes Gespraech
  // Eine Nachricht mit ihrer noch ausstehenden Antwort. Die Antwort erscheint spaeter genau hier, auch wenn du inzwischen weitergefragt hast.
  const begin = (id, text, pictures, quotes) => { log.querySelector(".chat-log > .chat-hint")?.remove();
    const job = { id, text, quotes: quotes || [], wait: el("div", { class: "bubble ki wait" }) }; job.turn = el("div", { class: "chat-turn" }, bubble("du", text, pictures, quotes), job.wait);
    job.cancel = async (e) => { e.preventDefault();
      try { await post(`/api/ki/auftraege/${job.id}/abbrechen`, {}); } catch {}
      chatOpen = chatOpen.filter((j) => j !== job); job.wait.replaceChildren(document.createTextNode("Abgebrochen.")); if (!bar.text()) bar.text(job.text); queueWatch(); };
    log.append(job.turn); if (id) chatOpen.push(job); waitLine(job.wait, null, id ? job.cancel : null); job.wait.scrollIntoView({ block: "nearest" }); return job; };
  const answer = (job, data) => {
    const nodes = [bubble("ki", data.antwort)];
    if (data.hinweis) nodes.push(el("p", { class: "chat-hint ai-hint", text: data.hinweis }));
    if (denseNote(data.verdichten)) nodes.push(el("p", { class: "chat-hint ai-hint", text: denseNote(data.verdichten) }));
    if (data.rechnung && data.rechnung.anzahl) { const r = data.rechnung;
      nodes.push(el("div", { class: "chat-sum" }, el("small", { text: `Von der App gerechnet: ${plural(r.anzahl, "Brief", "Briefe")} zu „${r.worte.join(" ")}“${r.jahr ? " im Jahr " + r.jahr : ""}. Die Beträge stammen aus den Steckbriefen; eine Mahnung oder Jahresabrechnung kann denselben Betrag doppelt nennen.` }),
        ...r.posten.slice(0, 40).map((p) => el("div", {}, el("span", {}, sourceLink("dokument", p.dokument_id, null, [de(p.datum), p.absender, p.titel].filter(Boolean).join(" · "))), el("b", { text: eur(p.betrag_eur) }))),
        el("div", { class: "total" }, el("span", { text: "Summe" }), el("b", { text: eur(r.summe_eur) })))); }
    if (data.liste && data.liste.anzahl) { const l = data.liste, shown = l.posten.slice(0, 60);   // eine Listenfrage: Die App hat alle passenden Schreiben herausgesucht
      const count = l.mails ? `${l.mehr ? "mehr als " : ""}${l.anzahl} Schreiben (${plural(l.briefe, "Brief", "Briefe")}, ${plural(l.mails, "Mail", "Mails")})` : `${l.mehr ? "mehr als " : ""}${plural(l.anzahl, "Brief", "Briefe")}`;
      nodes.push(el("div", { class: "chat-sum chat-list" }, el("small", { text: `Von der App herausgesucht: ${count} zu „${l.thema}“${l.jahr ? " aus " + l.jahr : ""}, ${plural(l.absender.length, "Absender", "Absender")}. Vollständig aus der Ablage${l.mit_mails ? "; Werbe- und Rundmails zählen nicht mit" : "; Mails sind nicht dabei"}.` }),
        ...shown.map((p) => el("div", {}, el("span", {}, sourceLink(p.quelle === "mail" ? "eintrag" : "dokument", p.quelle === "mail" ? p.eintrag_id : p.dokument_id, null, [de(p.datum), p.quelle === "mail" ? "Mail" : "", p.absender, p.titel].filter(Boolean).join(" · "))), p.vertrag_id ? addrChip(`vertrag:${p.vertrag_id}`) : null)),
        l.anzahl > shown.length ? el("small", { text: `und ${l.anzahl - shown.length} weitere. Grenze die Frage ein (Absender, Jahr), um sie zu sehen.` }) : null)); }
    if ((data.quellen || []).length) { const label = (q) => [q.titel || (q.art === "mail" ? "E-Mail" : "Brief"), q.absender, de(q.datum)].filter(Boolean).join(" · ");
      // Eine Zeile je Quelle (Tipp oeffnet das Schreiben; dort gibt es Zuordnen und Kommentieren). Ab drei Quellen zugeklappt.
      const guessed = data.quellen.some((q) => q.vermutet), head = `${guessed ? "Vermutlich aus diesen Schreiben" : "Quellen"} (${data.quellen.length})`;
      const rows = data.quellen.map((q) => el("div", { title: [label(q), q.adresse].filter(Boolean).join(" · ") }, el("b", { text: `[${q.nr}]` }), sourceLink(q.art === "mail" ? "eintrag" : "dokument", q.ref, null, label(q))));
      nodes.push(data.quellen.length > 2 ? el("details", { class: "chat-sources" }, el("summary", { text: head }), ...rows)
        : el("div", { class: "chat-sources" }, el("small", { text: head }), ...rows)); }
    // was die KI dabei vorgeschlagen hat, gehoert zum Verlauf: Sonst weiss sie in der naechsten Runde nicht mehr, wovon "die vorgeschlagenen" spricht
    const mine = { rolle: "ki", text: data.antwort, vorschlag: data.notiz || "", bezug: data.bezug || [] };
    chatTurns.push({ rolle: "du", text: [job.quotes.length && "(zitiert: " + job.quotes.map((q) => "„" + snip(q.text, 120) + "“").join(", ") + ")", job.text,
      data.erkannter_text && "[Text aus dem Bild]\n" + data.erkannter_text].filter(Boolean).join("\n") }, mine);
    if (data.vertraege.length || data.aufgaben.length || ["merken", "ordnen", "zahlungen", "splitwise", "vorgaenge", "zuordnen", "notizen", "termine"].some((k) => (data[k] || []).length) || data.erkannter_text) { const box = el("div", { class: "chat-picks" });
      showOrderResult(box, data, () => { mine.vorschlag = (mine.vorschlag + "\nDer Nutzer hat die ausgewählten Vorschläge inzwischen übernommen.").trim(); }); nodes.push(box); }
    job.wait.replaceWith(...nodes); readOut(data.antwort); compress(data.verdichten?.stufe);
  };
  const submit = async ({ text, bilder, wieder, modell, aufwand, verdichten }) => {
    window.speechSynthesis?.cancel();
    const quotes = chatQuotes.map(({ rolle, text: quoted }) => ({ rolle, text: quoted })); clearQuotes();
    const job = begin(null, text, wieder ? [] : bilder, quotes); job.wait.textContent = "Wird abgegeben …";
    bar.text(""); bar.busy(true);
    try {
      if (chatTalk && !chatTalk.id) { chatTalk.id = (await post(`/api/vorgaenge/${chatTalk.vorgang}/gespraeche`, {})).id; box.scope(false); }
      // Ein einzelner Eintrag ist "das hier"; mehrere gehen alle mit, ohne dass einer der geoeffnete ist
      const { items, open } = chatSeen(), opened = items.length === 1 ? items[0].adresse : !items.length && open ? open.adresse : "";
      const bezug = [...items.map((a) => a.adresse), ...(open ? [open.adresse] : [])].filter((a) => a !== opened);
      const out = await post("/api/chat/auftrag", { text, bilder, verlauf: chatTurns.slice(chatSummary.bis), kurz: chatSummary.text, zitate: quotes,
        modell, aufwand, verdichten, bereich: chatScope, gespraech: chatTalk ? chatTalk.id : null, geoeffnet: opened, bezug, offen: chatOpen.map((j) => j.id) });
      job.id = out.auftrag; chatOpen.push(job); waitLine(job.wait, { status: "wartet", davor: out.davor }, job.cancel);
      bar.sent(bar.can().bilder_art === "sehen"); queueWatch();
    } catch (error) { job.wait.replaceChildren(document.createTextNode(aiError(error))); if (!bar.text()) bar.text(text); }
    bar.busy(false); bar.input.focus();
  };
  const bar = composer({ store: "bm-modell", placeholder: "Frage oder Auftrag", actions: [{ text: "Senden", primary: true, run: submit }],
    onModel: (model, before) => {
      $("chat-sub").textContent = model ? (model.ort === "online" ? "Online · " : "Auf diesem Rechner · ") + model.name : "";
      if (before && model && before.ort !== model.ort && chatTurns.length) fresh(model.ort === "online" ? "Neues Gespräch: Das bisherige lief lokal und wird nicht an die Online-KI geschickt." : "Neues Gespräch mit einem lokalen Modell."); } });
  document.addEventListener("paste", (e) => {   // Strg+V irgendwo auf der Seite, solange das Chatfenster offen ist und kein anderes Feld gemeint ist
    const found = [...(e.clipboardData?.items || [])].filter((i) => i.kind === "file" && i.type.startsWith("image/"));
    if (e.defaultPrevented || !found.length || $("chat-pop").hidden) return;
    if (e.target.closest?.("input, textarea, select, dialog")) return;
    e.preventDefault(); bar.attach(found.map((i) => i.getAsFile())); });
  const scope = el("p", { class: "chat-scope", hidden: "" }), about = el("p", { class: "chat-about", hidden: "" });
  const box = el("div", { class: "chat" }, scope, log, about, quoteLine, bar.node, bar.about,
    el("div", { class: "chat-foot" }, el("button", { class: "chat-new", text: "Neues Gespräch", onclick: () => { chatBasket = []; box.about(); fresh(); bar.input.focus(); } }),
      el("button", { class: "chat-new", text: "An Vorgang hängen", title: "Das Gespräch im Vorgang speichern; was danach kommt, auch", onclick: () => attachTalk() }), speak));
  const attachTalk = () => {   // das Gespraech bisher, samt dem, was danach kommt, an einem Vorgang speichern
    if (!chatTurns.length) return toast("Noch gibt es kein Gespräch zum Anhängen.");
    if (chatScope.startsWith("vorgang:")) return toast("Dieses Gespräch ist schon am Vorgang gespeichert.");
    const first = chatSeen().open, name = el("input", { list: "vorgaenge", placeholder: "Vorgang wählen oder neuen Namen eingeben", "aria-label": "Vorgang", style: "width:100%" });
    if (first) name.value = first.titel;
    loadThreadNames();
    const go = async (e) => { if (!name.value.trim()) return name.focus(); e.target.disabled = true;
      try { const talk = await post("/api/gespraeche/anhaengen", { vorgang: name.value.trim(), verlauf: chatTurns, modell: (bar.model() || {}).name || "", ort: (bar.model() || {}).ort === "online" ? "online" : "lokal" });
        closeSheet(); box.talk(talk, chatTurns.slice()); toast(`Gespräch hängt am Vorgang „${talk.name}“. Was du jetzt schreibst, wird dort mitgespeichert.`); }
      catch (error) { toast(error.message); e.target.disabled = false; } };
    openSheet("Gespräch an Vorgang hängen", () => [el("p", { class: "note", text: "Das Gespräch wird im Vorgang gespeichert und geht dort weiter. Bilder werden nicht aufbewahrt." }), name,
      el("div", { class: "sheet-acts" }, el("button", { class: "primary", text: "Anhängen", onclick: go }))]);
    setTimeout(() => name.focus(), 30); };
  box.about = () => { const { items, open } = chatSeen(); about.hidden = !items.length && !open;   // die Zeile ueber dem Eingabefeld: was mitgeht
    const go = (a) => () => { if (a.adresse.startsWith("vorgang:")) { tab("threads", true); showThread(Number(a.adresse.slice(8))); } else openArtifact(a.adresse); };
    const clear = () => { chatBasket = []; box.about(); bar.input.focus(); }, nodes = [];
    if (items.length === 1) nodes.push(document.createTextNode("Bezug: "), link(`${items[0].art} „${items[0].titel}“`, go(items[0])), document.createTextNode(". „Das hier“ meint diesen Eintrag. "), link("Entfernen", clear));
    else if (items.length) {
      nodes.push(document.createTextNode(`Bezug (${items.length}): `));
      items.forEach((a, i) => nodes.push(...(i ? [document.createTextNode(" · ")] : []), link(`${a.art} „${a.titel}“`, go(a)),
        el("button", { class: "chat-chip-x", "aria-label": `„${a.titel}“ entfernen`, title: "Entfernen", text: "×", onclick: () => { chatBasket = chatBasket.filter((b) => b !== a); box.about(); } })));
      nodes.push(document.createTextNode(". Die KI bekommt alle mit. "), link("Alle entfernen", clear));
    }
    if (open) nodes.push(...(nodes.length ? [el("br", {})] : []), document.createTextNode("Geöffnet: "), link(`${open.art} „${open.titel}“`, go(open)),
      document.createTextNode(". Die KI bekommt ihn mit. "), link("Nicht mitgeben", () => { chatAboutOff = open.adresse; box.about(); bar.input.focus(); }));
    about.replaceChildren(...nodes); };
  box.refresh = bar.refresh; empty(); showSpeak();
  box.arrived = (entry) => {   // eine Antwort aus der Schlange: Sie kommt an die Stelle ihrer Frage
    const job = chatOpen.find((j) => j.id === entry.id); if (!job) return false;
    chatOpen = chatOpen.filter((j) => j !== job);
    if (entry.status === "fehler") job.wait.replaceChildren(document.createTextNode("Das hat nicht geklappt: " + (entry.meldung || "unbekannter Fehler")));
    else if (entry.ergebnis) { answer(job, entry.ergebnis); if (chatTalk) dispatchEvent(new Event("bm-gespraech")); }
    else job.wait.replaceChildren(document.createTextNode("Die Antwort wurde schon auf einem anderen Gerät abgeholt."));
    post(`/api/ki/auftraege/${entry.id}/abgeholt`, {}).catch(() => {});
    return true; };
  box.restore = (chats) => {   // nach dem Neuladen: das Gespraech wieder aufbauen, dessen Antworten noch ausstehen oder nicht abgeholt sind
    if (chatTurns.length || chatOpen.length || !chats.length) return 0;
    log.replaceChildren(); chatScope = chats[chats.length - 1].bereich || "";
    if (chatScope.startsWith("vorgang:")) { chatTalk = { id: chats[chats.length - 1].gespraech || null, vorgang: Number(chatScope.slice(8)), name: "" };
      api("/api/adressen/" + chatScope).then((v) => { if (chatTalk) { chatTalk.name = v.titel; box.scope(false); } }).catch(() => {}); }
    box.scope(false);
    chatSummary = { text: chats[0].kurz || "", bis: 0 };   // der gespeicherte Verlauf beginnt nach der Zusammenfassung
    for (const turn of chats[0].verlauf || []) if (turn && (turn.rolle === "du" || turn.rolle === "ki") && turn.text) { log.append(bubble(turn.rolle, turn.text)); chatTurns.push(turn); }
    let ready = 0;
    for (const chat of chats) { const job = begin(chat.id, chat.text, []); if (chat.status === "fertig" || chat.status === "fehler") { box.arrived(chat); ready++; }
      else if (chat.status === "veraltet") box.stale(job); }
    return ready; };
  box.stale = (job) => {   // liegen geblieben (laenger als zwei Stunden gewartet): noch beantworten oder verwerfen
    job.stale = true; job.wait.classList.add("wait");
    const resume = async (e) => { e.preventDefault(); try { await post(`/api/ki/auftraege/${job.id}/nachholen`, {}); job.stale = false; waitLine(job.wait, null, job.cancel); queueWatch(); } catch (error) { toast(error.message); } };
    job.wait.replaceChildren(el("span", { class: "wait-line", text: "Diese Frage ist liegen geblieben, etwa weil der Rechner aus war. Noch beantworten?" }),
      el("a", { href: "#", class: "wait-stop", text: "Jetzt beantworten", onclick: resume }), document.createTextNode(" "),
      el("a", { href: "#", class: "wait-stop", text: "Verwerfen", onclick: job.cancel })); };
  box.pending = () => chatOpen;
  box.scope = (changed) => {   // zeigt, worauf das Gespraech begrenzt ist; ein Wechsel beginnt ein neues
    const year = chatScope.startsWith("steuer:") ? chatScope.slice(7) : "";
    if (!chatScope.startsWith("vorgang:")) chatTalk = null;
    scope.hidden = !year && !chatTalk;
    scope.replaceChildren(...(year ? [document.createTextNode(`Nur die Steuerunterlagen ${year}. `), link("Aufheben", () => setChatScope(""))]
      : chatTalk ? [document.createTextNode("Gespräch zum Vorgang "), link(`„${chatTalk.name || "…"}“`, () => { tab("threads", true); showThread(chatTalk.vorgang); }),
          document.createTextNode(chatTalk.id ? ". Es bleibt dort gespeichert. " : ". Es wird mit deiner ersten Nachricht gespeichert. "), link("Beenden", () => setChatScope(""))] : []));
    if (changed) fresh(year ? `Neues Gespräch: Die KI sieht nur, was für die Steuer ${year} vorgemerkt ist.` : chatTalk ? "" : "Neues Gespräch ohne Begrenzung.");
    box.about();
  };
  box.talk = (talk, turns) => {   // ein Gespraech am Vorgang oeffnen (turns: sein bisheriger Wortlaut) oder dort ein neues beginnen
    for (const job of chatOpen) if (job.id) post(`/api/ki/auftraege/${job.id}/abbrechen`, {}).catch(() => {});
    chatOpen = []; chatTurns.length = 0; resetTalk(); bar.reset(); log.replaceChildren(); window.speechSynthesis?.cancel();
    chatTalk = talk; chatScope = "vorgang:" + talk.vorgang; box.scope(false);
    for (const turn of turns || []) { log.append(bubble(turn.rolle, turn.text)); chatTurns.push({ rolle: turn.rolle, text: turn.text }); }
    if (!log.childElementCount) log.append(el("p", { class: "chat-hint", text: `Die KI sieht die Zeitleiste und deine Notizen im Vorgang „${talk.name}“ und kann wie sonst auch auf alles andere zugreifen. Das Gespräch bleibt am Vorgang gespeichert; Bilder werden nicht aufbewahrt.` }));
    log.lastElementChild?.scrollIntoView({ block: "nearest" }); };
  box.scope(!!chatScope);
  return chatNode = box;
}
function showOrderResult(out, data, onSaved) {
  const picks = [], nodes = [];
  const row = (kind, entry, title, small) => { const box = el("input", { type: "checkbox", "aria-label": "Übernehmen" }); box.checked = true; picks.push({ kind, entry, box });
    const item = el("div", { class: "item" }, box, el("div", {}, el("b", { text: title }), el("small", { text: small }))); item.style.setProperty("--act", "var(--termin)"); return item; };
  for (const c of data.vertraege) nodes.push(row("vertraege", c, c.name, ["Vertrag", c.anbieter !== c.name && c.anbieter, c.betrag_eur ? `${eur(c.betrag_eur)} ${TURNUS[c.turnus] || ""}`.trim() + (c.richtung === "einnahme" ? " (Einnahme)" : "") : "Betrag unbekannt", c.konto && "über " + c.konto, c.laufzeit_ende && "läuft bis " + de(c.laufzeit_ende)].filter(Boolean).join(", ")));
  for (const m of data.merken || []) nodes.push(row("merken", m, m.thema || "Merken", "Merken: " + m.text));
  for (const a of data.aufgaben) nodes.push(row("aufgaben", a, a.titel, ["Aufgabe", a.faellig && "fällig am " + de(a.faellig), a.vorgang && "Vorgang: " + a.vorgang, a.notiz].filter(Boolean).join(", ")));
  for (const z of data.zahlungen || []) nodes.push(row("zahlungen", z, `Zahlung eintragen: ${z.empfaenger || z.zweck}`, [`−${eur(z.betrag)}`, de(z.datum), z.empfaenger && z.zweck,
    z.splitwise ? (z.teilbetrag ? `mit Splitwise-Karte, davon ${eur(z.teilbetrag)} teilen` : "mit Splitwise-Karte") : ""].filter(Boolean).join(" · ")));
  for (const k of data.splitwise || []) nodes.push(row("splitwise", k, `Splitwise-Karte: ${k.beschreibung}`, [k.vorhanden ? "ergänzt die offene Karte zu" : "legt in den Stapel:", `−${eur(k.betrag)}`, k.titel, de(k.datum),
    k.teilbetrag && `davon ${eur(k.teilbetrag)} teilen`, k.notiz && "Notiz: " + k.notiz, (k.beleg_titel || []).length && "Belege: " + k.beleg_titel.join(", ")].filter(Boolean).join(" ")));
  for (const v of data.vorgaenge || []) nodes.push(row("vorgaenge", v, `Neuer Vorgang: ${v.name}`, "Vorgang anlegen"));
  for (const z of data.zuordnen || []) nodes.push(row("zuordnen", z, z.titel, `Zuordnen: ${z.ziel_titel}`));
  for (const n of data.notizen || []) nodes.push(row("notizen", n, n.titel || "Notiz", [`Notiz im Vorgang „${n.vorgang}“${n.vorgang_id ? "" : " (neu)"}`, n.text].filter(Boolean).join(": ")));
  for (const t of data.termine || []) {   // ein Termin: Kalender und Zeit waehlst du im Formular, das sich damit oeffnet
    const item = el("div", { class: "item" }, el("div", {}, el("b", { text: t.titel }), el("small", { text: ["Termin", de(t.datum), t.uhrzeit ? t.uhrzeit + " Uhr" : "ganztägig", t.notiz].filter(Boolean).join(", ") })),
      el("button", { text: "Im Kalender anlegen …", onclick: () => newEventFrom(t) }));
    item.style.setProperty("--act", "var(--termin)"); nodes.push(item); }
  for (const o of data.ordnen || []) {   // Schreiben ordnen: Die App hat herausgesucht, welche gemeint sind
    const what = [o.vorgang && `dem Vorgang „${o.vorgang}“ zuordnen`, o.ablehnen && "Vorgangs-Vorschlag ablehnen", o.schlagworte.length && "Schlagworte: " + o.schlagworte.join(", ")].filter(Boolean).join("; ");
    const where = o.bereich === "ablage" ? "abgelegte Schreiben" : "nicht zugeordnete Schreiben";
    if (!o.anzahl) { nodes.push(el("p", { class: "note", text: `Zu „${o.suche}“ gibt es keine ${where}.` })); continue; }
    nodes.push(row("ordnen", o, `${o.anzahl} ${where} zu „${o.suche}“`, `${what}. Zum Beispiel: ${o.beispiele.join(" · ")}${o.anzahl > o.beispiele.length ? " …" : ""}`)); }
  if (picks.length) nodes.push(el("div", { class: "row" }, el("button", { text: "Ausgewählte übernehmen", onclick: async (e) => {
    const body = { vertraege: [], aufgaben: [], merken: [], ordnen: [], zahlungen: [], splitwise: [], vorgaenge: [], zuordnen: [], notizen: [], ort: data.ort || "lokal" };
    for (const p of picks) if (p.box.checked) body[p.kind].push(p.entry);
    e.target.disabled = true;
    try { const saved = await post("/api/auftrag/uebernehmen", body); toast("Übernommen: " + [saved.vertraege && `${saved.vertraege} Verträge`, saved.aufgaben && `${saved.aufgaben} Aufgaben`, saved.merken && `${saved.merken}-mal gemerkt`, saved.geordnet && `${saved.geordnet} Schreiben geordnet`, saved.zahlungen && `${plural(saved.zahlungen, "Zahlung", "Zahlungen")} eingetragen`, saved.splitwise && `${plural(saved.splitwise, "Splitwise-Karte", "Splitwise-Karten")} im Stapel`,
      saved.vorgaenge && plural(saved.vorgaenge, "Vorgang angelegt", "Vorgänge angelegt"), saved.zugeordnet && plural(saved.zugeordnet, "Eintrag zugeordnet", "Einträge zugeordnet"),
      saved.notizen && plural(saved.notizen, "Notiz", "Notizen")].filter(Boolean).join(", ") + (saved.fehler ? ". " + saved.fehler : "")); for (const p of picks) p.box.disabled = true; e.target.textContent = "Übernommen"; if (onSaved) onSaved(); refreshView(); } catch (error) { toast("Nicht übernommen: " + error.message); e.target.disabled = false; } } })));
  if (data.erkannter_text) nodes.push(el("details", {}, el("summary", { text: "Im Bild erkannter Text" }), el("p", { class: "note", text: data.erkannter_text })));
  out.replaceChildren(...nodes);
}
// ---- Das Chatfenster: oeffnen, schliessen, maximieren, Groesse ziehen ----
function openChat(text) {
  if (!$("chat-body").childElementCount) $("chat-body").append(chatBox()); else chatBox();
  $("chat-pop").hidden = false; $("chat-fab").hidden = true; $("chat-fab").classList.remove("news"); remember("bm-chat", "1");
  const input = $("chat-body").querySelector("textarea");
  if (text) { input.value = text; input.dispatchEvent(new Event("input")); }
  if (wide() || text) input.focus();
  dockSync(true);
}
function closeChat() { $("chat-pop").hidden = true; $("chat-fab").hidden = false; remember("bm-chat", ""); dockSync(true); }
$("chat-fab").addEventListener("click", () => openChat());
$("chat-min").addEventListener("click", closeChat);
// Am breiten Bildschirm laesst sich der Chat rechts andocken: Er steht dann neben dem Inhalt statt darueber und bleibt beim
// Wechsel der Ansicht stehen. Im Eingang macht er Platz, dort gibt es das Gespraech zur Karte. Ist das Fenster zu schmal
// (DOCK_MIN), gilt wieder das schwebende Fenster; gemerkt bleibt die Wahl trotzdem.
// Wird der Inhalt neben der Leiste schmaler als DOCK_ROOM, schrumpft die Navigation links zur Symbolleiste (NAV_RAIL statt NAV).
const DOCK_MIN = 1240, DOCK_ROOM = 800, NAV = 232, NAV_RAIL = 72;
const dockable = () => innerWidth >= DOCK_MIN;
const docked = () => { const pop = $("chat-pop"); return dockable() && pop.classList.contains("dock") && !pop.classList.contains("max"); };
function dockWidth(width) { width = Math.round(Math.max(300, Math.min(width || 380, innerWidth - NAV_RAIL - DOCK_ROOM, 720)));
  document.documentElement.style.setProperty("--chat-dock", width + "px"); return width; }
function dockSync(changed) {   // changed: Die Breite des Inhalts hat sich geaendert, Ansichten duerfen sich neu einrichten
  const pop = $("chat-pop"), on = docked() && !pop.hidden, was = document.body.classList.contains("chat-dock");
  const width = dockWidth(Number(remember("bm-chat-leiste-breite")) || 0); document.body.classList.toggle("chat-dock", on);
  document.body.classList.toggle("nav-schmal", on && !document.body.classList.contains("in-inbox") && innerWidth - width - NAV < DOCK_ROOM);
  if (changed && (on || was)) setTimeout(() => dispatchEvent(new Event("bm-breite")), 0); }
function chatDock(on) { const btn = $("chat-dock"); $("chat-pop").classList.toggle("dock", on); btn.setAttribute("aria-pressed", on ? "true" : "false");
  btn.title = on ? "Wieder als Fenster" : "Als Leiste rechts andocken"; btn.setAttribute("aria-label", on ? "Chat wieder als Fenster zeigen" : "Chat rechts andocken");
  remember("bm-chat-leiste", on ? "1" : ""); if (on && $("chat-pop").classList.contains("max")) chatMax(false); else dockSync(true); }
$("chat-dock").addEventListener("click", () => chatDock(!$("chat-pop").classList.contains("dock")));
if (remember("bm-chat-leiste") === "1") chatDock(true);
addEventListener("resize", () => dockSync(false));
// Chatfenster: maximieren (bleibt gemerkt) und am Rechner an der Ecke oben links auf die gewuenschte Groesse ziehen
function chatMax(on) { const pop = $("chat-pop"), btn = $("chat-max"); pop.classList.toggle("max", on); btn.setAttribute("aria-pressed", on ? "true" : "false");
  btn.title = on ? "Verkleinern" : "Maximieren"; btn.setAttribute("aria-label", on ? "Chat verkleinern" : "Chat maximieren");
  btn.firstElementChild.firstElementChild.setAttribute("d", on ? "M9 5v4H5M15 5v4h4M9 19v-4H5M15 19v-4h4" : "M5 9V5h4M19 9V5h-4M5 15v4h4M19 15v4h-4"); remember("bm-chat-max", on ? "1" : ""); dockSync(true); }
$("chat-max").addEventListener("click", () => chatMax(!$("chat-pop").classList.contains("max")));
function chatSize(width, height) { const pop = $("chat-pop");
  if (!width) { pop.style.width = pop.style.height = ""; remember("bm-chat-size", ""); return; }
  width = Math.round(Math.max(320, Math.min(width, innerWidth - 56))); height = Math.round(Math.max(360, Math.min(height, innerHeight - 56)));
  pop.style.width = width + "px"; pop.style.height = height + "px"; return [width, height]; }
{ const grip = $("chat-size"), pop = $("chat-pop"); let start = null;
  grip.addEventListener("pointerdown", (e) => { const box = pop.getBoundingClientRect(); start = { x: e.clientX, y: e.clientY, w: box.width, h: box.height }; grip.setPointerCapture(e.pointerId); pop.classList.add("sizing"); e.preventDefault(); });
  grip.addEventListener("pointermove", (e) => { if (!start) return; if (docked()) dockWidth(start.w + (start.x - e.clientX)); else chatSize(start.w + (start.x - e.clientX), start.h + (start.y - e.clientY)); });
  const done = () => { if (!start) return; start = null; pop.classList.remove("sizing"); const box = pop.getBoundingClientRect();
    if (docked()) { remember("bm-chat-leiste-breite", String(Math.round(box.width))); return dockSync(true); }
    remember("bm-chat-size", `${Math.round(box.width)}x${Math.round(box.height)}`); };
  grip.addEventListener("pointerup", done); grip.addEventListener("pointercancel", done);
  grip.addEventListener("dblclick", () => { if (docked()) { remember("bm-chat-leiste-breite", ""); dockSync(true); } else chatSize(0); });
  const saved = (remember("bm-chat-size") || "").match(/^(\d+)x(\d+)$/); if (saved) chatSize(Number(saved[1]), Number(saved[2]));
  if (remember("bm-chat-max") === "1") chatMax(true);
  addEventListener("resize", () => { if (pop.style.width) chatSize(parseFloat(pop.style.width), parseFloat(pop.style.height)); }); }
// Am Handy ist der Chat ein Blatt von unten: An der Kopfzeile ziehen stellt die Hoehe frei ein (ganz nach oben = ganzer
// Bildschirm), weit nach unten ziehen oder kurz nach unten wischen schliesst ihn. Gemerkt wird der Anteil der Bildschirmhoehe.
function chatTop(share) { const pop = $("chat-pop"), top = Math.max(0, Math.min(Math.round(share * innerHeight), innerHeight - 260));
  pop.style.setProperty("--chat-top", top + "px"); pop.classList.toggle("full", top < 1); return top; }
{ const pop = $("chat-pop"), head = pop.querySelector("header"); let start = null;
  const saved = () => { const share = parseFloat(remember("bm-chat-oben")); return share >= 0 && share <= 1 ? share : null; };
  const restore = () => { const share = saved(); if (share === null) { pop.style.removeProperty("--chat-top"); pop.classList.remove("full"); } else chatTop(share); };
  head.addEventListener("pointerdown", (e) => { if (wide() || e.target.closest("button")) return;
    start = { y: e.clientY, top: pop.getBoundingClientRect().top, at: Date.now() }; head.setPointerCapture(e.pointerId); pop.classList.add("sizing"); });
  head.addEventListener("pointermove", (e) => { if (!start) return; const top = Math.max(0, start.top + e.clientY - start.y);
    pop.style.setProperty("--chat-top", Math.round(top) + "px"); pop.classList.toggle("full", top < 1); });
  const done = (e) => { if (!start) return; const moved = e.clientY - start.y, top = Math.max(0, start.top + moved), quick = Date.now() - start.at < 300; start = null; pop.classList.remove("sizing");
    if (e.type === "pointercancel" || Math.abs(moved) < 6) return restore();   // nur angetippt
    if (top > innerHeight - 200 || (quick && moved > 80)) { restore(); return closeChat(); }
    remember("bm-chat-oben", String(Math.round((top < 28 ? 0 : chatTop(top / innerHeight)) / innerHeight * 1000) / 1000)); restore(); };
  head.addEventListener("pointerup", done); head.addEventListener("pointercancel", done);
  head.addEventListener("contextmenu", (e) => { if (!wide()) e.preventDefault(); });   // langes Druecken ist hier der Anfang des Ziehens
  restore(); addEventListener("resize", restore); }
