from datetime import date

from brainmanager.core import vertragsabgleich as va

TODAY = date(2026, 12, 1)


def test_numbers_providers_and_branches():
    assert va.number_norm("P 89 175 186-4") == "891751864" and va.number_norm("7849761.0") == "7849761"
    assert va.number_norm("L 222005004817") == "222005004817" and va.number_norm("9440") == ""
    assert va.number_norm("DE96ZZZ00000022103") == "" and va.number_norm("DE02 5001 0517 0137 0750 30") == ""   # Gläubiger-ID, IBAN
    assert va.same_number("25897376", "897376") and not va.same_number("553488769", "598297123") and not va.same_number("", "")
    assert va.provider_core("NÜRNBERGER Versicherung Lebensversicherung AG") == "nürnberger"
    assert va.provider_core("WGV Württembergische Gemeinde-Versicherung a.G.") == "wgv" == va.provider_core("WGV-Versicherung AG")
    assert va.same_provider(va.provider_core("Debek versichern und Bausparen"), va.provider_core("Debeka Krankenversicherungsverein a. G."))
    assert va.same_provider(va.provider_core("Continentaler"), va.provider_core("Continentale Lebensversicherung AG"))
    assert not va.same_provider("ergo", "wgv") and not va.same_provider("", "wgv")
    assert va.sparte_of("Fondsgebundene Rentenversicherung mit Pflegeoption") == "rente"
    assert va.sparte_of("Berufsunfähigkeits-Versicherung") == "bu" and va.sparte_of("Privathaftpflichtversicherung Single") == "haftpflicht"
    assert va.sparte_of("Stromvertrag") == "energie" and va.sparte_of("Irgendwas") == ""


def test_kind_of_letter_comes_from_the_title():
    assert va.belegart_of("Standmitteilung WWK Premium FörderRente", "Versicherung") == "standmitteilung"
    assert va.belegart_of("Beitragsanpassung BasisRente Invest", "Nachtrag zum Versicherungsschein") == "beitragsanpassung"
    assert va.belegart_of("Versicherungsschein Berufsunfähigkeits-Versicherung", "") == "vertrag"
    assert va.belegart_of("Antrag auf Abschluss ERGO BU", "Vertragsantrag") == "antrag"
    assert va.belegart_of("Verbraucherinformationen Haftpflichtversicherung", "") == "angebot"
    assert va.belegart_of("Nachtrag zum Versicherungsschein Berufsunfähigkeit", "") == "nachtrag"
    assert va.belegart_of("Schreiben", "", "rechnung") == "rechnung" and va.belegart_of("Schreiben", "", "quatsch") == "sonstiges"


def test_names_never_are_persons_or_filler():
    text = "Versicherungsnehmer: Max Mustermann, Musterweg 1"
    assert va.clean_name("Max Mustermann", text) == ""
    assert va.clean_name("Erika Beispiel", "", owners=("Erika Beispiel",)) == ""
    assert va.clean_name("Antrag BasisRente Invest Tarif BRI") == "BasisRente Invest Tarif BRI"
    assert va.clean_name("Versicherungsschein") == "" and va.clean_name("Versicherung") == ""
    assert va.clean_name("BasisRente Invest", text) == "BasisRente Invest"


def test_amounts_are_checked_against_the_letter():
    statement = "Ihr Vertragsguthaben zum 31.12.2025 beträgt 8.664,09 EUR. Der monatliche Beitrag von 100,00 EUR wird am 1. abgebucht."
    assert va.classify_amount(8664.09, statement) == "guthaben" and va.classify_amount(100.0, statement) == "beitrag"
    assert va.classify_amount(40800.0, statement) is None                       # steht gar nicht drin
    assert va.classify_amount(40800.0, "Versicherungssumme im Todesfall 40.800,00 EUR") == "anderes"
    assert va.classify_amount(103.42, "Neuer Beitrag ab 01.09.2024: 103,42 EUR monatlich") == "beitrag"
    assert va.classify_amount(1217.0, "Summe der gezahlten Beiträge im Jahr 2024: 1.217,00 EUR") == "anderes"
    assert va.classify_amount(57.1, "Bitte überweisen Sie 57,10 EUR.") == "unklar"
    assert va.interval_near(377.97, "Jahresbeitrag ab 01.07.2026: 377,97 EUR", "monatlich") == "jaehrlich"
    assert va.interval_near(22.42, "Betrag 22,42 EUR", "monatlich") == ""            # die KI hat geraten
    assert va.interval_near(22.42, "Zahlweise monatlich. Betrag 22,42 EUR", "") == "monatlich"


