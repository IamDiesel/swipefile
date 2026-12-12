// Ablage: was ohne Karte abgelegt wurde, nachsehen, verschlagworten, zuordnen
const filedView = { tage: "0", schlagwort: "", frage: "" };
async function openFiled(start) {   // was ohne Karte abgelegt wurde: nachsehen, verschlagworten, doch als Karte holen
  Object.assign(filedView, { schlagwort: "", frage: "" }, start || {});
  const list = el("div", { class: "group-list" }), count = el("p", { class: "note", style: "padding:0;margin:0" });
  const picked = new Set(), bar = el("div", { class: "filed-batch", hidden: "" }); let shownRows = [];
  const batch = async (body, done) => {
    try { const out = await post("/api/ablage/sammel", { aufgabe_ids: [...picked], ...body }); picked.clear();
      toast(done(out), out.aenderung_id ? async () => { await post(`/api/aenderungen/${out.aenderung_id}/zuruecknehmen`, {}); toast("Zurückgenommen"); fill(); loadTags(); } : null);
      if (body.als_karte) load(); if (body.vorgang) loadThreadNames(); await loadTags(); fill(); }
    catch (error) { toast("Das hat nicht geklappt: " + error.message); } };
  const showBar = () => { bar.hidden = !picked.size; if (!picked.size) return;
    const tagIn = el("input", { list: "schlagworte-alle", placeholder: "Schlagwort", "aria-label": "Schlagwort für die Auswahl" }), threadIn = el("input", { list: "vorgaenge", placeholder: "Vorgang", "aria-label": "Vorgang für die Auswahl" });
    const n = picked.size;
    bar.replaceChildren(el("b", { text: `${n} ausgewählt` }),
      el("div", { class: "row" }, tagIn, el("button", { text: "Schlagwort setzen", onclick: () => tagIn.value.trim() ? batch({ schlagwort: tagIn.value }, (out) => `Schlagwort „${tagIn.value.trim()}“ an ${out.geaendert} Schreiben gesetzt`) : tagIn.focus() })),
      el("div", { class: "row" }, threadIn, el("button", { text: "Zuordnen", onclick: () => threadIn.value.trim() ? batch({ vorgang: threadIn.value }, (out) => `${out.geaendert} Schreiben „${threadIn.value.trim()}“ zugeordnet`) : threadIn.focus() })),
      el("div", { class: "plan-links" }, link("Vertrag oder Termin …", () => { const chosen = shownRows.filter((row) => picked.has(row.aufgabe_id));
          pickTarget(chosen.map((row) => row.adresse), plural(chosen.length, "Schreiben", "Schreiben"), () => { picked.clear(); openFiled(filedView); }, { nur: ["vertrag", "termin"] }); }),
        link("Als Karten in den Eingang", () => batch({ als_karte: true }, (out) => `${plural(out.karten, "Karte liegt", "Karten liegen")} jetzt im Eingang`)),
        link("Auswahl aufheben", () => { picked.clear(); list.querySelectorAll("input.pick").forEach((box) => { box.checked = false; }); showBar(); }))); };
  const days = el("select", { "aria-label": "Zeitraum" }, ...[["0", "Heute"], ["7", "Letzte 7 Tage"], ["30", "Letzte 30 Tage"], ["", "Alles"]].map(([value, text]) => el("option", { value, text })));
  const tag = el("select", { "aria-label": "Schlagwort" }, el("option", { value: "", text: "Alle Schlagworte" }));
  const words = el("input", { type: "search", placeholder: "Titel oder Absender", "aria-label": "Ablage durchsuchen", enterkeyhint: "search" });
  days.value = filedView.tage; words.value = filedView.frage;
  const fill = async () => {
    Object.assign(filedView, { tage: days.value, schlagwort: tag.value, frage: words.value.trim() });
    const query = new URLSearchParams({ anzahl: "200" }); if (filedView.tage !== "") query.set("tage", filedView.tage);
    if (filedView.schlagwort) query.set("schlagwort", filedView.schlagwort); if (filedView.frage) query.set("frage", filedView.frage);
    let rows; try { rows = (await api("/api/ablage?" + query)).eintraege; } catch (error) { return toast(error.message); }
    shownRows = rows;
    count.textContent = rows.length ? `${rows.length === 200 ? "Die neuesten 200" : rows.length} Schreiben ohne Aufgabe: von der App ohne Karte abgelegt oder von dir nach links gewischt. Sie bleiben im Archiv und in der Suche.` : "Hier ist nichts abgelegt.";
    for (const id of [...picked]) if (!rows.some((row) => row.aufgabe_id === id)) picked.delete(id);
    const pickAll = rows.length > 1 ? el("p", { class: "note", style: "padding:0;margin:0" }, link(picked.size === rows.length ? "Keine auswählen" : `Alle ${rows.length} auswählen`, () => { const all = picked.size !== rows.length; picked.clear(); if (all) rows.forEach((row) => picked.add(row.aufgabe_id)); fill(); })) : null;
    list.replaceChildren(...[pickAll, ...rows.map((row) => { const pick = el("input", { type: "checkbox", class: "pick", "aria-label": "Auswählen: " + row.titel }); pick.checked = picked.has(row.aufgabe_id);
      pick.addEventListener("change", () => { if (pick.checked) picked.add(row.aufgabe_id); else picked.delete(row.aufgabe_id); showBar(); });
      const item = el("div", { class: "item filed" },
        el("label", { class: "pick-row" }, pick, el("b", { text: row.titel })),
        el("small", { class: "meta" }, kindMark(row.quelle), document.createTextNode(" " + [de(row.datum), row.absender].filter(Boolean).join(" · "))),
        row.von_dir ? el("small", { text: "Von dir nur abgelegt." }) : null,
        row.vermutung ? el("small", { class: "unsure", text: `Die KI vermutete „${row.vermutung}“, fand im Schreiben aber keinen Satz, der das verlangt.${row.hinweis ? " " + row.hinweis + "." : ""}` }) : null,
        tagRow(row, row.aufgabe_id, loadTags),
        (row.ziele || []).length ? el("div", { class: "tags" }, ...row.ziele.map((g) => el("span", { class: "tag", text: g.art_name + ": " + g.titel }))) : null,
        el("div", { class: "filed-links" }, row.eintrag_id ? sourceLink("eintrag", row.eintrag_id, () => openFiled(filedView), "E-Mail ansehen") : row.dokument_id ? sourceLink("dokument", row.dokument_id, null, "Brief öffnen") : null,
          link("Zuordnen und kommentieren", () => openArtifact(row.adresse, () => openFiled(filedView))), kiLink(row.adresse),
          link("Doch als Karte", async () => { const out = await post(`/api/aufgaben/${row.aufgabe_id}/als-karte`, {}); item.remove(); toast("Liegt jetzt als Karte im Eingang"); load(); if (out.regel_frage) askRule(out.regel_frage, $("sheet-body")); })));
      return item; })].filter(Boolean));
    showBar();
  };
  const loadTags = async () => { try { const all = await api("/api/schlagworte"); tag.replaceChildren(el("option", { value: "", text: "Alle Schlagworte" }), ...all.map((t) => el("option", { value: t.name, text: `${t.name} (${t.anzahl})` }))); tag.value = filedView.schlagwort;
    $("schlagworte-alle").replaceChildren(...all.map((t) => el("option", { value: t.name }))); } catch {} };
  days.addEventListener("change", fill); tag.addEventListener("change", fill);
  let timer; words.addEventListener("input", () => { clearTimeout(timer); timer = setTimeout(fill, 300); });
  openSheet("Ohne Karte abgelegt", () => [el("div", { class: "filed-tools" }, days, tag, words), count, bar, list]);
  $("sheet").classList.add("wide-sheet");
  await loadTags(); fill();
}
