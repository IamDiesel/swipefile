# Mail und Kalender einrichten

## Am einfachsten: der Tab „Konten“

Postfächer, CalDAV-Kalender und den Google-Zugang legst du in der Oberfläche im Tab „Konten“ an.
Jedes Modul bringt dort seine Formulare mit, samt Vorlagen für GMX, Gmail und Nextcloud.

- **Speichern und prüfen:** Nach dem Speichern meldet sich BrainManager einmal beim Dienst an und
  sagt dir, ob der Zugang funktioniert. Dabei wird nichts verändert.
- **Passwörter:** Sie liegen lokal in `<BM_DATA_DIR>/secrets/konten.json`, nicht in der Dropbox
  und nicht im Repository. Die Oberfläche bekommt sie nie zurück; beim Bearbeiten lässt du das
  Feld leer, um das gespeicherte Passwort zu behalten.
- **Wo eintragen:** Die Verbindung im Heimnetz ist unverschlüsselt. Trag Passwörter am besten am
  Rechner selbst ein, unter `http://localhost:8020`.
- **Google-Konten:** Erst den Google-Zugang (Client-ID und Clientschlüssel) anlegen, dann
  darunter je Konto einen Namen eingeben und auf „Verbinden“ gehen.

Die Angaben in der `.env`, die weiter unten beschrieben sind, gelten weiterhin. Zugänge von dort
erscheinen im Tab „Konten“ mit dem Vermerk „aus der .env“ und lassen sich nur in der Datei ändern.

Beide Module sind ohne Zugangsdaten inaktiv. Die Zugangsdaten trägst du selbst in die Datei `.env`
ein; sie wird nicht ins Git-Repository übernommen.

## E-Mail (IMAP, nur lesend)

```
BM_MAIL_HOST=imap.dein-anbieter.de
BM_MAIL_PORT=993
BM_MAIL_USER=du@dein-anbieter.de
BM_MAIL_PASSWORD=...
BM_MAIL_FOLDER=INBOX
BM_MAIL_DAYS=14
BM_MAIL_LIMIT=30
```

- Wenn dein Anbieter App-Passwörter anbietet, nimm eines statt des Hauptpassworts.

### Mehrere Postfächer

Weitere Postfächer bekommen dieselben Angaben mit einer Nummer: `BM_MAIL_2_HOST`,
`BM_MAIL_2_USER`, `BM_MAIL_2_PASSWORD`, dann `BM_MAIL_3_...` bis `BM_MAIL_9_...`. Mit
`BM_MAIL_NAME` bzw. `BM_MAIL_2_NAME` gibst du jedem einen Anzeigenamen. Fällt ein Postfach aus,
werden die anderen trotzdem abgerufen; der Fehler steht in der Oberfläche und unter `/modules`.

| Anbieter | Server | Was du vorher einstellen musst |
| --- | --- | --- |
| GMX | `imap.gmx.net`, Port 993 | In den GMX-Einstellungen unter „POP3/IMAP Abruf“ den Zugriff erlauben. Mit Zwei-Faktor-Anmeldung zusätzlich ein anwendungsspezifisches Passwort erzeugen. |
| Gmail | `imap.gmail.com`, Port 993 | Zwei-Faktor-Anmeldung einschalten und im Google-Konto ein App-Passwort erzeugen. Das normale Passwort funktioniert für IMAP nicht. |

Das Postfach steht bei jeder Mail dabei. Erkennt die KI in einem Beleg ein Abo, kann sie so das
Konto im Vertrag vermerken.
- BrainManager öffnet den Ordner schreibgeschützt. Es markiert nichts als gelesen, verschiebt und
  löscht nichts und sendet nichts.
- Abgerufen wird, wenn du die Oberfläche öffnest, höchstens alle zehn Minuten. Sofort geht es mit
  `POST /api/mail/abrufen`.
- Newsletter und Rundschreiben (erkennbar an den Kopfzeilen `List-Unsubscribe`, `List-Id` oder
  `Precedence: bulk`) werden ohne KI-Aufruf abgelegt. Du findest sie unter dem Status „abgelegt“.
- Zu allen anderen Mails bereitet die lokale KI eine Karte vor, wie bei Briefen. Der Mailtext
  bleibt in der lokalen Datenbank.
- Eine vorgeschlagene Antwort öffnet sich als Entwurf in deinem Mailprogramm. BrainManager sendet
  nie selbst.

## Mails versenden (standardmäßig aus)

Ohne Freigabe öffnet BrainManager Antworten nur als Entwurf in deinem Mailprogramm. Direktes
Senden braucht drei Dinge:

1. **Freigabe:** Im Tab „Konten“ unter „Einstellungen“ den Schalter „E-Mails aus BrainManager
   versenden“ einschalten.
