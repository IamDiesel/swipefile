from datetime import date
from decimal import Decimal

import pytest

from brainmanager.core import splitwisekarten, zahlungen

# So exportiert das Online-Banking der Sparkassen und der BW-Bank ("CSV-CAMT"): Semikolon, Windows-Zeichensatz
CAMT = (
    '"Auftragskonto";"Buchungstag";"Valutadatum";"Buchungstext";"Verwendungszweck";"Glaeubiger ID";"Mandatsreferenz";'
    '"Kundenreferenz (End-to-End)";"Sammlerreferenz";"Lastschrift Ursprungsbetrag";"Auslagenersatz Ruecklastschrift";'
    '"Beguenstigter/Zahlungspflichtiger";"Kontonummer/IBAN";"BIC (SWIFT-Code)";"Betrag";"Waehrung";"Info"\n'
    '"DE11600501010001234567";"02.12.26";"02.12.26";"FOLGELASTSCHRIFT";"302-1234567-7654321 AMZN Mktp DE";"DE24ZZZ00000561652";"abc";'
    '"302-1234567-7654321";"";"";"";"AMAZON PAYMENTS EUROPE S.C.A.";"DE87300308801908262006";"TUBDDEDD";"-23,90";"EUR";"Umsatz gebucht"\n'
    '"DE11600501010001234567";"01.12.26";"01.12.26";"KARTENZAHLUNG";"REWE SAGT DANKE";"";"";"";"";"";"";"REWE Markt GmbH";"DE00";"";"-1.234,56";"EUR";"Umsatz gebucht"\n'
    '"DE11600501010001234567";"01.12.26";"01.12.26";"KARTENZAHLUNG";"REWE SAGT DANKE";"";"";"";"";"";"";"REWE Markt GmbH";"DE00";"";"-1.234,56";"EUR";"Umsatz gebucht"\n'
    '"DE11600501010001234567";"30.11.26";"30.11.26";"GUTSCHRIFT";"Gehalt";"";"";"";"";"";"";"Arbeitgeber";"DE00";"";"2.500,00";"EUR";"Umsatz gebucht"\n'
    '"DE11600501010001234567";"03.12.26";"03.12.26";"LASTSCHRIFT";"Sammelabbuchung";"";"";"";"";"";"";"Klarna Bank AB";"SE00";"";"-89,97";"EUR";"Umsatz vorgemerkt"\n'
    '"DE11600501010001234567";"28.11.26";"28.11.26";"LASTSCHRIFT";"Ihre Zahlung";"";"";"";"";"";"";"Klarna Bank AB";"SE00";"";"-45,00";"EUR";"Umsatz gebucht"\n'
).encode("cp1252")


def test_reads_the_bw_bank_export():
    parsed = zahlungen.parse_csv(CAMT)
    assert parsed.columns["datum"] == "Buchungstag" and parsed.columns["empfaenger"] == "Beguenstigter/Zahlungspflichtiger"
    assert parsed.incoming == 1 and parsed.pending == 1 and parsed.unreadable == 0
    assert [(r["betrag"], r["richtung"]) for r in parsed.rows] == [(Decimal("23.90"), "ab"), (Decimal("1234.56"), "ab"), (Decimal("1234.56"), "ab"),
                                                                    (Decimal("2500.00"), "ein"), (Decimal("45.00"), "ab")]
    assert [zahlungen.source_of(r) for r in parsed.rows] == ["amazon", "", "", "", ""]
    amazon = parsed.rows[0]
    assert amazon["datum"] == date(2026, 12, 2) and amazon["empfaenger"] == "AMAZON PAYMENTS EUROPE S.C.A."
    assert amazon["buchungstext"] == "FOLGELASTSCHRIFT" and amazon["iban"] == "DE87300308801908262006"


def test_other_layouts_soll_haben_and_preamble():
    dkb = ('"Kontonummer:";"DE12 1203 0000 0000 0000 00"\n\n"Buchungsdatum";"Wertstellung";"Status";"Zahlungspflichtige*r";"Zahlungsempfänger*in";'
           '"Verwendungszweck";"Umsatztyp";"IBAN";"Betrag (€)"\n"03.12.2026";"03.12.2026";"Gebucht";"Ich";"Bäckerei Müller";"Brötchen";"Ausgang";"DE99";"-4,20 €"\n'
           '"04.12.2026";"04.12.2026";"Vorgemerkt";"Ich";"Tankstelle";"";"Ausgang";"";"-60,00 €"\n').encode("utf-8")
    parsed = zahlungen.parse_csv(dkb)
    assert len(parsed.rows) == 1 and parsed.pending == 1
    assert parsed.rows[0]["empfaenger"] == "Bäckerei Müller" and parsed.rows[0]["betrag"] == Decimal("4.20")
    soll = "Datum,Empfänger,Soll,Haben\n2026-12-01,Bäcker,\"3,10\",\n2026-12-02,Lohn,,\"100,00\"\n".encode("utf-8")
    parsed = zahlungen.parse_csv(soll)
    assert [(r["empfaenger"], r["betrag"], r["richtung"]) for r in parsed.rows] == [("Bäcker", Decimal("3.10"), "ab"), ("Lohn", Decimal("100.00"), "ein")] and parsed.incoming == 1


