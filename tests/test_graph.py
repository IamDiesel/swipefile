from brainmanager.core import graph


def sample() -> graph.Graph:
    g = graph.Graph()
    g.node("vorgang:1", "vorgang", "Hauskauf", "Wohnen", status="aktiv")
    g.node("vertrag:2", "vertrag", "Baufinanzierung", "Sparbank", status="aktiv")
    g.node("absender:sparbank", "absender", "Sparbank")
    g.node("schlagwort:zinsen", "schlagwort", "Zinsen")
    g.node("mail:10", "mail", "Zinsangebot", "Sparbank", "2026-11-30")
    g.node("mail:11", "mail", "Tilgungsplan", "Sparbank", "2026-11-20")
    g.node("brief:12", "brief", "Grundbuchauszug", "Notariat", "2026-10-01")
    g.node("termin:3", "termin", "Notartermin", "Notariat", "2026-12-10")
    g.edge("mail:10", "vorgang:1", "vorgang")
    g.edge("mail:10", "vertrag:2", "vertrag")
    g.edge("mail:11", "vertrag:2", "vertrag")
    g.edge("vertrag:2", "vorgang:1", "vorgang")
    g.edge("termin:3", "vorgang:1", "vorgang")
    g.edge("brief:12", "vorgang:1", "vorgang", firm=False, aufgabe_id=7)
    for mail in ("mail:10", "mail:11"):
        g.edge(mail, "absender:sparbank", "absender")
    g.edge("mail:10", "schlagwort:zinsen", "schlagwort")
    return g


def ids(view: dict) -> set[str]:
    return {node["id"] for node in view["knoten"]}


def test_edges_need_both_nodes_and_a_confirmed_one_wins():
    g = sample()
    g.edge("mail:10", "mail:99", "vorgang")
    g.edge("mail:10", "mail:10", "vorgang")
    assert "mail:99" not in g.adj["mail:10"] and "mail:10" not in g.adj["mail:10"]
    g.edge("brief:12", "vorgang:1", "vorgang")           # bestaetigt ersetzt vermutet
    assert g.adj["brief:12"]["vorgang:1"]["fest"] is True
    g.edge("brief:12", "vorgang:1", "vorgang", firm=False)   # und bleibt es
    assert g.adj["vorgang:1"]["brief:12"]["fest"] is True
    assert g.nodes["absender:sparbank"]["adresse"] is None and g.nodes["mail:10"]["adresse"] == "mail:10"


def test_around_shows_one_or_two_steps_and_marks_what_is_hidden():
    g = sample()
    one = graph.around(g, "vorgang:1")
    assert ids(one) == {"vorgang:1", "mail:10", "vertrag:2", "termin:3", "brief:12"}
    by = {node["id"]: node for node in one["knoten"]}
    assert by["vorgang:1"]["tiefe"] == 0 and by["vertrag:2"]["tiefe"] == 1 and by["vertrag:2"]["mehr"] == 1   # mail:11 fehlt noch
    two = graph.around(g, "vorgang:1", depth=2)
    assert {"mail:11", "absender:sparbank", "schlagwort:zinsen"} <= ids(two)
    guess = [edge for edge in one["kanten"] if not edge["fest"]]
    assert len(guess) == 1 and guess[0]["aufgabe_id"] == 7
    assert "brief:12" not in ids(graph.around(g, "vorgang:1", guessed=False))


def test_around_filters_kinds_but_keeps_the_center():
    g = sample()
    view = graph.around(g, "mail:10", kinds={"vorgang", "vertrag"})
    assert ids(view) == {"mail:10", "vorgang:1", "vertrag:2"}
    try:
        graph.around(g, "mail:404")
    except LookupError as exc:
        assert "mail:404" in str(exc)
    else:
        raise AssertionError("unbekannte Mitte muss abgelehnt werden")


def test_wide_hubs_are_not_fanned_out_in_the_second_step():
    g = sample()
    for number in range(30):
        g.node(f"mail:{100 + number}", "mail", f"Werbung {number}", "Sparbank", "2026-01-01")
        g.edge(f"mail:{100 + number}", "absender:sparbank", "absender")
    two = graph.around(g, "mail:10", depth=2)
    assert "mail:100" not in ids(two) and {node["id"]: node for node in two["knoten"]}["absender:sparbank"]["mehr"] >= 30
    assert "mail:100" in ids(graph.around(g, "absender:sparbank"))   # als Mitte faechert er auf


def test_overview_shows_hubs_with_counts_and_shared_entries():
    g = sample()
    view = graph.overview(g)
    by = {node["id"]: node for node in view["knoten"]}
    assert set(by) == {"vorgang:1", "vertrag:2", "absender:sparbank"} and view["mitte"] is None
    assert by["vorgang:1"]["anzahl"] == 2 and by["vertrag:2"]["anzahl"] == 2 and by["absender:sparbank"]["anzahl"] == 2   # der Vorschlag zaehlt nicht
    edges = {frozenset((edge["von"], edge["zu"])): edge for edge in view["kanten"]}
    assert edges[frozenset(("vorgang:1", "vertrag:2"))]["art"] == "vorgang"
    shared = edges[frozenset(("vertrag:2", "absender:sparbank"))]
    assert shared["art"] == "gemeinsam" and shared["gewicht"] == 2
    assert "schlagwort:zinsen" not in by and graph.overview(g, kinds={"schlagwort"})["knoten"] == []   # ein Schlagwort mit nur einem Eintrag bleibt weg


