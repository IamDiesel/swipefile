# swipefile (Arbeitstitel im Code: BrainManager)

Second Brain mit lokaler KI und Claude-Schnittstelle. Stand: Phase 1 (Fundament).

## Was schon da ist

- **KI-Schicht** (`brainmanager/ai`): eine Schnittstelle (Chat, Extraktion nach Schema, Embeddings),
  Anbieter Ollama (lokal) und Claude (Cloud), Umschalter und Regeln je Datenklasse.
  "Nur lokal" bleibt lokal, egal wie der Schalter steht.
- **Modulvertrag** (`brainmanager/core/modules.py`): ein Modul ist ein Ordner mit `manifest.json`
  und `module.py`. Beispiel: `brainmanager/modules/briefe`.
- **API** (`brainmanager/api.py`): `/health`, `/ai/status`, `/ai/switch`, `/modules`.
  `api.py` ist der Kern (App, Anmeldung, Aufgaben und Karten, Heute und Suche, Vorgänge, Start des Dienstes).
  Die übrigen Bereiche stehen je in einer Datei `brainmanager/api_<bereich>.py`: Warteschlange der KI, Mail und
  Kalender, Verträge, Konten und Einstellungen, Artefakte (Adressen, Verknüpfungen, Graph, Ablage), Sicherung,
  Zahlungen mit Splitwise, die Sicht für Claude, Wissen, der KI-Chat, Steuer, Import und Scanlauf, Notizen mit
  Gesprächen am Vorgang. Ein solcher Teil meldet seine Endpunkte an der App aus `api.py` an
  und holt, was er vom Kern braucht, über `kern.<name>`. Einen weiteren Abschnitt zieht `scripts/teil_auslagern.py`
  heraus; `tests/test_schnittstelle.py`, `tests/ablauf/routen.py` und `tests/ablauf/rundgang.py` fangen dabei die
  typischen Fehler (fehlender Name, abgefangener Endpunkt, Fehler beim Aufruf).
- **Oberfläche** (`brainmanager/web`): `index.html` ist nur das Gerüst. Stile liegen in `app.css` und
  `chat.css`, die Skripte je Bereich in einer Datei (`basis.js`, `eingang.js`, `chat.js`, …, `start.js`).
  Die Skripte teilen sich einen Namensraum und werden in der Reihenfolge aus `index.html` geladen;
  `start.js` kommt zuletzt. Grundlagen, die jeder Bereich braucht (Elemente bauen, Abruf, Datum, Meldung, Adress-Etikett),
  stehen in `basis.js`; je Thema eine Datei: Eingang, Aufgaben, Chat, Heute, Suche, Kalender, Graph, Artefakte (das Blatt
  zu jedem Eintrag, Zuordnen), Ablage, Vorgänge, Notizen, Zahlungen, Verträge, Steuer, Konten, Karte, Blatt, Import.
  Weil sich alle einen Namensraum teilen, prüft `tests/oberflaeche/skripte.py` sie am Stück mit ESLint: kein Name, den
  es nirgends gibt, keiner doppelt, nichts Unbenutztes, nichts, was beim Laden zu früh gebraucht wird.
- **Notizen und Gespräche am Vorgang** (`brainmanager/api_notizen.py`, `brainmanager/core/gespraeche.py`): Eine Notiz
  hat eine Adresse (`notiz:12`) und einen Editor. Nennt ihr Text eine Adresse wie `brief:412`, steht sie danach auch an
  diesem Eintrag; über „Zuordnen“ hängt sie an einem Termin, einer Aufgabe oder einem Schreiben. Zu jedem Vorgang lassen
  sich Gespräche mit der KI führen, die dort gespeichert bleiben (Wortlaut ja, Bilder nein). Online-Modelle sehen Notizen
  nur mit der Freigabe „Claude darf deine Notizen lesen“. Notizen stehen als eigene Gruppe in der Suche und als Knoten
  im Graphen (an ihrem Vorgang und an allem, worauf sie verweisen).