def observation(text, raw, **meta):
    base = {"ist_vertrag": True, "name": "", "anbieter": "", "belegart": "", "sparte": "", "vertragsnummer": "", "beitrag_eur": 0,
            "turnus": "", "guthaben_eur": 0, "laufzeit_ende": "", "datum": "", "aenderung": "", "kontakt": ""}
    return va.clean_observation({**base, **raw}, text, today=TODAY, **meta)


def test_observation_moves_a_balance_out_of_the_premium():
    text = "Standmitteilung. Versicherungsnehmer: Max Mustermann. Vertragsguthaben 3.788,00 EUR. Versicherungsschein-Nr. L 222005004817"
    obs = observation(text, {"name": "Max Mustermann", "anbieter": "x", "beitrag_eur": 3788.0, "turnus": "monatlich", "vertragsnummer": "L 222005004817"},
                      title="Standmitteilung Fondsgebundene Rentenversicherung mit Pflegeoption", provider="NÜRNBERGER Versicherung AG", year_hint=2023)
    assert obs["belegart"] == "standmitteilung" and obs["betrag_eur"] is None and obs["guthaben_eur"] == 3788.0 and obs["turnus"] == ""
    assert obs["name"] == "" and obs["sparte"] == "rente" and obs["nummer_norm"] == "222005004817"
    assert obs["datum"] == date(2023, 1, 1) and obs["datum_geschaetzt"]
    assert observation("irgendwas", {"ist_vertrag": False}) is None
    # ein Betrag, der nicht im Schreiben steht, oder ein unmoeglich hoher Monatsbeitrag wird verworfen
    assert observation("Beitrag monatlich 40.800,00 EUR", {"name": "Privatrente", "anbieter": "N", "beitrag_eur": 40800.0, "turnus": "monatlich"},
                       title="Versicherungsschein Privatrente")["betrag_eur"] is None
    assert observation("nichts", {"name": "Privatrente", "anbieter": "N", "beitrag_eur": 99.0}, title="Versicherungsschein")["betrag_eur"] is None
    future = observation("Beitrag 10,00 EUR", {"name": "Abo", "anbieter": "N", "datum": "2090-01-01"}, title="Rechnung")
    assert future["datum"] is None


def obs(ident, kind, provider, name, number="", premium=None, interval="", day=None, balance=None, change=""):
    return {"id": ident, "ref": ident, "art": "dokument", "vertrag_id": None, "belegart": kind, "anbieter": provider, "name": name,
            "sparte": va.sparte_of(name), "nummer": number, "nummer_norm": va.number_norm(number), "betrag_eur": premium, "turnus": interval,
            "guthaben_eur": balance, "datum": day, "datum_geschaetzt": False, "laufzeit_ende": None, "frist_wert": None,
            "frist_einheit": "monate", "verlaengerung_monate": None, "kontakt": "", "aenderung": change, "titel": f"Dokument {ident}"}


CONTI = "Continentale Lebensversicherung AG"


