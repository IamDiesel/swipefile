# Wissen: was sich die KI merkt

BrainManager hat einen Wissensspeicher für dauerhafte Tatsachen über dich und deine
Angelegenheiten, etwa „Der Vermieter ist nur per Brief erreichbar“ oder „Zählerstände gehen über
das Kundenportal“. Die KI liest dafür nie das ganze Archiv neu ein.

## Wie Wissen entsteht

- **Im Chat:** „Merk dir, dass …“. Die KI schlägt einen Eintrag vor, du bestätigst ihn.
- **Von Hand:** Ansicht „Wissen“, Abschnitt „Neuer Eintrag“.
- **Von Claude über MCP:** Werkzeug `wissen_vorschlagen`, nur mit der Freigabe „Claude darf
  Aufgaben, Verträge und Wissen vorschlagen“. Der Eintrag wartet als Vorschlag.

Nichts wird ohne deine Bestätigung gemerkt.

## Wie es benutzt wird

Zu jeder Anfrage sucht BrainManager die wenigen Einträge heraus, die zum Thema passen, und gibt
nur diese mit: im Chat zur Nachricht, beim Vorbereiten einer Karte zum Schreiben. Gesucht wird
über das Stichwort, gemeinsame Wörter und, wenn die lokale KI läuft, über die Bedeutung
(Einbettungen mit dem lokalen Modell). Einträge mit „Immer mitgeben“ sind jedes Mal dabei; nimm
das nur für wenige, kurze Regeln.

## Wie es aktuell bleibt

- **Ersetzen statt sammeln:** Ein neuer Eintrag zu einem vorhandenen Stichwort löst den alten ab.
  Der alte bleibt unter „Abgelegt“ nachlesbar und wird nicht mehr benutzt.
- **Ablaufdatum:** optional je Eintrag („gültig bis“).
- **Prüfen:** Abgelaufene Einträge und solche, die seit einem Jahr unverändert sind, stehen unter
  „Bitte prüfen“. „Stimmt noch“ setzt die Frist neu.
- **Nutzung:** Jeder Eintrag zeigt, wie oft er benutzt wurde. Was nie benutzt wird, kann weg.

## Zwei Speicher, drei Stufen

- **Lokaler Speicher:** die Referenz. Hier steht alles, und die Modelle auf diesem Rechner lesen
  alles.
- **Online-Speicher:** eine Teilmenge davon, nämlich die Einträge, die du einzeln „auch online“
  gestellt hast. Jeder Online-Eintrag steht auch im lokalen Speicher.

Was Claude bekommt, stellst du in der Ansicht Wissen ein (oder über die zwei Schalter unter
„Was Claude lesen darf“):

1. **Nur lokal:** Es gibt keinen Online-Speicher. Claude bekommt kein Wissen, und was Claude
   vorschlägt oder was du in einem Gespräch mit Claude merken lässt, landet nur lokal.
2. **Online-Speicher für Claude:** Claude liest im Gespräch und über MCP (`wissen_suchen`) nur
   den Online-Speicher, geschwärzt.
3. **Claude liest alles:** Claude liest zusätzlich den lokalen Speicher, geschwärzt. Diese Stufe
   wählst du nur einzeln; „Alle anhaken“ in den Einstellungen setzt sie nicht.

Der Hauptschalter „Onlinezugriff für Claude“ geht allen drei Stufen vor.

Passwörter, PINs und Kontonummern gehören nicht in den Wissensspeicher: Er liegt unverschlüsselt
in der lokalen Datenbank.

## Fragen ans Archiv

Der Wissensspeicher hält nur kurze Tatsachen. Was in deinen Briefen und Mails steht, findet der
Chat („Frag die KI“) über das Archiv: Zu jeder Nachricht sucht BrainManager die passenden
Textstellen heraus und gibt sie dem Modell mit. Die Antwort nennt ihre Quellen als Nummern, und
darunter stehen die Schreiben zum Öffnen. Findet sich nichts, sagt das Modell das.

- **Gesucht wird** über Wörter, Wortteile und Bedeutung zugleich, in den Abschnitten der Briefe
  und der Mails. Ist die lokale KI gerade nicht erreichbar, zählen nur die Wörter.
- **Mails** werden dafür im Hintergrund in Abschnitte zerlegt und eingebettet, neue beim nächsten
  Abruf. Newsletter und Rundschreiben bleiben draußen.
- **Lokale Modelle** bekommen Textstellen aus allem.
- **Ein Online-Modell** bekommt, was Claude auch über MCP lesen darf: kurze, geschwärzte Auszüge
  aus Briefen freigegebener Kategorien. Mail-Inhalte gehen nicht online.
- **Grenzen:** Mitgegeben werden höchstens fünf Textstellen von je rund 450 Zeichen. Fragen, die
  viele Schreiben zusammenzählen („Was habe ich 2026 insgesamt für Strom bezahlt?“), beantwortet
  das nicht zuverlässig; dafür sind Verträge und Vorgänge da.
