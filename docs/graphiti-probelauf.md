# Graphiti: Probelauf für einen Tatsachen-Graphen

Stand: vorbereitet, noch nicht gelaufen. Dieses Dokument beschreibt, was der Probelauf klären soll,
wie er gestartet wird und woran wir entscheiden.

## Worum es geht

BrainManager kann heute suchen („Frag dein Archiv“, siehe [wissen.md](wissen.md)) und sich
bestätigte Tatsachen merken. Was fehlt, sind Tatsachen über die Zeit, die niemand von Hand
einträgt: „Beitrag Hausrat seit 01.01.2027 9,80 EUR, vorher 9,20 EUR“, „Hausverwaltung ist seit
2025 Nordblick“. [Graphiti](https://github.com/getzep/graphiti) baut dafür einen Graphen aus
Dingen (Firmen, Personen, Verträge) und Tatsachen mit Gültigkeitszeitraum und arbeitet neue
Schreiben laufend ein.

Ob das mit lokalen Modellen auf der vorhandenen Hardware brauchbar ist, weiß niemand, bevor es
gemessen ist. Die Dokumentation warnt selbst: Kleine Modelle ohne verlässliche Strukturausgabe
liefern fehlerhafte Schemata, und das Einarbeiten scheitert dann.

## Was der Probelauf misst

1. **Geht es überhaupt?** Anteil der Schreiben, deren Einarbeiten ohne Fehler durchläuft.
2. **Wie lange dauert es?** Sekunden je Schreiben. Jedes Schreiben kostet mehrere KI-Aufrufe.
3. **Stimmt, was herauskommt?** Die erzeugten Tatsachen je Schreiben stehen im Bericht; du
   siehst sie durch wie die Karten: richtig, falsch, erfunden.
4. **Hilft es bei Fragen?** Vier Probefragen (im Skript anpassbar), Antwort sind Tatsachen mit
   „gilt ab“ und „abgelöst“.
5. **Hält die Trennung?** Eine Suche in einem Namensraum darf nichts aus anderen liefern.

## Woran wir entscheiden

Weiterbauen, wenn alle drei Punkte erfüllt sind:

- höchstens jedes zehnte Schreiben scheitert,
- du hältst mindestens vier von fünf Tatsachen für richtig und keine für erfunden,
- ein Schreiben braucht im Hintergrund nicht länger als etwa zwei Minuten.

Sonst bleibt es bei Archivsuche, Verträgen und Vorgängen, und wir prüfen es später mit besserer
Hardware oder einem besseren Modell noch einmal. Nachjustieren am Prompt ist kein Ziel des
Probelaufs.

## Starten (auf dem Heim-PC)

Der Probelauf lädt ein Docker-Abbild (FalkorDB) und ein Python-Paket herunter und läuft mit dem
großen lokalen Modell. Er ändert nichts an BrainManager.

```
cd C:\Users\<Name>\Documents\Github\BrainManager
docker compose -f docker-compose.yml -f docker-compose.graphiti.yml up -d falkordb
docker compose exec brainmanager pip install -q "graphiti-core[falkordb]"
docker compose exec brainmanager python scripts/graphiti_probe.py --trocken
docker compose exec brainmanager python scripts/graphiti_probe.py --anzahl 30
```

- `--trocken` zeigt nur, welche Schreiben in welchen Namensraum kämen.
- Der Bericht liegt danach unter `D:\BrainManager\data\secrets\berichte\graphiti_probe.json`. Er
  enthält Auszüge aus deinen Unterlagen und gehört nicht ins Repository.
- Scheitert fast alles mit Schemafehlern: noch einmal mit `--struktur json_object`.
- Mit dem kleinen Modell zum Vergleich: `--modell qwen3.5:4b --llm http://host.docker.internal:11434/v1`.
- Wegwerfen: `docker compose -f docker-compose.yml -f docker-compose.graphiti.yml rm -sf falkordb`
  und den Ordner `D:\BrainManager\data\graphiti-probe` löschen. Das Python-Paket verschwindet
  beim nächsten Neuerstellen des Containers von selbst.

Geschätzte Dauer mit Bonsai 2.5 27B: ungewiss, vermutlich eine bis mehrere Minuten je Schreiben,
also für 30 Schreiben gut eine Stunde oder mehr. Währenddessen ist das große Modell belegt.

## Wie es eingebaut würde, wenn der Probelauf trägt

- **Eine Referenz.** PostgreSQL bleibt die Wahrheit: Dokumente, Karten, Verträge, bestätigtes
  Wissen, Rechte. Der Graph ist ein abgeleiteter Index und lässt sich jederzeit aus der Referenz
  neu aufbauen. Im Graphen wird nichts von Hand gepflegt.
- **Episoden.** Eingearbeitet werden: der Steckbrief jedes Briefs und jeder Mail (keine
  Newsletter), deine Entscheidungen (Karte ausgeführt, Vorgang zugeordnet, Schlagwort gesetzt,
  Vertrag bestätigt) und bestätigte Wissenseinträge. Das läuft als Warteschlange im Hintergrund,
  nach den Karten. Wird ein Schreiben gelöscht oder korrigiert, wird seine Episode entfernt und
  neu eingearbeitet.
- **Trennung über Namensräume.** Ein Namensraum je Kategorie (`kat-versicherung`, `kat-steuer`
  …). Eine Online-Anfrage bekommt nur die Namensräume der freigegebenen Kategorien; eine geänderte
  Freigabe gilt sofort, ohne neu einzulesen. Einzelne Tatsachen zu kennzeichnen genügt nicht: Die
  Zusammenfassung einer Firma oder Person schreibt die KI aus allem, was sie darüber weiß, und
  würde Gesperrtes und Freies vermischen. Preis der Trennung: Dieselbe Firma ist in jedem
  Namensraum ein eigener Knoten.
- **Eine Tür.** Graphiti wird nur von BrainManager angesprochen, nie direkt von Claude. Die
  mitgelieferten Server von Graphiti haben keine Anmeldung, und die Dokumentation sagt selbst, dass
  ein Namensraum-Filter keine Zugriffskontrolle ersetzt. Schwärzen und gesperrte Kategorien bleiben
  in BrainManager.
- **Keine Nutzungsdaten nach außen.** Graphiti sammelt in der Vorgabe anonyme Nutzungsdaten; das
  Skript schaltet das ab (`GRAPHITI_TELEMETRY_ENABLED=false`), der Einbau ebenso.
- **Im Chat.** Zu jeder Nachricht kommen dann zwei Dinge mit: Textstellen aus dem Archiv (wie
  heute) und Tatsachen aus dem Graphen, jeweils mit dem Schreiben als Beleg.
- **In der App.** Eine Seite je Firma, Person oder Vertrag: Tatsachen über die Zeit, abgelöste
  durchgestrichen, jeweils mit Verweis auf das Schreiben.

## Offene Fragen

- Erkennt das Modell deutsche Datumsangaben und Beträge zuverlässig als Gültigkeitszeitraum?
- Wie viele Aufrufe braucht ein Schreiben tatsächlich? Die Dokumentation nennt keine Zahl.
- Reicht ein Namensraum je Kategorie, oder braucht es wegen der getrennten Knoten doch einen
  gemeinsamen Raum für alles Freigegebene?
- Mehrbenutzer: Namensräume je Nutzer und Kategorie wären möglich, sind aber nicht durchdacht.

## Danach, unabhängig vom Graphen

Wenn die Archivsuche im Chat zu oft die falschen Textstellen liefert: eine Nachsortierung der
Fundstellen (ein kleines Bewertungsmodell, lokal) und ein Zerlegen, das Tabellen beisammenhält.
Erst messen, an echten Fragen, dann bauen.
