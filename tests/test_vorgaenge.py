from datetime import date

import pytest

from brainmanager.core import einstellungen, policy, vorgaenge
from brainmanager.core.empfehlung import normalize, recommend
from brainmanager.core.modules import load_modules

TODAY = date(2026, 12, 1)


@pytest.fixture(autouse=True)
def isolated(tmp_path, monkeypatch):
    monkeypatch.setenv("BM_EINSTELLUNGEN_DATEI", str(tmp_path / "einstellungen.json"))
    monkeypatch.delenv("BM_LOCAL_ONLY_CATEGORIES", raising=False)


def test_names_match_regardless_of_spelling():
    assert vorgaenge.key_of("Steuer 2025") == vorgaenge.key_of("steuer  2025") == "steuer2025"
    assert vorgaenge.key_of("Kfz-Versicherung Müller") == vorgaenge.key_of("KFZ Versicherung Mueller")
    assert vorgaenge.key_of("  ") == "" and vorgaenge.clean_name("  Miet \n wohnung ") == "Miet wohnung"
    assert len(vorgaenge.clean_name("x" * 200)) == 80


def test_model_gets_existing_threads_and_suggestion_is_kept():
    seen = {}

    def extract(text, schema, *, instruction):
        seen["instruction"], seen["schema"] = instruction, schema
        return {"aktion": "todo", "titel": "Zahlen", "vorgang": "  mietwohnung \n", "todo": {"schritte": ["a"]},
                "beleg": "Bitte zahlen Sie die Miete bis Freitag"}

    letter = "Sehr geehrter Mieter, bitte zahlen Sie die Miete bis Freitag."
    rec = recommend(extract, letter, "Steckbrief", today=TODAY, threads=["Mietwohnung", "Steuer 2025"])
    assert rec["vorgang"] == "Mietwohnung" and "vorgang" in seen["schema"]["required"]   # genau der vorhandene Name
    assert "Mietwohnung; Steuer 2025" in seen["instruction"]
    # ein Name, den es nicht gibt, wird nicht uebernommen: Die KI erfindet keine Vorgaenge
    assert recommend(extract, letter, "Steckbrief", today=TODAY, threads=["Steuer 2025"])["vorgang"] == ""
    recommend(extract, letter, "Steckbrief", today=TODAY)
    assert "Die vorhandenen Vorgaenge:" not in seen["instruction"] and "noch keine Vorgaenge" in seen["instruction"]


def test_revision_does_not_lose_the_thread():
    def extract(text, schema, *, instruction):
        return {"aktion": "ablegen", "titel": "Ablegen", "vorgang": ""}
    rec = recommend(extract, "T", "S", today=TODAY, feedback="anders", previous={"aktion": "todo", "vorgang": "Knie"})
    assert rec["vorgang"] == "Knie"
    assert normalize({"aktion": "todo", "titel": "x"}, TODAY)["vorgang"] == ""


def test_sensitive_categories_are_locked_until_released():
    assert policy.local_only_categories() == {"Gesundheit", "Steuer", "Bank", "Familie"}
    einstellungen.put(policy.RELEASE + "Steuer", True)          # ausdruecklich freigegeben
    einstellungen.put(policy.RELEASE + "Wohnen", False)         # ausdruecklich gesperrt
    assert policy.local_only_categories() == {"Gesundheit", "Bank", "Wohnen", "Familie"}
    assert policy.cloud_view({"paperless_id": 1, "kategorie": "Gesundheit", "titel": "Befund"})["nur_lokal"] is True
    assert policy.cloud_view({"paperless_id": 2, "kategorie": "Steuer", "titel": "Bescheid"})["nur_lokal"] is False


def test_release_switches_are_declared_with_safe_defaults():
    settings = {s["schluessel"]: s for s in load_modules()["briefe"].settings()}
    assert settings[policy.RELEASE + "Gesundheit"]["standard"] is False
    assert settings[policy.RELEASE + "Bank"]["standard"] is False
    assert settings[policy.RELEASE + "Wohnen"]["standard"] is True
    assert settings["cloud.vertraege"]["standard"] is False and settings["cloud.vorgaenge"]["standard"] is True
    assert list(settings)[:4] == [policy.RELEASE + c for c in ("Bank", "Familie", "Gesundheit", "Steuer")]   # die gesperrten zuerst


def test_addresses_are_kind_and_number_and_reject_anything_else():
    from brainmanager.core import adressen
    assert adressen.parse(" Brief:412 ") == ("brief", 412) and adressen.make("vorgang", 3) == "vorgang:3"
    assert adressen.of_task({"id": 9, "dokument_id": 412}) == "brief:412"
    assert adressen.of_task({"aufgabe_id": 9, "eintrag_id": 88, "quelle": "mail"}) == "mail:88"
    assert adressen.of_task({"id": 9}) == "aufgabe:9"
    for bad in ("", "brief", "brief:0", "brief:-1", "brief:1; DROP", "haus:3", "brief:12345678901"):
        try:
            adressen.parse(bad)
        except ValueError:
            continue
        raise AssertionError(f"{bad!r} darf keine Adresse sein")


def test_addresses_are_found_in_a_message_and_events_get_a_stable_key():
    from brainmanager.core import adressen
    assert adressen.find_all("Vergleiche brief:412 mit Vertrag:7, nicht mit xbrief:9 oder brief:412.") == ["brief:412", "vertrag:7"]
    assert adressen.find_all("um 10:30 Uhr, http://host:8020/x") == []
    same = {"uid": "abc@cal", "beginn": "2026-12-10T09:30", "titel": "Notar"}
    assert adressen.event_key(same) == adressen.event_key({**same, "titel": "Notartermin", "beginn": "2026-12-10T11:00"})   # verschoben am selben Tag: derselbe Termin
    assert adressen.event_key(same) != adressen.event_key({**same, "beginn": "2026-12-17T09:30"})                           # Serientermin: je Tag ein eigener
    assert adressen.event_key({"titel": "A", "beginn": "2026-12-10"}) != adressen.event_key({"titel": "B", "beginn": "2026-12-10"})
