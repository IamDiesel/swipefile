from brainmanager.ai import DataClass
from brainmanager.core import load_modules


def test_briefe_module_loads():
    modules = load_modules()
    assert "briefe" in modules
    briefe = modules["briefe"]
    assert briefe.manifest.data_class is DataClass.LOCAL_ONLY
    assert briefe.status()["zustand"] == "bereit"
    assert list(briefe.sync()) == []


def test_mail_and_calendar_load_unconfigured(monkeypatch):
    for name in ("BM_MAIL_HOST", "BM_MAIL_USER", "BM_MAIL_PASSWORD", "BM_CALDAV_URL",
                 "BM_CALDAV_USER", "BM_CALDAV_PASSWORD"):
        monkeypatch.delenv(name, raising=False)
    modules = load_modules()
    assert modules["mail"].status()["zustand"] == "nicht eingerichtet"
    assert modules["kalender"].status()["zustand"] == "nicht eingerichtet"
    assert list(modules["mail"].sync(frozenset({"a"}))) == []   # ohne Zugang kein Abruf
