# Lokale Modelle: wer was übernimmt

BrainManager rechnet mit mehreren Modellen auf dem eigenen Rechner. Welches Modell welche Aufgabe
übernimmt, stellst du unter Einstellungen, „Lokale KI“ ein. Im Gespräch sind alle wählbar.

## Aufgaben und Voreinstellung

| Aufgabe | Voreinstellung | Warum |
|---|---|---|
| Neue Schreiben (Scan, einzelner Upload): Steckbrief und Karte | Qwen 4 35B | im Test am gründlichsten, kein Fehlgriff |
| Mails und Sammelimport (Ordner, Nachzug, Mail-Anhänge) | Gemma 4 E4B | schnell, erkennt jede Handlung; hält den Rechner frei |
| Verträge erkennen (Anbieter, Betrag, Rhythmus) | Standardmodell (qwen3.5:4b) | liest Beträge so gut wie die großen, in 6 s |
| Gespräch | Qwen 4 35B | dasselbe Modell wie für neue Schreiben: kein Umladen |
| Stapel trennen, Aufträge, Schwärzen | Standardmodell | kurz und häufig |
| Suche | bge-m3 | Einbettungen, läuft immer mit |

Die Zahlen dazu stehen in [modellmessung.md](modellmessung.md). „Voreinstellung“ nimmt das Modell
nur, wenn es auf dem Rechner bereitsteht. Fehlt es (Laptop ohne Grafikkarte, Server aus), übernimmt
das Standardmodell; dasselbe gilt, wenn ein ausdrücklich gewähltes Modell gerade nicht erreichbar
ist. An jeder Karte steht, welches Modell sie geschrieben hat.

Zweite Lesung: Legt ein kleines Modell ein Schreiben ab, obwohl es eine Aufgabe vermutete, liest
das große Modell nach (das für neue Schreiben, sonst das beste erreichbare).

## Wo die Modelle laufen

- **Ollama** (Port 11434): das Standardmodell (`OLLAMA_CHAT_MODEL`), Gemma 4 E4B und die Suche.
- **Modell-Server „gross“** (Port 9933, offizielles llama.cpp): Qwen 4, Qwen3.6, Gemma 4 26B, Ornith.
- **Modell-Server „bonsai“** (Port 9931, llama.cpp-Ableger von PrismML): Bonsai 2.5, siehe [bonsai.md](bonsai.md).

Beide Modell-Server laufen im Verteiler-Betrieb: Sie bieten ihre Modelle an und laden das verlangte
auf Zuruf, je Server höchstens eines. Welche Modelle mit welchen Einstellungen laufen, steht in
`scripts/modellserver/gross.ini` und `bonsai.ini`. Die Werte dort sind die abgestimmte Einstellung
für 6 GB Grafikkarte und 32 GB Arbeitsspeicher; ohne sie rechnen die großen Modelle bis zu sechsmal
langsamer.

## Eine Grafikkarte, ein Modell

Auf 6 GB passt immer nur ein Modell. Teilen sich zwei die Karte, weicht eines in den Arbeitsspeicher
aus (gemessen: Qwen 4 mit 6 statt 32 Token je Sekunde). Deshalb geht jede größere lokale Anfrage
durch eine gemeinsame Stelle (`brainmanager/ai/grafikkarte.py`): Sie wartet, bis die laufende fertig
ist, lässt die anderen ihr Modell entladen und rechnet dann allein. Folgen:

- Wechselt die Aufgabe das Modell, lädt das neue erst: rund 45 Sekunden bei den großen, 10 bis 20
  bei den kleinen. Gemessen in der App (7.12.2026, ein kurzes Schreiben): Qwen 4 nach dem Laden
  58 s, geladen 11 s; danach Gemma 4 E4B 28 s; zurück zu Qwen 4 67 s. Direkt nach dem Laden schreibt
  ein großes Modell noch langsamer (23 statt 32 Token je Sekunde), bis sein Zwischenspeicher gefüllt ist.

## Das Gespräch hat Vorrang