def letters():
    return [
        obs(1, "angebot", "Continentaler", "Versicherung BasisRente", "", 100.0, "monatlich", date(2022, 11, 16)),
        obs(2, "antrag", CONTI, "BasisRente Invest Tarif BRI", "283333175", 100.0, "monatlich", date(2022, 12, 1)),
        obs(3, "vertrag", CONTI, "BasisRente Invest", "553488769", 100.0, "monatlich", date(2023, 8, 9)),
        obs(4, "vertrag", CONTI, "fondsgebundene Rentenversicherung", "553488769", 100.0, "monatlich", date(2023, 8, 9)),
        obs(5, "beitragsanpassung", CONTI, "BasisRente Invest", "553488769", 103.42, "monatlich", date(2024, 8, 7), change="Dynamik zum 01.09.2024"),
        obs(6, "standmitteilung", CONTI, "Continentale BasisRente Invest", "553488769", None, "", date(2025, 1, 1), balance=2290.33),
        obs(7, "beitragsanpassung", CONTI, "Fondsgebundene Rentenversicherung", "553488769", 115.75, "monatlich", date(2026, 8, 7)),
        obs(8, "vertrag", CONTI, "Berufsunfähigkeits-Versicherung", "598297123", 52.35, "", date(2017, 8, 9)),
        obs(9, "nachtrag", CONTI, "Berufsunfähigkeits-Versicherung", "598297123", 55.54, "monatlich", date(2019, 7, 8)),
        obs(10, "antrag", "ERGO Vorsorge Lebensversicherung AG", "ERGO BU", "282991687", 94.98, "monatlich", date(2022, 11, 12)),
        obs(11, "angebot", "tecis Finanzdienstleistungen AG", "Privathaftpflichtversicherung", "", 63.65, "jaehrlich", date(2022, 11, 12)),
        obs(12, "rechnung", "WGV-Versicherung AG", "Privathaftpflichtversicherung Single", "P 89 175 186-4", 57.10, "jaehrlich", date(2021, 10, 30)),
        obs(13, "rechnung", "WGV-Versicherung AG", "Privathaftpflichtversicherung", "P 89 175 186-4", 57.10, "jaehrlich", date(2020, 10, 24)),
        obs(14, "rechnung", "WGV Württembergische Gemeinde-Versicherung", "Kraftfahrtversicherung", "V 90 048 338/765", 880.74, "jaehrlich", date(2023, 10, 28)),
        obs(15, "standmitteilung", "WWK Lebensversicherung a. G.", "Premium FörderRente protect", "25 897 376", None, "", date(2020, 9, 15), balance=5000.0),
        obs(16, "standmitteilung", "WWK Lebensversicherung a. G.", "Premium FörderRente protect 25", "897 376", None, "", date(2026, 9, 12), balance=15763.93),
    ]


def test_many_letters_become_few_contracts():
    everything = letters()
    assigned, created = va.assign(everything, [])
    groups = {}
    for ident, target in assigned.items():
        groups.setdefault(target, []).append(ident)
    by_members = sorted(sorted(members) for members in groups.values())
    assert by_members == [[1, 2, 3, 4, 5, 6, 7], [8, 9], [12, 13], [14], [15, 16]]
    assert len(created) == 5
    assert 10 not in assigned and 11 not in assigned        # ein fremder Antrag und ein fremdes Angebot ergeben keinen Vertrag


def test_new_letters_join_contracts_that_already_exist():
    confirmed = {"id": 7, "name": "Berufsunfähigkeit Continentale", "anbieter": "Continentale", "kundennummer": "598297123", "sparte": ""}
    rejected = {"id": 9, "name": "Kfz", "anbieter": "WGV", "kundennummer": "V 90 048 338/765", "sparte": "kfz"}
    assigned, created = va.assign(letters(), [confirmed, rejected])
    assert assigned[8] == 7 and assigned[9] == 7 and assigned[14] == 9 and len(created) == 3


def test_state_and_history_of_one_contract():
    mine = [o for o in letters() if o["id"] in (1, 2, 3, 4, 5, 6, 7)]
    state = va.state_of(mine)
    assert state["name"] == "BasisRente Invest" and state["anbieter"] == CONTI and state["sparte"] == "rente" and state["art"] == "versicherung"
    assert (state["betrag_eur"], state["turnus"]) == (115.75, "monatlich") and state["kundennummer"] == "553488769"
    assert state["guthaben_eur"] == 2290.33 and state["guthaben_stand"] == date(2025, 1, 1)
    assert state["seit"] == date(2022, 11, 16) and state["stand"] == date(2026, 8, 7)
    history = [(e["datum"].year, e["art"], e["text"]) for e in va.events_of(mine)]
    assert history == [
        (2022, "hinweis", "Angebot oder Information"),
        (2022, "hinweis", "Antrag"),
        (2023, "neu", "Erste Unterlage: Vertrag oder Versicherungsschein, Beitrag 100,00 € monatlich"),
        (2024, "beitrag", "Beitrag 100,00 € → 103,42 € monatlich"),
        (2025, "stand", "Standmitteilung: Guthaben 2.290,33 €"),
        (2026, "beitrag", "Beitrag 103,42 € → 115,75 € monatlich"),
    ]


