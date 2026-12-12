// ---- Eingang: Schreiben und Gespraech zur Karte (Desktop: rechte Spalte, Handy: Blatt) ---------
function docBox(task) {
  const kind = task.quelle === "mail" ? "Die E-Mail" : task.quelle === "vertrag" ? "Der Vertrag" : task.quelle === "eigen" ? "Kein Schreiben" : "Das Schreiben";
  const box = el("section", { class: "side-box" }, el("h3", { text: kind }));
  if (task.quelle === "eigen") { box.append(el("p", { text: task.herkunft === "claude" ? "Diese Aufgabe hat Claude vorgeschlagen. Es gibt kein Schreiben dazu." : "Diese Aufgabe hast du selbst angelegt." }),
    ...(task.notiz ? [el("h4", { text: "Notiz" }), noteView(task.notiz, null)] : [])); return box; }   // append(null) schriebe das Wort "null" hin
  if (task.quelle === "mail") box.append(el("p", { text: "Betreff: " + (task.dokument_titel || "") }));
  box.append(el("p", { text: task.kurzfassung || "Keine Kurzfassung vorhanden." }));
  if (task.eintrag_id) box.append(sourceLink("eintrag", task.eintrag_id, null, task.anhaenge ? `E-Mail und ${plural(task.anhaenge, "Anhang", "Anhänge")} ansehen` : "E-Mail ansehen"));
  if (task.dokument_id) {
    const thumb = el("img", { src: `http://${location.hostname}:8010/api/documents/${task.dokument_id}/thumb/`, alt: "Vorschau der ersten Seite", loading: "lazy",
      style: "max-height:220px;object-fit:contain;object-position:left top;border-radius:10px;border:1px solid var(--line);background:var(--field)" });
    thumb.addEventListener("error", () => thumb.remove());   // ohne Anmeldung bei Paperless gibt es kein Bild
    box.append(thumb, el("a", { href: `http://${location.hostname}:8010/documents/${task.dokument_id}/details`, target: "_blank", rel: "noopener", text: "In Paperless öffnen" }),
      link("Titel oder Kategorie korrigieren", () => openDocFix({ id: task.dokument_id, titel: task.dokument_titel, kategorie: task.kategorie }, () => load())));
  }
  return box;
}
const talkDraft = {};   // angefangene Nachricht je Karte, damit ein Neuzeichnen sie nicht verschluckt
const talkPending = {};   // laufende Frage je Karte: Text und Warte-Anzeige. Bleibt stehen, wenn du die Seite wechselst und zurueckkommst.
function talkBox(task) {
  const rec = task.empfehlung, talk = el("div", { class: "talk" }), lines = task.verlauf || [];
  const adopt = (text, label) => el("button", { class: "switch", text: label, onclick: async (e) => {
    e.target.disabled = true; e.target.textContent = "Wird vorbereitet …";
    try { Object.assign(task, await post(`/api/aufgaben/${task.id}/ueberarbeiten`, { text, rat: true })); } catch (error) { toast("Nicht übernommen: " + error.message); }
    render(); } });
  lines.forEach((line, i) => {
    talk.append(el("div", { class: "bubble " + line.rolle, text: line.text }));
    const adopted = lines.slice(i + 1).some((later) => later.rolle === "ki" && later.text.startsWith("Vorschlag"));
    if (line.rolle === "online" && !adopted) talk.append(adopt(line.text, "In die Karte übernehmen"));   // aelterer Rat, der noch nicht in der Karte steckt
  });
  const last = lines[lines.length - 1], before = lines[lines.length - 2];
  if (last && before && last.rolle === "ki" && before.rolle === "du" && !/^(Vorschlag|Neuer Vorschlag|Das hat nicht|Abgebrochen)/.test(last.text))
    talk.append(adopt(`Frage: ${before.text}\nAntwort: ${last.text}`.slice(0, 2900), "In die Karte übernehmen"));
  if (task._umstellen && task._umstellen !== rec.aktion)
    talk.append(el("button", { class: "switch", text: `Auf „${KIND[task._umstellen].short}“ umstellen`, onclick: () => { rec.aktion = task._umstellen; task._umstellen = null; render(); } }));
  if (!lines.length) talk.append(el("p", { class: "talk-help", text: "Noch kein Gespräch zu dieser Karte. Frag nach, wenn etwas unklar ist, oder lass die Karte ändern." }));
  const onlineBtn = el("button", { class: "pill", text: "Online fragen", title: "Anonymisiert an Claude geben; du siehst vorher, was gesendet wird",
    onclick: () => { const q = bar.text().trim(); bar.text(""); delete talkDraft[task.id]; openShare(task, q); } });
  const queued = queueJobs.find((q) => q.art === "frage" && q.aufgabe_id === task.id);
  if (queued && !talkPending[task.id]) talkPending[task.id] = { text: queued.text, job: queued.id };   // nach dem Neuladen: Die Frage steht noch in der Schlange
  const pending = talkPending[task.id];
  if (pending && pending.job) {   // eine Frage in der Schlange: Die Antwort erscheint hier, du kannst inzwischen weitermachen
    talk.querySelector(".talk-help")?.remove(); pending.node = el("div", { class: "bubble ki" });
    pending.cancel = async (e) => { e.preventDefault(); try { await post(`/api/ki/auftraege/${pending.job}/abbrechen`, {}); } catch {} delete talkPending[task.id]; queueWatch(); render(); };
    waitLine(pending.node, queueJobs.find((q) => q.id === pending.job) || null, pending.cancel);
    talk.append(el("div", { class: "bubble du", text: pending.text }), pending.node); requestAnimationFrame(() => pending.node.scrollIntoView({ block: "nearest" })); }
  else if (pending) { talk.querySelector(".talk-help")?.remove(); const waiting = pending.clock.mount(el("div", { class: "bubble ki" }));
    talk.append(el("div", { class: "bubble du", text: pending.text }), waiting); requestAnimationFrame(() => waiting.scrollIntoView({ block: "nearest" })); }
  const send = async (mode, { text, bilder, modell, aufwand, verdichten }) => {
    if (!text) return bar.input.focus();
    if (talkPending[task.id]) return toast("Zu dieser Karte läuft noch eine Frage.");
    if (mode === "frage") {   // in die Schlange: Die Karte bleibt liegen, die Antwort erscheint in diesem Gespraech
      bar.busy(true);
      try { const out = await post(`/api/aufgaben/${task.id}/frage-auftrag`, { text, modell, aufwand, bilder, verdichten });
        talkPending[task.id] = { text, job: out.auftrag }; delete talkDraft[task.id]; bar.text(""); talkBar.bar.sent(false); queueWatch(); }
      catch (error) { toast("Nicht abgegeben: " + error.message); }
      bar.busy(false); return render();
    }
    bar.busy(true); delete talkDraft[task.id];
    const clock = aiWait(modell, mode === "frage" ? "Die Frage geht an das Modell" : "Das Modell schreibt die Karte neu"), mine = talkBar.bar;
    talkPending[task.id] = { text, clock };
    bar.text(""); render();   // zeichnet Frage und Warte-Anzeige aus talkPending, wie nach jedem spaeteren Neuzeichnen auch
    let hint = "";
    try {
      if (mode === "frage") {
        const out = await post(`/api/aufgaben/${task.id}/frage`, { text, modell, aufwand, bilder, verdichten, fortschritt: clock.token });
        hint = [await clock.stop(true), denseNote(out.verdichten)].filter(Boolean).join(" · ");
        (task.verlauf ||= []).push({ rolle: "du", text }, { rolle: "ki", text: out.antwort + (hint ? "\n\n(" + hint + ")" : "") });
        task._umstellen = out.neue_aktion || null;
      } else { const next = await post(`/api/aufgaben/${task.id}/ueberarbeiten`, { text, modell, aufwand, bilder, verdichten, fortschritt: clock.token }); hint = await clock.stop(true); Object.assign(task, next); if (hint) toast(hint); }
    } catch (error) { clock.stop(false); (task.verlauf ||= []).push({ rolle: "du", text }, { rolle: "ki", text: aiError(error) }); }
    delete talkPending[task.id];
    mine.sent(false); mine.busy(false); render();
  };
  // eine Leiste je Karte: Sie ueberlebt das Neuzeichnen, damit Entwurf, Bild und Modellwahl stehen bleiben
  if (talkBar.id !== task.id) { talkBar.id = task.id; talkBar.send = null; talkBar.bar = composer({ store: "bm-modell-karte", placeholder: "Frage oder Änderungswunsch", localOnly: true, where: "karte",
    actions: [{ text: "An die KI geben", title: "Die KI schreibt die Karte im Hintergrund neu. Die Karte verlässt so lange den Stapel und kommt fertig zurück; du wischst inzwischen weiter.", run: (m) => talkBar.queue(m) },
      { text: "Karte ändern", title: "Schreibt den Vorschlag nach deinem Hinweis neu; du wartest hier auf das Ergebnis", run: (m) => talkBar.send("aendern", m) }, { text: "Fragen", primary: true, title: "Lässt die Karte, wie sie ist", run: (m) => talkBar.send("frage", m) }] });
    talkBar.bar.text(talkDraft[task.id] || ""); talkBar.bar.input.addEventListener("input", () => { talkDraft[talkBar.id] = talkBar.bar.input.value; }); }
  const bar = talkBar.bar; talkBar.send = send; talkBar.queue = (m) => queueCard(task, m);
  if (pending && !pending.job) bar.busy(true);   // beim Aendern bleibt die Leiste gesperrt, bis die Karte neu geschrieben ist; eine Frage in der Schlange sperrt nichts
  requestAnimationFrame(bar.fit);
  return el("section", { class: "side-box talkbox" }, el("h3", {}, document.createTextNode("Mit der KI besprechen"), onlineBtn), talk,
    el("details", { class: "talk-help" }, el("summary", { text: "Was machen die Knöpfe?" }), el("p", { text: "„Fragen“ lässt die Karte, wie sie ist; die Antwort erscheint hier, auch wenn du inzwischen weiterwischst. „Karte ändern“ schreibt den Vorschlag nach deinem Hinweis neu, du wartest darauf. „An die KI geben“ macht dasselbe im Hintergrund: Die Karte kommt fertig zurück. Das Schreiben bleibt dabei auf diesem Rechner." })),
    el("div", { class: "chat talk-chat" }, bar.node, bar.about));
}
const talkBar = { id: null, bar: null, send: null, queue: null };

