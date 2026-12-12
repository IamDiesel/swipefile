import pytest

from brainmanager.core import einstellungen, kategorien, policy
from brainmanager.modules.briefe import steckbrief


@pytest.fixture(autouse=True)
def isolated(tmp_path, monkeypatch):
    monkeypatch.setenv("BM_KATEGORIEN_DATEI", str(tmp_path / "kategorien.json"))
    monkeypatch.setenv("BM_EINSTELLUNGEN_DATEI", str(tmp_path / "einstellungen.json"))
    monkeypatch.delenv("BM_LOCAL_ONLY_CATEGORIES", raising=False)


def test_family_is_built_in_and_fallback_comes_last():
    names = kategorien.all_names()
    assert "Familie" in names and names[-1] == "Sonstiges"
    assert "- Familie: Kinder, Kita" in steckbrief.instruction()
    assert "Familie" in steckbrief.schema()["properties"]["kategorie"]["enum"]


def test_own_category_reaches_schema_instruction_and_validation():
    kategorien.add("  Garten ", "Pacht, Kleingartenverein,   Wasserrechnung")
    assert kategorien.custom() == [{"name": "Garten", "beschreibung": "Pacht, Kleingartenverein, Wasserrechnung"}]
    assert steckbrief.schema()["properties"]["kategorie"]["enum"][-2:] == ["Garten", "Sonstiges"]
    assert "- Garten: Pacht, Kleingartenverein, Wasserrechnung" in steckbrief.instruction()
    assert steckbrief.Steckbrief.from_model_output({"titel": "x", "kategorie": "Garten"}).kategorie == "Garten"
    assert steckbrief.Steckbrief.from_model_output({"titel": "x", "kategorie": "Erfunden"}).kategorie == "Sonstiges"
    assert "Garten" not in steckbrief.SCHEMA["properties"]["kategorie"]["enum"]   # die Vorlage bleibt unveraendert


@pytest.mark.parametrize("name", ["", "x", "familie", "Sonstiges", "A" * 31, "<script>", "Garten;DROP"])
def test_invalid_or_duplicate_names_are_refused(name):
    with pytest.raises(ValueError):
        kategorien.add(name)


def test_remove_only_own_categories():
    kategorien.add("Garten")
    with pytest.raises(LookupError):
        kategorien.remove("Steuer")
    kategorien.remove("Garten")
    assert kategorien.custom() == []


def test_family_and_own_categories_are_locked_until_released():
    kategorien.add("Garten")
    assert policy.local_only_categories() == {"Gesundheit", "Steuer", "Bank", "Familie", "Garten"}
    einstellungen.put(policy.RELEASE + "Garten", True)
    assert "Garten" not in policy.local_only_categories() and "Familie" in policy.local_only_categories()
