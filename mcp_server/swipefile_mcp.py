"""MCP-Server fuer Claude Desktop: Fragen an das swipefile-Archiv.

Laeuft auf dem Geraet, auf dem Claude Desktop laeuft (PC oder Laptop), und spricht
ueber das Heimnetz mit swipefile. Er liefert nur geschwaerzte Steckbriefe; Dokumente
selbst und alles aus Kategorien der Klasse "nur lokal" bleiben auf dem Rechner.

Voraussetzung:  pip install mcp httpx
Umgebungsvariablen:
  SWIPEFILE_URL       z. B. http://192.168.1.20:8020  (am PC selbst: http://localhost:8020)
  SWIPEFILE_USER      dein Paperless-Benutzer
  SWIPEFILE_PASSWORD  dein Paperless-Passwort
"""

from __future__ import annotations

import os

import httpx
try:  # mcp 2.x
    from mcp.server.mcpserver import MCPServer as _Server
except ImportError:  # mcp 1.x
    from mcp.server.fastmcp import FastMCP as _Server

URL = os.environ.get("SWIPEFILE_URL", os.environ.get("BRAINMANAGER_URL", "http://localhost:8020")).rstrip("/")
AUTH = (os.environ.get("SWIPEFILE_USER", os.environ.get("BRAINMANAGER_USER", "")), os.environ.get("SWIPEFILE_PASSWORD", os.environ.get("BRAINMANAGER_PASSWORD", "")))

mcp = _Server("swipefile")


def _call(method: str, path: str, **kwargs):
    try:
        reply = httpx.request(method, f"{URL}{path}", auth=AUTH, timeout=60, **kwargs)
    except httpx.HTTPError as exc:
        return {"fehler": f"swipefile nicht erreichbar unter {URL}: {exc}"}
    if reply.status_code == 401:
        return {"fehler": "Anmeldung abgelehnt. SWIPEFILE_USER/PASSWORD pruefen."}
    if reply.status_code == 403:
        try:
            reason = reply.json().get("detail", "")
        except ValueError:
            reason = ""
        return {"fehler": reason or "In den swipefile-Einstellungen nicht fuer Claude freigegeben."}
    if reply.status_code >= 400:
        return {"fehler": f"HTTP {reply.status_code}: {reply.text[:200]}"}
    return reply.json()


def _get(path: str, **params):
    return _call("GET", path, params=params)


def _post(path: str, body: dict):
    return _call("POST", path, json=body)


@mcp.tool()
def archiv_suchen(frage: str, anzahl: int = 5):
    """Durchsucht das persoenliche Dokumentenarchiv (Briefe, Rechnungen, Bescheide).

    Liefert je Treffer einen Steckbrief: Titel, Absender, Typ, Kategorie, Datum, Betrag,
    Frist, Kurzfassung. Kennnummern und Adressen sind geschwaerzt. Treffer mit
    "nur_lokal": true duerfen inhaltlich nicht angezeigt werden; nenne dann nur, dass es
    ein solches Dokument gibt und dass es in Paperless einsehbar ist.
    """
    return _get("/cloud/suche", q=frage, limit=anzahl)


@mcp.tool()
def dokument_steckbrief(dokument_id: int):
    """Holt den Steckbrief eines Dokuments anhand der ID aus archiv_suchen."""
    return _get(f"/cloud/dokument/{dokument_id}")


@mcp.tool()
def dokument_auszuege(dokument_id: int, frage: str):
    """Holt bis zu drei kurze, geschwaerzte Textauszuege eines Dokuments, die zur Frage
    passen. Nur nutzen, wenn der Steckbrief die Frage nicht beantwortet."""
    return _get(f"/cloud/abschnitte/{dokument_id}", q=frage)


@mcp.tool()
def eintrag_nachschlagen(adresse: str):
    """Schlaegt einen Eintrag ueber seine Adresse nach. Jeder Eintrag in swipefile hat eine Adresse aus
    Art und Nummer: brief:412, aufgabe:901, vertrag:7, vorgang:3, zahlung:17, splitwise:5 (auch mail:88
    und termin:15, deren Inhalt aber nicht freigegeben ist). Die Adressen stehen in den Ergebnissen der anderen Werkzeuge
    im Feld "adresse"; der Nutzer kann sie auch aus der App kopieren und dir nennen. Zahlungen und Splitwise-Karten
    lassen sich auch ueber ihre UUID nachschlagen."""
    return _call("GET", f"/cloud/adresse/{adresse.strip()}")