// ---- Die Warteschlange der KI: Karten mit Anweisung abgeben, weiterwischen, fertig zurueckbekommen ----
let queueJobs = [], queueStale = [], queueLast = null, queueTimer = null, queueLate = false;
const queueSeen = new Set();   // fertige Auftraege, die diese Seite schon gemeldet hat (zwei Abfragen koennen sich ueberschneiden)
const typingInCard = () => { const at = document.activeElement; return !!(at && /^(INPUT|TEXTAREA|SELECT)$/.test(at.tagName) && at.closest("#stack, #cardside, #sheet")); };
function putBack(task) {   // eine Karte kommt zurueck auf den Stapel: hinter die, die du gerade ansiehst
  if (task._sender === undefined) task._sender = defaultSender();
  const known = tasks.findIndex((t) => t.id === task.id);
  if (known >= 0) tasks[known] = task; else tasks.splice(Math.min(1, tasks.length), 0, task);
  if (typingInCard()) queueLate = true; else render();   // mitten im Tippen wird nicht neu gezeichnet; das holt die naechste Abfrage nach
}
async function queueCard(task, m) {
  if (talkPending[task.id]) return toast("Zu dieser Karte läuft noch eine Frage.");
  try {
    const out = await post(`/api/aufgaben/${task.id}/ki-auftrag`, { text: m.text || "", bilder: m.bilder || [], modell: m.modell || "", aufwand: m.aufwand || "", empfehlung: task.empfehlung });
    delete talkDraft[task.id];
    if (talkBar.id === task.id) { talkBar.bar.text(""); talkBar.bar.sent(false); }
    const fromSheet = sheetTask === task.id;
    tasks = tasks.filter((t) => t.id !== task.id); if (fromSheet) closeSheet(); render();
    toast(out.davor ? `Liegt bei der KI, ${plural(out.davor, "Auftrag", "Aufträge")} davor. Die Karte kommt fertig zurück.` : "Liegt bei der KI. Die Karte kommt fertig zurück.", async () => {
      const back = await post(`/api/ki/auftraege/${out.auftrag}/abbrechen`, {});
      if (back.aufgabe) putBack(back.aufgabe);
      toast("Zurückgeholt. Die Karte ist unverändert."); queueWatch(); });
    queueWatch();
  } catch (error) { toast("Nicht an die KI gegeben: " + error.message); }
}
function queueNote(task) {   // an der Karte: wonach die KI sie zuletzt ueberarbeitet hat, oder woran sie gescheitert ist
  const job = task.ki_auftrag; if (!job) return null;
  if (job.status === "fehler") return el("p", { class: "ki-note bad" },
    document.createTextNode(`Die KI hat ${job.text ? `deine Anweisung „${job.text}“` : "die neue Bearbeitung"} nicht geschafft: ${job.meldung || "unbekannter Fehler"} Die Karte ist unverändert. `),
    link("Nochmal versuchen", () => queueCard(task, { text: job.text || "Arbeite eine neue Bearbeitung aus." })));
  return el("p", { class: "ki-note", text: job.art === "stapel" ? "Die KI hat eine neue Bearbeitung ausgearbeitet" + (job.text ? `, mit deinem Hinweis „${job.text}“.` : ".")
    : `Von der KI überarbeitet nach deiner Anweisung „${job.text}“.` });
}
const queueState = (job, place) => job.status === "laeuft"
  ? (job.stand ? `${AI_PHASE[job.stand.phase] || "Das Modell wird gestartet"}, seit ${job.stand.sekunden} s` : "Wird gestartet")
  : `Wartet, ${plural(place, "Auftrag", "Aufträge")} davor`;
