from datetime import date, datetime

from brainmanager.core.empfehlung import (also_tax, describe, discuss, normalize, recommend,
                                          steps_from_advice, to_ics)

TODAY = date(2026, 11, 30)


def test_normalize_keeps_valid_email():
    out = normalize({"aktion": "email", "titel": "Widerspruch einlegen", "faellig": "2026-12-15",
                     "email": {"an": "service@example.org", "betreff": "Widerspruch",
                               "text": "Sehr geehrte Damen und Herren, ..."}}, TODAY)
    assert out["aktion"] == "email" and out["faellig"] == "2026-12-15"
    assert out["email"]["an"] == "service@example.org"


def test_email_without_text_falls_back_to_todo():
    assert normalize({"aktion": "email", "titel": "x", "email": {"text": ""}}, TODAY)["aktion"] == "todo"


def test_event_without_date_falls_back_to_todo():
    out = normalize({"aktion": "termin", "titel": "x", "termin": {"datum": "bald"}}, TODAY)
    assert out["aktion"] == "todo" and out["termin"]["datum"] == ""


def test_bad_values_are_cleaned():
    out = normalize({"aktion": "tanzen", "faellig": "31.02.2026",
                     "email": {"an": "kein-at-zeichen"}, "termin": {"uhrzeit": "25:99"},
                     "vormerken": {"steuerjahr": 1850}, "todo": {"schritte": ["a", " ", "b"]}}, TODAY)
    assert out["aktion"] == "todo" and out["faellig"] == "" and out["email"]["an"] == ""
    assert out["termin"]["uhrzeit"] == "" and out["vormerken"]["steuerjahr"] == 2026
    assert out["todo"]["schritte"] == ["a", "b"] and out["titel"]


def test_recommend_passes_feedback_to_model():
    seen = {}

    def extract(text, schema, *, instruction):
        seen["instruction"] = instruction
        return {"aktion": "ablegen", "titel": "Ablegen"}

    out = recommend(extract, "Brieftext", "Steckbrief", today=TODAY,
                    feedback="lieber als Termin", previous={"aktion": "todo"})
    assert out["aktion"] == "ablegen"
    assert "lieber als Termin" in seen["instruction"] and "2026-11-30" in seen["instruction"]


def test_ics_all_day_and_timed():
    now = datetime(2026, 11, 30, 12, 0, 0)
    all_day = to_ics({"titel": "Frist; Steuer", "datum": "2026-12-15", "uhrzeit": "", "notiz": ""},
                     "7", now)
    assert "DTSTART;VALUE=DATE:20261215" in all_day and "DTEND;VALUE=DATE:20261216" in all_day
    assert "SUMMARY:Frist\\; Steuer" in all_day and all_day.endswith("END:VCALENDAR\r\n")
    timed = to_ics({"titel": "Termin", "datum": "2026-12-15", "uhrzeit": "09:30", "notiz": "a\nb"},
                   "8", now)
    assert "DTSTART:20261215T093000" in timed and "DESCRIPTION:a\\nb" in timed


def test_discuss_gets_own_recommendation_and_history():
    seen = {}

    def extract(text, schema, *, instruction):
        seen["text"] = text
        return {"antwort": "Eine E-Mail ist nicht noetig.", "neue_aktion": "ablegen"}

    rec = normalize({"aktion": "email", "titel": "Anfrage stellen", "begruendung": "unklar",
                     "email": {"betreff": "Anfrage", "text": "Sehr geehrte Damen und Herren"}}, TODAY)
    out = discuss(extract, "Brieftext", "Steckbrief", rec,
                  [{"rolle": "du", "text": "Wieso eine Mail?"}], "Ist das noetig?", today=TODAY)
    assert out == {"antwort": "Eine E-Mail ist nicht noetig.", "neue_aktion": "ablegen", "nachgeschlagen": []}
    assert "E-Mail schreiben" in seen["text"] and "Anfrage" in seen["text"]
    assert "Wieso eine Mail?" in seen["text"] and "Ist das noetig?" in seen["text"]