@mcp.tool()
def archiv_uebersicht():
    """Zeigt, wie viele Dokumente es je Kategorie gibt und welche Kategorien 'nur lokal' sind."""
    return _get("/cloud/uebersicht")


@mcp.tool()
def vorgaenge_liste():
    """Listet die Vorgaenge (Themenstraenge wie 'Steuer 2025' oder 'Mietwohnung') mit Zahl der
    Eintraege und offenen Aufgaben. Vorgaenge gesperrter Kategorien erscheinen ohne Namen."""
    return _get("/cloud/vorgaenge")


@mcp.tool()
def vorgang_zeitleiste(vorgang_id: int):
    """Zeigt die Zeitleiste eines Vorgangs: Briefe, Mails, Termine, Aufgaben und Notizen in
    zeitlicher Folge, geschwaerzt. Eintraege aus gesperrten Kategorien fehlen."""
    return _get(f"/cloud/vorgang/{vorgang_id}")


@mcp.tool()
def vorgangs_vorschlaege():
    """Listet abgelegte Briefe und Mails, zu denen die lokale KI einen Vorgang vorgeschlagen hat
    und die noch keinem Vorgang zugeordnet sind: aufgabe_id, Art (brief/mail), Titel, Absender,
    Datum, Schlagworte und der vorgeschlagene Vorgangsname. Schreiben gesperrter Kategorien
    erscheinen nur mit ihrer Nummer. Zum Aufraeumen zusammen mit eintraege_ordnen verwenden."""
    return _get("/cloud/vorgangs-vorschlaege")


@mcp.tool()
def ablage_suchen(frage: str = "", schlagwort: str = "", tage: int = -1, anzahl: int = 100):
    """Sucht in den abgelegten Briefen und Mails (ohne Karte oder schon entschieden). `frage`:
    Woerter, die in Titel, Absender oder Schlagworten vorkommen muessen (z. B. "amazon");
    `schlagwort`: genau dieses Schlagwort; `tage`: nur die letzten n Tage (0 = heute, -1 = alle).
    Liefert aufgabe_id, Art, Titel, Absender, Datum und Schlagworte, geschwaerzt."""
    params = {"frage": frage, "schlagwort": schlagwort, "anzahl": anzahl}
    if tage >= 0:
        params["tage"] = tage
    return _get("/cloud/ablage", **params)


@mcp.tool()
def eintraege_ordnen(aufgabe_ids: list[int], vorgang: str = "", ablehnen: bool = False,
                     schlagworte_hinzu: list[str] | None = None, schlagworte_weg: list[str] | None = None):
    """Ordnet mehrere Schreiben auf einmal (hoechstens 200 je Aufruf). `vorgang`: Name eines
    Vorgangs, dem sie zugeordnet werden (er wird angelegt, wenn es ihn nicht gibt; vorhandene
    Namen stehen in vorgaenge_liste). `ablehnen`: den Vorgangs-Vorschlag der lokalen KI verwerfen,
    ohne zuzuordnen. `schlagworte_hinzu` / `schlagworte_weg`: Schlagworte setzen oder entfernen,
    z. B. ["Bestellung", "Amazon"]. Vorgaenge sind fuer Themen gedacht, die sich laenger hinziehen;
    fuer Bestellungen, Lieferungen und Newsletter genuegen Schlagworte. Wirkt sofort und nur, wenn
    der Nutzer "Claude darf Schreiben ordnen" freigegeben hat. Vorher dem Nutzer sagen, was
    geaendert wird."""
    return _post("/cloud/ordnen", {"aufgabe_ids": aufgabe_ids, "vorgang": vorgang, "ablehnen": ablehnen,
                                   "schlagworte_hinzu": schlagworte_hinzu or [], "schlagworte_weg": schlagworte_weg or []})


@mcp.tool()
def offene_aufgaben():
    """Listet die angenommenen, noch offenen Aufgaben mit Faelligkeit, geplantem Tag, Wiederholung
    und den Vorgaengen, zu denen sie gehoeren."""
    return _get("/cloud/aufgaben")


