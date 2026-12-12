// ---- Kalender: Tag, Woche, Monat. Gelesen wird die lokale Kopie; aendern schreibt in den Kalender zurueck. ----
const calView = { art: "", tag: "" };
const CAL_COLORS = ["--termin", "--email", "--todo", "--steuer", "--warn", "--reject"];
const dayDate = (iso) => new Date(iso + "T12:00:00"), dayIso = (d) => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
const dayAdd = (iso, n) => { const d = dayDate(iso); d.setDate(d.getDate() + n); return dayIso(d); };
const dayMonday = (iso) => dayAdd(iso, -((dayDate(iso).getDay() + 6) % 7));
const weekNo = (iso) => { const d = dayDate(iso); d.setDate(d.getDate() + 3 - ((d.getDay() + 6) % 7)); const first = new Date(d.getFullYear(), 0, 4, 12); return 1 + Math.round(((d - first) / 86400000 - 3 + ((first.getDay() + 6) % 7)) / 7); };
const evEnd = (ev) => ev.ende || (ev.ganztaegig ? ev.beginn : ev.beginn);
// Was an jedem Tag ansteht, als Zahlen: fuer die kleinen Monate (Punkt fuer Termine, Punkt fuer Fristen)
function calMarks(events, deadlines) {
  const marks = new Map(), at = (day) => { if (!marks.has(day)) marks.set(day, { termine: 0, fristen: 0, geplant: 0 }); return marks.get(day); };
  for (const ev of events) for (let day = ev.beginn.slice(0, 10), last = evEnd(ev).slice(0, 10), n = 0; day <= last && n < 400; day = dayAdd(day, 1), n++) at(day).termine++;
  for (const f of deadlines) at(f.tag)[f.art === "geplant" ? "geplant" : "fristen"]++;
  return marks;
}
// Ein kleiner Monat: jeder Tag ein Knopf. opts: today, selected, onDay(tag), onTitle() (ohne: nur Ueberschrift)
function calMiniMonth(month, marks, opts) {
  const first = month + "-01", last = (() => { const d = dayDate(first); d.setMonth(d.getMonth() + 1); d.setDate(0); return dayIso(d); })(), cells = [];
  for (let day = dayMonday(first); day <= last; day = dayAdd(day, 1)) {
    if (day < first) { cells.push(el("span", {})); continue; }
    const m = marks.get(day) || { termine: 0, fristen: 0, geplant: 0 }, what = [m.termine && plural(m.termine, "Termin", "Termine"), m.fristen && plural(m.fristen, "Frist", "Fristen"), m.geplant && plural(m.geplant, "geplante Aufgabe", "geplante Aufgaben")].filter(Boolean).join(", ");
    cells.push(el("button", { class: "mini-day" + (day === opts.today ? " today" : "") + (day === opts.selected ? " sel" : ""), "aria-label": de(day) + (what ? ", " + what : ""), title: what || "", onclick: () => opts.onDay(day) },
      document.createTextNode(String(Number(day.slice(8)))), m.termine || m.fristen || m.geplant ? el("span", { class: "dots" }, m.termine ? el("i", {}) : null, m.fristen ? el("i", { class: "f" }) : null, m.geplant ? el("i", { class: "p" }) : null) : null)); }
  const name = dayDate(first).toLocaleDateString("de-DE", opts.year === false ? { month: "long" } : { month: "long", year: "numeric" });
  return el("div", { class: "mini-month" }, opts.onTitle ? el("button", { class: "mini-title", title: "Diesen Monat zeigen", text: name, onclick: opts.onTitle }) : el("h4", { class: "mini-title", text: name }),
    el("div", { class: "mini-grid" }, ...["Mo", "Di", "Mi", "Do", "Fr", "Sa", "So"].map((wd) => el("span", { class: "wd", text: wd })), ...cells));
}
const DUE_LABEL = { geplant: "Geplant: " }, dueLabel = (f) => (DUE_LABEL[f.art] ?? "Frist: ") + f.titel;
async function settleDeadline(f, back, undo) {   // Frist eines abgelegten Briefs abhaken (oder zurueckholen)
  try { await post("/api/fristen/erledigt", { adresse: f.adresse, tag: f.tag, zurueck: !!undo });
    if (!undo) toast("Frist abgehakt", async () => { await settleDeadline(f, back, true); }, "Zurückholen"); else toast("Die Frist steht wieder da.");
    if (back) back(); } catch (error) { toast("Das hat nicht geklappt: " + error.message); } }
