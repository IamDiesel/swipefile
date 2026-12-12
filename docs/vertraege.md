# Verträge: Abgleich und Verlauf

BrainManager führt je Vertrag **einen** Eintrag, auch wenn dazu zwanzig Schreiben im Archiv
liegen. Jedes Schreiben wird einmal gelesen, einem Vertrag zugeordnet und im Verlauf dieses
Vertrags festgehalten.

## Wie ein Schreiben zu einem Vertrag kommt

1. **Beträge heraussuchen (ohne KI).** `vertragsabgleich.candidates` listet alle Geldbeträge des
   Schreibens auf, jeden mit dem Satz, in dem er steht (höchstens 30, gleiche Beträge einmal).
2. **Lesen (lokale KI).** Die KI bekommt Steckbrief, Anfang des Schreibens und diese Liste. Sie
   schreibt keine Zahl ab, sondern **wählt aus**: „Nr. 3 ist der gezahlte Beitrag, Nr. 7 der Wert
   des Vertrags.“ Dazu nennt sie Art des Schreibens, Anbieter, Produktname, Vertragsnummer,
   Zahlweise und Ablauf. Eine Zahl, die nicht im Schreiben steht, kann so nicht entstehen.
3. **Prüfen (ohne KI).** `vertragsabgleich.choose` und `clean_observation`:
   - Die Wahl gilt nur, wenn Nummer und genannter Betrag zusammenpassen. Lässt die KI die Cent
     weg oder verrutscht die Nummer, zählt der Betrag, sofern er eindeutig ist; widersprechen
     sich beide, gilt nichts.
   - Einspruch gibt es nur noch, wenn der gewählte „Beitrag“ überall im Schreiben als Wert
     beschriftet ist (Guthaben, Rückkaufswert, Versicherungssumme, Kaufpreis …). Was bei mehreren
     Beiträgen der richtige ist (vor oder nach Verrechnung, alt oder neu), entscheidet die KI am Satz.
   - Die Zahlweise zählt nur, wenn das Wort dazu im Schreiben steht.
   - Ein Guthaben gibt es nur bei Renten- und Sparverträgen; gespeichert wird, ob es der Gesamtwert
     oder ein Teilwert (einzelner Fonds, Deckungskapital) ist. Der Gesamtwert geht vor.
   - Der Name ist nie der Name einer Person (`BM_OWNER_NAMES`, „Herrn …“, „Versicherungsnehmer …“).
   Das Ergebnis ist eine **Beobachtung** (Tabelle `vertrag_beobachtung`) mit der **Belegstelle**
   (dem Satz, aus dem der Beitrag stammt) und der Antwort der KI (`roh`).
4. **Zuordnen (ohne KI).** `vertragsabgleich.assign`: gleiche Vertragsnummer, sonst gleicher
   Anbieter und gleiche Sparte, sonst gleicher eindeutiger Produktname. Passt nichts, entsteht ein
   **Vorschlag**, aber nur, wenn das Schreiben einen Beitrag, eine Nummer oder einen Wert nennt.
   - Anträge, Angebote und Bedingungen legen keinen Vertrag an; sie hängen sich nur an.
   - Zwei Verträge desselben Anbieters trennt nur eine **wiederkehrende** Nummer (in mindestens
     zwei Schreiben). Eine Nummer, die nur einmal vorkommt, ist meist eine Rechnungs- oder
     Vorgangsnummer.
   - Vorschläge werden bei jedem Abgleich von Grund auf neu gebildet. Das Ergebnis hängt deshalb
     nicht davon ab, in welcher Reihenfolge die Schreiben eingelesen wurden.
