from datetime import date

from brainmanager.core import auftrag, wissen

TODAY = date(2026, 12, 1)


def test_cleaning_and_keys():
    assert wissen.clean("  Vermieter ", " Herr   Beispiel,\nnur per Brief ") == ("Vermieter", "Herr Beispiel, nur per Brief")
    assert wissen.clean("", "Der Hausarzt sitzt in der Lindenstraße")[0] == "Der Hausarzt sitzt in"
    assert wissen.key_of("Haus-Arzt!") == wissen.key_of("haus arzt")
    assert wissen.words("Mein Vermieter ist nur per Brief erreichbar") == {"vermieter", "brief", "erreichbar"}
    try:
        wissen.clean("x", " ")
    except wissen.KnowledgeError:
        pass
    else:
        raise AssertionError("leerer Eintrag angenommen")


def test_cosine_and_block():
    assert round(wissen._cosine([1, 0], [1, 0]), 3) == 1 and wissen._cosine([1, 0], [0, 1]) == 0 and wissen._cosine([], [1]) == 0
    entries = [{"thema": "Vermieter", "text": "Herr Beispiel, Tel. 0301234567"}]
    assert wissen.block(entries) == "- Vermieter: Herr Beispiel, Tel. 0301234567"
    assert wissen.block(entries, lambda text: text.replace("0301234567", "[Nummer]")).endswith("[Nummer]")


def test_chat_proposes_knowledge_only_as_a_proposal_and_sees_stored_knowledge():
    seen = {}

    def converse(text, schema, *, instruction, images):
        seen.update(text=text, schema=schema, instruction=instruction)
        return {"antwort": "Das merke ich mir gern.", "vertraege": [], "aufgaben": [],
                "merken": [{"thema": " Vermieter ", "text": "Der Vermieter ist nur per Brief erreichbar."}, {"thema": "x", "text": ""}, "kaputt"]}

    out = auftrag.chat(converse, [], "Merk dir: Mein Vermieter ist nur per Brief erreichbar", "", TODAY,
                       knowledge="- Hausarzt: Praxis Dr. Muster")
    assert out["merken"] == [{"thema": "Vermieter", "text": "Der Vermieter ist nur per Brief erreichbar."}]
    assert "WISSEN:\n- Hausarzt: Praxis Dr. Muster" in seen["text"] and "merken" in seen["schema"]["required"]
    assert "merk dir" in seen["instruction"] and "Keine Passwoerter" in seen["instruction"]


class FakeConn:
    """Liefert feste Zeilen fuer die Auswahl passender Eintraege."""
    def __init__(self, rows): self.rows, self.used = rows, []
    def execute(self, sql, params=None):
        if sql.startswith("SELECT"): return type("R", (), {"fetchall": lambda _: self.rows})()
        self.used = params[0]
    def commit(self): pass


ROWS = [(1, "Vermieter", "Der Vermieter Herr Beispiel ist nur per Brief erreichbar.", False, None),
        (2, "Hausarzt", "Hausarzt ist Praxis Dr. Muster, Termine nur telefonisch.", False, None),
        (3, "Unterschrift", "Schreiben immer mit vollem Namen unterschreiben.", True, None),
        (4, "Zählerstand", "Den Zählerstand meldet man den Stadtwerken über das Kundenportal.", False, None)]


def test_relevant_entries_for_short_questions_and_long_letters():
    conn = FakeConn(ROWS)
    found = [e["thema"] for e in wissen.relevant(conn, "Wie erreiche ich meinen Vermieter?")]
    assert found == ["Unterschrift", "Vermieter"] and conn.used == [3, 1]   # wichtige immer, dann das Passende
    assert [e["thema"] for e in wissen.relevant(conn, "Wann hat der Arzt Sprechstunde?", note_use=False)] == ["Unterschrift", "Hausarzt"]
    letter = "Eigene Aufgabe des Nutzers, es gibt kein Schreiben dazu. Aufgabe: Zählerstand melden. " + "Sehr geehrte Damen und Herren, anbei die Abrechnung. " * 20
    assert "Zählerstand" in [e["thema"] for e in wissen.relevant(conn, letter, note_use=False)]
    assert [e["thema"] for e in wissen.relevant(conn, "Wie wird das Wetter morgen?", note_use=False)] == ["Unterschrift"]


def test_embeddings_help_when_words_differ():
    rows = [(1, "Auto", "Der Wagen steht in der Tiefgarage, Stellplatz 14.", False, [1.0, 0.0]),
            (2, "Garten", "Die Laube hat kein fließendes Wasser.", False, [0.0, 1.0])]
    embed = lambda texts: [[0.9, 0.1]]
    assert [e["thema"] for e in wissen.relevant(FakeConn(rows), "Wo parkt mein Pkw?", embed=embed, note_use=False)] == ["Auto"]