def test_discuss_ignores_unchanged_or_invalid_action():
    rec = normalize({"aktion": "todo", "titel": "x"}, TODAY)
    same = discuss(lambda *a, **k: {"antwort": "a", "neue_aktion": "todo"}, "", "", rec, [], "?", today=TODAY)
    bad = discuss(lambda *a, **k: {"antwort": "", "neue_aktion": "tanzen"}, "", "", rec, [], "?", today=TODAY)
    assert same["neue_aktion"] == "" and bad["neue_aktion"] == "" and bad["antwort"]


def test_describe_names_the_action():
    assert "nur ablegen" in describe(normalize({"aktion": "ablegen", "titel": "x"}, TODAY))


def test_recommend_turns_advice_into_the_proposal():
    seen = {}

    def extract(text, schema, *, instruction):
        seen["instruction"] = instruction
        return {"aktion": "todo", "titel": "Spende in der Steuererklaerung eintragen",
                "todo": {"schritte": ["Abbuchung im Kontoauszug pruefen", "Betrag eintragen"]}}

    out = recommend(extract, "Brief", "Steckbrief", today=TODAY, feedback="wird ignoriert",
                    advice="Pruefe den Kontoauszug und trage den Betrag ein.")
    assert out["aktion"] == "todo" and len(out["todo"]["schritte"]) == 2
    assert "Pruefe den Kontoauszug" in seen["instruction"]
    assert "wird ignoriert" not in seen["instruction"]     # der Rat hat Vorrang vor dem Wunsch


ADVICE = """## Was Sie praktisch tun koennen
- Pruefen Sie im Kontoauszug, wann die erste Abbuchung von 36 EUR erfolgte.
- **Tragen** Sie den Betrag in der Steuererklaerung unter Spenden ein.
1. Im Zweifel fragen Sie das Finanzamt.
Kein Punkt, nur Fliesstext."""


def test_steps_from_advice_reads_bullets():
    steps = steps_from_advice(ADVICE)
    assert steps == ["Pruefen Sie im Kontoauszug, wann die erste Abbuchung von 36 EUR erfolgte.",
                     "Tragen Sie den Betrag in der Steuererklaerung unter Spenden ein.",
                     "Im Zweifel fragen Sie das Finanzamt."]


def test_advice_is_not_lost_when_model_files_it_away():
    out = recommend(lambda *a, **k: {"aktion": "ablegen", "titel": ""}, "Brief", "Steckbrief",
                    today=TODAY, advice=ADVICE, previous={"titel": "Spende absetzen"})
    assert out["aktion"] == "todo" and len(out["todo"]["schritte"]) == 3
    assert out["titel"] == "Spende absetzen"


def test_advice_without_steps_keeps_model_choice():
    out = recommend(lambda *a, **k: {"aktion": "ablegen", "titel": "Ablegen"}, "Brief", "Steckbrief",
                    today=TODAY, advice="Hier ist nichts weiter zu tun.")
    assert out["aktion"] == "ablegen"


def test_advice_steps_are_shown_as_todo():
    raw = {"aktion": "vormerken_steuer", "titel": "Spende absetzen",
           "todo": {"schritte": ["Kontoauszug pruefen", "Betrag eintragen"]}}
    out = recommend(lambda *a, **k: raw, "Brief", "Steckbrief", today=TODAY, advice="Fliesstext ohne Punkte")
    assert out["aktion"] == "todo" and len(out["todo"]["schritte"]) == 2


def test_tax_flag_only_next_to_a_real_action():
    todo = normalize({"aktion": "todo", "titel": "Rechnung zahlen", "steuer_vormerken": True,
                      "todo": {"schritte": ["Ueberweisen"]}, "vormerken": {"steuerjahr": 2026}}, TODAY)
    assert todo["steuer_vormerken"] is True and also_tax(todo)
    assert "Steuererklaerung 2026" in describe(todo)
    filed = normalize({"aktion": "ablegen", "titel": "Info", "steuer_vormerken": True}, TODAY)
    assert filed["steuer_vormerken"] is False and not also_tax(filed)
    assert normalize({"aktion": "todo", "titel": "x", "steuer_vormerken": "ja"}, TODAY)["steuer_vormerken"] is False
    assert not also_tax(None) and not also_tax({"aktion": "todo"})


