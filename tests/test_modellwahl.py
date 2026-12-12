from brainmanager.core import einstellungen, modellwahl

STANDARD = "ollama:qwen3.5:4b"
ALL = [STANDARD, "ollama:gemma4:e4b", "llamacpp:gemma4-26b-a4b", "llamacpp:qwen4-35b", "llamacpp:bonsai-2.5-27b"]


def test_each_task_gets_the_measured_best_model_that_this_machine_has(tmp_path, monkeypatch):
    monkeypatch.setenv("BM_EINSTELLUNGEN_DATEI", str(tmp_path / "einst.json"))
    assert [modellwahl.chosen(task, ALL, STANDARD) for task in ("briefe", "mails", "vertraege", "chat")] == [
        "llamacpp:qwen4-35b", "ollama:gemma4:e4b", STANDARD, "llamacpp:qwen4-35b"]
    # ein Rechner ohne die grossen Modelle (Laptop): alles macht das Standardmodell
    assert [modellwahl.chosen(task, [STANDARD], STANDARD) for task in modellwahl.TASKS] == [STANDARD] * 4
    assert modellwahl.chosen("stapel-trennen", ALL, STANDARD) == STANDARD   # Aufgaben ohne eigene Einstellung


def test_your_choice_wins_while_the_model_is_there(tmp_path, monkeypatch):
    monkeypatch.setenv("BM_EINSTELLUNGEN_DATEI", str(tmp_path / "einst.json"))
    einstellungen.put(modellwahl.key("mails"), "llamacpp:bonsai-2.5-27b")
    assert modellwahl.stored("mails") == "llamacpp:bonsai-2.5-27b" and modellwahl.stored("briefe") == ""
    assert modellwahl.chosen("mails", ALL, STANDARD) == "llamacpp:bonsai-2.5-27b"
    assert modellwahl.chosen("briefe", ALL, STANDARD) == "llamacpp:qwen4-35b"   # jede Aufgabe fuer sich
    # der Server ist aus: Die Arbeit bleibt nicht liegen, es gilt die Voreinstellung
    assert modellwahl.chosen("mails", ALL[:2], STANDARD) == "ollama:gemma4:e4b"
    einstellungen.put(modellwahl.key("mails"), "")
    assert modellwahl.chosen("mails", ALL, STANDARD) == "ollama:gemma4:e4b"


def test_the_second_reader_is_a_big_model():
    assert modellwahl.second("llamacpp:gemma4-26b-a4b", ALL) == "llamacpp:gemma4-26b-a4b"   # das fuer neue Schreiben, wenn es gross ist
    assert modellwahl.second(STANDARD, ALL) == "llamacpp:qwen4-35b"
    assert modellwahl.second(STANDARD, [STANDARD, "llamacpp:bonsai-2.5-27b"]) == "llamacpp:bonsai-2.5-27b"
    assert modellwahl.second(STANDARD, [STANDARD, "llamacpp:neu-9b"]) == "llamacpp:neu-9b"
    assert modellwahl.second(STANDARD, [STANDARD, "ollama:gemma4:e4b"]) == ""


def test_bulk_imports_and_mail_attachments_count_as_mail_work():
    assert [modellwahl.task_for_import(kind) for kind in ("scan", "upload", None, "ordner", "skript", "nachzug", "mail")] == [
        "briefe", "briefe", "briefe", "mails", "mails", "mails", "mails"]