def test_amounts_and_dates():
    assert zahlungen.parse_amount("-1.234,56") == Decimal("-1234.56")
    assert zahlungen.parse_amount("1,234.56") == Decimal("1234.56")
    assert zahlungen.parse_amount("12,30-") == Decimal("-12.30")
    assert zahlungen.parse_amount("-1.500") == Decimal("-1500")
    assert zahlungen.parse_amount("-7.5") == Decimal("-7.5")
    assert zahlungen.parse_amount("€ -3,00") == Decimal("-3.00")
    assert zahlungen.parse_amount("abc") is None
    assert zahlungen.parse_date("02.12.26") == date(2026, 12, 2)
    assert zahlungen.parse_date("2026-12-02T00:00:00") == date(2026, 12, 2)
    assert zahlungen.parse_date("bald") is None


def test_rejects_what_is_not_a_bank_export():
    with pytest.raises(zahlungen.CsvError):
        zahlungen.parse_csv(b"Name;Telefon\nAnna;123\n")
    with pytest.raises(zahlungen.CsvError):
        zahlungen.parse_csv(b"\x89PNG\r\n\x1a\n\x00\x00")


def test_keys_are_stable_and_count_twins():
    rows = zahlungen.parse_csv(CAMT).rows
    twins = rows[1], rows[2]
    assert zahlungen._key(twins[0], 1) != zahlungen._key(twins[1], 2)
    flipped = {**rows[1], "richtung": "ein"}   # ein Eingang mit denselben Angaben ist eine andere Buchung
    assert zahlungen._key(flipped, 1) != zahlungen._key(rows[1], 1)
    assert zahlungen._key(rows[0], 1) == zahlungen._key(zahlungen.parse_csv(CAMT).rows[0], 1)


def test_descriptions_and_hints():
    assert zahlungen.default_description({"empfaenger": "REWE Markt GmbH", "zweck": "x"}) == "REWE Markt"
    assert zahlungen.default_description({"empfaenger": "AMAZON PAYMENTS EUROPE S.C.A.", "zweck": ""}) == "Amazon"
    assert zahlungen.default_description({"empfaenger": "", "zweck": "", "buchungstext": "BARGELD"}) == "BARGELD"
    assert zahlungen.is_klarna("Klarna Bank AB", "") and not zahlungen.is_klarna("Rewe", "")


ME, ANNE, TOM = {"id": 7, "name": "Daniel"}, {"id": 9, "name": "Anne"}, {"id": 4, "name": "Tom"}


def owed(shares):
    return {x["id"]: (x["bezahlt"], x["schuldet"]) for x in shares}


def test_split_equal_full_and_percent():
    two = [ME, ANNE]
    assert owed(splitwisekarten.split(Decimal("23.91"), two, 7, splitwisekarten.plan())) == {7: ("23.91", "11.96"), 9: ("0.00", "11.95")}
    # Anne hat bezahlt, gleichmaessig: der Cent-Rest geht an die, die bezahlt hat
    assert owed(splitwisekarten.split(Decimal("23.91"), two, 7, splitwisekarten.plan(9))) == {7: ("0.00", "11.95"), 9: ("23.91", "11.96")}
    # ich habe bezahlt, Anne schuldet alles
    assert owed(splitwisekarten.split(Decimal("40.00"), two, 7, splitwisekarten.plan(None, "voll", 9))) == {7: ("40.00", "0.00"), 9: ("0.00", "40.00")}
    # Anne hat bezahlt, ich schulde alles
    assert owed(splitwisekarten.split(Decimal("40.00"), two, 7, splitwisekarten.plan(9, "voll", 7))) == {7: ("0.00", "40.00"), 9: ("40.00", "0.00")}
    p = splitwisekarten.split(Decimal("10.00"), two, 7, splitwisekarten.plan(None, "prozent", percent={"7": "33,33", "9": "66.67"}))
    assert owed(p) == {7: ("10.00", "3.33"), 9: ("0.00", "6.67")}
    three = splitwisekarten.split(Decimal("10.00"), [ME, ANNE, TOM], 7, splitwisekarten.plan())
    assert owed(three) == {7: ("10.00", "3.34"), 9: ("0.00", "3.33"), 4: ("0.00", "3.33")} and three[1]["name"] == "Anne"
    # wer nichts bezahlt und nichts schuldet, steht nicht in der Ausgabe
    assert [x["id"] for x in splitwisekarten.split(Decimal("9.00"), [ME, ANNE, TOM], 7, splitwisekarten.plan(None, "voll", 4))] == [7, 4]