2. **Ein Konto, das senden kann:**
   - Postfach (IMAP): Beim Konto zusätzlich den SMTP-Server eintragen, z. B. `mail.gmx.net`,
     Port 587. Ohne SMTP-Server sendet dieses Postfach nie.
   - Google-Konto: Neu verbinden und dabei „Mail senden“ ankreuzen. Das ist ein eigenes Recht
     und nie vorausgewählt.
3. **Bestätigung je Mail:** An der Karte wählst du unter „Versand“ das Konto. Beim Ausführen
   erscheint ein Dialog mit Absender, Empfänger, Betreff und Text; erst „Jetzt senden“
   verschickt die Mail.

Was BrainManager dabei ablehnt: mehr als einen Empfänger, einen leeren Betreff oder Text und
Entwürfe, in denen noch ein Platzhalter wie `[Name]` steht. Gesendet wird nur verschlüsselt.
Die KI bereitet Entwürfe vor, löst aber nie selbst einen Versand aus.

Bei einer Antwort auf eine abgerufene Mail hängt BrainManager die Antwort an den ursprünglichen
Verlauf an. Ob die gesendete Mail im Ordner „Gesendet“ erscheint, entscheidet dein Anbieter;
BrainManager legt sie dort nicht selbst ab.

## Kalender (CalDAV)

```
BM_CALDAV_URL=https://server/pfad/zum/kalender/
BM_CALDAV_USER=...
BM_CALDAV_PASSWORD=...
```

- Die Adresse ist die eines einzelnen Kalenders, nicht die des Kontos.

### Beispiel: GMX

Für die Adresse `name@gmx.de` und den Standardkalender:

```
BM_CALDAV_URL=https://caldav.gmx.net/begenda/dav/name@gmx.de/calendar/
BM_CALDAV_USER=name@gmx.de
BM_CALDAV_PASSWORD=...
```

- Die Mailadresse steht zweimal drin: in der Adresse des Kalenders und als Benutzer.
- Als Passwort nimmst du ein anwendungsspezifisches Passwort. Du erzeugst es in den
  GMX-Einstellungen unter „Login & Sicherheit“.
- Bei einer Adresse auf `@gmx.com` heißt der Server `caldav.gmx.com`.
- Ob es klappt, zeigt `GET /api/kalender/termine`: Die Antwort listet deine kommenden Termine.

### Beispiel: Nextcloud

Für den Benutzer `max` und den Kalender `familie` auf `cloud.example.org`:

```
BM_CALDAV_URL=https://cloud.example.org/remote.php/dav/calendars/max/familie/
BM_CALDAV_USER=max
BM_CALDAV_PASSWORD=...
```

- **Adresse nicht raten, sondern kopieren:** In der Kalender-App von Nextcloud beim Kalender auf
  den Stift bzw. die drei Punkte gehen und „Internen Link kopieren“ wählen. Das ist genau die
  Adresse für `BM_CALDAV_URL`.
- **Geteilter Kalender:** Gehört der Kalender einem anderen Konto und ist mit dir geteilt, steht
  er trotzdem unter deinem Benutzernamen, mit einem Namen wie `familie_shared_by_anna`. Die
  Freigabe muss das Bearbeiten erlauben, sonst lehnt der Server neue Termine ab.
- **Passwort:** In Nextcloud unter Einstellungen, Sicherheit, „Geräte & Sitzungen“ ein
  App-Passwort erzeugen, z. B. mit dem Namen „BrainManager“. Es lässt sich dort jederzeit
  widerrufen.
- **Erreichbarkeit:** Der Rechner, auf dem BrainManager läuft, muss den Server über HTTPS mit
  gültigem Zertifikat erreichen. Ein selbst signiertes Zertifikat wird abgelehnt.
- Termine in einem gemeinsamen Kalender sehen alle, mit denen er geteilt ist.

### Mehrere Kalender

- Weitere CalDAV-Kalender bekommen eine Nummer: `BM_CALDAV_2_URL`, `BM_CALDAV_2_USER`,
  `BM_CALDAV_2_PASSWORD`, bis `BM_CALDAV_9_...`. Mit `BM_CALDAV_NAME` bzw. `BM_CALDAV_2_NAME`
  gibst du jedem einen Anzeigenamen.
- Gibt es mehr als einen beschreibbaren Kalender, wählst du an jeder Termin-Karte, wohin der
  Termin kommt. Die Oberfläche merkt sich die letzte Wahl.
- `BM_KALENDER_ZIEL` legt den Standard fest, z. B. `caldav:1`. Die Kennungen aller Kalender
  zeigt `GET /api/kalender/kalender`.
- `GET /api/kalender/termine` liest die kommenden Termine aus allen Kalendern.

### Rückblick: ältere Mails übernehmen

Je Postfach gibt es zwei Angaben (Konten, Postfach bearbeiten):

- **Rückblick in Tagen:** so weit zurück werden Mails übernommen. Standard 14; 365 ist ein Jahr,
  730 sind zwei Jahre. Danach kommt laufend dazu, was neu eintrifft.