function queueBox() {
  const late = staleBox();
  if (!queueJobs.length) return late.length ? late : el("p", { class: "note", style: "padding:0;margin:0", text: "Die KI hat gerade nichts zu tun. Fertige Karten liegen wieder im Eingang." });
  const cancel = (job) => async (e) => { e.target.disabled = true;
    try { const back = await post(`/api/ki/auftraege/${job.id}/abbrechen`, {});
      if (back.aufgabe && job.art !== "frage") putBack(back.aufgabe);
      if (job.art === "frage") { delete talkPending[job.aufgabe_id]; render(); }
      const mine = chatOpen.find((j) => j.id === job.id);
      if (mine) { chatOpen = chatOpen.filter((j) => j !== mine); mine.wait.replaceChildren(document.createTextNode("Abgebrochen.")); }
      toast(job.art === "chat" || job.art === "frage" ? "Abgebrochen." : "Zurückgeholt. Die Karte liegt unverändert im Eingang."); }
    catch (error) { toast(error.message); }
    queueWatch(); };
  const kind = { chat: "Frage im KI-Chat", frage: "Frage zur Karte", stapel: "Neue Bearbeitung", aendern: "Karte ändern" };
  return [el("p", { class: "note", style: "padding:0;margin:0", text: "Die Aufträge laufen einzeln nacheinander. Karten kommen mit dem neuen Vorschlag zurück in den Eingang, Antworten erscheinen dort, wo du gefragt hast. Entschieden und gesendet wird erst durch dich." }),
    ...queueJobs.map((job, i) => el("div", { class: "qjob" },
      el("div", {}, el("b", { text: job.art === "chat" ? shortly(job.titel, 70) : job.titel }), el("small", { text: kind[job.art] + (job.art === "chat" ? "" : ": " + (job.text || "ohne Hinweis")) }), el("small", { class: job.status === "laeuft" ? "now" : "", text: queueState(job, i) })),
      el("button", { class: "pill", text: job.status === "laeuft" || job.art === "chat" || job.art === "frage" ? "Abbrechen" : "Zurückholen", onclick: cancel(job) }))), ...late];
}
// Liegen gebliebene Auftraege (laenger als zwei Stunden gewartet, z. B. weil der Rechner aus war): Die KI rechnet sie nicht
// still nach. Du entscheidest: noch beantworten oder verwerfen.
const QUEUE_KIND = { chat: "Frage im KI-Chat", frage: "Frage zur Karte", stapel: "Neue Bearbeitung", aendern: "Karte ändern" };
function staleBox() {
  if (!queueStale.length) return [];
  const act = (job, how) => async (e) => { e.target.disabled = true;
    try { await post(`/api/ki/auftraege/${job.id}/${how}`, {});
      const mine = chatOpen.find((j) => j.id === job.id);
      if (mine && how === "abbrechen") { chatOpen = chatOpen.filter((j) => j !== mine); mine.wait.replaceChildren(document.createTextNode("Verworfen.")); }
      toast(how === "nachholen" ? "Die KI beantwortet es jetzt." : "Verworfen."); }
    catch (error) { toast(error.message); }
    queueWatch(); };
  return [el("h3", { class: "group", text: `Liegen geblieben (${queueStale.length})` }),
    el("p", { class: "note", style: "padding:0;margin:0", text: "Diese Aufträge haben länger als zwei Stunden gewartet, etwa weil der Rechner aus war. Die KI rechnet sie nicht von selbst nach." }),
    ...queueStale.map((job) => el("div", { class: "qjob" },
      el("div", {}, el("b", { text: shortly(job.titel || job.text || "Auftrag", 70) }), el("small", { text: `${QUEUE_KIND[job.art] || job.art}, gegeben am ${de(job.angelegt.slice(0, 10))} um ${job.angelegt.slice(11, 16)}` })),
      el("div", { class: "qjob-acts" }, el("button", { class: "pill", text: "Jetzt beantworten", onclick: act(job, "nachholen") }), el("button", { class: "pill", text: "Verwerfen", onclick: act(job, "abbrechen") }))))];
}
function queueChip() {
  const running = queueJobs.filter((j) => j.status === "laeuft").length, waiting = queueJobs.length - running;
  $("ki-chip").hidden = !queueJobs.length && !queueStale.length;
  $("ki-chip-text").textContent = !queueJobs.length ? `${plural(queueStale.length, "Auftrag ist", "Aufträge sind")} liegen geblieben` : running ? `Die KI arbeitet an einem Auftrag${waiting ? `, ${plural(waiting, "weiterer wartet", "weitere warten")}` : ""}` : `${plural(waiting, "Auftrag wartet", "Aufträge warten")} auf die KI`;
}
const shortly = (text, n = 60) => text.length > n ? text.slice(0, n - 1).trimEnd() + "…" : text;
function showCardTalk(task) {   // zur Karte springen und ihr Gespraech zeigen
  if (!tasks.includes(task)) return toast("Die Karte liegt nicht mehr im Eingang. Frage und Antwort stehen in ihrem Verlauf.");
  tasks = [task, ...tasks.filter((t) => t !== task)]; closeChat(); tab("inbox"); render();
  if (!wide()) cardSheet("Mit der KI besprechen", talkBox);
}
function queueArrived(job) {   // ein Auftrag ist fertig oder gescheitert: das Ergebnis dorthin, wo gefragt wurde
  if (job.art === "chat") {
    if (!chatNode || !chatNode.arrived(job)) return;   // nicht aus dem Gespraech dieser Seite
    if (!$("chat-pop").hidden) return;
    $("chat-fab").classList.add("news");
    return toast(job.status === "fehler" ? `Die KI hat „${shortly(job.text)}“ nicht beantwortet.` : `Die KI hat geantwortet: „${shortly(job.text)}“`, () => openChat(), "Ansehen");
  }
  if (job.art === "frage") {
    const mine = talkPending[job.aufgabe_id] && talkPending[job.aufgabe_id].job === job.id;
    if (mine) delete talkPending[job.aufgabe_id];
    const task = tasks.find((t) => t.id === job.aufgabe_id), failed = job.status === "fehler", result = job.ergebnis || {};
    const reply = failed ? "Das hat nicht geklappt: " + (job.meldung || "unbekannter Fehler") : (result.antwort || "") + (result.hinweis ? "\n\n(" + result.hinweis + ")" : "");
    if (task) { const talk = (task.verlauf ||= []), last = talk[talk.length - 1];
      if (!last || last.text !== reply) talk.push({ rolle: "du", text: job.text }, { rolle: "ki", text: reply });   // eine frisch geladene Karte hat beides schon
      if (!failed) task._umstellen = result.neue_aktion || null;
      if (typingInCard()) queueLate = true; else render(); }
    if (!mine) return;   // von einem anderen Geraet gefragt: dort wird gemeldet
    const here = task && tasks[0] === task && !$("inbox").hidden && (wide() || sheetTask === task.id);
    return toast(failed ? `Die KI hat deine Frage zu „${shortly(job.titel, 40)}“ nicht beantwortet.` : `Die KI hat deine Frage zu „${shortly(job.titel, 40)}“ beantwortet.`, here || !task ? null : () => showCardTalk(task), "Ansehen");
  }
  if (!job.aufgabe) return;
  putBack(job.aufgabe);
  toast(job.status === "fehler" ? `Die KI hat „${shortly(job.titel, 40)}“ nicht geschafft. Die Karte liegt wieder im Eingang.` : `Die KI ist fertig: „${shortly(job.titel, 40)}“ liegt wieder im Eingang.`);
}
async function queueWatch() {
  clearTimeout(queueTimer); queueTimer = null;
  let data; const first = queueLast === null;
  try { data = await (await fetch("/api/ki/auftraege" + (queueLast === null ? "" : "?nach=" + queueLast))).json(); if (!data.auftraege) throw new Error(); }
  catch { queueTimer = setTimeout(queueWatch, 10000); return; }   // der Dienst startet gerade neu: spaeter wieder fragen, ohne Meldung
  queueLast = Math.max(queueLast ?? 0, data.letzter); queueJobs = data.auftraege; queueStale = data.veraltet || [];
  queueJobs.forEach((job, i) => { job.davor = i; });
  const back = data.fertig.filter((job) => !queueSeen.has(job.id));
  data.fertig.forEach((job) => queueSeen.add(job.id));
  back.forEach(queueArrived);
  if ((data.gespraech || []).length && !chatTurns.length && !chatOpen.length) {   // die Seite wurde neu geladen, waehrend Antworten ausstanden
    if (!$("chat-body").childElementCount) $("chat-body").append(chatBox());
    const ready = chatNode.restore(data.gespraech);
    if ($("chat-pop").hidden && ready) { $("chat-fab").classList.add("news"); toast(ready === 1 ? "Im KI-Chat liegt eine Antwort für dich." : `Im KI-Chat liegen ${ready} Antworten für dich.`, () => openChat(), "Ansehen"); }
  }
  for (const job of chatOpen) if (job.id && !job.stale) waitLine(job.wait, queueJobs.find((q) => q.id === job.id) || null, job.cancel);
  for (const job of chatOpen) if (job.id && !job.stale && queueStale.some((s) => s.id === job.id)) chatNode.stale(job);
  for (const pending of Object.values(talkPending)) if (pending.job && pending.node) waitLine(pending.node, queueJobs.find((q) => q.id === pending.job) || null, pending.cancel);
  if (first && queueJobs.some((job) => job.art === "frage")) queueLate = true;   // nach dem Neuladen: die Karte zeigt, dass ihre Frage noch laeuft
  if (queueLate && !typingInCard()) { queueLate = false; render(); }
  queueChip();
  if (sheetFill === queueBox) refillSheet();
  if (queueJobs.length || queueLate) queueTimer = setTimeout(queueWatch, chatOpen.length || Object.values(talkPending).some((p) => p.job) ? 2000 : 3000);
}
$("ki-chip").addEventListener("click", () => { openSheet("Bei der KI", queueBox); queueWatch(); });
queueWatch();   // beim Laden: Was steht in der Schlange, und wartet im Gespraech noch eine Antwort auf mich?
document.addEventListener("visibilitychange", () => { if (!document.hidden && (queueJobs.length || chatOpen.length)) queueWatch(); });   // das Handy war gesperrt: gleich nachsehen
let sheetTask = null;
function renderSide() {
  const top = tasks[0];
  $("queue").replaceChildren(el("h2", { text: "Eingang" }), ...tasks.map((t, i) => el("button", { "aria-current": i === 0 ? "true" : "false", onclick: () => { tasks = [t, ...tasks.filter((o) => o !== t)]; render(); } },
    el("b", { text: (t.empfehlung && t.empfehlung.titel) || t.titel }),
    el("small", { text: [t.absender || (t.herkunft === "claude" ? "Vorschlag von Claude" : t.quelle === "eigen" ? "Eigene Aufgabe" : ""), t.empfehlung && KIND[t.empfehlung.aktion] ? KIND[t.empfehlung.aktion].short : ""].filter(Boolean).join(" · ") }))));
  const focused = document.activeElement && document.activeElement.closest("#cardside");
  $("cardside").replaceChildren(...(top ? [docBox(top), talkBox(top)] : []));
  if (focused) $("cardside").querySelector(".chat-field textarea")?.focus();
  const log = $("cardside").querySelector(".talk"); if (log && log.lastElementChild) log.lastElementChild.scrollIntoView({ block: "nearest" });
  if (sheetTask === null) return;   // das offene Blatt gehoert nicht zu einer Karte (z. B. die Liste eines Imports)
  if (sheetFill && (!top || top.id !== sheetTask)) closeSheet(); else refillSheet();
}
function cardSheet(title, fill) { openSheet(title, () => tasks[0] ? fill(tasks[0]) : null); sheetTask = tasks[0] ? tasks[0].id : -1; }
document.addEventListener("keydown", (e) => {   // Tastenkuerzel im Eingang, solange nichts getippt wird
  if ($("inbox").hidden || !tasks[0] || e.ctrlKey || e.metaKey || e.altKey || document.querySelector("dialog[open]") || !$("sheet").hidden) return;
  if (e.target.closest && e.target.closest("input, textarea, select, [contenteditable=true], #chat-pop")) return;
  const key = { ArrowRight: "b-go", ArrowLeft: "b-no", s: "b-later", S: "b-later", " ": "b-skip" }[e.key];
  if (key) { e.preventDefault(); $(key).click(); }
});