# ---- eine Karte verlangt nur etwas, wenn das Schreiben es verlangt ------------------------------

def _rec(**fields):
    return normalize({"aktion": "todo", "titel": "Zahlen", "begruendung": "x", **fields}, TODAY)


def test_quote_must_be_in_the_letter():
    from brainmanager.core.empfehlung import quoted
    letter = "Sehr geehrter Herr M.,\nbitte überweisen Sie den Betrag von 120,00 EUR\nbis zum 15.12.2026 auf unser Konto."
    assert quoted("Bitte überweisen Sie den Betrag von 120,00 EUR bis zum 15.12.2026", letter)   # Zeilenumbruch, Gross/Klein egal
    assert quoted("bitte überweisen Sie den Betrag von 120,00 EUR bis zum 15.12.2026 auf unser Kont0", letter)   # ein Lesefehler
    assert not quoted("Sie sollten dringend einen Termin vereinbaren", letter)
    assert not quoted("bitte zahlen", letter)   # zu kurz, um etwas zu belegen


def test_action_without_proof_becomes_a_note():
    from brainmanager.core.empfehlung import ground
    letter = "Ihre Werte sind unauffällig. Gegen diesen Bescheid können Sie innerhalb eines Monats Widerspruch einlegen."
    kept = ground(_rec(beleg="Ihre Werte sind unauffällig"), letter)
    assert kept["aktion"] == "todo"                                    # der Satz steht da: Die Karte bleibt
    invented = ground(_rec(titel="Termin machen", beleg="Bitte vereinbaren Sie umgehend einen Termin"), letter)
    assert invented["aktion"] == "ablegen" and invented["titel"] == "Zur Kenntnis"
    assert invented["vermutung"] == "Aufgabe: Termin machen" and invented["beleg"] == ""
    remedy = ground(_rec(aktion="email", titel="Widerspruch einlegen", faellig="2026-12-20",
                         beleg="Gegen diesen Bescheid können Sie innerhalb eines Monats Widerspruch einlegen"), letter)
    assert remedy["aktion"] == "ablegen" and remedy["hinweis"] == "Widerspruch wäre möglich bis 20.12.2026"
    assert ground(_rec(aktion="vormerken_steuer"), letter)["aktion"] == "vormerken_steuer"   # betrifft nur Handlungen


def test_the_app_finds_the_demanding_sentence_when_the_model_did_not_quote_it():
    # kleine Modelle schlagen das Richtige vor, lassen den Beleg aber leer: Dann sucht die App den Satz selbst
    from brainmanager.core.empfehlung import demand_sentence, ground
    bill = "Abrechnung 2025.\nEs ergibt sich eine Nachzahlung von 312,40 EUR. Wir bitten um Überweisung bis zum 31.12.2026 auf das Mietkonto.\nMit freundlichen Grüßen"
    kept = ground(_rec(beleg=""), bill)
    assert kept["aktion"] == "todo" and kept["beleg"].startswith("Wir bitten um Überweisung bis zum 31.12.2026") and kept["beleg_von"] == "app"
    assert ground(_rec(beleg="Wir bitten um Überweisung bis zum 31.12.2026 auf das Mietkonto"), bill)["beleg_von"] == "modell"
    assert ground(_rec(beleg="Zahlen Sie sofort den vollen Betrag"), bill)["beleg_von"] == "app"   # falsch zitiert, aber das Schreiben verlangt es
    # was abgebucht wird, was man nur tun kann, und Fragen verlangen nichts
    debit = "Die Steuer beträgt 142,00 EUR. Der Betrag wird per Lastschrift eingezogen. Überweisen Sie den Betrag nicht zusätzlich. Bitte sorgen Sie für Kontodeckung."
    offer = "Sie möchten Ihren Abschlag ändern? Das geht im Kundenportal. Sollten Sie Fragen haben, senden Sie uns bitte eine Nachricht. Falls Sie wechseln wollen, füllen Sie bitte das Formular aus."
    for letter in (debit, offer):
        out = ground(_rec(beleg=""), letter)
        assert out["aktion"] == "ablegen" and out["titel"] == "Zur Kenntnis" and out["vermutung"] == "Aufgabe: Zahlen", letter
    assert demand_sentence("Wir fordern Sie auf, den Betrag zu zahlen. Bitte senden Sie die Unterlagen bis zum 09.12.2026 an uns.", _rec()).startswith("Bitte senden Sie")   # der Satz mit Datum