Nach einer Antwort im Gespräch (auch im Gespräch an einer Karte) bleibt das Modell eine einstellbare
Zeit geladen: Einstellungen, „Lokale KI“, „Gespräch hat Vorrang“, Vorgabe 5 Minuten. In dieser Zeit
wartet Hintergrundarbeit, die ein anderes Modell bräuchte (Mails lesen, Verträge erkennen, Import),
statt das Modell zu verdrängen; der Eingang zeigt dann, wie lange noch. Hintergrundarbeit mit
demselben Modell läuft weiter, und was du selbst anstößt, wartet nie.

Danach entlädt die App die großen Modelle selbst (`Grafikkarte.tidy`), weil sie neben der Karte rund
20 GB Arbeitsspeicher belegen: nach einem Gespräch mit dem Ende der Bereitzeit, nach Hintergrundarbeit
nach drei Minuten. Der Server hat nur noch ein Netz darunter (`-Ruhe`, 40 Minuten), falls die App
nicht läuft. Für die Modelle in Ollama gilt weiter die Haltezeit („Modell geladen lassen“).

Das Suchmodell (bge-m3, 0,66 GB) bleibt dabei auf der Karte: Gemessen am 8.12.2026 schrieb Qwen 4
daneben genauso schnell (31 Token je Sekunde, Karte 5,8 von 6 GB), und die Suche zu jeder Frage im
Gespräch braucht dann 1,0 statt 2,2 Sekunden.

## Ladezeit und Vorwärmen

Gemessen am 10.12.2026 auf dem Heim-PC (Qwen 4, erfundener Text, nur Zeiten): Laden bis zur ersten Antwort 77 bis
219 Sekunden, danach noch 17 bis 21 Sekunden für die ersten 30 Token; geladen antwortet dasselbe in 0,3 Sekunden.
Ursache: Die Modelldateien (30 GB) liegen auf der SATA-SSD, und Qwen 4 läuft mit `--load-mode mmap --lazy-mode on`.
Der Server holt die Gewichte also erst beim Rechnen in kleinen Stücken von der Platte. Hat Windows die Datei noch
im Arbeitsspeicher (Cache), geht das in gut einer Minute; ist sie verdrängt (32 GB Arbeitsspeicher, davon belegen
Docker, Paperless und die Experten selbst einen großen Teil), dauert es drei bis vier Minuten. Ohne `lazy-mode`
müsste das ganze Modell in den Arbeitsspeicher, das passt neben allem anderen nicht.

Deshalb **wärmt die App vor**: Gehst du ins Eingabefeld des Chats oder eines Kartengesprächs und ist ein großes Modell
gewählt, das nicht geladen ist, lädt die App es schon, während du tippst (`POST /api/chat/vorwaermen`). Belegt gerade
etwas anderes die Grafikkarte, passiert nichts. Danach gilt die Bereitzeit des Gesprächs. Was wirklich hülfe, wäre
mehr Arbeitsspeicher (64 GB), damit Windows die Modelldatei behalten kann.

## Nachdenken

Im Gespräch wählst du es neben dem Modell (die Wahl merkt sich der Browser je Modell). Für die
Hintergrundaufgaben steht es in den Einstellungen neben dem Modell der Aufgabe; Vorgabe ist „aus“.

| Modell | Stufen | Wie |
|---|---|---|
| Qwen 4 | aus, mittel, hoch | Der Server beendet das Nachdenken nach 300 bzw. 1000 Token (`thinking_budget_tokens`). Stufen (`reasoning_effort`) lehnt er bei diesem Modell ab. |
| Bonsai 2.5 | aus, mittel, hoch | `reasoning_effort` medium bzw. xhigh; nach 700 bzw. 1400 Token setzt es mit seinen Notizen neu an. |
| Modelle in Ollama | aus, an | soweit Ollama „thinking“ meldet |
| Qwen3.6, Gemma 4 26B, Ornith | aus | nicht gemessen |

Gemessen am 8.12.2026 mit Qwen 4 (geladen, rund 35 Token je Sekunde):