def test_a_wild_amount_does_not_become_the_premium():
    mine = [obs(1, "vertrag", "DEURAG", "Rechtsschutzversicherung", "002593790", 22.42, "monatlich", date(2017, 6, 30)),
            obs(2, "beitragsanpassung", "DEURAG", "Rechtsschutzversicherung", "002593790", 292.30, "jaehrlich", date(2024, 8, 6)),
            obs(3, "nachtrag", "DEURAG", "Rechtsschutzversicherung", "002593790", 3779.70, "monatlich", date(2026, 6, 8))]
    state = va.state_of(mine)
    assert (state["betrag_eur"], state["turnus"]) == (292.30, "jaehrlich")      # 3.779,70 im Monat ist ein Lesefehler
    assert [e["art"] for e in va.events_of(mine)] == ["neu", "beitrag"]
    yearly = [obs(1, "rechnung", "WGV", "Privathaftpflicht", "1234567", 57.10, "jaehrlich", date(2020, 1, 1)),
              obs(2, "rechnung", "WGV", "Privathaftpflicht", "1234567", 57.10, "", date(2021, 1, 1))]
    assert va.state_of(yearly)["turnus"] == "jaehrlich" and len(va.events_of(yearly)) == 1   # gleiche Rechnung: kein Ereignis


# ---- Faelle aus dem echten Altbestand (nachgestellt) ---------------------------------------

def test_labels_only_veto_what_is_clearly_a_value():
    text = "Rentenversicherung 97,09 EUR GarantiePlus 2,91 EUR Monatlicher Beitrag insgesamt 100,00 EUR Die Beitragszahlung endet"
    assert va.classify_amount(100.0, text) == "beitrag"                      # "insgesamt" macht daraus kein Guthaben
    assert va.classify_amount(1926.0, "Eigenbeiträge 1.926,00 EUR Staatliche Zulagen 175,00 EUR") == "beitrag"
    assert va.classify_amount(8664.09, "Neues Altersvorsorgevermögen zum 31.12.2022 8.664,09 EUR") == "guthaben"
    assert va.balance_label(15763.93, "Neues Altersvorsorgevermögen zum 31.12.2025 15.763,93 EUR") == ("Altersvorsorgevermögen", True)
    assert va.balance_label(9922.09, "Gesamtwert des Fondsbestands 9.922,09") == ("Fondswert", False)


BU = ("Der Beitrag beträgt ab dem 01.08.2022 monatlich 101,17 EUR. Durch das vereinbarte Überschuss-System Beitragsverrechnung "
      "reduziert sich Ihr Beitrag um 40,47 EUR. Sie zahlen stattdessen zurzeit nur 60,70 EUR. Garantierte Rente 1.000 EUR, Zins 3,25 %, "
      "Versicherungsschein 598297123 vom 06.07.2022")


