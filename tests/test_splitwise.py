import json
from datetime import date
from decimal import Decimal

import httpx
import pytest

from brainmanager.modules.splitwise import splitwise


def transport(log, *, status=200, create_errors=None):
    def handle(request: httpx.Request) -> httpx.Response:
        log.append(request)
        assert request.headers["Authorization"] == "Bearer geheim"
        path = request.url.path.rsplit("/", 1)[-1]
        if status != 200:
            return httpx.Response(status, json={})
        if path == "get_current_user":
            return httpx.Response(200, json={"user": {"id": 7, "first_name": "Max", "last_name": "M"}})
        if path == "get_groups":
            return httpx.Response(200, json={"groups": [{"id": 0, "name": "Ohne Gruppe", "members": []},
                                                        {"id": 55, "name": "Haushaltskasse", "members": [{"id": 7, "first_name": "Max"}, {"id": 9, "first_name": "Sara"}]}]})
        if request.url.path.endswith("get_group/55"):
            return httpx.Response(200, json={"group": {"id": 55, "name": "Haushaltskasse", "members": [{"id": 7, "first_name": "Max"}]}})
        if path == "get_friends":
            return httpx.Response(200, json={"friends": [{"id": 9, "first_name": "Sara"}, {"id": 3, "first_name": "Anton", "last_name": "B"}]})
        if path == "get_expenses":
            return httpx.Response(200, json={"expenses": [
                {"id": 1, "cost": "23.9", "description": "Amazon", "date": "2026-12-03T12:00:00Z", "currency_code": "EUR"},
                {"id": 2, "cost": "23.9", "description": "alt", "date": "2026-12-02T12:00:00Z", "deleted_at": "2026-12-02"},
                {"id": 3, "cost": "50.0", "description": "Ausgleich", "date": "2026-12-02T12:00:00Z", "payment": True}]})
        if path == "create_expense":
            if create_errors:
                return httpx.Response(200, json={"expenses": [], "errors": create_errors})
            return httpx.Response(200, json={"expenses": [{"id": 555}], "errors": {}})
        return httpx.Response(404)
    return httpx.MockTransport(handle)


def test_reads_and_creates():
    log = []
    with splitwise.Client(splitwise.Config("geheim"), transport(log)) as client:
        assert client.me() == {"id": 7, "name": "Max M"}
        assert [f["name"] for f in client.friends()] == ["Anton B", "Sara"]
        near = client.expenses_near(date(2026, 12, 2), friend_id=9)
        assert [e["id"] for e in near] == [1] and near[0]["datum"] == "2026-12-03"
        assert log[-1].url.params["friend_id"] == "9" and log[-1].url.params["dated_after"] == "2026-11-28"
        assert log[-1].url.params["dated_before"] == "2027-03-05" and log[-1].url.params["offset"] == "0"
        assert client.groups() == [{"id": 55, "name": "Haushaltskasse", "mitglieder": [{"id": 7, "name": "Max"}, {"id": 9, "name": "Sara"}]}]
        assert client.group(55)["mitglieder"] == [{"id": 7, "name": "Max"}]
        client.expenses_near(date(2026, 12, 2), group_id=55)
        assert log[-1].url.params["group_id"] == "55" and "friend_id" not in log[-1].url.params
        made = client.create(cost=Decimal("23.90"), description="Amazon", day=date(2026, 12, 2), group_id=55, shares=[
            {"id": 7, "bezahlt": "23.90", "schuldet": "11.95"}, {"id": 9, "bezahlt": "0.00", "schuldet": "11.95"}])
        with pytest.raises(splitwise.SplitwiseError, match="ergibt nicht den Betrag"):
            client.create(cost=Decimal("23.90"), description="x", day=date(2026, 12, 2), shares=[{"id": 7, "bezahlt": "23.90", "schuldet": "1"}])
    assert made == {"id": 555}
    body = json.loads(log[-1].content)
    assert body["cost"] == "23.90" and body["users__0__paid_share"] == "23.90" and body["users__0__owed_share"] == "11.95"
    assert body["users__1__user_id"] == 9 and body["users__1__owed_share"] == "11.95" and body["group_id"] == 55
    assert body["date"] == "2026-12-02T12:00:00Z" and body["currency_code"] == "EUR"


def test_errors_are_readable():
    with pytest.raises(splitwise.SplitwiseError, match="lehnt den API-Schlüssel ab"):
        splitwise.Client(splitwise.Config("geheim"), transport([], status=401)).me()
    with pytest.raises(splitwise.SplitwiseError, match="Kosten fehlen"):
        splitwise.Client(splitwise.Config("geheim"), transport([], create_errors={"base": ["Kosten fehlen"]})).create(
            cost=Decimal("1"), description="x", day=date(2026, 1, 1), shares=[{"id": 1, "bezahlt": "1", "schuldet": "0.5"}, {"id": 2, "bezahlt": "0", "schuldet": "0.5"}])
    with pytest.raises(splitwise.SplitwiseError, match="noch nicht eingerichtet"):
        splitwise.Client(splitwise.Config(""))


def test_check_names_the_account():
    assert splitwise.check(splitwise.Config("geheim"), transport([])) == "Verbunden als Max M, 1 Gruppe und 2 Freunde in Splitwise."


def test_pages_through_many_expenses(monkeypatch):
    monkeypatch.setattr(splitwise, "PAGE", 2)
    seen = []
    def handle(request):
        seen.append(int(request.url.params["offset"]))
        rows = [{"id": i, "cost": "1", "date": "2026-12-02"} for i in range(5)][int(request.url.params["offset"]):][:2]
        return httpx.Response(200, json={"expenses": rows})
    with splitwise.Client(splitwise.Config("geheim"), httpx.MockTransport(handle)) as client:
        assert [e["id"] for e in client.expenses_near(date(2026, 12, 2))] == [0, 1, 2, 3, 4]
    assert seen == [0, 2, 4]