def test_find_prefers_names_and_hubs():
    g = sample()
    hits = [node["id"] for node in graph.find(g, ("sparbank",))]
    assert hits[0] == "absender:sparbank" and {"vertrag:2", "mail:10", "mail:11"} <= set(hits)
    assert [node["id"] for node in graph.find(g, ("zins", "angebot"))] == ["mail:10"] and graph.find(g, ("",)) == []
    assert graph.counts(g)["knoten"] == 8 and graph.counts(g)["je_art"]["mail"] == 2
    assert graph.cutoff(None) == "" and len(graph.cutoff(30)) == 10


def test_limits_come_from_the_settings_without_an_upper_bound(tmp_path, monkeypatch):
    monkeypatch.setenv("BM_EINSTELLUNGEN_DATEI", str(tmp_path / "einstellungen.json"))
    assert graph.limits() == graph.stored_limits() == {"nachbarn": 40, "weitere": 10, "knoten": 170, "uebersicht": 40}
    assert graph.set_limit("nachbarn", 80) == 80 and graph.set_limit("knoten", 1) == 2 and graph.set_limit("weitere", 99999) == 99999
    assert graph.set_limit("uebersicht", 0) == 0 and graph.set_limit("nachbarn", -5) == 0          # 0 oder weniger: keine Grenze
    assert graph.stored_limits() == {"nachbarn": 0, "weitere": 99999, "knoten": 2, "uebersicht": 0}
    assert graph.limits() == {"nachbarn": graph.NO_LIMIT, "weitere": 99999, "knoten": 2, "uebersicht": graph.NO_LIMIT}
    by = {item["schluessel"]: item for item in graph.describe_limits()}
    assert by["nachbarn"]["wert"] == 0 and by["nachbarn"]["ohne_grenze"] is True and by["nachbarn"]["standard"] == 40 and by["knoten"]["min"] == 2
    assert "max" not in by["knoten"]
    try:
        graph.set_limit("quatsch", 3)
    except LookupError:
        pass
    else:
        raise AssertionError("unbekannte Grenze muss abgelehnt werden")


def test_without_limits_everything_is_shown():
    g = sample()
    for number in range(300):
        g.node(f"mail:{100 + number}", "mail", f"Werbung {number}", "Sparbank", "2026-01-01")
        g.edge(f"mail:{100 + number}", "absender:sparbank", "absender")
    free = {name: graph.NO_LIMIT for name in graph.LIMITS}
    view = graph.around(g, "absender:sparbank", caps=free)
    assert len(view["knoten"]) == 303 and view["gekuerzt"] is False        # der Absender und alle 302 Mails
    assert len(graph.around(g, "mail:10", depth=2, caps=free)["knoten"]) < 20   # breite Sammelpunkte faechern im zweiten Schritt trotzdem nicht auf


def test_caps_shorten_the_neighbourhood_and_the_overview():
    g = sample()
    for number in range(30):
        g.node(f"mail:{100 + number}", "mail", f"Werbung {number}", "Sparbank", f"2026-01-{number + 1:02d}")
        g.edge(f"mail:{100 + number}", "absender:sparbank", "absender")
    caps = {"nachbarn": 5, "weitere": 2, "knoten": 9, "uebersicht": 1}
    one = graph.around(g, "absender:sparbank", caps=caps)
    assert len(one["knoten"]) == 6 and one["gekuerzt"] is True and "mail:10" in ids(one)        # die Mitte und die fuenf neuesten
    assert {node["id"]: node for node in one["knoten"]}["absender:sparbank"]["mehr"] == 27
    two = graph.around(g, "vorgang:1", depth=2, caps=caps)
    assert len(two["knoten"]) <= 9
    assert graph.around(g, "absender:sparbank", caps={**caps, "nachbarn": 300, "knoten": 600})["gekuerzt"] is False
    assert graph.around(g, "absender:sparbank", caps={**caps, "nachbarn": 300})["gekuerzt"] is True   # die Gesamtgrenze gilt auch im ersten Schritt
    assert ids(graph.overview(g, caps=caps)) == {"vorgang:1", "vertrag:2", "absender:sparbank"}   # je Art einer
    g.node("vorgang:5", "vorgang", "Elternzeit", "Familie", status="aktiv")
    assert "vorgang:5" not in ids(graph.overview(g, caps=caps)) and "vorgang:5" in ids(graph.overview(g))


def test_path_finds_the_fewest_steps_and_respects_kinds_and_guesses():
    g = sample()
    way = graph.path(g, "termin:3", "absender:sparbank")
    assert [node["id"] for node in way["knoten"]] == ["termin:3", "vorgang:1", "mail:10", "absender:sparbank"] or \
        [node["id"] for node in way["knoten"]] == ["termin:3", "vorgang:1", "vertrag:2", "absender:sparbank"] or way["schritte"] == 3
    assert way["schritte"] == len(way["kanten"]) == len(way["knoten"]) - 1 and way["mitte"] == "termin:3" and way["ziel"] == "absender:sparbank"
    assert [node["schritt"] for node in way["knoten"]] == list(range(len(way["knoten"])))
    only = graph.path(g, "termin:3", "mail:11", kinds={"vorgang", "vertrag"})
    assert [node["id"] for node in only["knoten"]] == ["termin:3", "vorgang:1", "vertrag:2", "mail:11"]
    assert graph.path(g, "termin:3", "mail:11", kinds={"absender"})["knoten"] == []          # ueber Absender allein kommt man nicht hin
    assert graph.path(g, "brief:12", "vorgang:1")["schritte"] == 1                          # ueber den Vorschlag der KI
    assert graph.path(g, "brief:12", "vorgang:1", guessed=False)["knoten"] == []
    try:
        graph.path(g, "brief:12", "brief:404")
    except LookupError:
        pass
    else:
        raise AssertionError("unbekannte Knoten muessen abgelehnt werden")