- **Der Chat weiß, was du offen hast**: Steht ein Vorgang in der Ansicht, bekommt die KI ihn mit; aus jedem Blatt und
  aus dem Notiz-Editor setzt „Frag die KI dazu“ den Bezug auf diesen Eintrag. Die Zeile über dem Eingabefeld zeigt den
  Bezug und nimmt ihn wieder weg. Für Online-Modelle gilt dabei dasselbe wie für genannte Adressen: nur, was freigegeben ist.
- **Prüfen** (`scripts/pruefen.py`): ein Befehl für Unit-Tests, die statische Prüfung der Skripte (braucht Node; ohne
  Node wird sie übersprungen, auf GitHub ist sie Pflicht), Ablauftests (`tests/ablauf`, die echte Schnittstelle
  gegen eine Datenbank) und mit `--browser` die Oberfläche im Browser (`tests/browser`, auch mit Berührungen und
  Bildschirmtastatur). Ablauf- und Browsertests arbeiten nie mit echten Daten: Sie legen sich bei jedem Lauf die
  Datenbank `brainmanager_test` neu an und nutzen eigene Einstellungen ohne Konten, Schlüssel und erreichbare KI
  (`tests/hilfen/umgebung.py`). Im Container: `docker compose exec brainmanager python scripts/pruefen.py`.
  GitHub führt bei jedem Push alles aus (`.github/workflows/pruefen.yml`).
- **Dienste** (`docker-compose.yml`): PostgreSQL mit pgvector, Paperless-ngx.
- **Mail** (`brainmanager/modules/mail`): liest neue E-Mails per IMAP, nur lesend, und macht daraus
  Karten wie bei Briefen. **Kalender** (`brainmanager/modules/kalender`): trägt Termine per CalDAV
  (Nextcloud, GMX) oder in Google-Kalender ein, mehrere Kalender und Konten nebeneinander. Einrichtung: `docs/mail-kalender-einrichten.md`.
- **Heute** (Startseite der Oberfläche): was auf deine Entscheidung wartet, was überfällig, heute
  und diese Woche ansteht, Termine, Kündigungsfristen, Suche über alles und eigene Aufgaben.
- **Navigation:** Heute, Eingang, Vorgänge, Verträge, Kalender, Ablage (Mails, Zahlungen, Splitwise, Steuer, Wissen als
  Unterreiter), Suche; unten Werkzeuge (Graph, Import), Konten, Einstellungen. Am Handy alles unter „Mehr“.
- **Erinnerung per Mail** (`brainmanager/core/erinnerung.py`): einmal am Tag ab 8 Uhr eine Mail an dich mit der Zahl
  wartender Karten und den Fristen der nächsten sieben Tage, ohne Inhalte. Aus, bis du sie in den Einstellungen setzt.
- **KI-Schlange:** Aufträge, die länger als zwei Stunden warten (Rechner aus), rechnet die KI nicht still nach; sie stehen
  als „liegen geblieben“ zum Nachholen oder Verwerfen.
- **Suche** (`brainmanager/core/suchsprache.py`): über alles, mit „genauer Wortfolge“, `-ausschließen`, `A ODER B`,
  `versich*` und Filtern `absender:`, `jahr:2024` bzw. `jahr:2022-2024`, `kategorie:`, `art:`. Dieselbe Sprache nutzt
  die KI beim Nachschlagen. Die Art eines Briefs kommt aus einer festen Auswahl (`core/arten.py`); die genaue
  Bezeichnung („Lohnsteuerbescheinigung“) bleibt daneben erhalten.
- **Vorgänge** (`brainmanager/core/vorgaenge.py`): Themenstränge wie „Steuer 2025“ mit Zeitleiste
  aus Briefen, Mails, Aufgaben, Terminen und eigenen Notizen. Die KI schlägt beim Vorbereiten
  einer Karte einen Vorgang vor; zugeordnet wird mit deiner Bestätigung. Ein Schreiben kann in
  mehreren Vorgängen stehen; die Graphenansicht zeigt diese Berührungspunkte.