def test_the_model_chooses_among_the_amounts_of_the_letter():
    found = va.candidates(BU)
    assert [entry["betrag"] for entry in found] == [101.17, 40.47, 60.70, 1000.0]     # kein Datum, kein Prozentsatz, keine Nummer
    assert found[2]["nr"] == 3 and "[60,70]" in found[2]["stellen"][0] and "zurzeit nur" in found[2]["stellen"][0] and len(va.render_candidates(va.candidates("Beitrag 1,00 EUR " * 400))) < 200
    many = va.candidates(" ".join(f"Posten {n} kostet {n},50 EUR laut Tabelle der Fondsanteile" for n in range(1, 200)))
    assert len(many) == va.MAX_CANDIDATES and len(va.render_candidates(many)) < 6000   # passt in den Kontext des kleinen Modells
    assert va.render_candidates(found).splitlines()[2].startswith("3: … ")
    assert va.candidates("Miete 650,- € kalt, EUR 80 Nebenkosten, 3 Zimmer, 12 Monate")[0]["betrag"] == 650.0
    assert [entry["betrag"] for entry in va.candidates("Miete 650,- € kalt, EUR 80 Nebenkosten, 3 Zimmer")] == [650.0, 80.0]
    amounts = lambda text: [entry["betrag"] for entry in va.candidates(text)]   # noqa: E731
    assert amounts("Tarifbeitrag (monatlich) 100,00 EUR 5,00 EUR 105,00 EUR\n\nAb dem 01.09.2024") == [100.0, 5.0, 105.0]
    assert amounts("Mitgliedschaft 01.09.2019 Jahresbeitrag € 36.00 Sie haben uns") == [36.0]
    assert amounts("Mehrwertsteuer und somit € 25,59. Ab dem 01.01.2025 sind 1.250 EUR und 36.00 € faellig, Zins 3,29 Prozent") == [25.59, 1250.0, 36.0]
    twice = va.candidates("Beitrag 57,10 EUR ... Summe 57,10 EUR ... noch einmal 57,10 EUR")
    assert len(twice) == 1 and len(twice[0]["stellen"]) == 2                           # gleiche Betraege zaehlen einmal

    chosen = va.choose({"beitrag_nr": 3, "beitrag_eur": 60.7, "guthaben_nr": 0, "guthaben_eur": 0}, found)
    assert chosen["beitrag_gewaehlt"] == 60.70 and "Sie zahlen stattdessen" in chosen["beitrag_beleg"] and chosen["guthaben_gewaehlt"] is None
    assert va.choose({"beitrag_nr": 3, "beitrag_eur": 60}, found)["beitrag_gewaehlt"] == 60.70      # Cent weggelassen
    assert va.choose({"beitrag_nr": 2, "beitrag_eur": 60.7}, found)["beitrag_gewaehlt"] == 60.70    # Nummer verrutscht, Betrag eindeutig
    assert va.choose({"beitrag_nr": 1, "beitrag_eur": 55.0}, found)["beitrag_gewaehlt"] is None     # Widerspruch: gilt nicht
    assert va.choose({"beitrag_nr": 9, "beitrag_eur": 99.0}, found)["beitrag_gewaehlt"] is None     # steht nicht im Schreiben
    assert va.choose({"beitrag_nr": 3, "beitrag_eur": 60.7, "guthaben_nr": 3, "guthaben_eur": 60.7}, found)["guthaben_gewaehlt"] is None

    got = va.clean_observation({**chosen, "ist_vertrag": True, "name": "Berufsunfähigkeits-Versicherung", "anbieter": "C", "turnus": "monatlich",
                                "vertragsnummer": "598297123"}, BU, title="Beitragsanpassung Berufsunfähigkeitsversicherung", today=TODAY)
    assert (got["betrag_eur"], got["turnus"]) == (60.70, "monatlich") and "zurzeit nur [60,70]" in got["beitrag_beleg"]
    # waehlt die KI einen Wert als Beitrag, gibt es Einspruch: Er wird zum Guthaben (Rente) oder faellt weg (BU)
    wrong = va.choose({"beitrag_nr": 1, "beitrag_eur": 3788.0}, va.candidates("Standmitteilung. Vertragsguthaben 3.788,00 EUR."))
    moved = va.clean_observation({**wrong, "ist_vertrag": True, "name": "Privatrente", "anbieter": "N"}, "Standmitteilung. Vertragsguthaben 3.788,00 EUR.",
                                 title="Standmitteilung Rentenversicherung", today=TODAY)
    assert moved["betrag_eur"] is None and moved["guthaben_eur"] == 3788.0 and "[3.788,00]" in moved["guthaben_beleg"]


def test_what_has_no_balance_and_what_is_too_little_for_a_contract():
    bill = observation("Mitgliedsbeitrag 35,00 EUR Jahresbeitrag. Guthaben 39,20 EUR", {"name": "Freunde des Skisports", "anbieter": "DSV",
                       "beitrag_eur": 35.0, "turnus": "jaehrlich", "guthaben_eur": 39.2}, title="Mitgliedsbeitragsrechnung")
    assert bill["guthaben_eur"] is None and (bill["betrag_eur"], bill["turnus"]) == (35.0, "jaehrlich")
    assert va.sparte_of("Kraftfahrtversicherung (Haftpflicht und Vollkasko)") == "kfz"
    long = observation("Beitrag 100,00 EUR monatlich", {"name": "Privatrente", "anbieter": "N", "vertragsnummer": "LV-Antrag von Antragsteller Max Mustermann geb. 1980"},
                       title="Antrag Privatrente")
    assert long["nummer"] == ""
    assert va.clean_provider("Haus-, Wohnungs- und Herrn Max Mustermann Grundeigentümerverein Stuttgart Hauptweg 19 und Umgebung e.V.",
                             ("Max Mustermann",)) == "Haus-, Wohnungs- und Grundeigentümerverein Stuttgart und Umgebung e.V."
    # ein Kaufvertrag: kein Beitrag, keine Vertragsnummer, kein Guthaben -> daraus entsteht kein Vertrag
    deed = observation("Kaufpreis 72.000,00 EUR Vertrag", {"name": "Kaufvertrag Wohnungseigentum", "anbieter": "Notar", "guthaben_eur": 72000.0},
                       title="Kaufvertrag Wohnungseigentum")
    assert deed["betrag_eur"] is None and deed["guthaben_eur"] is None
    deed.update(id=1, ref=1, art="dokument", vertrag_id=None)
    assert va.assign([deed], []) == ({}, [])