- Steckbrief eines kurzen Schreibens über den Weg der App: ohne Nachdenken 8 bis 9 s, mittel 15 s,
  hoch 10 s. Bei einem einfachen Schreiben hört das Modell von selbst auf zu denken, lange bevor
  die Grenze erreicht ist.
- Eine Fristfrage direkt am Server: ohne Grenze dachte es 2500 Token lang nach und kam nicht zur
  Antwort; mit der Grenze von 300 Token antwortete es richtig. Deshalb gibt es kein „Nachdenken ohne
  Grenze“.

Die Grenze ist also die Obergrenze des Aufschlags: bei mittel rund 10 bis 25 s, bei hoch bis etwa
anderthalb Minuten. Mit Nachdenken streut Qwen 4 laut Fremdmessung etwa doppelt so oft fremde
Schriftzeichen ein (11 statt 5 %); die Schriftprüfung fängt das ab. Ob Nachdenken die Karten besser
macht, ist nicht gemessen.

## Bilder

Qwen 4 sieht angehängte Bilder direkt (Bildteil `mmproj` in `gross.ini`, im Arbeitsspeicher, weil auf
der Karte kein Platz mehr ist). Die App verkleinert Bilder vorher auf 1280 Pixel an der längsten Seite
(`llamacpp.shrink`). Gemessen am 8.12.2026 mit einem erfundenen A4-Schreiben: in Originalgröße
(1240 × 1754) 45 s, verkleinert 15 s, beide Male Betrag und Frist richtig; Text ohne Bild bleibt
gleich schnell. Die übrigen großen Modelle bekommen aus Bildern weiter nur den Text der Texterkennung.

## Fremde Schriftzeichen

Qwen 4 streut in rund jede zwanzigste längere deutsche Antwort einzelne chinesische Wörter ein
(bekannter Fehler des Modells). Jede Antwort eines lokalen Modells wird deshalb geprüft: Enthält
sie Zeichen einer fremden Schrift, die im Schreiben selbst nicht vorkommen, fragt die App einmal
neu; bleibt es dabei, werden die Zeichen entfernt (`brainmanager/ai/schrift.py`).

## Einrichten (Rechner mit Grafikkarte)

1. Programme nach `C:\BrainManager\werkzeuge`: offizielles llama.cpp (CUDA-Fassung samt
   `cudart`-Paket) nach `llama-cpp\b13035\bin`, den PrismML-Ableger nach `prismml\llama`.
2. Modelldateien an die Orte, die in `scripts/modellserver/*.ini` stehen. Andere Pfade: Kopie der
   Datei als `C:\BrainManager\werkzeuge\modellserver-gross.ini` (bzw. `-bonsai.ini`) anpassen;
   sie hat Vorrang.
3. In `.env`: `LLAMACPP_URL=http://host.docker.internal:9933,http://host.docker.internal:9931`,
   dann `docker compose up -d --force-recreate brainmanager`.
4. Starten: `powershell -ExecutionPolicy Bypass -File scripts\modellserver_starten.ps1 -Waechter`
   (so startet es die geplante Aufgabe „BrainManager Modell-Server“ bei der Anmeldung).
   `-Stoppen` beendet Server und Wächter, `-Nur gross` startet nur einen.

Der Wächter startet einen Server neu, wenn er sich beendet. Jeder Neustart steht in
`modellserver-waechter.log`, das Protokoll des beendeten Laufs bleibt als
`modellserver-<Name>-absturz-<Zeit>.log` liegen. Nach fünf Fehlstarts in Folge gibt er den Server auf.

Die Server lauschen nur auf dem eigenen Rechner (127.0.0.1) und nehmen keine Anfragen aus dem Netz an.

## Ein Modell hinzufügen

1. Datei laden, Abschnitt in `gross.ini` ergänzen (Name in eckigen Klammern = Kennung in der App).
2. Mit `scripts/modell_messen.ps1` und `scripts/verstehen_messen.py` messen.
3. Optional Name und Hinweis in `brainmanager/ai/llamacpp.py` (`MODELS`) eintragen; ohne Eintrag
   erscheint das Modell unter seiner Kennung.
