from brainmanager.core import schlagworte as sw


def test_tags_are_cleaned():
    assert sw.clean([" Amazon ", "amazon", "", "#Bestellung,", "x" * 50, None, 7]) == ["Amazon", "Bestellung", "x" * 30]
    assert sw.clean("kein Feld") == [] and len(sw.clean([str(n) for n in range(20)])) == 8


def test_kind_of_a_mail_is_read_from_the_subject():
    for subject in ('Bestellt: „eufy Indoor Cam C220,..." und 2 weitere Artikel', 'Geliefert: "Toshiba 32LV3F63DAZ..."',
                    "In Zustellung: Kennzeichenhalter ohne...", "Ihre Bestellung wurde versendet", "Your order has shipped",
                    "Versandbestätigung zu Auftrag 123", "Ihre Retoure ist eingegangen"):
        assert sw.kind_of(subject) == sw.ORDER, subject
    for subject in ("GMX Sicherheitshinweis: Anwendungsspezifisches Passwort erstellt", "Neue Anmeldung bei Ihrem Konto",
                    "Your verification code", "Passwort geändert"):
        assert sw.kind_of(subject) == sw.ACCOUNT, subject
    assert sw.kind_of("TV-INFORM - Dezember 2026", bulk=True) == sw.BULK
    for subject in ("Zuteilung Steuernummer", "Beitragsanpassung Lebensversicherung", "Einladung zur Eigentümerversammlung",
                    "Rechnung 2026-114 für November"):
        assert sw.kind_of(subject) == "", subject           # nichts Erkennbares: Das entscheidet die KI


def test_trouble_in_the_subject_is_never_routine():
    for subject in ("Ihre Bestellung konnte nicht zugestellt werden", "Zahlung fehlgeschlagen für Ihre Bestellung 123",
                    "Problem mit Ihrer Lieferung", "Ihr Konto wurde gesperrt: neue Anmeldung", "Letzte Erinnerung: Paket abholen",
                    "Action required: confirm your order", "Mahnung zu Ihrer Bestellung"):
        assert sw.kind_of(subject) == "", subject      # das soll die KI lesen
    assert sw.kind_of("Problem gelöst? Unser Newsletter", bulk=True) == sw.BULK   # ein Rundschreiben bleibt eines


def test_sender_key_and_merchant():
    assert sw.domain_label("versand@mail.amazon.de") == "amazon" and sw.domain_label("shop@amazon.co.uk") == "amazon"
    assert sw.sender_key("Amazon.de", "bestellbestaetigung@amazon.de") == "@amazon"
    assert sw.sender_key("Max Mustermann", "max.mustermann@gmx.de") == "max.mustermann@gmx.de"   # Freemail: die Person, nicht GMX
    assert sw.sender_key("Finanzamt  Stuttgart II") == "finanzamt stuttgart ii"                  # Brief: der Name
    assert sw.merchant("Amazon.de", "versand@amazon.de") == "Amazon"
    assert sw.merchant("OBI Markt", "service@obi.de") == "OBI" and sw.merchant("", "info@zalando.de") == "Zalando"
    assert sw.merchant("Buchladen Müller GmbH", "mueller@gmx.de") == "Buchladen Müller"


class Rules:
    """Eine Verbindung, die nur die Absender-Regeln kennt."""
    def __init__(self, rules=None): self.rules = rules or {}
    def execute(self, sql, params=None):
        hit = self.rules.get(params[0]) if "schlagwort_regel" in sql else None
        return type("R", (), {"fetchone": lambda _: (hit,) if hit else None})()


def test_automatic_tags_and_learned_rule():
    order = dict(title="Bestellt: Kabel", sender="Amazon.de", address="order@amazon.de")
    assert sw.auto_tags(Rules(), **order) == (["Bestellung", "Amazon"], sw.ORDER)
    assert sw.auto_tags(Rules(), title="Ihr Kontoauszug", sender="Bank", address="info@bank.example") == ([], "")
    assert sw.auto_tags(Rules(), title="Neuigkeiten", sender="Verein", address="news@verein.example", bulk=True) == (["Newsletter"], sw.BULK)
    # was du fuer den Absender gesetzt hast, geht vor; die Art bleibt erkannt (fuer den Routine-Weg)
    assert sw.auto_tags(Rules({"@amazon": ["Einkauf", "Amazon"]}), **order) == (["Einkauf", "Amazon"], sw.ORDER)