function openDeadline(f, back) {   // eine Frist: woher sie kommt und wohin es von hier geht
  const go = f.art === "vertrag" ? ["Zu den Verträgen", () => tab("contracts")]
    : f.art === "brief" ? ["Brief öffnen", () => window.open(`http://${location.hostname}:8010/documents/${f.adresse.split(":")[1]}/details`, "_blank", "noopener")]
    : f.status === "angenommen" ? ["Zu den Aufgaben auf der Startseite", () => tab("today")]
    : ["Zur Karte im Eingang", () => { const hit = tasks.find((x) => x.id === f.aufgabe_id); if (hit) tasks = [hit, ...tasks.filter((x) => x !== hit)]; tab("inbox"); }];
  const WHY = { vertrag: "Bis zu diesem Tag muss die Kündigung beim Anbieter sein. Die Frist ergibt sich aus Laufzeit und Kündigungsfrist des Vertrags.",
    brief: "Diese Frist hat die KI im Brief gelesen. Der Brief ist abgelegt und hat keine offene Aufgabe; ist die Sache erledigt, hakst du die Frist ab.",
    geplant: "Diesen Tag hast du für die Aufgabe geplant. Fällig ist sie damit nicht; eine Frist hätte sie nur mit Fälligkeitsdatum.",
    aufgabe: "Das Fälligkeitsdatum dieser Aufgabe. Es steht nicht im Kalender des Anbieters, sondern kommt aus BrainManager." };
  openSheet(f.titel, () => [
    el("p", { class: "note", style: "padding:0;margin:0;display:flex;flex-wrap:wrap;gap:6px 10px;align-items:center" }, document.createTextNode(`${f.art === "geplant" ? "Geplant für" : "Frist am"} ${de(f.tag)} · ${f.info}`), addrChip(f.adresse)),
    el("p", { class: "note", style: "padding:0;margin:0", text: WHY[f.art] || WHY.aufgabe }),
    el("div", { class: "sheet-acts draft-acts" }, el("button", { class: "primary", text: go[0], onclick: () => { if (f.art !== "brief") closeSheet(); go[1](); } }),
      f.art === "brief" ? el("button", { text: "Erledigt, Frist abhaken", onclick: () => { closeSheet(); settleDeadline(f, back); } }) : null,
      f.art === "brief" ? el("button", { text: "Als Karte in den Eingang", onclick: async () => { if (!f.aufgabe_id) return toast("Zu diesem Brief gibt es noch keine Karte. Er wird gerade vorbereitet.");
        try { await post(`/api/aufgaben/${f.aufgabe_id}/als-karte`, {}); closeSheet(); toast("Liegt jetzt als Karte im Eingang"); load(); if (back) back(); } catch (error) { toast(error.message); } } }) : null,
      el("button", { text: "Zuordnen und kommentieren", onclick: () => openArtifact(f.adresse, back) }))]);
}
const evWhen = (ev) => ev.ganztaegig ? (ev.ende && ev.ende !== ev.beginn ? `${de(ev.beginn)} bis ${de(ev.ende)}, ganztägig` : `${de(ev.beginn)}, ganztägig`)
  : `${de(ev.beginn.slice(0, 10))}, ${ev.beginn.slice(11, 16)}` + (ev.ende ? (ev.ende.slice(0, 10) === ev.beginn.slice(0, 10) ? ` bis ${ev.ende.slice(11, 16)} Uhr` : ` Uhr bis ${de(ev.ende.slice(0, 10))}, ${ev.ende.slice(11, 16)} Uhr`) : " Uhr");
