// ---- Graph: wie alles zusammenhaengt. Uebersicht der Sammelpunkte oder das Umfeld eines Knotens. ----
const G_KINDS = [["vorgang", "Vorgänge"], ["vertrag", "Verträge"], ["termin", "Termine"], ["brief", "Briefe"], ["mail", "Mails"], ["aufgabe", "Aufgaben"], ["wissen", "Wissen"], ["notiz", "Notizen"], ["zahlung", "Zahlungen"], ["splitwise", "Splitwise-Karten"], ["absender", "Absender"], ["steuer", "Steuerjahre"], ["schlagwort", "Schlagworte"]];
const G_COLOR = { brief: "--todo", mail: "--email", eintrag: "--email", aufgabe: "--ablegen", termin: "--termin", wissen: "--todo", notiz: "--ablegen", zahlung: "--steuer", splitwise: "--todo", vorgang: "--termin", vertrag: "--steuer", absender: "--muted", steuer: "--warn", schlagwort: "--reject" };
const G_HUB = ["vorgang", "vertrag", "absender", "steuer", "schlagwort"];
const graphView = { weg: null, mitte: "", tiefe: 1, arten: new Set(G_KINDS.map(([k]) => k).filter((k) => k !== "schlagwort")), tage: "", massenmails: false, vermutet: true, spur: [] };
function openGraphAt(id) { graphView.weg = null; if (graphView.mitte !== id) graphView.spur.push(graphView.mitte); graphView.mitte = id || ""; if (current() !== "graph") tab("graph"); else showGraph(); }
const sv = (tag, attrs, ...kids) => { const node = document.createElementNS("http://www.w3.org/2000/svg", tag); for (const [k, v] of Object.entries(attrs || {})) node.setAttribute(k, v); node.append(...kids.filter(Boolean)); return node; };
let graphRun = null;   // die laufende Anordnung; eine neue Ansicht haelt die alte an
async function showGraph() {
  viewKey = "graph"; if (graphRun) graphRun.stop();
  const v = graphView, stage = el("div", { class: "graph-stage" }), info = el("div", { class: "graph-info" }), hits = el("div", { class: "graph-hits", hidden: "" });
  const go = (id) => openGraphAt(id), again = () => showGraph();
  // Werkzeuge
  const search = el("input", { type: "search", placeholder: "Knoten suchen: Absender, Vertrag, Brief, Schlagwort …", "aria-label": "Im Graphen suchen", enterkeyhint: "search" });
  let timer; search.addEventListener("input", () => { clearTimeout(timer); const q = search.value.trim(); if (q.length < 2) { hits.hidden = true; return; }
    timer = setTimeout(async () => { let found; try { found = (await api("/api/graph/suche?q=" + encodeURIComponent(q) + (v.massenmails ? "&massenmails=true" : ""))).treffer; } catch { return; }
      if (search.value.trim() !== q) return;
      hits.replaceChildren(...(found.length ? found.slice(0, 10).map((n) => el("button", { onclick: () => { hits.hidden = true; go(n.id); } }, el("b", { text: n.titel }), el("small", { text: [n.art_name, n.info, de(n.datum)].filter(Boolean).join(" · ") })))
        : [el("p", { class: "note", style: "padding:6px 8px;margin:0", text: "Kein Knoten passt." })])); hits.hidden = false; }, 250); });
  search.addEventListener("keydown", (e) => { if (e.key === "Escape") hits.hidden = true; if (e.key === "Enter") hits.querySelector("button")?.click(); });
  const pick = (label, key, options) => { const box = el("select", { "aria-label": label }, ...options.map(([value, text]) => el("option", { value, text }))); box.value = String(v[key]); box.addEventListener("change", () => { v[key] = key === "tiefe" ? Number(box.value) : box.value; again(); }); return box; };
  const days = pick("Zeitraum der Einträge", "tage", [["", "Jeder Zeitraum"], ["90", "Letzte 3 Monate"], ["365", "Letzte 12 Monate"], ["1095", "Letzte 3 Jahre"]]);
  const depth = v.mitte && !v.weg ? pick("Wie weit um die Mitte", "tiefe", [["1", "Ein Schritt"], ["2", "Zwei Schritte"]]) : null;
  const flag = (label, key, mark) => el("button", { "aria-pressed": String(v[key]), onclick: () => { v[key] = !v[key]; again(); } }, mark, document.createTextNode(label));
  const kinds = el("div", { class: "graph-kinds", role: "group", "aria-label": "Was der Graph zeigt" }, ...G_KINDS.filter(([k]) => v.mitte || v.weg || G_HUB.includes(k)).map(([k, label]) => { const dot = el("i", { class: k === "absender" ? "ring" : "" }); dot.style.setProperty("--kc", `var(${G_COLOR[k]})`);
      return el("button", { "aria-pressed": String(v.arten.has(k)), onclick: () => { if (v.arten.has(k)) v.arten.delete(k); else v.arten.add(k); again(); } }, dot, document.createTextNode(label)); }),
    flag("Vorschläge der KI", "vermutet", el("i", { class: "dash" })), flag("Massenmails", "massenmails", null));
  const back = v.weg ? el("div", { class: "back", style: "margin:0;padding:0" }, link("← Zurück", () => { v.weg = null; again(); }), document.createTextNode("  ·  "), link("Zur Übersicht", () => { v.weg = null; v.spur = []; v.mitte = ""; again(); }))
    : v.mitte ? el("div", { class: "back", style: "margin:0;padding:0" }, v.spur.length && v.spur[v.spur.length - 1] ? link("← Zurück", () => { v.mitte = v.spur.pop() || ""; again(); }) : null,
    v.spur.length && v.spur[v.spur.length - 1] ? document.createTextNode("  ·  ") : null, link("Zur Übersicht", () => { v.spur = []; v.mitte = ""; again(); })) : null;
  $("list").replaceChildren(el("div", { class: "view-head" }, el("div", { class: "hello" }, el("h2", { text: "Graph" }),
      el("p", { text: v.weg ? "Der kürzeste Weg zwischen zwei Knoten: worüber sie zusammenhängen. Die Filter oben bestimmen, über welche Arten der Weg führen darf." : v.mitte ? "Das Umfeld eines Knotens. Ein Tipp wählt aus, ein Doppeltipp macht ihn zur Mitte." : "Die Übersicht: woran deine Schreiben hängen. Ein Tipp wählt aus, ein Doppeltipp zeigt das Umfeld." }))),
    el("div", { class: "graph-page" }, back, el("div", { class: "graph-tools" }, search, days, depth, hits), kinds, el("div", { class: "graph-body" }, stage, info)));
  stage.replaceChildren(el("p", { class: "graph-note", text: "Lade …" }));
  // Daten
  const query = new URLSearchParams({ tiefe: String(v.tiefe), vermutet: String(v.vermutet), massenmails: String(v.massenmails) });
  if (v.mitte) query.set("mitte", v.mitte); if (v.tage) query.set("tage", v.tage);
  const wanted = [...v.arten].flatMap((k) => k === "mail" ? ["mail", "eintrag"] : [k]); query.set("arten", (v.mitte ? wanted : wanted.filter((k) => G_HUB.includes(k))).join(",") || "keine");
  if (v.weg) { query.delete("tiefe"); query.delete("mitte"); query.delete("tage"); query.set("von", v.weg.von); query.set("zu", v.weg.zu); query.set("arten", wanted.join(",") || "keine"); }
  let data; try { data = await api((v.weg ? "/api/graph/weg?" : "/api/graph?") + query); } catch (error) { if (viewKey !== "graph") return;
    stage.replaceChildren(el("p", { class: "graph-note", style: "pointer-events:auto" }, document.createTextNode(error.message + " "), v.mitte ? link("Zur Übersicht", () => { v.spur = []; v.mitte = ""; again(); }) : null)); info.replaceChildren(); return; }
  if (viewKey !== "graph") return;
  const nodes = data.knoten.map((n) => ({ ...n, hub: G_HUB.includes(n.art) })), byId = new Map(nodes.map((n) => [n.id, n]));
  const edges = data.kanten.filter((e) => byId.has(e.von) && byId.has(e.zu)).map((e) => ({ ...e, s: byId.get(e.von), t: byId.get(e.zu) }));
  if (v.weg && !nodes.length) { stage.replaceChildren(el("p", { class: "graph-note", text: `Zwischen „${v.weg.vonTitel}“ und „${v.weg.zuTitel}“ gibt es keinen Weg über die gewählten Arten. Schalte oben mehr Arten ein, etwa Absender oder Schlagworte.` })); info.replaceChildren(); return; }
  if (!nodes.length) { stage.replaceChildren(el("p", { class: "graph-note", text: "Hier gibt es noch nichts zu zeigen. Der Graph füllt sich, sobald Briefe und Mails eingelesen und zugeordnet sind." })); info.replaceChildren(); return; }
  // Groesse und Startlage: die Mitte in der Mitte, die Schritte als Ringe; die Uebersicht als Kreis
  const count = (n) => v.mitte ? n.grad : (n.anzahl || 0);
  nodes.forEach((n, i) => { n.r = n.id === data.mitte ? 17 : n.hub ? 9 + Math.min(13, Math.sqrt(count(n)) * 2.2) : 7;
    const ring = n.id === data.mitte ? 0 : (n.tiefe || 1) * 150, angle = i * 2.399963;   // goldener Winkel: gleichmaessig verteilt
    n.x = Math.cos(angle) * ring * (v.mitte ? 1 : 1.5); n.y = Math.sin(angle) * ring * (v.mitte ? 1 : 1.5); n.vx = n.vy = 0; });
  // Beschriftet ist, was Platz hat: am Rechner alle Sammelpunkte (und bei wenigen Knoten alles), am Handy die groessten.
  // Der Rest zeigt seinen Namen, sobald er ausgewaehlt oder Nachbar der Auswahl ist.
  const ranked = [...nodes].sort((a, b) => (b.id === data.mitte) - (a.id === data.mitte) || b.hub - a.hub || count(b) - count(a));
  const labelled = new Set((v.weg ? ranked : wide() ? ranked.filter((n) => n.hub || nodes.length <= 42) : ranked.slice(0, 9)).map((n) => n.id));
  const short = (text, max) => text.length > max ? text.slice(0, max - 1) + "…" : text;
  // Zeichnen
  const view = sv("g"), lines = sv("g"), dots = sv("g"); view.append(lines, dots);
  const svg = sv("svg", { role: "group", "aria-label": `Graph mit ${nodes.length} Knoten und ${edges.length} Verbindungen` }, view);
  for (const e of edges) { e.line = sv("line", { class: "ge" + (e.fest ? "" : " guess") + (e.art === "gemeinsam" ? " shared" : "") });
    if (e.gewicht) e.line.style.strokeWidth = String(Math.min(6, 1 + Math.sqrt(e.gewicht))); lines.append(e.line); }
  for (const n of nodes) {
    const shape = n.art === "termin" ? sv("rect", { class: "shape", x: -n.r, y: -n.r, width: n.r * 2, height: n.r * 2, rx: 2, transform: "rotate(45)" }) : sv("circle", { class: "shape", r: n.r });
    n.g = sv("g", { class: "gn k-" + n.art + (n.art === "absender" ? " ring" : "") + (n.id === data.mitte ? " mid" : "") + (labelled.has(n.id) ? " lab" : ""), tabindex: "0", role: "button",
        "aria-label": `${n.art_name}: ${n.titel}` + (n.info ? ", " + n.info : "") },
      sv("circle", { class: "halo", r: n.r + 5 }), shape, sv("text", { x: n.r + 9, y: 4 }, document.createTextNode(short(n.titel, n.hub ? 30 : 24))),
      !v.mitte && n.anzahl ? sv("text", { class: "more", x: n.r + 9, y: 4, dy: "1.25em" }, document.createTextNode(plural(n.anzahl, "Eintrag", "Einträge"))) : n.mehr && n.id !== data.mitte ? sv("text", { class: "more", x: n.r + 9, y: 4, dy: "1.25em" }, document.createTextNode(`+${n.mehr} weitere`)) : null);
    n.g.style.setProperty("--kc", `var(${G_COLOR[n.art] || "--muted"})`); dots.append(n.g); }
  const zoom = el("div", { class: "graph-zoom" }, el("button", { "aria-label": "Vergrößern", text: "+", onclick: () => scaleBy(1.3) }), el("button", { "aria-label": "Verkleinern", text: "−", onclick: () => scaleBy(1 / 1.3) }), el("button", { text: "Einpassen", onclick: () => fit() }));
  stage.replaceChildren(...[svg, zoom, data.gekuerzt ? el("p", { class: "graph-note", style: "pointer-events:auto" }, document.createTextNode(v.mitte ? `Gekürzt auf die neuesten Einträge (höchstens ${data.grenzen.nachbarn || "beliebig viele"} Nachbarn, ${data.grenzen.knoten || "beliebig viele"} Knoten). ` : `Gezeigt sind die größten Sammelpunkte (höchstens ${data.grenzen.uebersicht} je Art). `),
    link("Grenzen ändern", () => tab("settings"))) : null].filter(Boolean));
  let k = 1, tx = 0, ty = 0, touched = false;
  // verkleinert bleibt die Schrift lesbar: Sie waechst gegen den Massstab
  const place = () => { view.setAttribute("transform", `translate(${tx},${ty}) scale(${k})`); svg.style.setProperty("--gf", (12 / Math.min(1, Math.max(0.45, k))).toFixed(1) + "px"); };
  const paint = () => { for (const n of nodes) n.g.setAttribute("transform", `translate(${n.x.toFixed(1)},${n.y.toFixed(1)})`);
    for (const e of edges) { e.line.setAttribute("x1", e.s.x.toFixed(1)); e.line.setAttribute("y1", e.s.y.toFixed(1)); e.line.setAttribute("x2", e.t.x.toFixed(1)); e.line.setAttribute("y2", e.t.y.toFixed(1)); } };
  const fit = () => { const box = svg.getBoundingClientRect(); if (!box.width) return; let x0 = 1e9, y0 = 1e9, x1 = -1e9, y1 = -1e9;
    for (const n of nodes) { x0 = Math.min(x0, n.x - n.r); y0 = Math.min(y0, n.y - n.r); x1 = Math.max(x1, n.x + n.r + (n.g.classList.contains("lab") ? 150 : 0)); y1 = Math.max(y1, n.y + n.r + 16); }
    k = Math.max(0.45, Math.min(1.6, Math.min((box.width - 40) / Math.max(1, x1 - x0), (box.height - 70) / Math.max(1, y1 - y0)))); tx = box.width / 2 - (x0 + x1) / 2 * k; ty = box.height / 2 + 14 - (y0 + y1) / 2 * k; place(); };
  const scaleBy = (f, cx, cy) => { const box = svg.getBoundingClientRect(); cx = cx ?? box.width / 2; cy = cy ?? box.height / 2; const next = Math.max(0.2, Math.min(4, k * f)); tx = cx - (cx - tx) * next / k; ty = cy - (cy - ty) * next / k; k = next; touched = true; place(); };
  // Anordnen: Knoten stossen sich ab, Verbindungen ziehen zusammen
  let alpha = 1, frame = 0, stopped = false;
  // Jeder Knoten stoesst jeden ab. Ab 450 Knoten nur noch eine wechselnde Stichprobe von 160 je Knoten, entsprechend
  // staerker gewichtet: Sonst waeren es bei 2000 Knoten zwei Millionen Paare je Schritt und der Browser stuende.
  const N = nodes.length, sampled = N > 450, SAMPLE = 160; let round = 0;
  const push = (a, b, i, j, weight, both) => { let dx = b.x - a.x, dy = b.y - a.y, d2 = dx * dx + dy * dy;
    if (d2 < 1) { dx = (i % 7) - 3 || 1; dy = (j % 5) - 2 || 1; }
    dx *= 0.6; d2 = dx * dx + dy * dy;   // waagrecht zaehlt der Abstand weniger: Die Knoten ruecken dort weiter auseinander, wo die Beschriftung steht
    const f = Math.min(6, 2400 * alpha / d2) * weight, d = Math.sqrt(d2); dx = dx / d * f; dy = dy / d * f; a.vx -= dx; a.vy -= dy; if (both) { b.vx += dx; b.vy += dy; } };
  const step = () => { round++;
    if (!sampled) { for (let i = 0; i < N; i++) for (let j = i + 1; j < N; j++) push(nodes[i], nodes[j], i, j, 1, true); }
    else for (let i = 0; i < N; i++) for (let s = 0; s < SAMPLE; s++) { const j = (i + 1 + ((s * 7919 + round * 104729 + i * 31) % (N - 1))) % N; push(nodes[i], nodes[j], i, j, (N - 1) / SAMPLE, false); }
    for (const e of edges) { const dx = e.t.x - e.s.x, dy = e.t.y - e.s.y, d = Math.sqrt(dx * dx + dy * dy) || 1, want = (e.art === "gemeinsam" ? 120 : 78) + e.s.r + e.t.r, f = (d - want) * (e.art === "gemeinsam" ? 0.02 * Math.min(3, Math.sqrt(e.gewicht || 1)) : 0.05) * alpha;
      e.s.vx += dx / d * f; e.s.vy += dy / d * f; e.t.vx -= dx / d * f; e.t.vy -= dy / d * f; }
    for (const n of nodes) { n.vx -= n.x * 0.006 * alpha; n.vy -= n.y * 0.006 * alpha; if (n.pin) { n.vx = n.vy = 0; continue; } n.vx *= 0.8; n.vy *= 0.8; n.x += n.vx; n.y += n.vy; }
    alpha *= 0.985; };
  const still = matchMedia("(prefers-reduced-motion: reduce)").matches;
  const tick = () => { if (stopped) return; step(); if (N <= 900) step(); paint(); if (!touched && alpha > 0.12) fit(); if (alpha > 0.03) frame = requestAnimationFrame(tick); };
  const heat = (to) => { alpha = Math.max(alpha, to); if (!stopped && alpha > 0.03) { cancelAnimationFrame(frame); frame = requestAnimationFrame(tick); } };
  graphRun = { stop: () => { stopped = true; cancelAnimationFrame(frame); } };
  if (still) { for (let i = 0; i < (N > 900 ? 120 : 320); i++) step(); paint(); fit(); } else { for (let i = 0; i < (N > 900 ? 10 : 40); i++) step(); paint(); fit(); frame = requestAnimationFrame(tick); }
  // Auswahl und rechte Spalte
  const near = (n) => edges.filter((e) => e.s === n || e.t === n).map((e) => ({ e, o: e.s === n ? e.t : e.s }));
  const open = (n) => { if (n.art === "vorgang") { tab("threads", true); showThread(Number(n.id.split(":")[1])); } else if (n.adresse) openArtifact(n.adresse, again); };
  const pathBox = el("div", { class: "graph-pick", hidden: "" });
  const pathFrom = (n) => { const box = el("input", { type: "search", placeholder: "Wohin? Absender, Vertrag, Brief …", "aria-label": "Ziel des Wegs suchen" }), found = el("div", { class: "graph-near" }); let timer;
    box.addEventListener("input", () => { clearTimeout(timer); const q = box.value.trim(); if (q.length < 2) return found.replaceChildren();
      timer = setTimeout(async () => { let hits; try { hits = (await api("/api/graph/suche?q=" + encodeURIComponent(q) + (v.massenmails ? "&massenmails=true" : ""))).treffer; } catch { return; }
        if (box.value.trim() !== q) return;
        found.replaceChildren(...(hits.filter((h) => h.id !== n.id).slice(0, 8).map((h) => el("button", { onclick: () => { v.weg = { von: n.id, zu: h.id, vonTitel: n.titel, zuTitel: h.titel }; again(); } }, el("b", { text: h.titel }), el("small", { text: [h.art_name, h.info, de(h.datum)].filter(Boolean).join(" · ") }))))
          .concat(hits.length ? [] : [el("p", { class: "note", style: "padding:0;margin:0", text: "Kein Knoten passt." })])); }, 250); });
    pathBox.replaceChildren(el("b", { text: `Weg von „${n.titel}“ zu …` }), box, found); pathBox.hidden = false; box.focus(); };
  const choose = (n) => { pathBox.hidden = true; const around = n ? near(n) : [], lit = new Set(around.map((x) => x.o)); if (n) lit.add(n);
    for (const m of nodes) { m.g.classList.toggle("sel", m === n); m.g.classList.toggle("dim", !!n && !lit.has(m)); m.g.classList.toggle("near", !!n && lit.has(m)); } for (const e of edges) e.line.classList.toggle("on", !!n && (e.s === n || e.t === n));
    if (!n && v.weg) { const steps = [...nodes].sort((a, b) => a.schritt - b.schritt), rows = [];
      steps.forEach((m, i) => { if (i) { const e = edges.find((x) => (x.s === steps[i - 1] && x.t === m) || (x.t === steps[i - 1] && x.s === m));
          rows.push(el("div", { class: "via" + (e && !e.fest ? " guess" : ""), text: e && !e.fest ? "vermutet (Vorschlag der KI)" : "verbunden" })); }
        rows.push(el("button", { onclick: () => choose(m) }, el("b", { text: m.titel }), el("small", { text: [m.art_name, m.info, de(m.datum)].filter(Boolean).join(" · ") }))); });
      return info.replaceChildren(el("h3", { text: plural(data.schritte, "Schritt", "Schritte") }), el("div", { class: "graph-path" }, ...rows)); }
    if (!n) return info.replaceChildren(el("h3", { text: v.mitte ? "Umfeld" : "Übersicht" }),
      el("p", { class: "note", text: `${plural(nodes.length, "Knoten", "Knoten")} und ${plural(edges.length, "Verbindung", "Verbindungen")} gezeigt, von ${data.zahlen.knoten.toLocaleString("de-DE")} Knoten insgesamt. Wähle einen Knoten aus, um zu sehen, womit er verbunden ist.` }),
      el("p", { class: "note", text: "Verschieben: ziehen. Vergrößern: Mausrad oder die Knöpfe. Gestrichelte Linien sind Vorschläge der KI, die du am Knoten bestätigst. Der Graph bleibt auf diesem Rechner." }));
    const guesses = around.filter((x) => !x.e.fest && x.e.aufgabe_id);
    const settle = (x, yes) => async (ev) => { ev.target.disabled = true; const thread = x.e.vorgang || (x.o.art === "vorgang" ? x.o.titel : n.titel);
      try { await post("/api/vorgaenge/zuordnen", yes ? { aufgabe_id: x.e.aufgabe_id, vorgang: thread } : { aufgabe_id: x.e.aufgabe_id, ablehnen: true }); toast(yes ? `Zugeordnet zu „${thread}“.` : "Der Vorschlag ist verworfen."); again(); }
      catch (error) { toast("Das hat nicht geklappt: " + error.message); ev.target.disabled = false; } };
    info.replaceChildren(...[el("h3", { text: n.titel }),
      el("p", { class: "note", style: "display:flex;flex-wrap:wrap;gap:6px 10px;align-items:center" }, document.createTextNode([n.art_name, n.info, de(n.datum), !v.mitte && n.anzahl ? plural(n.anzahl, "Eintrag", "Einträge") : null].filter(Boolean).join(" · ")), addrChip(n.adresse)),
      el("div", { class: "acts" }, n.id !== data.mitte ? el("button", { class: "primary", text: v.mitte ? "In die Mitte" : "Umfeld zeigen", onclick: () => go(n.id) }) : null,
        n.adresse ? el("button", { text: n.art === "vorgang" ? "Vorgang öffnen" : "Zuordnen und kommentieren", onclick: () => open(n) }) : null,
        n.art === "mail" || n.art === "eintrag" ? el("button", { text: "E-Mail ansehen", onclick: () => openEntry(Number(n.id.split(":")[1])) }) : null,
        n.art === "brief" ? el("button", { text: "Brief öffnen", onclick: () => window.open(`http://${location.hostname}:8010/documents/${n.id.split(":")[1]}/details`, "_blank", "noopener") }) : null,
        el("button", { text: "Weg zu …", title: "Den kürzesten Weg von hier zu einem anderen Knoten zeigen", onclick: () => pathFrom(n) })),
      pathBox,
      ...guesses.map((x) => el("div", { class: "graph-guess" }, el("span", {}, document.createTextNode("Vorschlag der KI: "), el("b", { text: x.o.titel }), document.createTextNode(n.art === "vorgang" ? " gehört zu diesem Vorgang." : " ist der passende Vorgang.")),
        el("div", { class: "acts" }, el("button", { class: "primary", text: "Gehört dazu", onclick: settle(x, true) }), el("button", { text: "Gehört nicht dazu", onclick: settle(x, false) })))),
      el("h4", { text: around.length ? `Verbunden mit (${around.length})` : "Hier mit nichts verbunden" }),
      el("div", { class: "graph-near" }, ...around.sort((a, b) => (b.o.hub - a.o.hub) || (b.o.datum || "").localeCompare(a.o.datum || "")).map((x) => el("button", { onclick: () => choose(x.o) }, el("b", { text: x.o.titel }),
        el("small", { text: [x.o.art_name, x.e.art === "gemeinsam" ? plural(x.e.gewicht, "gemeinsamer Eintrag", "gemeinsame Einträge") : null, x.e.fest ? null : "vermutet", x.o.info, de(x.o.datum)].filter(Boolean).join(" · ") })))),
      n.mehr && n.id !== data.mitte ? el("p", { class: "note", text: `${v.mitte ? plural(n.mehr, "weiterer Nachbar ist", "weitere Nachbarn sind") : plural(n.mehr, "Eintrag ist", "Einträge sind")} hier nicht gezeigt. „${v.mitte ? "In die Mitte" : "Umfeld zeigen"}“ holt sie.` }) : null].filter(Boolean)); };
  choose(data.mitte && !v.weg ? byId.get(data.mitte) : null);
  // Bedienen: Flaeche ziehen = verschieben, Knoten ziehen = umsetzen, Tipp = auswaehlen, Doppeltipp = Mitte
  let drag = null, lastTap = { id: "", at: 0 };
  const world = (ev) => { const box = svg.getBoundingClientRect(); return { x: (ev.clientX - box.left - tx) / k, y: (ev.clientY - box.top - ty) / k }; };
  svg.addEventListener("pointerdown", (ev) => { const hit = ev.target.closest(".gn"), n = hit ? nodes.find((m) => m.g === hit) : null;
    drag = { n, x: ev.clientX, y: ev.clientY, tx, ty, moved: false }; svg.setPointerCapture(ev.pointerId); if (!n) svg.classList.add("moving"); });
  svg.addEventListener("pointermove", (ev) => { if (!drag) return; const dx = ev.clientX - drag.x, dy = ev.clientY - drag.y; if (!drag.moved && Math.hypot(dx, dy) < 5) return; drag.moved = true; touched = true;
    if (drag.n) { const p = world(ev); drag.n.pin = true; drag.n.x = p.x; drag.n.y = p.y; if (still || stopped) paint(); else heat(0.3); } else { tx = drag.tx + dx; ty = drag.ty + dy; place(); } });
  const drop = () => { if (!drag) return; const d = drag; drag = null; svg.classList.remove("moving"); if (d.n) d.n.pin = false;
    if (d.moved) return; if (!d.n) return choose(null);
    const now = Date.now(); if (lastTap.id === d.n.id && now - lastTap.at < 450 && d.n.id !== data.mitte) return go(d.n.id); lastTap = { id: d.n.id, at: now }; choose(d.n); };
  svg.addEventListener("pointerup", drop); svg.addEventListener("pointercancel", () => { if (drag && drag.n) drag.n.pin = false; drag = null; svg.classList.remove("moving"); });
  svg.addEventListener("wheel", (ev) => { ev.preventDefault(); const box = svg.getBoundingClientRect(); scaleBy(ev.deltaY < 0 ? 1.12 : 1 / 1.12, ev.clientX - box.left, ev.clientY - box.top); }, { passive: false });
  svg.addEventListener("keydown", (ev) => { const hit = ev.target.closest && ev.target.closest(".gn"); if (!hit || (ev.key !== "Enter" && ev.key !== " ")) return; ev.preventDefault(); const n = nodes.find((m) => m.g === hit); if (ev.shiftKey && n.id !== data.mitte) go(n.id); else choose(n); });
}
function openProblems() {   // was zuletzt schiefging, mit Uhrzeit
  openSheet("Meldungen", () => [problems.length ? null : el("p", { class: "note", style: "padding:0", text: "Keine Meldungen." }),
    ...problems.map((m) => { const d = new Date(m.zeit), item = el("div", { class: "item" }, el("div", {}, el("b", { text: m.text }),
      el("small", { text: [d.toLocaleDateString("de-DE", { day: "2-digit", month: "2-digit" }) + ", " + d.toLocaleTimeString("de-DE", { hour: "2-digit", minute: "2-digit" }) + " Uhr", m.wo, m.mal > 1 ? m.mal + " Mal" : null].filter(Boolean).join(" · ") })));
      item.style.setProperty("--act", "var(--steuer)"); return item; }),
    problems.length ? el("p", { class: "note", style: "padding:0" }, link("Liste leeren", () => { problems = []; try { sessionStorage.removeItem("bm-meldungen"); } catch {} closeSheet(); refreshView(); })) : null]);
}