def test_invoice_numbers_do_not_split_a_contract():
    wgv = "WGV-Versicherung AG"
    found = [obs(1, "vertrag", wgv, "Haftpflichtversicherung", "V 90 059 189/911", 57.10, "jaehrlich", date(2017, 7, 3)),
             obs(2, "rechnung", wgv, "Privathaftpflichtversicherung Single", "R 546 881 190 4", 57.10, "jaehrlich", date(2020, 10, 24)),
             obs(3, "rechnung", wgv, "Privathaftpflichtversicherung Single", "R 552 483 151 2", 57.10, "jaehrlich", date(2021, 10, 30)),
             obs(4, "rechnung", wgv, "Kraftfahrtversicherung (Haftpflicht und Vollkasko)", "V 90 048 338/765", 880.74, "jaehrlich", date(2023, 10, 28))]
    assigned, created = va.assign(found, [])
    assert len(created) == 2 and assigned[1] == assigned[2] == assigned[3] != assigned[4]
    assert va.state_of(found[:3])["kundennummer"] == "V 90 059 189/911"       # die Nummer vom Versicherungsschein, nicht von der Rechnung


def test_total_value_wins_over_partial_values_and_one_bad_start_does_not_poison_the_chain():
    wwk = "WWK Lebensversicherung a. G."
    found = [obs(1, "standmitteilung", wwk, "FörderRente", "25897376", None, "", date(2025, 12, 31), balance=15763.93),
             obs(2, "standmitteilung", wwk, "FörderRente", "25897376", None, "", date(2026, 9, 12), balance=9922.09)]
    found[0].update(guthaben_art="Altersvorsorgevermögen", guthaben_gesamt=True)
    found[1].update(guthaben_art="Fondswert", guthaben_gesamt=False)
    state = va.state_of(found)
    assert (state["guthaben_eur"], state["guthaben_art"], state["guthaben_stand"]) == (15763.93, "Altersvorsorgevermögen", date(2025, 12, 31))
    assert [e["text"] for e in va.events_of(found)][-1] == "Standmitteilung: Fondswert 9.922,09 €"
    dsv = [obs(1, "rechnung", "DSV", "Freunde des Skisports", "940888007", 115.60, "", None),
           obs(2, "bestaetigung", "DSV", "Freunde des Skisports", "940888007", 35.0, "jaehrlich", date(2023, 11, 10)),
           obs(3, "bestaetigung", "DSV", "Freunde des Skisports", "940888007", 35.0, "jaehrlich", date(2024, 11, 10))]
    assert (va.state_of(dsv)["betrag_eur"], va.state_of(dsv)["turnus"]) == (35.0, "jaehrlich")
    # eine Beitragsanpassung ergibt einen Eintrag, nicht zwei
    chain = [obs(1, "vertrag", "N", "PrivatRente", "222005004817", 105.0, "monatlich", date(2024, 9, 1)),
             obs(2, "beitragsanpassung", "N", "PrivatRente", "222005004817", 110.25, "monatlich", date(2025, 9, 1), change="Der Beitrag steigt auf 110,25 EUR"),
             obs(3, "beitragsanpassung", "N", "PrivatRente", "222005004817", 110.25, "monatlich", date(2025, 9, 1), change="Der monatliche Beitrag steigt von 105,00 auf 110,25 EUR")]
    assert [e["art"] for e in va.events_of(chain)] == ["neu", "beitrag"]