async function showCalendar() {
  viewKey = "calendar";
  const v = calView, today = dayIso(new Date()); if (!v.tag) v.tag = today; if (!v.art) v.art = wide() ? "woche" : "tag";
  const again = () => showCalendar(), HOUR = 44;
  const range = v.art === "jahr" ? [v.tag.slice(0, 4) + "-01-01", (Number(v.tag.slice(0, 4)) + 1) + "-01-01"] : v.art === "tag" ? [v.tag, dayAdd(v.tag, 1)] : v.art === "woche" ? [dayMonday(v.tag), dayAdd(dayMonday(v.tag), 7)]
    : (() => { const first = v.tag.slice(0, 8) + "01", start = dayMonday(first), d = dayDate(first); d.setMonth(d.getMonth() + 1); d.setDate(0); return [start, dayAdd(dayMonday(dayIso(d)), 7)]; })();
  const move = (dir) => { if (v.art === "jahr") v.tag = (Number(v.tag.slice(0, 4)) + dir) + v.tag.slice(4, 8) + "01"; else if (v.art === "monat") { const d = dayDate(v.tag.slice(0, 8) + "15"); d.setMonth(d.getMonth() + dir); v.tag = dayIso(d).slice(0, 8) + "01"; } else v.tag = dayAdd(v.tag, dir * (v.art === "woche" ? 7 : 1)); again(); };
  const d0 = dayDate(v.tag), title = v.art === "jahr" ? v.tag.slice(0, 4) : v.art === "monat" ? d0.toLocaleDateString("de-DE", { month: "long", year: "numeric" })
    : v.art === "tag" ? d0.toLocaleDateString("de-DE", { weekday: "long", day: "numeric", month: "long", year: "numeric" })
    : `${dayDate(range[0]).toLocaleDateString("de-DE", { day: "numeric", month: "numeric" })} bis ${dayDate(dayAdd(range[1], -1)).toLocaleDateString("de-DE", { day: "numeric", month: "numeric", year: "numeric" })} · KW ${weekNo(v.tag)}`;
  const seg = el("div", { class: "cal-seg", role: "group", "aria-label": "Ansicht" }, ...[["tag", "Tag"], ["woche", "Woche"], ["monat", "Monat"], ["jahr", "Jahr"]].map(([key, label]) => el("button", { "aria-pressed": String(v.art === key), text: label, onclick: () => { v.art = key; again(); } })));
  const addSlot = el("span", { class: "cal-add" });
  const head = el("div", { class: "cal-head" }, el("div", { class: "cal-nav" }, el("button", { "aria-label": "Zurück", text: "‹", onclick: () => move(-1) }), el("button", { text: "Heute", onclick: () => { v.tag = today; again(); } }), el("button", { "aria-label": "Weiter", text: "›", onclick: () => move(1) })),
    el("h3", { text: title }), addSlot, seg);
  const sync = el("div", { class: "cal-sync" }), body = el("div", {});
  if (!$("list").querySelector(".cal-head")) $("list").replaceChildren(el("div", { class: "view-head" }, el("div", { class: "hello" }, el("h2", { text: "Kalender" }), el("p", { text: "Deine Termine aus allen verbundenen Kalendern. Ein Tipp auf einen Termin öffnet ihn." }))), head, sync, body);
  else { const old = $("list").querySelector(".cal-head"); old.replaceWith(head); $("list").querySelector(".cal-sync").replaceWith(sync); $("list").querySelector(".cal-sync").nextElementSibling.replaceWith(body); }
  let data; try { data = await api(`/api/kalender?von=${range[0]}&bis=${range[1]}`); } catch (error) { if (viewKey === "calendar") body.replaceChildren(el("p", { class: "note", text: error.message })); return; }
  if (viewKey !== "calendar" || calView.tag !== v.tag) return;
  const st = data.stand, events = data.termine, deadlines = data.fristen || [], names = [...new Set(st.kalender.map((k) => k.name))];
  const color = (ev) => `var(${CAL_COLORS[Math.max(0, names.indexOf(ev.kalender)) % CAL_COLORS.length]})`;
  // Stand des Abgleichs
  const when = st.abgeglichen ? (() => { const d = new Date(st.abgeglichen); return (dayIso(d) === today ? "heute" : de(dayIso(d))) + ", " + d.toLocaleTimeString("de-DE", { hour: "2-digit", minute: "2-digit" }) + " Uhr"; })() : "";
  const run = el("button", { text: "Jetzt abgleichen", onclick: async () => { run.disabled = true; run.textContent = "Gleiche ab …";
    try { const out = await post("/api/kalender/abgleich", {}); toast(out.fehler.length ? "Nicht alle Kalender erreichbar: " + out.fehler[0] : `Abgeglichen: ${plural(out.termine, "Termin", "Termine")}` + (out.entfallen ? `, ${out.entfallen} nicht mehr im Kalender` : "")); } catch (error) { toast(error.message); }
    again(); } });
  sync.replaceChildren(...(!st.verbunden ? [document.createTextNode("Kein Kalender verbunden. Unter Konten lässt sich einer einrichten.")]
    : [document.createTextNode(st.laeuft ? "Abgleich mit dem Kalender läuft …" : when ? `Stand des Kalenders: ${when}` : "Noch nicht abgeglichen."), run,
       ...st.fehler.map((text) => el("span", { style: "color:var(--warn);font-weight:600", text })),
       range[0] < data.abgeglichen_von || range[1] > data.abgeglichen_bis ? el("span", { text: `Abgeglichen wird von ${de(data.abgeglichen_von)} bis ${de(data.abgeglichen_bis)}; außerhalb davon sind Termine nicht gespeichert.` }) : null].filter(Boolean)));
  if (st.laeuft) setTimeout(() => { if (viewKey === "calendar" && calView.tag === v.tag && $("sheet").hidden) again(); }, 3500);
  const open = (ev, moved) => openEvent(ev, again, st.kalender, st.aendern_erlaubt, moved);
  const writable = st.kalender.filter((k) => k.schreibbar), canWrite = st.aendern_erlaubt && writable.length > 0;
  const create = (start, allDay) => canWrite ? newEvent(start, allDay, writable, again)
    : toast(!st.verbunden ? "Kein Kalender verbunden." : !writable.length ? "Kein beschreibbarer Kalender verbunden." : "Termine anzulegen ist ausgeschaltet. Unter Einstellungen, Abschnitt Kalender, lässt es sich einschalten.");
  if (st.verbunden) addSlot.replaceChildren(el("button", { class: "cal-new", text: "Neuer Termin", title: canWrite ? "Termin anlegen" : "Anlegen ist ausgeschaltet oder kein Kalender beschreibbar",
    onclick: () => { const now = new Date(), day = v.art === "jahr" || v.art === "monat" ? (v.tag.slice(0, 7) === today.slice(0, 7) ? today : v.tag) : v.tag;
      create(`${day}T${String(day === today ? Math.min(22, now.getHours() + 1) : 9).padStart(2, "0")}:00`, false); } }));
  const legend = el("div", { class: "cal-legend" }, el("span", {}, el("i", {}), document.createTextNode("Termin")), el("span", {}, el("i", { class: "f" }), document.createTextNode("Frist: fällige Aufgaben und Karten, Fristen aus abgelegten Briefen, Kündigungsfristen")), el("span", {}, el("i", { class: "p" }), document.createTextNode("Geplante Aufgabe")));
  // Jahr: zwoelf kleine Monate; ein Tag oeffnet die Tagesansicht, der Monatsname den Monat
  if (v.art === "jahr") { const marks = calMarks(events, deadlines), year = v.tag.slice(0, 4);
    body.replaceChildren(el("div", { class: "cal-year" }, ...Array.from({ length: 12 }, (_, i) => { const month = `${year}-${String(i + 1).padStart(2, "0")}`;
      return calMiniMonth(month, marks, { today, year: false, onDay: (day) => { v.tag = day; v.art = "tag"; again(); }, onTitle: () => { v.tag = month + "-01"; v.art = "monat"; again(); } }); })), legend);
    return; }
  const label = (ev) => `${ev.titel}, ${evWhen(ev)}` + (ev.ort ? ", " + ev.ort : "");
  // Monat
  if (v.art === "monat") {
    const month = v.tag.slice(0, 7), cells = [], most = wide() ? 3 : 2;
    for (let day = range[0]; day < range[1]; day = dayAdd(day, 1)) {
      const due = deadlines.filter((f) => f.tag === day).map((f) => ({ ...f, frist: true }));   // Fristen und geplante Aufgaben
      const list = [...due, ...events.filter((ev) => ev.beginn.slice(0, 10) <= day && evEnd(ev).slice(0, 10) >= day).sort((a, b) => (b.ganztaegig - a.ganztaegig) || a.beginn.localeCompare(b.beginn))];
      const cell = el("button", { class: "cal-cell" + (day.slice(0, 7) !== month ? " off" : "") + (day === today ? " today" : ""), "aria-label": `${de(day)}, ${plural(list.length - due.length, "Termin", "Termine")}` + (due.length ? `, ${plural(due.length, "Frist", "Fristen")}` : ""), onclick: () => { v.tag = day; v.art = "tag"; again(); } },
        el("span", { class: "num", text: String(Number(day.slice(8))) }),
        ...list.slice(0, most).map((ev) => { if (ev.frist) return el("span", { class: "cal-line frist" + (ev.art === "geplant" ? " plan" : ""), title: `${dueLabel(ev)}, ${ev.info}`, text: dueLabel(ev) });
          const line = el("span", { class: "cal-line" + (ev.ganztaegig ? " whole" : ""), title: label(ev), text: (ev.ganztaegig || ev.beginn.slice(0, 10) !== day ? "" : ev.beginn.slice(11, 16) + " ") + ev.titel }); line.style.setProperty("--kc", color(ev)); return line; }),
        list.length > most ? el("span", { class: "rest", text: `+${list.length - most} weitere` }) : null);
      cells.push(cell); }
    body.replaceChildren(el("div", { class: "cal-month" }, ...["Mo", "Di", "Mi", "Do", "Fr", "Sa", "So"].map((name) => el("div", { class: "cal-wd", text: name })), ...cells), legend);
    return; }
  // Tag und Woche: Stundenraster
  const days = []; for (let day = range[0]; day < range[1]; day = dayAdd(day, 1)) days.push(day);
  const minutes = (stamp) => Number(stamp.slice(11, 13)) * 60 + Number(stamp.slice(14, 16));
  const headRow = el("div", { class: "cal-row cal-headrow" }, el("div", {}), ...days.map((day) => { const d = dayDate(day);
    return el("button", { class: "cal-dayhead" + (day === today ? " today" : ""), title: "Diesen Tag zeigen", onclick: () => { v.tag = day; v.art = "tag"; again(); } }, el("small", { text: d.toLocaleDateString("de-DE", { weekday: "short" }) }), el("b", { text: `${d.getDate()}.${d.getMonth() + 1}.` })); }));
  // Ganztaegige und mehrtaegige Termine: ein durchgehender Balken vom ersten bis zum letzten Tag. Reicht er ueber die
  // gezeigten Tage hinaus, ist das Ende gerade abgeschnitten. Fristen stehen als gestrichelte Marke an ihrem Tag.
  const firstDay = days[0], lastDay = days[days.length - 1], span = (chip, from, to) => { chip.style.gridColumn = `${days.indexOf(from) + 1} / ${days.indexOf(to) + 2}`; return chip; };
  const bars = events.filter((ev) => ev.ganztaegig && ev.beginn <= lastDay && evEnd(ev) >= firstDay).sort((a, b) => a.beginn.localeCompare(b.beginn) || evEnd(b).localeCompare(evEnd(a))).map((ev) => {
    const chip = el("button", { class: "cal-ev chip" + (ev.beginn < firstDay ? " cut-l" : "") + (evEnd(ev) > lastDay ? " cut-r" : ""), "aria-label": label(ev), title: label(ev), text: ev.titel, onclick: () => open(ev) });
    chip.style.setProperty("--kc", color(ev)); return span(chip, ev.beginn < firstDay ? firstDay : ev.beginn, evEnd(ev) > lastDay ? lastDay : evEnd(ev)); });
  const dues = deadlines.filter((f) => f.tag >= firstDay && f.tag <= lastDay).map((f) => span(el("button", { class: "cal-ev chip frist" + (f.art === "geplant" ? " plan" : ""), "aria-label": `${dueLabel(f)}, ${de(f.tag)}, ${f.info}`, title: `${dueLabel(f)}, ${f.info}`, text: dueLabel(f), onclick: () => openDeadline(f, again) }), f.tag, f.tag));
  const allGrid = el("div", { class: "cal-allgrid" }, ...bars, ...dues);
  allGrid.addEventListener("click", (e) => { if (e.target !== allGrid) return; const r = allGrid.getBoundingClientRect(), i = Math.floor((e.clientX - r.left) / (r.width / days.length)); create(days[Math.max(0, Math.min(days.length - 1, i))], true); });
  const allRow = el("div", { class: "cal-row cal-allrow" }, el("div", { class: "cal-gutter", text: "ganz-tägig" }), allGrid);
  let earliest = 24 * 60;
  const cols = days.map((day) => { const col = el("div", { class: "cal-col" + (day === today ? " today" : "") });
    // die Termine des Tages, auf den Tag beschnitten; ohne Ende dauern sie in der Ansicht 45 Minuten
    const list = events.filter((ev) => !ev.ganztaegig && ev.beginn.slice(0, 10) <= day && (evEnd(ev).slice(0, 10) >= day)).map((ev) => { const from = ev.beginn.slice(0, 10) < day ? 0 : minutes(ev.beginn);
      let to = !ev.ende ? from + 45 : ev.ende.slice(0, 10) > day ? 24 * 60 : minutes(ev.ende); if (ev.ende && ev.ende.slice(0, 10) === day && to === 0 && ev.beginn.slice(0, 10) < day) return null;
      return { ev, from, to: Math.max(to, from + 20) }; }).filter(Boolean).sort((a, b) => a.from - b.from || b.to - a.to);
    // ueberlappende Termine nebeneinander: je Gruppe so viele Spalten wie gleichzeitig laufen
    let group = [], until = -1; const flush = () => { const lanes = []; for (const item of group) { let lane = lanes.findIndex((end) => end <= item.from); if (lane < 0) { lane = lanes.length; lanes.push(0); } lanes[lane] = item.to; item.lane = lane; }
      for (const item of group) item.lanes = lanes.length; group = []; };
    for (const item of list) { if (group.length && item.from >= until) flush(); group.push(item); until = Math.max(until, item.to); } flush();
    for (const item of list) { earliest = Math.min(earliest, item.from); const { ev } = item;
      const block = el("button", { class: "cal-ev" + (canWrite && ev.aenderbar ? " movable" : ""), "aria-label": label(ev), title: label(ev), onclick: () => { if (!block.dataset.dragged) open(ev); delete block.dataset.dragged; } }, el("b", { text: ev.titel }), item.to - item.from >= 40 ? el("small", { text: ev.beginn.slice(0, 10) === day ? ev.beginn.slice(11, 16) + (ev.ort ? " · " + ev.ort : "") : "seit " + de(ev.beginn.slice(0, 10)) }) : null);
      block.style.cssText = `top:${item.from / 60 * HOUR}px;height:${Math.max(18, (Math.min(item.to, 24 * 60) - item.from) / 60 * HOUR - 2)}px;left:calc(${item.lane / item.lanes * 100}% + 2px);width:calc(${100 / item.lanes}% - 4px)`;
      block.style.setProperty("--kc", color(ev)); col.append(block);
      if (canWrite && ev.aenderbar && ev.beginn.slice(0, 10) === day) dragMove(block, ev, day, item.from); }
    col.addEventListener("click", (e) => { if (e.target !== col) return; const at = Math.max(0, Math.min(23 * 60 + 30, Math.floor(e.offsetY / HOUR * 2) * 30));
      create(`${day}T${String(Math.floor(at / 60)).padStart(2, "0")}:${String(at % 60).padStart(2, "0")}`, false); });
    if (day === today) { const now = new Date(), line = el("div", { class: "cal-now" }); line.style.top = `${(now.getHours() * 60 + now.getMinutes()) / 60 * HOUR}px`; col.append(line); }
    return col; });
  // Ziehen verschiebt einen Termin (15-Minuten-Schritte, auch auf einen anderen Tag). Gespeichert wird erst im Blatt.
  function dragMove(block, ev, day, from) {
    let start = null;
    block.addEventListener("pointerdown", (e) => { if (e.button !== 0) return; start = { x: e.clientX, y: e.clientY, top: block.offsetTop, moved: false }; block.setPointerCapture(e.pointerId); });
    block.addEventListener("pointermove", (e) => { if (!start) return; const dx = e.clientX - start.x, dy = e.clientY - start.y;
      if (!start.moved && Math.hypot(dx, dy) < 6) return; start.moved = true; block.classList.add("dragging");
      block.style.transform = `translate(${dx}px, ${Math.round(dy / (HOUR / 4)) * (HOUR / 4)}px)`; });
    const drop = (e) => { if (!start) return; const s = start; start = null; block.classList.remove("dragging"); block.style.transform = "";
      if (!s.moved) return; block.dataset.dragged = "1";
      const shift = Math.round((e.clientY - s.y) / (HOUR / 4)) * 15;
      const target = cols.findIndex((c) => { const r = c.getBoundingClientRect(); return e.clientX >= r.left && e.clientX < r.right; });
      const newDay = target >= 0 ? days[target] : day, begin = Math.max(0, Math.min(24 * 60 - 15, from + shift));
      const length = ev.ende ? Math.max(15, Math.round((new Date(ev.ende) - new Date(ev.beginn)) / 60000)) : 60;
      const at = new Date(`${newDay}T00:00`); at.setMinutes(begin); const stop = new Date(at.getTime() + length * 60000);
      const fmt = (d) => `${dayIso(d)}T${String(d.getHours()).padStart(2, "0")}:${String(d.getMinutes()).padStart(2, "0")}`;
      if (fmt(at) === ev.beginn) return;
      open({ ...ev, beginn: fmt(at), ende: fmt(stop) }, true); };
    block.addEventListener("pointerup", drop); block.addEventListener("pointercancel", () => { start = null; block.classList.remove("dragging"); block.style.transform = ""; });
  }
  const gutter = el("div", { class: "cal-gutter" }, ...Array.from({ length: 23 }, (_, i) => { const mark = el("span", { text: `${String(i + 1).padStart(2, "0")}:00` }); mark.style.top = `${(i + 1) * HOUR}px`; return mark; }));
  const scroll = el("div", { class: "cal-scroll" }, el("div", { class: "cal-row cal-times" }, gutter, ...cols));
  const table = el("div", { class: "cal-table" }, headRow, allRow, scroll); table.style.setProperty("--cols", String(days.length)); table.style.setProperty("--hour", HOUR + "px"); table.style.setProperty("--colmin", days.length > 1 ? "104px" : "0px");
  body.replaceChildren(el("div", { class: "cal-wrap" + (canWrite ? " writable" : "") }, table), legend);
  scroll.scrollTop = Math.max(0, (Math.min(earliest, 7 * 60 + 30) - 30) / 60 * HOUR);   // beim fruehesten Termin beginnen, spaetestens um sieben
}
function openEvent(ev, back, calendars, allowed, moved) {   // ein Termin: ansehen, zuordnen, aendern und im Kalender speichern; moved: per Ziehen verschoben, noch nicht gespeichert
  const writable = (calendars || []).find((k) => k.id === ev.kalender_id), could = ev.aenderbar && (!writable || writable.schreibbar), can = could && allowed;
  const why = ev.serie ? "Das ist ein Termin einer Serie. Serientermine änderst du im Kalender selbst; BrainManager übernimmt die Änderung beim nächsten Abgleich."
    : !ev.kalender_id ? "Dieser Termin ist noch nicht mit einem Kalender abgeglichen." : !could ? "Dieser Kalender ist nur lesbar." : "Termine im Kalender zu ändern ist ausgeschaltet.";
  const remove = async (e) => { const b = e.currentTarget; if (b.dataset.sure !== "1") { b.dataset.sure = "1"; b.textContent = "Wirklich im Kalender löschen?"; return; } b.disabled = true;
    try { const out = await api(`/api/kalender/termine/${ev.id}`, { method: "DELETE" }); closeSheet();
      toast(`Im Kalender „${ev.kalender}“ gelöscht.` + (out.lokal === "entfallen" ? " Kommentare und Zuordnungen bleiben am Termin; er steht jetzt als entfallen." : "")); if (back) back(); }
    catch (error) { toast(error.message); b.disabled = false; if (/neu geladen/.test(error.message)) { closeSheet(); if (back) back(); } } };
  const title = el("input", { "aria-label": "Titel" }), whole = el("input", { type: "checkbox", id: "ev-ganz" }), place = el("input", { "aria-label": "Ort" }), text = el("textarea", { rows: 3, "aria-label": "Beschreibung" });
  const from = el("input", { "aria-label": "Beginn" }), to = el("input", { "aria-label": "Ende" });
  title.value = ev.titel; whole.checked = ev.ganztaegig; place.value = ev.ort; text.value = ev.beschreibung;
  const plusHour = (stamp) => { const d = new Date(stamp); d.setHours(d.getHours() + 1); return `${dayIso(d)}T${String(d.getHours()).padStart(2, "0")}:${String(d.getMinutes()).padStart(2, "0")}`; };
  const fields = () => { const day = whole.checked; from.type = to.type = day ? "date" : "datetime-local";
    from.value = day ? ev.beginn.slice(0, 10) : ev.ganztaegig ? ev.beginn + "T09:00" : ev.beginn; to.value = day ? (ev.ende || ev.beginn).slice(0, 10) : ev.ganztaegig ? ev.beginn + "T10:00" : ev.ende || plusHour(ev.beginn); };
  whole.addEventListener("change", fields); fields();
  from.addEventListener("change", () => { if (!whole.checked && from.value && to.value && to.value <= from.value) to.value = plusHour(from.value); if (whole.checked && from.value && to.value < from.value) to.value = from.value; });
  const save = async (e) => { if (!title.value.trim()) return title.focus(); if (!from.value) return from.focus(); e.target.disabled = true;
    try { const out = await post(`/api/kalender/termine/${ev.id}`, { titel: title.value, ganztaegig: whole.checked, beginn: from.value, ende: to.value, ort: place.value, beschreibung: text.value });
      closeSheet(); toast(`Im Kalender „${out.kalender}“ gespeichert.`); if (back) back(); }
    catch (error) { toast(error.message); e.target.disabled = false; if (/neu geladen|nicht mehr/.test(error.message)) { closeSheet(); if (back) back(); } } };
  const marks = [(ev.vorgaenge || []).length && "Vorgang: " + ev.vorgaenge.join(", "), (ev.vertraege || []).length && "Vertrag: " + ev.vertraege.join(", "), ev.eintraege && plural(ev.eintraege, "Eintrag hängt daran", "Einträge hängen daran"), ev.kommentare && plural(ev.kommentare, "Kommentar", "Kommentare")].filter(Boolean);
  openSheet(ev.titel || "Termin", () => [
    el("p", { class: "note", style: "padding:0;margin:0;display:flex;flex-wrap:wrap;gap:6px 10px;align-items:center" }, kindMark("termin"), document.createTextNode([evWhen(ev), ev.ort, ev.kalender].filter(Boolean).join(" · ")), addrChip(ev.adresse)),
    marks.length ? el("p", { class: "note", style: "padding:0;margin:0;color:var(--termin);font-weight:600", text: marks.join(" · ") }) : null,
    moved ? el("p", { class: "note", style: "padding:0;margin:0;color:var(--warn);font-weight:650", text: "Verschoben, aber noch nicht gespeichert. Prüfe Beginn und Ende und speichere, oder schließe das Blatt, um nichts zu ändern." }) : null,
    el("div", {}, link("Zuordnen und kommentieren", () => openArtifact(ev.adresse, back)), document.createTextNode(" · "), kiLink(ev.adresse, ev.titel, "Termin")),
    can ? el("div", { class: "ev-form" }, el("label", {}, document.createTextNode("Titel"), title),
        el("label", { class: "check", for: "ev-ganz" }, whole, document.createTextNode("Ganztägig")),
        el("div", { class: "two" }, el("label", {}, document.createTextNode("Beginn"), from), el("label", {}, document.createTextNode("Ende"), to)),
        el("label", {}, document.createTextNode("Ort"), place), el("label", {}, document.createTextNode("Beschreibung"), text))
      : el("div", { style: "display:grid;gap:8px" }, ev.beschreibung ? el("p", { style: "margin:0;white-space:pre-wrap", text: ev.beschreibung }) : null,
          el("p", { class: "note", style: "padding:0;margin:0" }, document.createTextNode(why + " "), could && !allowed ? link("In den Einstellungen einschalten", () => tab("settings")) : null)),
    can ? el("div", { class: "sheet-acts draft-acts" }, el("button", { class: "primary", text: "Im Kalender speichern", onclick: save }), moved ? null : el("button", { class: "danger", text: "Termin löschen", onclick: remove })) : null,
    can ? el("p", { class: "talk-help", text: `Speichern ändert den Termin im Kalender „${ev.kalender}“, also auch auf deinen anderen Geräten. Erinnerungen und Teilnehmer bleiben, wie sie sind. Wurde der Termin dort inzwischen geändert, wird nichts überschrieben.` }) : null]);
}
async function newEventFrom(t) {   // ein Termin, den die KI im Chat vorgeschlagen hat: das Formular, vorausgefuellt
  let data; try { data = await api(`/api/kalender?von=${t.datum}&bis=${t.datum}`); } catch (error) { return toast(error.message); }
  const st = data.stand, writable = st.kalender.filter((k) => k.schreibbar);
  if (!st.verbunden || !writable.length || !st.aendern_erlaubt) return toast(!st.verbunden ? "Kein Kalender verbunden." : !writable.length ? "Kein beschreibbarer Kalender verbunden."
    : "Termine anzulegen ist ausgeschaltet. Unter Einstellungen, Abschnitt Kalender, lässt es sich einschalten.");
  newEvent(t.uhrzeit ? `${t.datum}T${t.uhrzeit}` : t.datum, !t.uhrzeit, writable, null, { titel: t.titel, beschreibung: t.notiz });
}
function newEvent(start, allDay, writable, back, prefill) {   // einen Termin anlegen: Kalender waehlen, Zeit, Wiederholung
  const pick = el("select", { "aria-label": "Kalender" }, ...writable.map((k) => el("option", { value: k.id, text: k.name })));
  try { const last = remember("bm-kalender-neu"); if (writable.some((k) => k.id === last)) pick.value = last; } catch {}
  const title = el("input", { "aria-label": "Titel", placeholder: "z. B. Zahnarzt" }), whole = el("input", { type: "checkbox", id: "new-ganz" }), place = el("input", { "aria-label": "Ort" }), text = el("textarea", { rows: 2, "aria-label": "Beschreibung" });
  const from = el("input", { "aria-label": "Beginn" }), to = el("input", { "aria-label": "Ende" }), until = el("input", { type: "date", "aria-label": "Wiederholen bis" });
  const repeat = el("select", { "aria-label": "Wiederholung" }, ...[["", "Keine Wiederholung"], ["taeglich", "Täglich"], ["woechentlich", "Wöchentlich"], ["monatlich", "Monatlich"], ["jaehrlich", "Jährlich"]].map(([value, label]) => el("option", { value, text: label })));
  const untilRow = el("label", { hidden: "" }, document.createTextNode("Wiederholen bis (leer: ohne Ende)"), until);
  repeat.addEventListener("change", () => { untilRow.hidden = !repeat.value; });
  if (prefill) { title.value = prefill.titel || ""; text.value = prefill.beschreibung || ""; }
  const plusHour = (stamp) => { const d = new Date(stamp); d.setHours(d.getHours() + 1); return `${dayIso(d)}T${String(d.getHours()).padStart(2, "0")}:${String(d.getMinutes()).padStart(2, "0")}`; };
  whole.checked = !!allDay; let base = allDay ? start + "T09:00" : start;
  const fields = () => { const day = whole.checked; from.type = to.type = day ? "date" : "datetime-local"; from.value = day ? base.slice(0, 10) : base; to.value = day ? base.slice(0, 10) : plusHour(base); };
  whole.addEventListener("change", () => { if (from.value) base = whole.checked ? from.value + "T09:00" : (from.value.length === 10 ? from.value + "T09:00" : from.value); fields(); }); fields();
  from.addEventListener("change", () => { if (!whole.checked && from.value && to.value <= from.value) to.value = plusHour(from.value); if (whole.checked && from.value && to.value < from.value) to.value = from.value; });
  const save = async (e) => { if (!title.value.trim()) return title.focus(); if (!from.value) return from.focus(); e.target.disabled = true;
    try { await post("/api/kalender/termine", { kalender: pick.value, titel: title.value, ganztaegig: whole.checked, beginn: from.value, ende: to.value, ort: place.value, beschreibung: text.value, wiederholung: repeat.value, bis: repeat.value ? until.value : "" });
      remember("bm-kalender-neu", pick.value); closeSheet(); toast(`Im Kalender „${writable.find((k) => k.id === pick.value).name}“ angelegt` + (repeat.value ? ", mit allen Wiederholungen." : ".")); if (back) back(); }
    catch (error) { toast(error.message); e.target.disabled = false; } };
  openSheet("Neuer Termin", () => [
    el("div", { class: "ev-form" }, writable.length > 1 ? el("label", {}, document.createTextNode("Kalender"), pick) : null, el("label", {}, document.createTextNode("Titel"), title),
      el("label", { class: "check", for: "new-ganz" }, whole, document.createTextNode("Ganztägig")),
      el("div", { class: "two" }, el("label", {}, document.createTextNode("Beginn"), from), el("label", {}, document.createTextNode("Ende"), to)),
      el("label", {}, document.createTextNode("Wiederholung"), repeat), untilRow,
      el("label", {}, document.createTextNode("Ort"), place), el("label", {}, document.createTextNode("Beschreibung"), text)),
    el("div", { class: "sheet-acts draft-acts" }, el("button", { class: "primary", text: "Im Kalender anlegen", onclick: save })),
    el("p", { class: "talk-help", text: `Der Termin entsteht im Kalender „${writable.length === 1 ? writable[0].name : "den du oben wählst"}“, also auch auf deinen anderen Geräten. Einen wiederkehrenden Termin änderst oder löschst du danach im Kalender selbst.` })]);
  setTimeout(() => title.focus(), 30);
}
