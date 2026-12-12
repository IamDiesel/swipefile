"""Schreibende Anfragen nur von der App selbst, und nicht beliebig gross."""

from brainmanager.core import herkunft

HOST = {"host": "192.168.1.20:8020"}


def test_own_page_and_programs_without_browser_pass():
    assert herkunft.check("POST", "/api/aufgaben", {**HOST, "origin": "http://192.168.1.20:8020"}) is None
    assert herkunft.check("POST", "/cloud/ordnen", HOST) is None                    # MCP-Server: keine Herkunft
    assert herkunft.check("GET", "/api/aufgaben", {**HOST, "origin": "https://boese.example"}) is None   # Lesen aendert nichts
    assert herkunft.check("POST", "/api/aufgaben", {**HOST, "origin": "HTTP://192.168.1.20:8020", "sec-fetch-site": "same-origin"}) is None


def test_foreign_page_is_refused_for_every_changing_method():
    for method in ("POST", "PUT", "PATCH", "DELETE"):
        assert herkunft.check(method, "/api/import/dateien", {**HOST, "origin": "https://boese.example"}) == (403, herkunft.FOREIGN)
    assert herkunft.check("POST", "/api/scan/datei", {**HOST, "origin": "http://192.168.1.20:9999"})[0] == 403     # anderer Port: andere Seite
    assert herkunft.check("POST", "/api/aufgaben", {**HOST, "sec-fetch-site": "cross-site"})[0] == 403             # ohne Herkunft, aber vom Browser als fremd gemeldet
    assert herkunft.check("POST", "/api/aufgaben", {**HOST, "origin": "null"})[0] == 403


def test_share_target_and_proxy_still_work(monkeypatch):
    assert herkunft.check("POST", herkunft.SHARE_TARGET, {**HOST, "origin": "null"}) is None
    assert herkunft.check("POST", herkunft.SHARE_TARGET, {**HOST, "origin": "https://boese.example"})[0] == 403
    proxied = {"host": "brainmanager:8000", "x-forwarded-host": "brain.example.org", "origin": "https://brain.example.org"}
    assert herkunft.check("POST", "/api/aufgaben", proxied) is None
    monkeypatch.setenv("BM_ALLOWED_ORIGINS", "https://brain.example.org, heimpc.local:8020")
    assert herkunft.check("POST", "/api/aufgaben", {"host": "intern:8000", "origin": "https://brain.example.org"}) is None
    assert herkunft.check("POST", "/api/aufgaben", {"host": "intern:8000", "origin": "http://heimpc.local:8020"}) is None
    assert herkunft.check("POST", "/api/aufgaben", {"host": "intern:8000", "origin": "https://anders.example"})[0] == 403


def test_size_limits_depend_on_what_the_request_may_carry():
    big, huge = str(2 * 1024 * 1024), str(40 * 1024 * 1024)
    assert herkunft.check("POST", "/api/aufgaben", {**HOST, "content-length": big}) == (413, herkunft.TOO_LARGE)
    assert herkunft.check("POST", "/api/chat", {**HOST, "content-length": big}) is None          # Bilder im Gespraech
    assert herkunft.check("POST", "/api/aufgaben/5/frage", {**HOST, "content-length": big}) is None
    assert herkunft.check("POST", "/api/chat", {**HOST, "content-length": huge})[0] == 413
    assert herkunft.check("POST", "/api/import/dateien", {**HOST, "content-length": huge}) is None   # Dateien: eigene Grenze
    assert herkunft.check("POST", "/api/aufgaben", {**HOST, "content-length": "abc"}) is None
