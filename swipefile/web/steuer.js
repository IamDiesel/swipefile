// Steuer: alles, was fuer ein Steuerjahr vorgemerkt ist
let taxYear = Number(remember("bm-steuerjahr")) || new Date().getFullYear(), taxFilter = { q: "", art: "", stand: "" };
async function showTax() {   // alles, was fuer ein Steuerjahr vorgemerkt ist: finden, abhaken, mitnehmen
  viewKey = "tax";
  let years, data; loading();
  try { years = await api("/api/steuer"); if (!years.jahre.includes(taxYear)) taxYear = years.jahre[0]; data = await api(`/api/steuer/${taxYear}`); } catch (error) { return toast(error.message); }
  if (viewKey !== "tax") return;
  const year = data.jahr, again = () => showTax();
  const amount = (b) => b.betrag_eur === null ? "Betrag fehlt" : eur(b.betrag_eur);
  const meta = (b) => [de(b.datum), b.absender, b.quelle === "mail" ? (b.anhaenge ? `E-Mail mit ${plural(b.anhaenge, "Anhang", "Anhängen")}` : "E-Mail") : null].filter(Boolean).join(" · ");
  const words = taxFilter.q.toLowerCase().split(/\s+/).filter(Boolean);
  const shown = data.belege.filter((b) => (!taxFilter.art || b.art === taxFilter.art) && (!taxFilter.stand || (taxFilter.stand === "offen") !== b.erledigt)
    && words.every((w) => [b.titel, b.absender, b.hinweis, b.notiz, b.kurzfassung, b.art].join(" ").toLowerCase().includes(w)));
  const list = el("div", { class: "tax-list" });
  const draw = () => list.replaceChildren(...(shown.length ? shown.map((b) => {
    const box = el("input", { type: "checkbox", "aria-label": "In der Erklärung eingetragen", title: "In der Erklärung eingetragen" }); box.checked = b.erledigt;
    box.addEventListener("click", (e) => e.stopPropagation());
    box.addEventListener("change", async () => { try { await post(`/api/steuer/beleg/${b.id}`, { erledigt: box.checked }); again(); } catch (error) { box.checked = !box.checked; toast(error.message); } });
    const item = el("div", { class: "item tax" + (b.erledigt ? " done" : "") }, box, el("div", { class: "tax-main" }, el("b", { text: b.titel }), el("small", { text: meta(b) }),
      b.hinweis || b.notiz ? el("small", { class: "tax-hint", text: [b.hinweis, b.notiz].filter(Boolean).join(" · ") }) : null),
      el("div", { class: "tax-side" }, el("b", { class: b.betrag_eur === null ? "missing" : "", text: amount(b) }), el("small", { text: b.art })));
    item.addEventListener("click", () => openReceipt(b, year, data.arten_alle, again)); return item; })
    : [el("p", { class: "note", text: data.belege.length ? "Kein Beleg passt zu Suche und Filter." : `Für ${year} ist noch nichts vorgemerkt. Vormerken kannst du ein Schreiben auf seiner Karte („Für die Steuer vormerken“) oder nachträglich mit dem Schlagwort „Steuer ${year}“ in der Ablage und in der Suche.` })]));
  draw();
  const search = el("input", { type: "search", placeholder: "In den Belegen suchen", value: taxFilter.q, "aria-label": "In den Belegen suchen" });
  search.addEventListener("input", () => { taxFilter.q = search.value; clearTimeout(search.t); search.t = setTimeout(() => { const at = search.selectionStart; showTax().then(() => { const s = document.querySelector(".tax-tools input[type=search]"); if (s) { s.focus(); s.setSelectionRange(at, at); } }); }, 250); });
  const pick = (key, options, label) => { const node = el("select", { "aria-label": label }, ...options.map(([value, text]) => el("option", { value, text })));
    node.value = taxFilter[key]; node.addEventListener("change", () => { taxFilter[key] = node.value; again(); }); return node; };
  const sums = data.arten.map((a) => { const chip = el("button", { class: "tax-sum", "aria-pressed": String(taxFilter.art === a.art), onclick: () => { taxFilter.art = taxFilter.art === a.art ? "" : a.art; again(); } },
    el("span", { text: `${a.art} (${a.anzahl})` }), el("b", { text: a.ohne_betrag === a.anzahl ? "Betrag fehlt" : eur(a.summe_eur) }), a.ohne_betrag && a.ohne_betrag < a.anzahl ? el("small", { text: `${a.ohne_betrag} ohne Betrag` }) : null); return chip; });
  $("list").replaceChildren(...[el("div", { class: "view-head" }, el("div", { class: "hello" }, el("h2", { text: "Steuer " + year }),
      el("p", { text: data.anzahl ? `${plural(data.anzahl, "Beleg", "Belege")} vorgemerkt, ${data.erledigt} davon in der Erklärung eingetragen.` : "Belege und Hinweise für die Steuererklärung, je Jahr." })),
      el("div", { class: "seg2 tax-years" }, ...years.jahre.slice(0, 5).map((y) => el("button", { "aria-pressed": String(y === year), text: String(y), onclick: () => { taxYear = y; remember("bm-steuerjahr", String(y)); taxFilter = { q: "", art: "", stand: "" }; showTax(); } })))),
    sums.length ? el("div", { class: "tax-sums" }, ...sums) : null,
    data.anzahl ? el("div", { class: "tax-tools" }, search, pick("art", [["", "Alle Belegarten"], ...data.arten.map((a) => [a.art, a.art])], "Belegart"),
      pick("stand", [["", "Alle"], ["offen", "Noch nicht eingetragen"], ["erledigt", "Schon eingetragen"]], "Stand")) : null,
    data.anzahl ? el("div", { class: "plan-links tax-acts" }, link("In einen Ordner exportieren", () => openTaxExport(data)), link("Frag die KI zu diesen Unterlagen", () => { setChatScope("steuer:" + year); openChat(); })) : null,
    list].filter(Boolean));
}