def test_split_rejects_what_does_not_add_up():
    two = [ME, ANNE]
    for how in (splitwisekarten.plan(None, "voll", 7), splitwisekarten.plan(5), splitwisekarten.plan(None, "voll", 5),
                splitwisekarten.plan(None, "prozent", percent={"7": "50", "9": "40"}), splitwisekarten.plan(None, "prozent", percent={"7": "x"})):
        with pytest.raises(ValueError):
            splitwisekarten.split(Decimal("10.00"), two, 7, how)
    with pytest.raises(ValueError):
        splitwisekarten.plan(None, "drittel")
    with pytest.raises(ValueError):
        splitwisekarten.plan(None, "voll")


def test_matches_same_amount_nearest_first():
    row = {"betrag": Decimal("23.90"), "datum": date(2026, 12, 2), "waehrung": "EUR"}
    found = splitwisekarten.matches(row, [
        {"id": 1, "betrag": "23.9", "datum": "2026-11-29", "waehrung": "EUR"},
        {"id": 2, "betrag": "23.90", "datum": "2026-12-03", "waehrung": "EUR"},
        {"id": 3, "betrag": "23.91", "datum": "2026-12-02", "waehrung": "EUR"},
        {"id": 4, "betrag": "23.90", "datum": "2026-12-02", "waehrung": "USD"}])
    assert [f["id"] for f in found] == [2, 1] and found[0]["abstand"] == 1


def test_partial_amount_parsing_and_split():
    from decimal import Decimal
    from brainmanager.core import splitwisekarten as k
    total = Decimal("100.00")
    assert k.parse_part("60,00", total) == Decimal("60.00") and k.parse_part("60.5", total) == Decimal("60.50")
    assert k.parse_part("1.234,50", Decimal("2000")) == Decimal("1234.50") and k.parse_part(" 30 € ", total) == Decimal("30.00")
    assert k.parse_part("", total) is None and k.parse_part(None, total) is None and k.parse_part("100", total) is None   # ganzer Betrag
    for bad in ("0", "-5", "100,01", "abc"):
        try:
            k.parse_part(bad, total)
        except ValueError:
            continue
        raise AssertionError(bad)
    assert k.amount_of({"betrag": total, "teilbetrag": Decimal("60.00")}) == Decimal("60.00")
    assert k.amount_of({"betrag": total, "teilbetrag": None}) == total
    members = [{"id": 1, "name": "Ich"}, {"id": 2, "name": "Anne"}]
    shares = k.split(k.amount_of({"betrag": total, "teilbetrag": Decimal("60.00")}), members, 1, k.plan())
    assert shares == [{"id": 1, "name": "Ich", "bezahlt": "60.00", "schuldet": "30.00"}, {"id": 2, "name": "Anne", "bezahlt": "0.00", "schuldet": "30.00"}]
    expenses = [{"id": 5, "betrag": "60.00", "datum": "2026-11-20", "beschreibung": "Teil"}, {"id": 6, "betrag": "100.00", "datum": "2026-11-20"}]
    from datetime import date
    row = {"betrag": total, "teilbetrag": Decimal("60.00"), "datum": date(2026, 11, 18), "waehrung": "EUR"}
    assert [m["id"] for m in k.matches(row, expenses)] == [5]   # verglichen wird mit dem geteilten Betrag


def test_probable_duplicates_from_another_export_format():
    from datetime import date
    from decimal import Decimal
    from brainmanager.core import zahlungen as z
    row = lambda day, amount, name, purpose="x", direction="ab": {"datum": date(2026, 11, day), "betrag": Decimal(amount), "richtung": direction,
                                                                   "empfaenger": name, "iban": "", "zweck": purpose}
    loose = lambda r: z.loose_key(r["datum"], r["betrag"], r["richtung"], r["empfaenger"], r["iban"])
    assert z.loose_key(date(2026, 11, 5), "900", "ab", "Vermieter Müller GmbH & Co. KG") == z.loose_key(date(2026, 11, 5), Decimal("900.00"), "ab", "VERMIETER MUELLER GMBH")
    assert z.loose_key(date(2026, 11, 5), "900", "ab", "A") != z.loose_key(date(2026, 11, 5), "900", "ein", "A")
    rent, order_a, order_b = row(5, "900.00", "Vermieter"), row(6, "9.99", "Amazon", "302-A"), row(6, "9.99", "Amazon", "302-B")
    # anderes Format: nichts genau wiedererkannt, aber Miete und Bestellung A liegen schon in der Ablage
    assert z.probable_duplicates([rent, order_a], ["k1", "k2"], set(), {loose(rent): 1, loose(order_a): 1}) == {0, 1}
    # gleiches Format: A genau wiedererkannt, B ist eine zweite echte Bestellung am selben Tag zum selben Preis
    assert z.probable_duplicates([order_b, order_a], ["kb", "ka"], {"ka"}, {loose(order_a): 1}) == set()
    # in der Ablage liegt eine, in der Datei stehen (anderes Format) zwei: eine vermutlich doppelt, eine neu
    assert z.probable_duplicates([order_a, order_b], ["k1", "k2"], set(), {loose(order_a): 1}) == {0}
    # nichts in der Ablage: alles neu
    assert z.probable_duplicates([rent], ["k1"], set(), {}) == set()
