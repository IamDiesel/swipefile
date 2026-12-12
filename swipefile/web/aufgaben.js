// Aufgaben: die Zeile eines To-dos, E-Mail-Entwurf, Bearbeiten
function swipeTask(item, right, left) {   // am Handy: nach rechts erledigt, nach links auf morgen; wie im Eingang, nur ohne Karte
  let x0 = null, y0 = 0, dx = 0, live = false;
  item.addEventListener("touchstart", (e) => { if (e.touches.length !== 1 || e.target.closest("input, textarea, select, a, button, .task-more")) return; x0 = e.touches[0].clientX; y0 = e.touches[0].clientY; dx = 0; live = false; }, { passive: true });
  item.addEventListener("touchmove", (e) => { if (x0 === null) return; dx = e.touches[0].clientX - x0; const dy = e.touches[0].clientY - y0;
    if (!live && Math.abs(dy) > Math.abs(dx)) { x0 = null; return; }   // senkrecht: die Seite soll scrollen
    if (Math.abs(dx) > 12) live = true;
    if (live) { item.style.transform = `translateX(${dx}px)`; item.style.opacity = String(Math.max(0.35, 1 - Math.abs(dx) / 320)); item.dataset.swipe = dx > 0 ? "rechts" : "links"; } }, { passive: true });
  const end = () => { if (x0 === null) return; const far = live && Math.abs(dx) > Math.min(110, item.offsetWidth * 0.3); x0 = null;
    if (!far) { item.style.transform = ""; item.style.opacity = ""; delete item.dataset.swipe; return; }
    item.style.transition = "transform .16s, opacity .16s"; item.style.transform = `translateX(${dx > 0 ? 110 : -110}%)`; item.style.opacity = "0";
    setTimeout(dx > 0 ? right : left, 150); };
  item.addEventListener("touchend", end); item.addEventListener("touchcancel", () => { x0 = null; item.style.transform = ""; item.style.opacity = ""; delete item.dataset.swipe; });
}
function taskItem(task, refresh) {
  const rec = task.empfehlung || {}, box = el("input", { type: "checkbox", "aria-label": "Erledigt" });
  const plan = (text, tag) => link(text, async () => { await post(`/api/aufgaben/${task.id}/planen`, { tag }); refresh(); });
  const hint = el("input", { placeholder: "Hinweis für die KI (optional), z. B. per E-Mail kündigen", "aria-label": "Hinweis für die KI" });
  const restack = async () => { try { await post(`/api/aufgaben/${task.id}/stapel`, { text: hint.value }); item.remove(); toast("Liegt bei der KI. Die Karte kommt mit dem neuen Vorschlag in den Eingang."); queueWatch(); refresh(); } catch (error) { toast("Nicht verschoben: " + error.message); } };
  hint.addEventListener("keydown", (e) => { if (e.key === "Enter") restack(); });
  const ask = el("div", { class: "row task-ask", hidden: "" }, hint, el("button", { text: "In den Stapel", onclick: restack }));
  // Alle Aktionen stehen erst nach dem Aufklappen (Titel oder Pfeil): Bei vielen Aufgaben war die Liste sonst ein Linkteppich.
  const more = el("div", { class: "task-more", hidden: "" },
    task.notiz ? noteView(task.notiz, refresh) : null,   // Adressen wie brief:412 werden zu Verweisen
    el("div", { class: "plan-links" }, plan("Heute", dayPlus(0)), plan("Morgen", dayPlus(1)), plan("In einer Woche", dayPlus(7)), task.geplant ? plan("Kein Tag", null) : null),
    el("div", { class: "plan-links" }, link("Zuordnen und kommentieren", () => openArtifact(taskAddress(task), refresh)), kiLink(taskAddress(task), task.titel)),
    el("div", { class: "plan-links" }, link("Bearbeiten", () => openTaskEdit(task, refresh)), link("KI vorbereiten lassen", () => { ask.hidden = !ask.hidden; if (!ask.hidden) hint.focus(); }),
      link("Verwerfen", async () => { await post(`/api/aufgaben/${task.id}/entscheidung`, { aktion: "verwerfen" }); item.remove(); toast("Verworfen", task.id); }),
      task.wiederholung ? link("Wiederholung beenden", async () => { await post(`/api/aufgaben/${task.id}/wiederholung`, { turnus: "" }); refresh(); }) : null), ask,
    rec.aktion === "termin" ? el("a", { href: `/api/aufgaben/${task.id}/termin.ics`, text: "Termin als Datei" }) : null);
  // eine E-Mail, die noch zu senden ist: Entwurf und "Gesendet" stehen direkt an der Aufgabe, nicht erst nach dem Aufklappen
  const mailOpen = rec.aktion && actionsOf(rec).includes("email") && rec.email && (rec.email.text || rec.email.betreff) && !/^Gesendet an /m.test(task.notiz || "");
  const draft = mailOpen ? el("div", { class: "plan-links draft-row" },
    link("Entwurf ansehen", () => openDraft(task, refresh)),
    el("a", { href: mailLink(rec.email), text: "Im Mailprogramm öffnen" }),
    link("Gesendet", async () => { await post(`/api/aufgaben/${task.id}/entscheidung`, { aktion: "erledigen", notiz: [task.notiz, "Von dir als gesendet bestätigt."].filter(Boolean).join(" ") }); item.remove(); toast("Gesendet, Aufgabe erledigt", task.id); })) : null;
  const toggle = () => { more.hidden = !more.hidden; arrow.setAttribute("aria-expanded", String(!more.hidden)); };
  const arrow = el("button", { class: "task-arrow", "aria-label": "Weitere Aktionen", "aria-expanded": "false", title: "Weitere Aktionen", onclick: toggle }, glyph("pfeil"));
  const quick = null;   // frueher: Morgen, Bearbeiten, Zuordnen, Zur KI immer sichtbar; jetzt nach dem Aufklappen
  const item = el("div", { class: "item task" }, box, el("div", { class: "task-body" },
    el("b", { class: "task-title", title: "Aktionen zeigen", text: task.titel, onclick: toggle }),
    el("small", { text: [task.geplant && "Geplant: " + shortDay(task.geplant), task.faellig && "Fällig am " + de(task.faellig), task.absender, ...(task.vorgaenge || []).map((v) => "Vorgang: " + v)].filter(Boolean).join(", ") }),
    task.wiederholung ? el("small", { text: "Wiederholt sich " + REPEAT[task.wiederholung] }) : null,
    draft, quick, more), arrow);
  swipeTask(item, () => { box.checked = true; box.dispatchEvent(new Event("change")); }, async () => { try { await post(`/api/aufgaben/${task.id}/planen`, { tag: dayPlus(1) }); toast("Auf morgen verschoben"); refresh(); } catch (error) { toast(error.message); } });
  item.style.setProperty("--act", `var(${COLOR[rec.aktion] || "--todo"})`);
  box.addEventListener("change", async () => { const out = await post(`/api/aufgaben/${task.id}/entscheidung`, { aktion: "erledigen" }); item.remove();
    toast(out.naechste ? "Erledigt. Nächstes Mal am " + de(out.naechste.am) : "Erledigt", task.id); if (out.naechste) refresh(); });
  return item;
}
// Der E-Mail-Entwurf einer angenommenen Aufgabe: lesen, aendern, speichern und erst dann oeffnen oder senden.
function openDraft(task, done) {
  const rec = task.empfehlung, mail = { ...rec.email };
  const to = el("input", { type: "email", value: mail.an || "", "aria-label": "An" }), subject = el("input", { value: mail.betreff || "", "aria-label": "Betreff" });
  const text = el("textarea", { rows: 12, "aria-label": "Text der E-Mail" }); text.value = mail.text || "";
  const read = () => ({ an: to.value.trim(), betreff: subject.value.trim(), text: text.value });
  const save = async () => { const next = await post(`/api/aufgaben/${task.id}/entwurf`, read()); Object.assign(task, next); return next.empfehlung.email; };
  const fail = (error) => toast("Nicht gespeichert: " + error.message);
  const account = senders.length ? el("select", { "aria-label": "Konto" }, ...senders.map((s) => el("option", { value: s.id, text: "Senden von " + s.name }))) : null;
  if (account && senders.some((s) => s.id === defaultSender())) account.value = defaultSender();
  openSheet("E-Mail-Entwurf", () => [
    el("p", { class: "note", style: "padding:0;margin:0", text: `Zu „${task.titel}“. Gesendet wird erst, wenn du es unten auslöst.` }),
    el("div", { class: "draft-form" }, el("label", { text: "An" }), to, el("label", { text: "Betreff" }), subject, el("label", { text: "Text" }), text),
    el("div", { class: "sheet-acts draft-acts" },
      el("button", { text: "Speichern", onclick: async () => { try { await save(); closeSheet(); toast("Entwurf gespeichert"); done(); } catch (error) { fail(error); } } }),
      el("button", { text: "Im Mailprogramm öffnen", onclick: async () => { try { const saved = await save(); done(); location.href = mailLink(saved); } catch (error) { fail(error); } } }),
      account ? el("div", { class: "row", style: "padding:0" }, account, el("button", { class: "primary", text: "Prüfen und senden", onclick: async () => {
        try { await save(); task._sender = account.value; task._fromList = done; openSend(task); } catch (error) { fail(error); } } })) : null),
    el("p", { class: "talk-help", text: "Soll die KI den Entwurf noch einmal überarbeiten? Dann an der Aufgabe „KI vorbereiten lassen“ wählen und dazuschreiben, was sich ändern soll." })]);
}
let editTask = null, editDone = null;
function openTaskEdit(task, done) {
  editTask = task; editDone = done;
  const f = $("taskedit-form").elements;
  f.titel.value = task.titel; f.faellig.value = task.faellig || ""; f.geplant.value = task.geplant || ""; f.notiz.value = task.notiz || ""; f.wiederholung.value = task.wiederholung || ""; f.vorgang.value = "";
  $("taskedit-threads").textContent = (task.vorgaenge || []).length ? `Weiterer Vorgang (steht schon in: ${task.vorgaenge.join(", ")})` : "Vorgang";
  $("taskedit").showModal(); f.titel.focus();
}
$("taskedit-close").addEventListener("click", () => $("taskedit").close());
$("taskedit-form").addEventListener("submit", (e) => { e.preventDefault(); $("taskedit-save").click(); });
$("taskedit-save").addEventListener("click", async () => {
  const form = $("taskedit-form"), f = form.elements;
  if (!form.reportValidity()) return;
  try { await post(`/api/aufgaben/${editTask.id}/bearbeiten`, { titel: f.titel.value, faellig: f.faellig.value || null, geplant: f.geplant.value || null, notiz: f.notiz.value, wiederholung: f.wiederholung.value });
    if (f.vorgang.value.trim()) { await post("/api/vorgaenge/zuordnen", { aufgabe_id: editTask.id, vorgang: f.vorgang.value }); loadThreadNames(); }
    $("taskedit").close(); toast("Gespeichert"); if (editDone) editDone(); } catch (error) { toast("Nicht gespeichert: " + error.message); }
});
const REPEAT = { woechentlich: "jede Woche", monatlich: "jeden Monat", vierteljaehrlich: "jedes Vierteljahr", jaehrlich: "jedes Jahr" };
