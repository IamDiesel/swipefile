from datetime import date

from brainmanager.core import vertraege as v

TODAY = date(2026, 12, 1)


def contract(**extra):
    return {"name": "Fitnessstudio", "anbieter": "FitPoint", "art": "mitgliedschaft",
            "betrag_eur": 29.9, "turnus": "monatlich", "laufzeit_ende": date(2027, 3, 31),
            "frist_wert": 3, "frist_einheit": "monate", "verlaengerung_monate": 12,
            "kundennummer": "M-4711", "kontakt": "service@example.org", "status": "aktiv", **extra}


def test_normalize_rejects_non_contracts_and_cleans_values():
    assert v.normalize({"ist_vertrag": False, "name": "Rechnung"}) is None
    assert v.normalize({"ist_vertrag": True, "name": "", "anbieter": ""}) is None
    out = v.normalize({"ist_vertrag": True, "name": "Zeitung", "anbieter": "Verlag", "art": "sonstwas",
                       "betrag_eur": "abc", "turnus": "woechentlich", "laufzeit_ende": "31.12.2026",
                       "frist_wert": 0, "frist_einheit": "jahre", "verlaengerung_monate": 999,
                       "kontakt": "keine adresse"})
    assert out["art"] == "vertrag" and out["betrag_eur"] is None and out["turnus"] == ""
    # ein deutsch geschriebenes Ende gilt (core/datum.py); frueher ging es verloren
    assert out["laufzeit_ende"] == date(2026, 12, 31) and out["frist_wert"] is None and out["frist_einheit"] == "monate"
    assert out["verlaengerung_monate"] is None and out["kontakt"] == ""


def test_costs_per_month():
    assert v.monthly_cost(29.9, "monatlich") == 29.9
    assert v.monthly_cost(120, "jaehrlich") == 10.0 and v.monthly_cost(45, "vierteljaehrlich") == 15.0
    assert v.monthly_cost(None, "monatlich") == 0.0 and v.monthly_cost(10, "") == 0.0


def test_month_arithmetic_handles_month_ends():
    assert v.add_months(date(2027, 3, 31), -1) == date(2027, 2, 28)
    assert v.add_months(date(2026, 11, 30), 3) == date(2027, 2, 28)
    assert v.add_months(date(2026, 1, 15), 12) == date(2027, 1, 15)
    assert v.cancel_by(date(2027, 3, 31), 3, "monate") == date(2026, 12, 31)
    assert v.cancel_by(date(2027, 3, 31), 6, "wochen") == date(2027, 2, 17)
    assert v.cancel_by(date(2027, 3, 31), None, "monate") == date(2027, 3, 31)


def test_next_deadline_rolls_over_after_missed_notice():
    assert v.next_deadline(contract(), TODAY) == (date(2026, 12, 31), date(2027, 3, 31))
    # Frist am 31.12.2026 verpasst: es gilt die naechste Periode
    assert v.next_deadline(contract(), date(2027, 1, 5)) == (date(2027, 12, 31), date(2028, 3, 31))
    assert v.next_deadline(contract(verlaengerung_monate=None), date(2027, 1, 5)) is None
    assert v.next_deadline(contract(laufzeit_ende=None), TODAY) is None


def test_enrich_and_summary():
    rows = [v.enrich(contract(), TODAY),
            v.enrich(contract(name="Zeitung", betrag_eur=240, turnus="jaehrlich"), TODAY),
            v.enrich(contract(name="Verein", betrag_eur=None), TODAY),
            v.enrich(contract(name="Streaming", status="vorschlag"), TODAY)]
    assert rows[0]["kuendigen_bis"] == "2026-12-31" and rows[0]["tage_bis_frist"] == 30
    assert rows[0]["laufzeit_ende"] == "2027-03-31"
    total = v.summary(rows)
    assert total == {"aktiv": 3, "vorschlaege": 1, "monatlich_eur": 49.9, "jaehrlich_eur": 598.8,
                     "ohne_betrag": 1, "je_konto": {"": 49.9}, "ausgaben": 3, "einnahmen": 0,
                     "einnahmen_monatlich_eur": 0.0, "einnahmen_jaehrlich_eur": 0.0}