def test_an_appointment_is_proven_by_its_date_in_the_letter():
    from brainmanager.core.empfehlung import ground
    confirm = "Wir bestätigen Ihren Termin zur Untersuchung:\n\nMittwoch, 16.12.2026, 08:40 Uhr\nPraxis am Park"
    event = lambda day: _rec(aktion="termin", titel="MRT", termin={"titel": "MRT", "datum": day, "uhrzeit": "08:40", "notiz": ""})
    assert ground(event("2026-12-16"), confirm)["aktion"] == "termin" and ground(event("2026-12-16"), confirm)["beleg"] == "Mittwoch, 16.12.2026, 08:40 Uhr"
    assert ground(event("2026-12-17"), confirm)["aktion"] == "ablegen"   # ein Datum, das nicht im Schreiben steht
    info = "Ihre Rente würde am 01.02.2047 beginnen. Die Information ist unverbindlich."
    assert ground(event("2047-02-01"), info)["aktion"] == "ablegen"      # ein Datum allein ist kein Termin
    rates = "Fälligkeiten: 15.02.2027 96,25 EUR.\nBitte überweisen Sie die Beträge zu den genannten Terminen auf das Konto der Stadtkasse."
    assert ground(event("2027-02-15"), rates)["beleg"].startswith("Bitte überweisen Sie")   # Datum hier, Aufforderung im naechsten Satz


def test_advertising_never_becomes_a_task_and_one_marketing_line_is_not_advertising():
    from brainmanager.core.empfehlung import advert, ground
    ad = ("WICHTIGE MITTEILUNG. Für Sie wurde ein Sonderkontingent reserviert. Rufen Sie bitte bis zum 10.12.2026 unsere kostenlose Servicenummer an "
          "oder senden Sie die Antwortkarte zurück. Dieses Angebot ist unverbindlich. Wir sind ein unabhängiger Vermittler.")
    assert advert(ad)
    quote = "Rufen Sie bitte bis zum 10.12.2026 unsere kostenlose Servicenummer an oder senden Sie die Antwortkarte zurück"
    out = ground(_rec(aktion="email", titel="Antworten", beleg=quote, email={"an": "", "betreff": "x", "text": "Hallo"}), ad)
    assert out["aktion"] == "ablegen" and "Werbung" in out["begruendung"] and out["vermutung"] == "E-Mail: Antworten"   # auch mit richtigem Zitat
    # das kleine Modell haelt den versprochenen Gewinn fuer steuerlich wichtig: Werbung wird trotzdem nur abgelegt
    taxed = ground(normalize({"aktion": "email", "titel": "Antworten", "begruendung": "x", "steuer_vormerken": True, "email": {"betreff": "x", "text": "Hallo"}}, TODAY), ad)
    assert taxed["aktion"] == "ablegen" and taxed["titel"] == "Zur Kenntnis" and taxed["steuer_vormerken"] is False
    real = ("Bitte teilen Sie uns bis zum 20.12.2026 die Wohnfläche mit. Übrigens: Ihr Berater erstellt gern ein unverbindliches Angebot. "
            "Wenn Sie keine Werbung wünschen, können Sie widersprechen.")
    assert not advert(real) and ground(_rec(beleg=""), real)["aktion"] == "todo"


