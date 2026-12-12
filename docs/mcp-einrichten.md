# Claude Desktop mit BrainManager verbinden (MCP)

Der MCP-Server laeuft auf dem Geraet, auf dem Claude Desktop laeuft, und fragt BrainManager
ueber das Netz ab. Claude sieht nur geschwaerzte Steckbriefe, nie Dokumente.

## Auf dem jeweiligen Geraet (PC oder Laptop)

1. Python installieren, dann: `pip install mcp httpx`
2. Die Datei `mcp_server/brainmanager_mcp.py` auf das Geraet kopieren.
3. In Claude Desktop: Einstellungen > Entwickler > Konfiguration bearbeiten und eintragen:

```json
{
  "mcpServers": {
    "brainmanager": {
      "command": "python",
      "args": ["C:\\Pfad\\zu\\brainmanager_mcp.py"],
      "env": {
        "BRAINMANAGER_URL": "http://192.168.1.20:8020",
        "BRAINMANAGER_USER": "dein-paperless-benutzer",
        "BRAINMANAGER_PASSWORD": "dein-paperless-passwort"
      }
    }
  }
}
```

Am PC selbst lautet die Adresse `http://localhost:8020`.
4. Claude Desktop neu starten. Danach z. B. fragen: "Was kostet meine Haftpflicht?"

## Was Claude sieht

- Steckbriefe: Titel, Absender, Typ, Kategorie, Datum, Betrag, Frist, Kurzfassung.
- Kennnummern, Adressen und E-Mail-Adressen sind entfernt.
- Kategorien aus `BM_LOCAL_ONLY_CATEGORIES` (Standard: Gesundheit, Steuer, Bank) erscheinen
  nur als "es gibt ein Dokument", ohne Titel und Inhalt.
- Eigene Namen lassen sich ueber `BM_OWNER_NAMES` zusaetzlich schwaerzen.

## Was Claude darf

Das legst du in BrainManager unter „Konten & Einstellungen“ fest, alles ist standardmäßig aus:

- **Kein Onlinezugriff für Claude** (Hauptschalter): Ist er an, bekommt der MCP-Server auf jede
  Anfrage eine Absage, egal was sonst freigegeben ist.
- **Claude darf Aufgaben und Verträge vorschlagen**: schaltet die Werkzeuge `aufgabe_vorschlagen`
  und `vertrag_vorschlagen` frei. Aufgaben landen als Karte im Eingang, Verträge als Vorschlag im
  Reiter Verträge. Nichts gilt, bevor du es annimmst.
- **Claude darf Schreiben ordnen**: schaltet `eintraege_ordnen` frei. Damit ordnet Claude abgelegte
  Briefe und Mails einem Vorgang zu (er wird bei Bedarf angelegt), lehnt Vorgangs-Vorschläge der
  lokalen KI ab und setzt oder entfernt Schlagworte, bis zu 200 Schreiben je Aufruf. Das gilt
  sofort, ohne Karte; im Vorgang und am Schreiben lässt sich alles wieder ändern. Zum Nachsehen
  gibt es `vorgangs_vorschlaege` (was die lokale KI vorgeschlagen hat) und `ablage_suchen`
  (abgelegte Schreiben nach Wörtern, Schlagwort oder Tagen); beide zeigen nur Titel, Absender,
  Datum und Schlagworte, geschwärzt, und Schreiben gesperrter Kategorien nur als Nummer.
  Beispiel: „Zeig mir die Vorgangs-Vorschläge. Alles von Amazon bekommt die Schlagworte
  Bestellung und Amazon, die Vorschläge dazu lehnst du ab.“
- **Alle anhaken**: setzt alle Freigaben für Claude auf einmal, auch die gesperrten Kategorien.
  Dokumente selbst werden auch dann nicht übertragen, und Nummern und Adressen bleiben geschwärzt.

Nach einer Aktualisierung von BrainManager die Datei `brainmanager_mcp.py` neu auf das Gerät mit
Claude Desktop kopieren und Claude Desktop neu starten, sonst fehlen die neuen Werkzeuge.