def test_end_dates_come_from_contracts_only_and_expire_when_letters_keep_coming():
    d = "Deurag"
    bill = obs(1, "rechnung", d, "Rechtsschutzversicherung", "002593790", 22.42, "monatlich", date(2017, 6, 30)); bill["laufzeit_ende"] = date(2018, 9, 1)
    assert va.state_of([bill])["laufzeit_ende"] is None                       # ein Abrechnungszeitraum ist kein Vertragsende
    policy = obs(2, "vertrag", d, "Rechtsschutzversicherung", "002593790", 22.42, "monatlich", date(2017, 6, 1)); policy["laufzeit_ende"] = date(2018, 9, 1)
    assert va.state_of([policy])["laufzeit_ende"] == date(2018, 9, 1)
    later = obs(3, "beitragsanpassung", d, "Rechtsschutzversicherung", "002593790", 24.35, "monatlich", date(2024, 8, 6))
    assert va.state_of([policy, later])["laufzeit_ende"] is None              # 2024 kam noch Post: der Vertrag lief weiter
    note = obs(6, "standmitteilung", d, "Privatrente", "222005004817", None, "", date(2026, 8, 18)); note["laufzeit_ende"] = date(2048, 9, 1)
    assert va.state_of([note])["laufzeit_ende"] == date(2048, 9, 1)           # ein Ablauf in 22 Jahren ist kein Abrechnungszeitraum
    first = obs(4, "vertrag", d, "Krankenversicherung", "7849761", None, "", date(2015, 1, 1))
    second = obs(5, "beitragsanpassung", d, "Krankenversicherung", "7849761", 12.81, "monatlich", date(2023, 1, 1))
    assert [e["text"] for e in va.events_of([first, second])] == ["Erste Unterlage: Vertrag oder Versicherungsschein", "Beitrag 12,81 € monatlich"]


def test_only_recurring_numbers_separate_contracts_and_order_does_not_matter():
    import itertools
    wgv = "WGV-Versicherung AG"
    found = [obs(1, "sonstiges", wgv, "Privathaftpflichtversicherung Single", "R 541 198 354 2", 57.10, "jaehrlich", date(2019, 10, 20)),   # Rechnungsnummer, einmalig
             obs(2, "vertrag", wgv, "Privathaftpflichtversicherung", "V 90 059 189/911", 57.10, "jaehrlich", date(2017, 7, 3)),
             obs(3, "nachtrag", wgv, "Privathaftpflichtversicherung", "V 90 059 189/911", 59.00, "jaehrlich", date(2022, 7, 3)),
             obs(4, "rechnung", wgv, "Privathaftpflichtversicherung Single", "R 552 483 151 2", 57.10, "jaehrlich", date(2021, 10, 30)),
             # ein zweiter Haftpflichtvertrag beim selben Versicherer, eigene wiederkehrende Nummer
             obs(5, "vertrag", wgv, "Tierhalterhaftpflicht", "V 77 000 111/222", 80.0, "jaehrlich", date(2020, 1, 1)),
             obs(6, "rechnung", wgv, "Tierhalterhaftpflicht", "V 77 000 111/222", 80.0, "jaehrlich", date(2021, 1, 1))]
    assert va.stable_numbers(found) == {"90059189911", "77000111222"}
    shapes = set()
    for order in itertools.permutations(found):
        fresh = [dict(item) for item in order]
        assigned, created = va.assign(fresh, [])
        groups = {}
        for ident, target in assigned.items():
            groups.setdefault(target, set()).add(ident)
        shapes.add(frozenset(frozenset(group) for group in groups.values()))
    assert shapes == {frozenset({frozenset({1, 2, 3, 4}), frozenset({5, 6})})}       # in jeder Reihenfolge dasselbe
    assert va.state_of(found[:4])["kundennummer"] == "V 90 059 189/911"


def test_a_statement_does_not_turn_back_an_announced_premium():
    n = "NÜRNBERGER"
    found = [obs(1, "vertrag", n, "PrivatRente", "222005004817", 105.0, "monatlich", date(2024, 9, 1)),
             obs(2, "beitragsanpassung", n, "PrivatRente", "222005004817", 110.25, "monatlich", date(2025, 7, 18)),   # gilt ab 01.09.
             obs(3, "standmitteilung", n, "PrivatRente", "222005004817", 105.0, "monatlich", date(2025, 8, 15), balance=2091.13)]
    assert va.state_of(found)["betrag_eur"] == 110.25
    assert [e["art"] for e in va.events_of(found)] == ["neu", "beitrag", "stand"]


