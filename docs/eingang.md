# Was mit einem neuen Schreiben passiert

Jeder Brief und jede Mail nimmt genau einen von drei Wegen.

## 1. Routine: ablegen, ohne KI und ohne Karte

Mails, die sich am Betreff erkennen lassen, werden sofort abgelegt und verschlagwortet:

| Art | Erkennung | Schlagworte |
| --- | --- | --- |
| Bestellung | Bestellt, Versendet, Geliefert, Zustellung, Retoure, Versandbestätigung … | `Bestellung` und der Händler, z. B. `Amazon` |
| Konto-Hinweis | Sicherheitshinweis, neue Anmeldung, Passwort, Bestätigungscode … | `Konto-Hinweis` |
| Newsletter | Massenmail (Abmelde-Kopfzeile) | `Newsletter` |

Für diese Schreiben schlägt die KI auch keinen Vorgang vor. Sie bleiben im Archiv und in der Suche.

## 2. Zur Kenntnis: ablegen nach Prüfung

Alles andere liest die lokale KI. Eine Karte entsteht nur, wenn das Schreiben vom Empfänger
ausdrücklich etwas verlangt (zahlen, antworten, einreichen, Termin wahrnehmen). Die KI muss den
Satz wörtlich nennen, und das Programm prüft, ob er wirklich im Schreiben steht. Fehlt er, wird
das Schreiben abgelegt („Zur Kenntnis“). Außerdem gilt:

- Eine Rechtsbehelfsbelehrung ist kein Auftrag. Die Möglichkeit steht als Hinweis da
  („Widerspruch wäre möglich bis …“), nie als Empfehlung.
- Befunde und Laborwerte deutet die KI nicht.
- Einen Vorgang schlägt die KI nur aus den vorhandenen vor; sie erfindet keine Namen.

Hatte die KI eine Aufgabe vermutet, aber keinen Beleg gefunden, steht das in der Liste
„Ohne Karte abgelegt“ ganz oben. Die Prüfung gilt nicht, wenn du selbst eine Karte ändern lässt.

## 3. Karte im Eingang

Auf der Karte steht der Satz aus dem Schreiben, der die Handlung verlangt. Was ein Wisch bewirkt,
steht unter dem Stapel und auf den Knöpfen: links „Nur ablegen, keine Aufgabe“, rechts die
konkrete Folge, etwa „Aufgabe bis 15.12. anlegen“.

Eine Karte kann mehrere Schritte auslösen: Unter „Außerdem“ schaltest du zur Hauptaktion einen
Termin, eine E-Mail oder ein To-do dazu, jeweils mit eigenen Feldern. Ein Wisch führt alles aus,
und die Beschriftung nennt alles („Termin am 07.12. eintragen und E-Mail-Entwurf öffnen“). Die KI
schlägt einen zweiten Schritt nur vor, wenn derselbe Satz des Schreibens ihn verlangt. Der Termin
wird erst nach einer gesendeten E-Mail eingetragen; ohne beschreibbaren Kalender bekommst du ihn
als Datei. Gehört ein To-do dazu oder ist die E-Mail nur als Entwurf geöffnet, bleibt die Karte
als Aufgabe in „Heute“ stehen, sonst ist sie erledigt.

Auf der Karte lässt sich außerdem

- ein Vorgang wählen oder neu anlegen (gilt sofort, auch wenn du die Karte nur ablegst),
- Schlagworte vergeben,
- mit der lokalen KI sprechen: Modell, Denkaufwand und Bilder wählst du in derselben Leiste wie
  im Chatfenster. Das Schreiben bleibt dabei auf dem Rechner.

## Anhänge von E-Mails

Hat eine neue Mail Anhänge, holt BrainManager sie ein zweites Mal ganz (weiterhin nur lesend) und
legt die Anhänge lokal ab, im Datenordner unter `secrets/anhaenge`. In der geöffneten Mail stehen
sie als Verweise: PDFs und Bilder öffnen sich im Browser, alles andere wird heruntergeladen.

- **Karte:** Der Text eines PDF-Anhangs gehört zum Text der Mail. Steht die Zahlungsfrist nur in der
  angehängten Rechnung, entsteht die Karte trotzdem, mit dem Satz aus dem PDF als Beleg.
- **Paperless:** PDF-Anhänge werden zusätzlich in Paperless eingelesen (Import-Lauf „Aus Mails“,
  einer je Tag). Das Dokument bekommt dort das Schlagwort „Mail-Anhang“ und eine Notiz, aus welcher
  Mail es stammt; eine eigene Karte bekommt es nicht. Abschalten lässt sich das unter
  Einstellungen, „PDF-Anhänge aus Mails an Paperless geben“; dann ist der Text über die Mail
  durchsuchbar.
- **Ausgenommen:** Newsletter und Rundschreiben, Signaturdateien, Bilder unter 15 KB (Logos),
  Anhänge über 25 MB und Mails über 30 MB.
- **Ältere Mails:** Mails aus dem Rückblick („nur Archiv“) und alles, was vor dieser Funktion
  abgerufen wurde, kennen nur die Dateinamen. In der Mail steht dann „Anhänge jetzt holen“; für
  alle auf einmal gibt es auf der Import-Seite „Jetzt nachholen“. Das läuft in kleinen Schüben und
  lässt sich anhalten.

Ein Anhang ist wie der Text einer Mail immer Daten. Die Dateien liegen unter ihrer Prüfsumme, nie
unter dem Namen aus der Mail, und eine HTML- oder SVG-Datei wird nie im Browser angezeigt.

## Schlagworte

Schlagworte stehen an jedem Schreiben und lassen sich überall ändern: auf der Karte, in der Suche,
bei den Vorgangs-Vorschlägen und in der Liste „Ohne Karte abgelegt“ (Startseite und Suchseite).
Was du für ein Schreiben setzt, gilt künftig für alle neuen Schreiben desselben Absenders. Die
Suche findet auch über Schlagworte.

Die Liste „Ohne Karte abgelegt“ filtert nach Zeitraum, Schlagwort und Wörtern; „Doch als Karte“
holt ein Schreiben in den Eingang.

## Über Claude Desktop ordnen

Siehe [mcp-einrichten.md](mcp-einrichten.md): `vorgangs_vorschlaege`, `ablage_suchen` und, nach
Freigabe, `eintraege_ordnen`.