5. **Stand und Verlauf.** Aus allen Schreiben eines Vertrags ergeben sich der aktuelle Beitrag
   (das jüngste Schreiben mit belegtem Beitrag), das Guthaben (die jüngste Mitteilung mit
   Gesamtwert) und die Ereignisse im Verlauf (`vertrag_ereignis`): erste Unterlage,
   Beitragsänderung, Standmitteilung, Änderung der Bedingungen, Kündigung. Ein Beitrag, der um ein
   Vielfaches vom üblichen Beitrag dieses Vertrags abweicht, gilt als Lesefehler. Ein Ablaufdatum
   zählt aus Vertrag oder Nachtrag; Rechnungen nennen nur Abrechnungszeiträume.

## Einmal lesen, beliebig oft neu rechnen

Die KI liest jedes Schreiben einmal (einige Sekunden). Ihre Antwort bleibt gespeichert; Schritt 3
bis 5 lassen sich daraus in Sekunden neu rechnen (`vertraege.rejudge`, in der App **Neu
abgleichen**). Ändert sich der Leseauftrag, zählt `READ_VERSION` hoch: Dann werden im Hintergrund
nur die Schreiben neu gelesen, die zu einem Vertrag gehören.

## Wer welche Angaben pflegt

- **Vorschläge** pflegt der Abgleich vollständig. Kommt ein weiteres Schreiben, ändern sich Name,
  Beitrag und Verlauf des Vorschlags.
- **Übernommene oder selbst geänderte Verträge** gehören dir. Der Abgleich hängt neue Schreiben an
  und schreibt den Verlauf fort. Den Beitrag ändert er nur, wenn ein Schreiben neuer ist als dein
  letzter Stand; die Änderung steht dann im Verlauf.
- **Verworfene Verträge** bleiben unsichtbar gemerkt, damit das nächste Schreiben sie nicht erneut
  vorschlägt.

## In der App

- Reiter **Verträge**: je Vertrag Beitrag, Guthaben mit Stand, Zahl der Schreiben und die letzte
  Änderung. **Verlauf** zeigt die Ereignisse in zeitlicher Folge und alle zugehörigen Schreiben.
- **Neu abgleichen** ordnet alle Schreiben neu zu und baut die Vorschläge neu auf, ohne die KI zu
  fragen. Übernommene, selbst eingetragene und verworfene Verträge bleiben.
- Im Verlauf steht unter jedem Schreiben die Belegstelle zum Beitrag. So lässt sich ein Betrag
  nachprüfen, ohne das Schreiben zu öffnen.
- Ein Ablaufdatum ohne bekannte Kündigungsfrist steht als „Läuft bis …“, nicht als Kündigungstermin.

## Schnittstellen

- `GET /api/vertraege` – Liste, dazu `in_pruefung` (Schreiben, die noch gelesen werden)
- `GET /api/vertraege/{id}/verlauf` – Ereignisse und Schreiben
- `POST /api/vertraege/neu-erkennen` – neu abgleichen ohne KI; mit `?lesen=true` liest die KI alle
  Schreiben erneut (dauert)

## Modelle vergleichen

`scripts/vertragsvergleich.py` lässt mehrere lokale Modelle dieselben Vertragsschreiben lesen und
schreibt einen Bericht in den Datenordner (`secrets\berichte`): Sekunden je Schreiben, wie oft Nummer und Betrag der Wahl
zusammenpassen, wie oft ein Modell wie die Mehrheit wählt, dazu je Schreiben die Wahl jedes
Modells mit Belegstelle.

## Grenzen

- Ohne wiederkehrende Vertragsnummer hängt die Zuordnung an Anbieter und Sparte. Zwei Verträge
  derselben Sparte beim selben Anbieter, deren Nummern je nur einmal vorkommen, landen in einem Eintrag.
- Die Auswahlliste fasst 30 Beträge. In Schreiben mit langen Tabellen fehlen die hinteren.
- Welcher Beitrag der richtige ist, entscheidet das lokale Modell. Geprüft wird nur, dass er im
  Schreiben steht und kein offensichtlicher Wert ist. Die Belegstelle im Verlauf zeigt, worauf
  sich der Betrag stützt.
