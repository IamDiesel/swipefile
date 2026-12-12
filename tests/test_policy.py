from datetime import date

from brainmanager.core.policy import Pseudonyms, cloud_view, redact


def test_redact_removes_identifiers_keeps_dates_and_amounts():
    text = ("Kundennummer 4711-081599, IBAN DE89 3704 0044 0532 0130 00, faellig am 03.12.2026, "
            "Betrag 1.187,43 EUR, Steuernummer 99/123/45678.")
    out = redact(text)
    assert "4711" not in out and "3704" not in out and "45678" not in out
    assert "03.12.2026" in out and "1.187,43" in out


def test_redact_removes_address_and_mail():
    out = redact("Max Mustermann, Beispielweg 7, 12345 Musterstadt, max@example.org")
    assert "Beispielweg" not in out and "12345" not in out and "example.org" not in out


def test_redact_owner_name(monkeypatch):
    monkeypatch.setenv("BM_OWNER_NAMES", "Mustermann")
    assert "Mustermann" not in redact("Sehr geehrter Herr Mustermann")


def test_local_only_category_hides_content():
    view = cloud_view({"paperless_id": 5, "kategorie": "Gesundheit", "titel": "Befund XY",
                       "datum": date(2026, 3, 1), "kurzfassung": "geheim"})
    assert view == {"id": 5, "adresse": "brief:5", "kategorie": "Gesundheit", "nur_lokal": True, "jahr": 2026,
                    "hinweis": view["hinweis"]}
    assert "Befund" not in str(view) and "geheim" not in str(view)


def test_other_category_gives_redacted_steckbrief():
    view = cloud_view({"paperless_id": 7, "kategorie": "Versicherung", "titel": "Beitragsrechnung",
                       "absender": "Nordlicht", "datum": date(2026, 11, 5), "betrag_eur": 148.6,
                       "kurzfassung": "Vertrag HR-2291774 kostet 148,60 EUR.", "frist": None})
    assert view["nur_lokal"] is False and view["betrag_eur"] == 148.6
    assert "2291774" not in view["kurzfassung"] and "148,60" in view["kurzfassung"]


def test_local_only_set_is_configurable(monkeypatch):
    monkeypatch.setenv("BM_LOCAL_ONLY_CATEGORIES", "Versicherung")
    assert cloud_view({"paperless_id": 1, "kategorie": "Versicherung"})["nur_lokal"] is True
    assert cloud_view({"paperless_id": 2, "kategorie": "Gesundheit", "titel": "x"})["nur_lokal"] is False


def test_pseudonyms_replace_and_restore():
    text = ("Herrn Max Mustermann, Beispielweg 7, 12345 Musterstadt. Kundennummer 4711-081599. "
            "Max Mustermann zahlt 187,43 EUR bis 03.12.2026. Mail: max@example.org")
    pseudo = Pseudonyms()
    safe = pseudo.apply(text, {"personen": ["Max Mustermann"], "anschriften": [], "kennungen": []})
    for secret in ("Mustermann", "Beispielweg", "12345", "4711", "example.org"):
        assert secret not in safe
    assert "187,43" in safe and "03.12.2026" in safe
    assert safe.count("[Person 1]") == 2            # dieselbe Person, derselbe Platzhalter
    assert pseudo.restore(safe) == text


def test_pseudonyms_keep_numbering_across_calls():
    pseudo = Pseudonyms()
    pseudo.apply("Anna Beispiel", {"personen": ["Anna Beispiel"]})
    again = Pseudonyms(pseudo.mapping)
    out = again.apply("Anna Beispiel und Bernd Probe", {"personen": ["Bernd Probe", "Anna Beispiel"]})
    assert out == "[Person 1] und [Person 2]"


def test_pseudonyms_ignore_hallucinated_entities():
    pseudo = Pseudonyms()
    assert pseudo.apply("Nur dieser Satz.", {"personen": ["Erfunden Niemand"]}) == "Nur dieser Satz."
    assert pseudo.mapping == {}