def test_a_downgraded_card_keeps_what_belongs_to_the_tax_return():
    from brainmanager.core.empfehlung import ground
    receipt = "Wir bestätigen Ihre Spende von 120,00 EUR vom 05.11.2026. Herzlichen Dank."
    rec = normalize({"aktion": "todo", "titel": "Spende prüfen", "begruendung": "x", "steuer_vormerken": True, "todo": {"schritte": ["Ablegen"]},
                     "vormerken": {"steuerjahr": 2026, "hinweis": "Spende"}}, TODAY)
    out = ground(rec, receipt)
    assert out["aktion"] == "vormerken_steuer" and out["titel"] == "Für die Steuer vormerken" and out["vormerken"]["steuerjahr"] == 2026
    assert out["vermutung"] == "Aufgabe: Spende prüfen" and out["steuer_vormerken"] is False   # die Vormerkung ist jetzt die Aktion selbst


def test_recommend_checks_proof_unless_you_asked_for_the_change():
    letter = "Zur Information: Ihr Beitrag bleibt unverändert."
    answer = {"aktion": "todo", "titel": "Beitrag prüfen", "begruendung": "x", "beleg": "", "todo": {"schritte": ["a"]}}
    extract = lambda text, schema, *, instruction: dict(answer)
    assert recommend(extract, letter, "Steckbrief", today=TODAY)["aktion"] == "ablegen"
    assert recommend(extract, letter, "Steckbrief", today=TODAY, feedback="Mach ein To-do daraus")["aktion"] == "todo"


# ---- eine Karte, mehrere Schritte ----------------------------------------------------------------

def test_extra_steps_need_a_real_action_and_their_content():
    from brainmanager.core.empfehlung import actions_of
    both = normalize({"aktion": "termin", "titel": "Kontrolltermin", "zusatz": ["email", "termin", "email", "todo", "quatsch"],
                      "termin": {"datum": "2026-12-07", "uhrzeit": "09:30"},
                      "email": {"an": "praxis@example.org", "betreff": "Terminbestätigung", "text": "Ich komme."}}, TODAY)
    assert both["zusatz"] == ["email", "todo"] and actions_of(both) == ["termin", "email", "todo"]
    # ohne Text keine E-Mail, ohne Datum kein Termin: Der Zusatz faellt weg, die Karte bleibt
    assert normalize({"aktion": "todo", "titel": "x", "zusatz": ["email", "termin"]}, TODAY)["zusatz"] == []
    # neben "ablegen" gibt es keine Schritte
    assert normalize({"aktion": "ablegen", "titel": "x", "zusatz": ["todo"]}, TODAY)["zusatz"] == []
    assert actions_of(None) == [] and "Ausserdem: E-Mail" in describe(both).replace("E-Mail-Entwurf", "E-Mail")


def test_execute_records_every_step():
    from brainmanager.core import aufgaben

    class Conn:
        def execute(self, sql, params=None):
            self.params = params
            return type("R", (), {"fetchone": lambda _: (5, params[0])})()
        def commit(self): pass

    rec = normalize({"aktion": "termin", "titel": "Kontrolltermin", "zusatz": ["email", "todo"],
                     "termin": {"titel": "Zahnarzt", "datum": "2026-12-07"}, "todo": {"schritte": ["Karte mitnehmen"]},
                     "email": {"an": "praxis@example.org", "betreff": "Bestätigung", "text": "Ich komme."}}, TODAY)
    conn = Conn()
    out = aufgaben.execute(conn, 5, rec)
    assert out["aktionen"] == ["termin", "email", "todo"] and out["status"] == "angenommen"
    assert conn.params[3] == "Im Kalender eingetragen: Zahnarzt\nE-Mail-Entwurf: Bestätigung\n- Karte mitnehmen"
    assert conn.params[4] == date(2026, 12, 7)
    aufgaben.execute(conn, 5, rec, sent="Gesendet an praxis@example.org", in_calendar=False)
    assert "Gesendet an praxis@example.org" in conn.params[3] and "E-Mail-Entwurf" not in conn.params[3]
    assert "Termin als Datei übergeben: Zahnarzt" in conn.params[3]


