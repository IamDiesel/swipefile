# Steuerunterlagen je Jahr

Die Seite „Steuer“ zeigt alles, was für ein Steuerjahr vorgemerkt ist: Briefe, Mails und deren
Anhänge. Zum Jahr gehört jedes Schreiben mit dem Schlagwort „Steuer <Jahr>“.

## Wie ein Schreiben dorthin kommt

- Auf der Karte: „Für die Steuer vormerken“, allein oder zusätzlich zu einer anderen Aktion.
- Nachträglich: das Schlagwort „Steuer 2026“ setzen, in der Ablage, in der Suche oder über den Chat
  („Ordne die Spendenquittungen der Steuer 2026 zu“).
- Wieder herausnehmen: Beleg antippen, „Aus der Steuer 2026 herausnehmen“. Das Schreiben bleibt im
  Archiv.

## Was die Seite zeigt

- **Summen je Belegart.** Die Belegart (Spende, Handwerker und Haushalt, Versicherung, …) erkennt
  die App an Stichworten in Titel, Absender und Hinweis. Sie lässt sich je Beleg ändern.
- **Betrag.** Er stammt aus dem Steckbrief des Briefs. Fehlt er oder stimmt er nicht, trägst du ihn
  am Beleg ein; dein Wert gilt dann.
- **Haken.** „In der Erklärung eingetragen“, damit du siehst, was noch offen ist.
- **Suche und Filter** nach Belegart und Stand.
- **„Frag die KI zu diesen Unterlagen“.** Das Gespräch sieht dann nur die Belegliste und die
  Textstellen dieser Schreiben. Für Online-Modelle gilt dasselbe wie überall: nur Briefe
  freigegebener Kategorien, geschwärzt, keine Mails.

## Export in einen Ordner

„In einen Ordner exportieren“ schreibt einen Ordner „Steuer <Jahr>“: je Belegart ein Unterordner,
Briefe als PDF, Mails als Text mit ihren Anhängen, dazu „Belege <Jahr>.csv“ für Excel. Die Dateien
heißen „Datum Absender - Titel“. Ein zweiter Export ersetzt nur gleichnamige Dateien.

Zwei Wege:

1. **Export-Ordner der App.** In der `.env` `BM_EXPORT_DIR` auf den Ordner deiner Wahl setzen
   (ohne Angabe `<BM_DATA_DIR>/export`), dann `docker compose up -d`. Geht von jedem Gerät.
2. **Ordner im Browser wählen.** Chrome oder Edge am Rechner fragen, wohin geschrieben wird. Das
   geht nur über `localhost` oder https.

Für WISO Steuer: den exportierten Ordner in der Steuer-Box unter „Belege & Dokumente“ hochladen.
Eine Schnittstelle, über die BrainManager Daten direkt an WISO geben könnte, nennt Buhl nicht.
