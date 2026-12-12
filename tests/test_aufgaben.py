from datetime import date

from brainmanager.core.aufgaben import ACTIONS, STATES, proposal_from

TODAY = date(2026, 11, 30)


def doc(**extra):
    return {"paperless_id": 7, "titel": "Beitragsrechnung", "absender": "Nordlicht",
            "datum": date(2026, 11, 5), "frist": None, "handlung": "", **extra}


def test_no_action_no_proposal():
    assert proposal_from(doc(), TODAY) is None
    assert proposal_from(doc(handlung="Keine Handlung erforderlich."), TODAY) is None


def test_proposal_carries_source_and_due_date():
    p = proposal_from(doc(handlung="148,60 EUR ueberweisen", frist=date(2026, 12, 15)), TODAY)
    assert p["paperless_id"] == 7 and p["faellig"] == date(2026, 12, 15)
    assert "Beitragsrechnung" in p["grund"] and "Nordlicht" in p["grund"]
    assert "abgelaufen" not in p["grund"]


def test_past_deadline_is_flagged():
    p = proposal_from(doc(handlung="Steuererklaerung abgeben", frist=date(2021, 12, 31)), TODAY)
    assert "abgelaufen" in p["grund"] and "31.12.2021" in p["grund"]


def test_actions_map_to_known_states():
    assert ACTIONS["annehmen"] == "angenommen" and ACTIONS["verwerfen"] == "verworfen"
    assert set(ACTIONS.values()) <= STATES


def test_far_future_date_is_not_a_due_date():
    p = proposal_from(doc(handlung="Beleg ablegen", frist=date(2056, 10, 1)), TODAY)
    assert p["faellig"] is None


def test_restack_wish_reaches_the_ai_for_own_tasks():
    from datetime import date
    from brainmanager.core import aufgaben

    task = {"id": 7, "quelle": "eigen", "titel": "Fitnessstudio kündigen", "notiz": "Vertrag endet im März",
            "empfehlung": {"aktion": "todo", "titel": "Fitnessstudio kündigen", "vorgang": "Sport"}}
    seen, saved = {}, {}

    class Conn:
        def commit(self): pass

    def extract(text, schema, *, instruction):
        seen.update(text=text, instruction=instruction)
        return {"aktion": "email", "titel": "Fitnessstudio kündigen", "begruendung": "Kündigung per Mail ist am schnellsten.",
                "email": {"an": "", "betreff": "Kündigung", "text": "Hiermit kündige ich."}}

    old_knowledge, aufgaben.with_knowledge = aufgaben.with_knowledge, lambda conn, brief, text: brief + "\nWISSEN: FitPoint kündigt man per E-Mail"
    old = (aufgaben.get_task, aufgaben.save_recommendation, aufgaben.add_to_history)
    aufgaben.get_task = lambda conn, task_id: task
    aufgaben.save_recommendation = lambda conn, task_id, rec: saved.update(rec=rec)
    aufgaben.add_to_history = lambda conn, task_id, role, text: saved.update(note=text)
    try:
        rec = aufgaben.rework(Conn(), extract, 7, "per E-Mail kündigen", today=date(2026, 12, 1))
    finally:
        aufgaben.get_task, aufgaben.save_recommendation, aufgaben.add_to_history = old
        aufgaben.with_knowledge = old_knowledge
    assert rec["aktion"] == "email" and saved["rec"] is rec and saved["note"].startswith("Neuer Vorschlag")
    assert "Eigene Aufgabe des Nutzers" in seen["text"] and "Vertrag endet im März" in seen["text"]
    assert "per E-Mail kündigen" in seen["text"] + seen["instruction"]
    assert rec["vorgang"] == "Sport" and "FitPoint kündigt man per E-Mail" in seen["text"]