def test_a_wish_sees_the_previous_draft_and_may_ask_for_several_steps():
    seen = {}

    def extract(text, schema, *, instruction):
        seen.update(text=text, instruction=instruction)
        return {"aktion": "email", "titel": "Antworten", "zusatz": ["todo"], "todo": {"schritte": ["Belege heraussuchen"]},
                "email": {"an": "a@b.de", "betreff": "Rueckfrage", "text": "Guten Tag,\n\nkurz.\n\nGruss"}}

    previous = {"aktion": "email", "titel": "Antworten", "email": {"an": "a@b.de", "betreff": "Rueckfrage", "text": "Guten Tag, ein langer erster Entwurf."}}
    out = recommend(extract, "Brieftext", "Steckbrief", today=TODAY, feedback="kuerzer, und leg mir ein To-do an", previous=previous)
    assert "BISHERIGER VORSCHLAG" in seen["text"] and "ein langer erster Entwurf" in seen["text"]   # als Daten, nicht in der Anweisung
    assert "ein langer erster Entwurf" not in seen["instruction"] and "kuerzer, und leg mir ein To-do an" in seen["instruction"]
    assert "zusatz" in seen["instruction"].split("Sein Wunsch:")[1]                                  # mehrere Schritte sind auf Wunsch erlaubt
    assert out["aktion"] == "email" and out["zusatz"] == ["todo"] and "\n\n" in out["email"]["text"]


def test_without_a_wish_the_model_sees_no_previous_draft():
    seen = {}

    def extract(text, schema, *, instruction):
        seen["text"] = text
        return {"aktion": "ablegen", "titel": "Ablegen"}

    recommend(extract, "Brieftext", "Steckbrief", today=TODAY, previous={"aktion": "email", "email": {"text": "alt"}})
    assert "BISHERIGER VORSCHLAG" not in seen["text"]


def test_dates_and_times_are_accepted_the_way_models_actually_write_them():
    # so kam es von Gemma 4 E4B: richtig erkannt, aber deutsch geschrieben. Frueher wurde daraus "zur Kenntnis".
    raw = {"aktion": "termin", "titel": "MRT Oberbauch", "begruendung": "x", "faellig": "16.12.2026, 08:40 Uhr",
           "termin": {"titel": "MRT Oberbauch", "datum": "16.12.2026", "uhrzeit": "08:40 Uhr", "notiz": "Nüchtern"}}
    rec = normalize(raw, TODAY)
    assert rec["aktion"] == "termin" and rec["termin"]["datum"] == "2026-12-16" and rec["termin"]["uhrzeit"] == "08:40" and rec["faellig"] == "2026-12-16"
    both = normalize({**raw, "termin": {"titel": "MRT", "datum": "2026-12-16T08:40:00", "uhrzeit": ""}}, TODAY)["termin"]
    assert both["datum"] == "2026-12-16" and both["uhrzeit"] == "08:40"      # Uhrzeit haengt am Datum
    assert normalize({**raw, "termin": {"titel": "MRT", "datum": "2026-12-16", "uhrzeit": "8.40"}}, TODAY)["termin"]["uhrzeit"] == "08:40"
    day = normalize({**raw, "termin": {"titel": "Frist", "datum": "16.12.2026", "uhrzeit": "ganztägig"}}, TODAY)["termin"]
    assert day["datum"] == "2026-12-16" and day["uhrzeit"] == ""             # das Datum ist keine Uhrzeit
    for nonsense in ("bald", "31.02.2026", "2026-13-01", "Mitte Dezember", "16.12.", ""):
        assert normalize({**raw, "faellig": nonsense, "termin": {"titel": "x", "datum": nonsense}}, TODAY)["aktion"] == "todo", nonsense