def test_income_is_summed_apart_and_never_offsets_costs():
    rows = [v.enrich(contract(), TODAY),
            v.enrich(contract(name="Wohnraummietvertrag", anbieter="Mieter", art="vertrag", betrag_eur=650, richtung="einnahme"), TODAY),
            v.enrich(contract(name="Garage", betrag_eur=600, turnus="jaehrlich", richtung="einnahme", konto="Girokonto"), TODAY)]
    total = v.summary(rows)
    assert total["monatlich_eur"] == 29.9 and total["jaehrlich_eur"] == 358.8 and total["ausgaben"] == 1
    assert total["einnahmen"] == 2 and total["einnahmen_monatlich_eur"] == 700.0 and total["einnahmen_jaehrlich_eur"] == 8400.0
    assert total["je_konto"] == {"": 29.9} and total["aktiv"] == 3   # Einnahmen stehen nicht bei den Kosten je Konto


def test_direction_defaults_to_cost_and_rejects_negative_amounts():
    base = {"ist_vertrag": True, "name": "Miete", "anbieter": "Mieter", "betrag_eur": 650, "turnus": "monatlich"}
    assert v.normalize(base)["richtung"] == "ausgabe"
    assert v.normalize({**base, "richtung": "einnahme"})["richtung"] == "einnahme"
    assert v.normalize({**base, "richtung": "geschenkt"})["richtung"] == "ausgabe"
    assert v.normalize({**base, "betrag_eur": -650})["betrag_eur"] is None   # das Vorzeichen traegt die Richtung, nicht der Betrag


def test_same_subscription_in_two_accounts_stays_separate():
    one = v.normalize({"name": "Cloud-Speicher", "anbieter": "Google", "betrag_eur": 1.99,
                       "turnus": "monatlich", "konto": "Google Play, a@example.org"})
    two = {**one, "konto": "Google Play, b@example.org"}
    assert one["konto"] == "Google Play, a@example.org"
    assert v.key_of(one["anbieter"], one["name"], one["konto"]) != \
        v.key_of(two["anbieter"], two["name"], two["konto"])
    rows = [v.enrich({**one, "status": "aktiv"}, TODAY), v.enrich({**two, "status": "aktiv"}, TODAY)]
    assert v.summary(rows)["je_konto"] == {"Google Play, a@example.org": 1.99,
                                          "Google Play, b@example.org": 1.99}


def test_prefilter_and_key():
    assert v.looks_like_contract("Ihre Mitgliedschaft verlängert sich, Kündigung bis 31.12.")
    assert not v.looks_like_contract("Einladung zum Sommerfest am Samstag")
    assert v.looks_like_contract("Mitgliedschaft verlaengert sich, Kuendigung 3 Monate vorher")
    assert v.key_of("FitPoint GmbH", "Fitness-Studio") == v.key_of("fitpoint gmbh", "Fitness Studio")


def test_reminder_card_is_a_decision_with_prepared_letter():
    rec = v.reminder(contract(), date(2026, 12, 31), date(2027, 3, 31), TODAY)
    assert rec["aktion"] == "todo" and rec["faellig"] == "2026-12-31"
    assert "31.12.2026" in rec["begruendung"] and "12 Monate" in rec["begruendung"]
    assert "29,90 EUR monatlich" in rec["begruendung"]
    assert rec["email"]["an"] == "service@example.org" and "M-4711" in rec["email"]["betreff"]
    assert "zum 31.03.2027" in rec["email"]["text"] and "[Name]" in rec["email"]["text"]
    assert rec["termin"]["datum"] == "2026-12-31"