@mcp.tool()
def vertraege_uebersicht():
    """Zeigt Abos, Mitgliedschaften und Vertraege mit Kosten und Kuendigungsfristen. Nur
    verfuegbar, wenn das in den swipefile-Einstellungen freigegeben ist."""
    return _get("/cloud/vertraege")


@mcp.tool()
def aufgabe_vorschlagen(titel: str, faellig: str = "", notiz: str = "", vorgang: str = ""):
    """Schlaegt dem Nutzer eine Aufgabe vor. Sie erscheint als Karte in seinem Eingang und gilt
    erst, wenn er sie annimmt. `faellig` als JJJJ-MM-TT oder leer; `vorgang` ist der Name eines
    Themenstrangs (siehe vorgaenge_liste) oder leer. Nur verwenden, wenn der Nutzer das moechte."""
    return _post("/cloud/aufgabe", {"titel": titel, "faellig": faellig or None, "notiz": notiz,
                                    "vorgang": vorgang})


@mcp.tool()
def vertrag_vorschlagen(name: str, anbieter: str, art: str = "abo", betrag_eur: float = 0,
                        turnus: str = "", laufzeit_ende: str = "", konto: str = "",
                        notiz: str = ""):
    """Schlaegt dem Nutzer ein Abo, eine Mitgliedschaft oder einen Vertrag vor. Der Eintrag
    erscheint als Vorschlag im Reiter Vertraege und gilt erst nach seiner Bestaetigung.
    `art`: abo, mitgliedschaft, versicherung oder vertrag. `turnus`: monatlich,
    vierteljaehrlich, halbjaehrlich oder jaehrlich. `laufzeit_ende` als JJJJ-MM-TT oder leer.
    Trage nur ein, was du sicher weisst."""
    return _post("/cloud/vertrag", {"name": name, "anbieter": anbieter, "art": art,
                                    "betrag_eur": betrag_eur, "turnus": turnus,
                                    "laufzeit_ende": laufzeit_ende, "konto": konto,
                                    "notiz": notiz})


@mcp.tool()
def wissen_suchen(frage: str = ""):
    """Schlaegt im Wissensspeicher des Nutzers nach: dauerhafte Tatsachen ueber ihn und seine
    Angelegenheiten, die er fuer dich freigegeben hat. Mit `frage` kommen die passenden Eintraege,
    ohne `frage` alle freigegebenen. Vor einer Antwort zu persoenlichen Themen hier nachsehen."""
    return _get("/cloud/wissen", q=frage)


@mcp.tool()
def wissen_vorschlagen(thema: str, text: str):
    """Schlaegt dem Nutzer vor, sich eine dauerhafte Tatsache zu merken. `thema` ist ein Stichwort,
    `text` ein vollstaendiger Satz, der fuer sich allein verstaendlich ist. Der Eintrag gilt erst
    nach seiner Bestaetigung. Keine Passwoerter, PINs oder Kontonummern."""
    return _post("/cloud/wissen", {"thema": thema, "text": text})


@mcp.tool()
def zahlungen_suchen(frage: str = "", monat: str = "", anzahl: int = 50):
    """Durchsucht die Zahlungen aus dem Kontoauszug des Nutzers (Abbuchungen mit "-", Eingaenge mit "+"), neueste zuerst.
    `frage`: Woerter aus Empfaenger, Verwendungszweck oder Produktnamen, auch ein Betrag wie 24,99 oder eine UUID.
    `monat`: JJJJ-MM. Zu Amazon-Zahlungen stehen die Produkte aus den Bestellmails dabei. IBAN und Nummern sind
    geschwaerzt. Jede Zahlung hat eine Adresse (zahlung:17) und eine UUID. Nur mit Freigabe in den Einstellungen."""
    return _get("/cloud/zahlungen", q=frage, monat=monat, anzahl=anzahl)


@mcp.tool()
def splitwise_karten():
    """Die offenen Splitwise-Karten: Zahlungen (Amazon automatisch, andere vom Nutzer oder einer KI vorgelegt), bei
    denen noch nicht entschieden ist, ob sie in Splitwise geteilt werden. Je Karte: Betrag, Teilbetrag, Datum, Notiz,
    Produkte, und was der Abgleich mit Splitwise gefunden hat (Kandidaten mit splitwise_id). Dazu die Gruppe, in der
    geteilt wird, mit ihren Mitgliedern (ids fuer zahler und voll) und ob du entscheiden bzw. vorlegen darfst."""
    return _get("/cloud/splitwise")