- **Karten nur für Mails der letzten … Tage:** Standard 14. Ältere Mails werden nur archiviert:
  Sie sind durchsuchbar und lassen sich Vorgängen zuordnen, bekommen aber keine Karte im Eingang
  und werden nicht von der KI ausgewertet. So bleibt der Eingang bei einem Rückblick leer.

Ein Rückblick läuft in Paketen von 150 Mails, die neuesten zuerst, auch wenn die Oberfläche nicht
offen ist. Der Stand steht im Bereich Import unter „Läuft gerade“. Das Postfach wird dabei nur
gelesen; geholt wird der Text der Mail, Anhänge nicht.

### Google: Kalender und Mail (Anmeldung per OAuth)

Google nimmt für Kalender kein Passwort und kein App-Passwort an. Du brauchst einmalig einen
eigenen Zugang in der Google Cloud Console; er gilt danach für alle deine Google-Konten.
Die Menüpunkte der Console ändern sich gelegentlich, die Schritte bleiben dieselben.

**Einmalig in der Google Cloud Console** (console.cloud.google.com, mit einem deiner Konten):

1. Neues Projekt anlegen, z. B. „BrainManager“.
2. Die „Google Calendar API“ für das Projekt aktivieren, und für Mail zusätzlich die
   „Gmail API“.
3. Den OAuth-Zustimmungsbildschirm einrichten: Nutzertyp „Extern“, App-Name und deine
   Mailadresse eintragen.
4. Den Veröffentlichungsstatus auf „In Produktion“ stellen. Im Status „Test“ läuft die
   Anmeldung alle sieben Tage ab und du müsstest jedes Konto wöchentlich neu verbinden.
   Eine Prüfung durch Google brauchst du für den Eigengebrauch nicht; du siehst bei der
   Anmeldung dann den Hinweis, dass die App nicht überprüft ist, und gehst über „Erweitert“
   weiter.
5. Anmeldedaten erstellen: „OAuth-Client-ID“, Anwendungstyp „Webanwendung“. Als autorisierte
   Weiterleitungs-URI genau eintragen: `http://localhost:8020/api/google/callback`
6. Client-ID und Clientschlüssel in die `.env` eintragen und BrainManager neu starten:

```
BM_GOOGLE_CLIENT_ID=...
BM_GOOGLE_CLIENT_SECRET=...
```

**Je Google-Konto, am Rechner, auf dem BrainManager läuft:**

1. Im Browser öffnen: `http://localhost:8020/api/google/verbinden?konto=Privat`
   (den Namen hinter `konto=` wählst du frei, je Konto einen anderen).
2. Bei Google das gewünschte Konto wählen und den Zugriff bestätigen.
3. Du landest wieder bei BrainManager mit der Meldung „Google-Konto verbunden“.

Das muss am Rechner selbst passieren, nicht am Handy: Google leitet nur an `localhost` zurück,
nicht an eine Adresse im Heimnetz.

**Was BrainManager darf und speichert**

- Beim Verbinden kreuzt du an, wofür das Konto gilt: Kalender, Mail oder beides. Angefragt
  werden nur die Rechte der gewählten Dienste.
- Kalender: Termine lesen und schreiben sowie die Liste deiner Kalender lesen. Vorhandene
  Termine ändert oder löscht BrainManager nicht.
- Mail: nur lesen. Mit diesem Recht kann BrainManager keine Mail ändern, verschieben, löschen
  oder senden. Ein App-Passwort brauchst du für Gmail dann nicht mehr.
- Du kannst auf der Google-Seite einzelne Rechte abwählen; BrainManager nutzt dann nur, was du
  bestätigt hast. Um Dienste später zu ändern, verbindest du das Konto mit demselben Namen neu.
- Gespeichert wird je Konto ein Erneuerungs-Token im lokalen Geheimnis-Ordner
  (`<BM_DATA_DIR>/secrets/google`), nicht in der Dropbox und nicht im Repository. Dein
  Google-Passwort sieht BrainManager nie.
- Angezeigt werden die Kalender, die du in Google eingeblendet hast. Nur lesbare Kalender
  (z. B. Feiertage) stehen nicht als Ziel zur Auswahl.
- Trennen: `POST /api/google/trennen?konto=Privat` löscht das Token lokal. Den Zugriff selbst
  widerrufst du im Google-Konto unter Sicherheit bei den Drittanbieter-Zugriffen.

Nach einer Änderung an `.env`: `docker compose up -d brainmanager`.

## Stand der Prüfung

Mail, CalDAV und Google sind mit Attrappen getestet (nachgebildetes Postfach, nachgebildete
Kalender-Server, nachgebildete Google-Antworten). Gegen ein echtes Postfach, einen echten
Nextcloud- oder GMX-Kalender und gegen Google selbst sind sie noch nicht gelaufen.
