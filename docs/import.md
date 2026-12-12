# Import

Im Bereich **Import** kommen Unterlagen ins Archiv, ohne dass ein Skript gestartet werden muss.
Die Originale bleiben immer, wo sie sind.

## Drei Wege

| Weg | Wofür | Was passiert |
|---|---|---|
| Hochladen | einzelne PDFs und Fotos, auch vom Handy | Dateien auswählen, hineinziehen, mit Strg+V einfügen oder fotografieren. Mehrere Fotos werden auf Wunsch ein Dokument (jedes Foto eine Seite). |
| Ordner übernehmen | vorhandene Ablagen auf dem Gerät | „Ordner auswählen …“ öffnet den Auswahldialog. Danach Unterordner und Dateien einzeln ankreuzen, je Oberordner eine Kategorie festlegen und übernehmen. Der Browser überträgt nur die Auswahl; schon Übernommenes wird vorher erkannt und nicht noch einmal übertragen. |
| Teilen vom Handy | aus anderen Apps heraus | BrainManager als App installieren; PDFs und Fotos landen im Import, Text und Links im Chat. Braucht https und Android. |

Übernommen werden PDF, JPG, PNG und TIFF.

## Ablauf eines Laufs

1. **Übergeben**: Die Datei geht an Paperless (höchstens sechs gleichzeitig).
2. **Einlesen**: Paperless erkennt den Text und legt das Dokument ab. Was Paperless schon kennt, wird als „schon im Archiv“ vermerkt.
3. **Auswerten**: Die lokale KI erzeugt Steckbrief und Suchindex. Das passiert nie online.
4. **Karten**: Je nach Regel entsteht eine Karte im Eingang oder das Dokument wird nur archiviert.

Der Stand steht in der Datenbank. Nach einem Neustart geht ein Lauf dort weiter, wo er war.
Abbrechen stoppt nur, was noch nicht bei Paperless liegt.

## Regeln für Karten

- **Als neuen Eingang behandeln**: Es entsteht eine Karte wie bei einem frischen Brief.
- **Nur archivieren**: Steckbrief und Suche ja, Karte nein.
- **Ab einem Jahr** (nur Ordner): Karten für Unterlagen ab diesem Jahr, Älteres wird nur archiviert. Es zählt das Datum im Dokument, ersatzweise ein Jahresordner im Pfad. Ohne beides gilt ein Dokument als alt.

## Kategorie

Je Ordner oder Upload lässt sich eine Kategorie festlegen. Ohne Angabe entscheidet die KI anhand des Inhalts.

## Fortschritt

Die Läufe stehen in einer Tabelle mit einer Spalte je Schritt:

| Spalte | Bedeutung |
|---|---|
| Übergabe | Die Datei ist bei Paperless angekommen. |
| Einlesen | Paperless hat den Text erkannt und das Dokument abgelegt. Doppelte zählen hier als „schon im Archiv“. |
| Steckbrief | Die lokale KI hat Steckbrief und Suchindex erzeugt. |
| Karten | Es gibt eine Karte im Eingang, oder das Dokument ist nur archiviert. |

Jede Zelle zeigt den Stand (✓ fertig, ● läuft, ○ wartet, ✕ fehlgeschlagen, – entfällt) und wie
viele Dateien den Schritt hinter sich haben. „Dateien ansehen“ zeigt dieselben Spalten je Datei.
Sobald einige Dokumente ausgewertet sind, steht beim Lauf eine Schätzung der Restzeit. Solange
etwas läuft, steht der Stand auch über den anderen Ansichten und als Prozentzahl in der
Seitenleiste.

Beim Übernehmen eines Ordners muss die Seite offen bleiben, bis die Übertragung fertig ist. Das
Einlesen und Auswerten läuft danach ohne offene Seite weiter. Bricht die Übertragung ab, wählst
du den Ordner noch einmal: Übertragen wird dann nur der Rest.

## Ablageordner auf dem Server

Zusätzlich kann der Dienst einen Ordner auf dem Server selbst durchsuchen, ohne offene Seite.
Dazu in der `.env` `BM_IMPORT_DIR=…` setzen (nur lesend eingebunden) und `docker compose up -d
brainmanager` ausführen. Ohne Angabe gilt `<BM_DATA_DIR>/import` als Ablage zum Hineinkopieren.
Der Abschnitt erscheint in der Oberfläche nur, wenn dort etwas liegt.

## Noch nicht ausgewertet

Liegen Dokumente in Paperless, die keinen Steckbrief haben (zum Beispiel frisch gescannt), zeigt
der Import das an. „Jetzt auswerten“ holt es nach. Das Skript `scripts/steckbriefe.py` macht
dasselbe; beide stimmen sich über eine Sperre in der Datenbank ab und werten nie doppelt aus.

## Skript

`scripts/altbestand_import.py` bleibt für große Übernahmen ohne Browser. Das Skript meldet seinen
Lauf in der App an: Der Fortschritt steht unter „Import“, und die App wertet die Dokumente aus,
sobald sie in Paperless angekommen sind. Was das Skript übernommen hat, nimmt die App nicht noch
einmal.