@mcp.tool()
def splitwise_karte(karte: str):
    """Eine Splitwise-Karte ueber ihre Adresse (splitwise:5) oder UUID."""
    return _get(f"/cloud/splitwise/{karte.strip().removeprefix('splitwise:')}")


@mcp.tool()
def splitwise_entscheiden(karte: str, aktion: str, beschreibung: str = "", zahler: int | None = None, modus: str = "gleich",
                          voll: int | None = None, prozent: dict | None = None, splitwise_id: int | None = None, trotzdem: bool = False,
                          notiz: str | None = None, teilbetrag: str | None = None):
    """Entscheidet eine Splitwise-Karte (Adresse splitwise:5 oder UUID). `aktion`:
    - "teilen": als Ausgabe in Splitwise anlegen (oder vormerken, wenn Uebertragen aus ist). `beschreibung` wie sie in
      Splitwise heissen soll; `zahler` die Mitglieds-id, die bezahlt hat (leer: der Nutzer); `modus` "gleich",
      "voll" (dann `voll` = id dessen, der alles schuldet) oder "prozent" (dann `prozent` = {id: Prozent}, Summe 100).
      Findet die Pruefung eine gleiche Ausgabe, wird nichts angelegt und die Kandidaten kommen zurueck; mit
      trotzdem=true wird sie dennoch angelegt.
    - "schon_drin": steht schon in Splitwise; `splitwise_id` des passenden Kandidaten mitgeben.
    - "nicht": nicht teilen.
    - "zurueck": wieder offen.
    `notiz`: was es war (wird an der Karte gespeichert). `teilbetrag`: nur diesen Betrag in Euro teilen, z. B. "60,00"
    (leer lassen: unveraendert; "" setzt ihn auf den ganzen Betrag zurueck). Aufteilung und Pruefung auf Doppelte
    gehen dann vom Teilbetrag aus.
    Nur bei klarer Lage entscheiden; im Zweifel den Nutzer fragen. Nur mit Freigabe in den Einstellungen."""
    body = {"aktion": aktion, "beschreibung": beschreibung, "zahler": zahler, "modus": modus, "voll": voll,
            "prozent": {str(k): str(v) for k, v in (prozent or {}).items()} or None, "splitwise_id": splitwise_id, "trotzdem": trotzdem,
            "notiz": notiz, "teilbetrag": teilbetrag}
    return _post(f"/cloud/splitwise/{karte.strip().removeprefix('splitwise:')}/entscheidung", body)


@mcp.tool()
def splitwise_vorlegen(zahlung: str, beschreibung: str = "", notiz: str = "", teilbetrag: str = "", belege: list[str] | None = None):
    """Legt eine Abbuchung (Adresse zahlung:17 oder UUID, z. B. aus zahlungen_suchen) als Splitwise-Karte in den Stapel,
    damit der Nutzer sie per Wischen entscheidet. Nur auf ausdruecklichen Wunsch des Nutzers, nie von dir aus.
    `beschreibung`: wie die Ausgabe in Splitwise heissen soll (leer: aus dem Empfaenger). `notiz`: was es war,
    z. B. "Wocheneinkauf" oder was in einem Beleg steht; nichts erfinden. `teilbetrag`: nur wenn nur ein Teil geteilt
    werden soll, in Euro ("60,00"); leer: der ganze Betrag. `belege`: Adressen von Briefen oder Mails (brief:12, mail:88),
    die zur Zahlung gehoeren, z. B. eine Rechnung mit gleichem Betrag; sie haengen dann an der Karte.
    Gibt es schon eine offene Karte, werden nur die Felder ergaenzt. Braucht die Freigaben "Claude darf Zahlungen ...
    lesen" und "Claude darf ... vorschlagen"."""
    body = {"beschreibung": beschreibung or None, "notiz": notiz or None, "teilbetrag": teilbetrag or None, "belege": list(belege or [])[:5]}
    return _post(f"/cloud/zahlungen/{zahlung.strip().removeprefix('zahlung:')}/splitwise", body)


@mcp.tool()
def absender_liste():
    """Listet alle Absender mit der Anzahl ihrer Dokumente."""
    return _get("/cloud/absender")


if __name__ == "__main__":
    mcp.run()