def test_master_switch_beats_every_release(tmp_path, monkeypatch):
    from brainmanager.core import einstellungen, policy

    monkeypatch.setenv("BM_EINSTELLUNGEN_DATEI", str(tmp_path / "e.json"))
    monkeypatch.setenv("BM_KATEGORIEN_DATEI", str(tmp_path / "k.json"))
    assert "Gesundheit" in policy.local_only_categories() and "Sonstiges" not in policy.local_only_categories()
    assert not policy.cloud_may(policy.PROPOSE) and policy.cloud_may("cloud.vorgaenge", True)
    einstellungen.put(policy.PROPOSE, True)
    einstellungen.put(policy.RELEASE + "Gesundheit", True)
    assert policy.cloud_may(policy.PROPOSE) and "Gesundheit" not in policy.local_only_categories()
    einstellungen.put(policy.BLOCKED, True)   # der Hauptschalter schlaegt jede einzelne Freigabe
    assert policy.cloud_blocked()
    assert {"Gesundheit", "Sonstiges"} <= policy.local_only_categories()
    assert not policy.cloud_may(policy.PROPOSE) and not policy.cloud_may("cloud.vorgaenge", True)
    einstellungen.put(policy.BLOCKED, False)   # die Auswahl ist danach unveraendert wieder da
    assert policy.cloud_may(policy.PROPOSE) and "Gesundheit" not in policy.local_only_categories()


def test_settings_are_grouped_and_default_off():
    from brainmanager.core import chatmodelle, policy

    items = [*policy.core_settings(), *chatmodelle.settings()]
    assert all(not item["standard"] for item in items)
    assert {item["gruppe"] for item in items} <= set(policy.GROUPS)
    assert items[0]["schluessel"] == policy.BLOCKED and items[0]["gruppe"] == policy.GROUP_MAIN


def test_knowledge_has_three_levels(tmp_path, monkeypatch):
    from brainmanager.core import einstellungen, policy

    monkeypatch.setenv("BM_EINSTELLUNGEN_DATEI", str(tmp_path / "e.json"))
    assert policy.knowledge_mode() == "lokal" and policy.claude_reads_knowledge() == ""
    einstellungen.put(policy.KNOWLEDGE_ALL, True)   # allein bewirkt der zweite Schalter nichts
    assert policy.knowledge_mode() == "lokal" and policy.claude_reads_knowledge() == ""
    policy.set_knowledge_mode("online")
    assert policy.claude_reads_knowledge() == "online" and not einstellungen.get(policy.KNOWLEDGE_ALL)
    policy.set_knowledge_mode("alles")
    assert policy.claude_reads_knowledge() == "alles"
    einstellungen.put(policy.BLOCKED, True)
    assert policy.knowledge_mode() == "alles" and policy.claude_reads_knowledge() == ""   # Auswahl bleibt, Wirkung ist weg
    assert policy.KNOWLEDGE_ALL in policy.ONLY_SINGLY


def test_every_list_in_an_answer_schema_has_an_upper_bound():
    """Ohne maxItems darf ein Modell eine Liste endlos fuellen: Gemma 4 26B schrieb "email" in Schleife, bis die
    Antwort abgeschnitten und unlesbar war. Gilt fuer jedes Schema, das an ein Modell geht."""
    from brainmanager.core import auftrag, empfehlung, policy, vertraege
    from brainmanager.modules.briefe import splitter, steckbrief

    def unbounded(node, path=""):
        if isinstance(node, dict):
            if node.get("type") == "array" and "maxItems" not in node:
                yield path
            for key, value in node.items():
                yield from unbounded(value, f"{path}.{key}")
        elif isinstance(node, list):
            for value in node:
                yield from unbounded(value, path)

    schemas = {"empfehlung": empfehlung.SCHEMA, "gespraech": empfehlung.DISCUSS_SCHEMA, "steckbrief": steckbrief.SCHEMA, "personen": policy.ENTITY_SCHEMA,
               "auftrag": auftrag.SCHEMA, "chat": auftrag.CHAT_SCHEMA, "chat-archiv": auftrag.CHAT_SCHEMA_ARCHIVE, "vertrag": vertraege.EXTRACT_SCHEMA,
               "vertrag-beobachten": vertraege.OBSERVE_SCHEMA, "trennung": splitter.BOUNDARY_SCHEMA}
    assert {name: list(unbounded(schema)) for name, schema in schemas.items() if list(unbounded(schema))} == {}