- **Freigaben für Claude**: in den Einstellungen je Kategorie schaltbar. Gesundheit, Steuer und
  Bank sind gesperrt, bis du sie freigibst. MCP-Werkzeuge: Archivsuche, Vorgänge, offene Aufgaben
  und (nur nach Freigabe) Verträge.
- **Konten** (`brainmanager/core/konten.py`): Zugänge der Module pflegst du in der Oberfläche im
  Tab „Konten“. Jedes Modul meldet seine Kontotypen über `account_types()`; die Formulare
  entstehen daraus. Geheime Werte liegen lokal im Geheimnis-Ordner.
- **Verträge** (`brainmanager/core/vertraege.py`): Abos, Mitgliedschaften und laufende Verträge mit
  Kosten je Monat und Konto. Die KI schlägt sie aus Briefen und Mails vor, du kannst sie auch selbst
  eintragen. Vor einer Kündigungsfrist (Vorlauf `BM_VERTRAG_VORLAUF_TAGE`, Standard 30) entsteht
  eine Karte mit vorbereitetem Kündigungsschreiben.
  Viele Schreiben zum selben Vertrag ergeben einen Eintrag mit Verlauf (Beitragsänderungen,
  Standmitteilungen, Nachträge); wie der Abgleich arbeitet, steht in `docs/vertraege.md`.
- **Modellvergleich** (`scripts/modellvergleich.py`): wertet dieselben Dokumente mit mehreren
  lokalen Modellen aus und schreibt einen Bericht; Archiv und Aufgaben bleiben unverändert.

## Einrichten

```powershell
copy .env.example .env        # Passwoerter und ggf. ANTHROPIC_API_KEY eintragen
py -m venv .venv
.venv\Scripts\pip install -e ".[dev]"
.venv\Scripts\pytest
.venv\Scripts\python scripts\check_local_ai.py
.venv\Scripts\uvicorn brainmanager.api:app --port 8000
docker compose --env-file .env up -d      # Paperless: http://localhost:8010
```

## Lokale KI

Ollama laeuft nativ unter Windows, Modelle liegen in `C:\BrainManager\models`. Massgeblich ist der
Modellordner in den Einstellungen der Ollama-App; die Umgebungsvariable `OLLAMA_MODELS` allein
aendert ihn dort nicht. Sie liegen auf der SSD: Die Modelle wechseln sich auf der Grafikkarte ab und werden
dabei immer wieder von der Platte geladen.

| Zweck | Modell | Wo |
| --- | --- | --- |
| Standardmodell: Vertraege, Stapel trennen, Auftraege | `qwen3.5:4b` | Ollama |
| Mails und Sammelimport | `gemma4:e4b` | Ollama |
| Neue Schreiben und Gespraech | Qwen 4 35B | Modell-Server (llama.cpp) |
| Embeddings | `bge-m3` | Ollama |

Welches Modell welche Aufgabe uebernimmt, steht unter Einstellungen, "Lokale KI"; im Gespraech sind
alle waehlbar. Auf einem Rechner ohne die grossen Modelle uebernimmt das Standardmodell alles.
Einrichtung der Modell-Server und wie sich die Modelle die Grafikkarte teilen: `docs/lokale-modelle.md`.

`ollama ps` zeigt, ob ein Modell zu 100 % auf der GPU liegt.

## Ordner

- Code: dieser Ordner
- Daten: `D:\BrainManager\data` (Archiv, Datenbank)
- Modelle: `C:\BrainManager\models` (Ollama), `C:\BrainManager\modelle` und `C:\BrainManager\werkzeuge` (Modell-Server), alles auf der SSD

## Naechste Schritte (Phase 2)

Scan-Profil am Brother MFC-L2750DW, Stapel-Trennung durch die KI, Paperless-Anbindung,
Felder extrahieren, Suche.