def _filed():
    return {"aktion": "ablegen", "titel": "Zur Kenntnis", "begruendung": "", "faellig": "", "beleg": "", "hinweis": "", "vermutung": "",
            "email": {"an": "", "betreff": "", "text": ""}, "termin": {"titel": "", "datum": "", "uhrzeit": "", "notiz": ""},
            "todo": {"schritte": []}, "vormerken": {"steuerjahr": 2026, "hinweis": ""}, "zusatz": [], "vorgang": "", "steuer_vormerken": False}


def test_a_premium_increase_with_special_cancellation_right_becomes_a_card():
    from brainmanager.core.empfehlung import notice
    text = ("Sehr geehrter Herr Beispiel,\nzum 01.01.2027 passen wir den Beitrag Ihrer Hausratversicherung an. "
            "Ihr Beitrag steigt von 12,40 EUR auf 13,90 EUR monatlich. "
            "Wegen der Beitragserhöhung haben Sie ein Sonderkündigungsrecht bis zum 31.12.2026. Mit freundlichen Grüßen")
    card = notice(_filed(), text)
    assert card["aktion"] == "todo" and card["regel"] == "beitragserhoehung" and card["beitrag_neu"] == 13.90
    assert card["faellig"] == "2026-12-31" and "Sonderkündigungsrecht bis zum 31.12.2026" in card["beleg"] and "bis 31.12.2026" in card["begruendung"]
    # ohne Sonderkuendigungsrecht bleibt eine Beitragsanpassung abgelegt
    assert notice(_filed(), "Ihr Beitrag steigt ab Januar auf 13,90 EUR.")["aktion"] == "ablegen"
    # schlug das Modell ohnehin etwas vor, bleibt das; die Erhoehung wird nur vermerkt (fuer das Feld auf der Karte)
    todo = {**_filed(), "aktion": "todo", "titel": "Zahlen"}
    marked = notice(todo, text)
    assert marked["aktion"] == "todo" and marked["titel"] == "Zahlen" and marked["regel"] == "beitragserhoehung"


def test_a_requested_offer_that_expires_becomes_a_card():
    from brainmanager.core.empfehlung import notice
    text = ("Vielen Dank für Ihre Anfrage. Gern bieten wir Ihnen die Dachrinne für 1.480,00 EUR an. "
            "Dieses Angebot ist gültig bis 15.01.2027. Mit freundlichen Grüßen")
    card = notice(_filed(), text)
    assert card["aktion"] == "todo" and card["regel"] == "angebot" and card["faellig"] == "2027-01-15" and "gültig bis 15.01.2027" in card["beleg"]
    # nicht angefragt (Werbung) oder ohne Frist: abgelegt
    assert notice(_filed(), "Gern bieten wir Ihnen die Dachrinne an. Dieses Angebot ist gültig bis 15.01.2027.")["aktion"] == "ablegen"
    assert notice(_filed(), "Vielen Dank für Ihre Anfrage. Gern bieten wir Ihnen die Dachrinne an.")["aktion"] == "ablegen"


def test_a_deadline_counted_from_receipt_is_worked_out():
    from datetime import date

    from brainmanager.core.empfehlung import notice
    text = ("Ab dem 01.02.2027 erhöht sich Ihr Beitrag auf 48,30 EUR. Sie können den Vertrag innerhalb eines Monats nach Zugang "
            "dieser Mitteilung kündigen; dieses Sonderkündigungsrecht gilt zum Zeitpunkt der Erhöhung.")
    card = notice(_filed(), text, date(2026, 12, 8))
    assert card["faellig"] == "2027-01-08" and card["beitrag_neu"] == 48.30 and "8.1.2027" in card["begruendung"]
    weeks = text.replace("innerhalb eines Monats", "binnen zwei Wochen")
    assert notice(_filed(), weeks, date(2026, 12, 8))["faellig"] == "2026-12-22"
    assert notice(_filed(), text.replace("innerhalb eines Monats nach Zugang dieser Mitteilung", "jederzeit"), date(2026, 12, 8))["faellig"] == ""