# ---- Doppelte Eintraege und Herkunft des Beitrags -------------------------------------------

def _row(ident, name, provider, number="", branch="", status="vorschlag", letters=1, split=False):
    return {"id": ident, "name": name, "anbieter": provider, "nummer": number, "sparte": branch, "status": status,
            "schreiben": letters, "getrennt": split}


def test_twins_merge_only_on_same_provider_and_number():
    rows = [_row(1, "Privathaftpflicht", "HUK-COBURG Versicherung", "4711123456", "haftpflicht", "aktiv"),
            _row(2, "Haftpflicht", "HUK Coburg", "4711123456", "haftpflicht"),
            _row(3, "Kfz-Versicherung", "HUK-COBURG", "889998887", "kfz"),
            _row(4, "Haftpflichtversicherung", "Allianz", "4711123456", "haftpflicht")]   # gleiche Nummer, anderer Anbieter
    sure, hints = va.twins(rows)
    assert sure == [(1, 2, "4711123456")] and hints == {}


def test_twins_keep_the_confirmed_contract_or_the_one_with_more_letters():
    sure, _ = va.twins([_row(1, "A", "DEVK", "1234567", letters=1), _row(2, "B", "DEVK", "1234567", letters=4)])
    assert sure == [(2, 1, "1234567")]
    sure, _ = va.twins([_row(1, "A", "DEVK", "1234567", letters=9), _row(2, "B", "DEVK", "1234567", status="aktiv", letters=0)])
    assert sure == [(2, 1, "1234567")]


def test_similar_entries_are_only_a_hint():
    rows = [_row(1, "Privathaftpflicht", "HUK-COBURG", "4711123456", "haftpflicht", "aktiv"),
            _row(2, "Haftpflichtversicherung", "HUK-COBURG", "", "haftpflicht"),
            _row(3, "Rechtsschutz", "HUK-COBURG", "", "rechtsschutz")]
    sure, hints = va.twins(rows)
    assert sure == [] and set(hints) == {2}
    assert hints[2]["id"] == 1 and hints[2]["grund"] == "gleicher Anbieter und gleiche Sparte"


def test_what_you_split_off_is_never_merged_or_hinted():
    rows = [_row(1, "Privathaftpflicht", "HUK-COBURG", "4711123456", "haftpflicht", "aktiv"),
            _row(2, "Haftpflicht", "HUK-COBURG", "4711123456", "haftpflicht", split=True)]
    assert va.twins(rows) == ([], {})


def _letter(ref, amount, day, interval="jaehrlich", kind="rechnung"):
    return {"art": "dokument", "ref": ref, "belegart": kind, "betrag_eur": amount, "turnus": interval, "datum": day}


def test_premium_source_is_the_latest_letter_naming_that_amount():
    letters = [_letter(1, 60.0, date(2025, 1, 1)), _letter(2, 60.0, date(2026, 1, 1)), _letter(3, 64.0, date(2026, 6, 1))]
    assert va.premium_source(letters, 60.0, "jaehrlich")["ref"] == 2
    assert va.premium_source(letters, 5.0, "monatlich")["ref"] == 2   # derselbe Beitrag, monatlich genannt
    assert va.premium_source(letters, 58.0, "jaehrlich") is None and va.premium_source(letters, None) is None


def test_premium_question_only_for_a_newer_letter_with_another_amount():
    letters = [_letter(1, 60.0, date(2026, 1, 1)), _letter(2, 64.0, date(2026, 6, 1))]
    assert va.premium_question(letters, 58.0, "jaehrlich", None) is None                     # kein eigener Wert
    assert va.premium_question(letters, 58.0, "jaehrlich", date(2026, 7, 1)) is None         # Schreiben aelter als deine Eingabe
    assert va.premium_question(letters, 58.0, "jaehrlich", date(2026, 4, 1))["ref"] == 2
    assert va.premium_question(letters, 64.0, "jaehrlich", date(2026, 4, 1)) is None         # nennt denselben Wert
    assert va.premium_question(letters, 58.0, "jaehrlich", date(2026, 4, 1), "dokument/2") is None   # schon abgelehnt
