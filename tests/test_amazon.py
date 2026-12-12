from brainmanager.core import amazon

# So sehen die Mails von Amazon als Text aus (Produktnamen erfunden)
ORDERED = """Meine Bestellungen
https://www.amazon.de/gp/css/order-history?ref_=pe_x
Du hast etwas bestellt!
Bestellt
Versendet
Zustellung: 4. Dezember - 5. Dezember
302-5711084-9621144
Bestellung anzeigen
https://www.amazon.de/your-orders/order-details?orderID=302-5711084-9621144&ref_=x
* Testlampe Pro 220, warmweiß, 3 x Leuchtmittel | 360° drehbar, für Büro
 Menge: 1
 48.99 EUR
Summe
 48.99 EUR
Zustellung: 4. Dezember
302-5832748-5579501
* Kabelbinder 5 x 16 cm, schwarz - 100 Stück
 Menge: 2
9.999999999999999 EUR
* Testlampe Mini 220, 2 x Leuchtmittel | 360°
 Menge: 1
 24.99 EUR
Summe
 34.99 EUR
Amazon.de ist ein Handelsname
"""
SHIPPED = """Dein Paket ist auf dem Weg!
302-5832748-5579501
Lieferung verfolgen
* Testlampe Mini 220, 2 x Leuchtmittel | 360°
 Menge: 1
 24.99 EUR
Summe
 24.99 EUR
"""


def test_blocks_read_orders_items_and_sums():
    found = amazon.blocks(ORDERED)
    assert [b["nr"] for b in found] == ["302-5711084-9621144", "302-5832748-5579501"]
    assert found[0]["artikel"] == [{"name": "Testlampe Pro 220, warmweiß, 3 x Leuchtmittel | 360° drehbar, für Büro", "menge": 1, "preis": "48.99"}]
    assert found[0]["summe"] == "48.99"
    assert [(a["menge"], a["preis"]) for a in found[1]["artikel"]] == [(2, "10.00"), (1, "24.99")] and found[1]["summe"] == "34.99"
    assert amazon.blocks("Keine Bestellung hier\n* nur ein Stern") == []


def test_order_number_and_short_names():
    assert amazon.order_number("303-5333685-9833104 AMZN Mktp DE 23EJEPG5S6CUY1FJ") == "303-5333685-9833104"
    assert amazon.order_number("AMZN Mktp DE") == ""
    assert amazon.short_name("Testlampe Pro 220, warmweiß, 3 x Leuchtmittel | 360°") == "Testlampe Pro 220"
    assert amazon.short_name("Kabelbinder 5 x 16 cm - 100 Stück") == "Kabelbinder 5 x 16 cm"
    assert len(amazon.short_name("Sehr " * 40)) <= 60


def test_search_from_covers_earlier_cutoff_and_gaps():
    from datetime import date
    from brainmanager.core import amazon
    start, today = date(2026, 4, 24), date(2026, 12, 20)
    assert amazon.search_from(start, None, None, today) == start                       # noch nie gesucht
    assert amazon.search_from(start, "2026-06-01", "2026-12-19", today) == start       # Stichtag liegt jetzt frueher
    assert amazon.search_from(start, "2026-04-24", None, today) == start               # Tag der letzten Suche unbekannt
    assert amazon.search_from(start, "2026-04-24", "2026-12-18", today) is None        # vor zwei Tagen gesucht: der normale Abruf reicht
    assert amazon.search_from(start, "2026-04-24", "2026-12-03", today) == date(2026, 12, 1)   # 17 Tage her: die Luecke nachholen
    assert amazon.search_from(start, "2026-03-01", "2026-12-19", today) is None
    assert amazon.search_from(start, "2026-04-24", "2026-12-19", today, force=True) == start   # von Hand: alles noch einmal
