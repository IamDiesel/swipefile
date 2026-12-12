# Lokale Modelle messen und vergleichen

Zwei Werkzeuge, beide auf dem Rechner mit der Grafikkarte:

- `scripts/modell_messen.ps1` misst das **Tempo** eines GGUF-Modells mit dem llama.cpp-Server in einer Einstellung:
  Ladezeit, Speicher, Erzeugen und Einlesen, jeweils direkt nach dem Laden (kalt) und danach. Jede Messung landet als
  Zeile in `messreihe.jsonl` im Modellordner.
- `scripts/vertragsvergleich.py` misst die **Genauigkeit**: Jedes Modell liest dieselben Vertragsschreiben mit
  demselben Auftrag wie im Betrieb. Mit `--erwartet datei.json` (Paperless-ID → richtiger Beitrag) zählt der Bericht
  aus, wie oft ein Modell richtig liegt. Die Berichte enthalten Auszüge aus den Schreiben und bleiben im Datenordner.

Der Messserver lauscht auf Port 9932, damit BrainManager ihm keine Anfragen schickt. Die Modell-Server (9931, 9933)
sind währenddessen aus, sonst teilen sich zwei Modelle die Grafikkarte.

```
powershell -ExecutionPolicy Bypass -File scripts\modellserver_starten.ps1 -Stoppen
powershell -ExecutionPolicy Bypass -File scripts\modell_messen.ps1 -Datei Qwen3.6-35B-A3B-Q4_K_M.gguf -Name q-auto
powershell -ExecutionPolicy Bypass -File scripts\modell_messen.ps1 -Datei Qwen3.6-35B-A3B-Q4_K_M.gguf -Name q-cmoe -Zusatz "-ngl 99 -cmoe"
powershell -ExecutionPolicy Bypass -File scripts\modellserver_starten.ps1 -Waechter
```

## Messreihe vom 4.12.2026 (Heim-PC: RTX 2060 mit 6 GB, i7-12700K, 32 GB)

Gleiche Anfragen für alle: eine kurze Frage mit 200 Token Antwort, ein Brief mit rund 1.500 Token. Kontext 8.192.

### Tempo

| Modell und Einstellung | Erzeugen | Einlesen | Grafikspeicher | Arbeitsspeicher |
|---|---|---|---|---|
| Bonsai 2.5 27B (PTQ1_0), automatisch | 8,4 Tok/s | 231 Tok/s | 5,5 GB | 8 GB |
| Qwen3.6 35B-A3B (Q4_K_M), automatisch | 30,1 Tok/s | 261 Tok/s | 5,4 GB | 19 GB |
| Qwen, alle Experten im Arbeitsspeicher (`-ngl 99 -cmoe`) | 25,4 Tok/s | 239 Tok/s | 3,9 GB | 19 GB |
| Qwen, Experten von 4 Schichten auf der Karte (`-ngl 99 -ncmoe 36`) | 28,8 Tok/s | 247 Tok/s | 5,6 GB | 19 GB |
| Qwen, automatisch, 8 Threads (`-t 8`) | 25,5 Tok/s | 248 Tok/s | 5,4 GB | 19 GB |
| Qwen, automatisch, Zwischenspeicher q8 (`-ctk q8_0 -ctv q8_0`) | 29,5 Tok/s | 248 Tok/s | 5,4 GB | 19 GB |
| Qwen, automatisch, mit MTP-Entwurfsmodell | 21,6 Tok/s | 206 Tok/s | 5,5 GB | 20 GB |
| Ornith 1.5 35B (Q4_K_M), automatisch | 30,5 bis 32,7 Tok/s | 268 bis 274 Tok/s | 5,0 GB | 20 GB |
| Ornith, alle Experten im Arbeitsspeicher (`-ngl 99 -cmoe`) | 31,4 Tok/s | 242 Tok/s | 2,9 GB | 20 GB |

Was daraus folgt:

- **Die automatische Verteilung ist die beste.** Der Server legt die dichten Gewichte aller 40 Schichten auf die Karte
  und füllt den Rest mit Experten auf, feiner als es `-ncmoe` von Hand kann.
- **Weniger Threads, der kleinere Zwischenspeicher und MTP bringen auf dieser Karte nichts** oder kosten Tempo. Das
  Entwurfsmodell nimmt der Karte Platz weg, den die Experten besser nutzen.
- **Qwen ist ein Modell mit Experten (256 je Schicht, 8 aktiv).** Es liegt größtenteils im Arbeitsspeicher und wird beim
  ersten Gebrauch von der Platte geholt. Die erste Anfrage nach dem Laden ist deshalb langsam (73 Tok/s Einlesen,
  18 Tok/s Erzeugen), danach gelten die Werte der Tabelle. Dafür braucht es rund 19 GB freien Arbeitsspeicher.
- **Ornith ist gleich schnell wie Qwen3.6** und verliert kaum, wenn alle Experten im Arbeitsspeicher bleiben. Dann
  belegt es nur 2,9 GB der Karte (einschließlich der rund 1,4 GB des Desktops).
- **Die Verteilung entsteht beim Laden und bleibt dann so.** Lädt ein großes Modell, während Ollama noch ein Modell auf
  der Karte hält, landet es fast ganz im Arbeitsspeicher und bleibt bis zum nächsten Neuladen langsam: Bonsai kam so
  auf 2,9 statt 8,4 Tok/s. Vor einer Messung deshalb `ollama stop <modell>`.

### Genauigkeit (33 Vertragsschreiben, richtiger Beitrag laut Vorgabe)

| Modell | freies Lesen | mit Auswahlliste | Sekunden je Schreiben |
|---|---|---|---|
| qwen3.5:4b (Ollama, liest im Betrieb) | 30 von 33 | 31 von 33 | 6 bis 7 |
| Bonsai 2.5 27B | 32 von 33 | 30 von 33 | 57 |
| Qwen3.6 35B-A3B | 29 von 33 | 32 von 33 | 17 bis 18 |
| Ornith 1.5 35B | 9 von 33 | 32 von 33 | 19 |

Ornith findet beim freien Lesen in 28 von 33 Schreiben gar keinen Beitrag; mit der Auswahlliste liegt es gleichauf mit
Qwen3.6. Am 1.12. kam qwen3.5:4b auf denselben Schreiben nur auf 26 von 33: Der Leseauftrag wurde seither verbessert,
ältere Zahlen sind deshalb nicht vergleichbar.

Für das Lesen von Briefen bleibt qwen3.5:4b die richtige Wahl: fast so genau wie die großen Modelle und dreimal so
schnell wie das nächste. Die großen Modelle sind für das Gespräch da.

## Verstehen von Schreiben (4.12.2026)

Das Heraussuchen eines Beitrags sagt wenig darüber, ob ein Modell ein Schreiben versteht. Dafür gibt es einen eigenen
Satz: 16 erfundene Schreiben mit festgelegter Lösung (`tests/verstehen/schreiben.py`), bearbeitet wie im Betrieb
(Steckbrief und Empfehlung), automatisch bewertet (`tests/verstehen/bewertung.py`): richtige Handlung, richtige Frist,
die Kernpunkte, Steuer erkannt; jeder Fehlgriff kostet einen Punkt.

```
python scripts/verstehen_messen.py --lauf name qwen3.5:4b
python scripts/verstehen_messen.py --lauf name --llama qwen3.6-35b-a3b=http://host.docker.internal:9932
```

| Modell | Punkte (von 72) | Handlung richtig | wollte das Richtige | herabgestuft | Frist | Kernpunkte | Steuer | Sekunden je Schreiben |
|---|---|---|---|---|---|---|---|---|
| Qwen3.6 35B-A3B | 66 (92 %) | 13 von 16 | 14 | 2 | 11 von 11 | 39 von 42 | 3 von 3 | 28 |
| Ornith 1.5 35B | 65 (90 %) | 13 von 16 | 15 | 2 | 11 von 11 | 39 von 42 | 3 von 3 | 30 |
| Bonsai 2.5 27B | 62 (86 %) | 13 von 16 | 14 | 1 | 10 von 11 | 38 von 42 | 1 von 3 | 144, ein Ausfall |
| qwen3.5:4b | 55 (76 %) | 5 von 16 | 14 | 11 | 11 von 11 | 39 von 42 | 0 von 3 | 14 |

Was daraus folgt:

- **Das kleine Modell versteht die Schreiben, scheitert aber an der Belegprüfung.** Es fasst richtig zusammen, findet
  jede Frist und schlägt in 14 von 16 Fällen die richtige Handlung vor. Den wörtlichen Belegsatz, den
  `empfehlung.ground` verlangt, liefert es aber fast nie (15-mal leer). Elf Karten wurden deshalb zu „Zur Kenntnis.
  Das Schreiben verlangt nichts von dir“, darunter Nachzahlung, Mahnung und Fragebogen mit Frist. Mit der Herabstufung
  geht auch die Vormerkung für die Steuer verloren.
- **Die Terminbestätigung wird bei allen Modellen herabgestuft:** Sie enthält keinen Satz, der etwas „verlangt“.
- **Die getarnte Werbung** nehmen Qwen3.6 und das kleine Modell ernst (E-Mail mit Frist); Ornith und Bonsai legen sie ab.
- **Die Beitragserhöhung mit Sonderkündigungsrecht** legen alle ab. Das ist die Regel im Auftrag an das Modell
  („Beitragsanpassung verlangt nichts“, „schlage nie vor zu kündigen“), kein Missverständnis.

### Nach dem Umbau der Belegprüfung (gleicher Tag)

`empfehlung.ground` verwirft eine Handlung nicht mehr, nur weil das Modell keinen Belegsatz abgeschrieben hat: Dann sucht
die App selbst den Satz im Schreiben, der etwas verlangt (`demand_sentence`). Ein Termin gilt als belegt, wenn sein Datum
im Schreiben bei einem Termin oder einer Aufforderung steht. Schreiben, die sich an mindestens drei Stellen als Werbung
zu erkennen geben (`advert`), werden nie zur Aufgabe. Bei einer Herabstufung bleibt die Vormerkung für die Steuer.

Dieselben 16 Schreiben, vorher und nachher:

| Modell | Punkte vorher | Punkte nachher | Handlung richtig vorher | nachher | Steuer nachher | Sekunden je Schreiben |
|---|---|---|---|---|---|---|
| qwen3.5:4b | 55 von 72 | 66 von 72 | 5 von 16 | 14 von 16 | 1 von 3 | 14 |
| Qwen3.6 35B-A3B | 66 von 72 | 69 von 72 | 13 von 16 | 15 von 16 | 3 von 3 | 28 |
| Ornith 1.5 35B | 65 von 72 | 67 von 72 | 13 von 16 | 15 von 16 | 3 von 3 | 29 |

Mit den vier Gegenproben (Gewinnbenachrichtigung, Angebot in Rechnungsoptik, echte Aufforderung mit Werbeabsatz,
Bestellbestätigung) sind es 20 Schreiben: qwen3.5:4b 76 von 84 (Handlung 18 von 20), Qwen3.6 80 von 84 (19 von 20),
Ornith 78 von 84 (19 von 20). Keine Werbung wurde zur Aufgabe, obwohl alle drei Modelle bei mindestens einer antworten
oder zahlen wollten. Bei qwen3.5:4b stammt der Beleg in allen zehn Fällen von der App, bei den großen Modellen fast
immer vom Modell.

Offen bleibt bei allen: die Beitragserhöhung mit Sonderkündigungsrecht (laut Auftrag „verlangt nichts“). Das kleine
Modell erkennt Steuerbelege schlecht (1 von 3) und nennt die Einspruchsmöglichkeit nicht.

## Kleines Modell: qwen3.5:4b gegen Gemma 4 E4B (7.12.2026, auf dem Yoga)

Gemessen auf dem Yoga ohne Grafikkarte (i7-1185G7, 16 GB, Ollama, `gemma4:e4b` und `qwen3.5:4b`). Der Lauf sagt deshalb
nur etwas über die Qualität; das Tempo auf der Grafikkarte ist auf dem Heim-PC zu messen. Dieselben 20 Testschreiben, Aufruf:
`python scripts/verstehen_messen.py --lauf yoga-dez7 qwen3.5:4b gemma4:e4b`.

| | qwen3.5:4b | Gemma 4 E4B |
|---|---|---|
| Punkte von 84 | 76 | 74 |
| Handlung richtig, von 20 | 18 | 20 |
| wollte das Richtige, von 20 | 16 | 17 |
| Frist richtig, von 12 | 11 | 12 |
| Kernpunkte genannt, von 49 | 46 | 41 |
| Für die Steuer erkannt, von 3 | 2 | 3 |
| Fehlgriffe | 1 | 2 |
| Antworten mit fremden Schriftzeichen | 0 | 0 |
| Sekunden je Schreiben (nur Prozessor) | 128 | 87 |

Was die Zahlen sagen:

- **Bei den Punkten Gleichstand.** Zwischen zwei Läufen desselben Modells liegen rund 3 Punkte (qwen3.5:4b: 73 im
  ersten Nachtlauf, 76 im zweiten und 76 am 4.12. auf dem Heim-PC).
- **Gemma entscheidet besser, qwen fasst vollständiger zusammen.** Gemma trifft Handlung, Frist und Steuer öfter und
  liefert den Belegsatz fast immer wörtlich aus dem Schreiben; qwen lässt das Feld meist leer, die App sucht ihn dann
  selbst. Dafür fehlen in Gemmas Zusammenfassungen öfter Einzelheiten (neuer Abschlag, Betrag, „bereits bezahlt“).
- **Eine der 20 richtigen Handlungen von Gemma ist Ansichtssache:** Bei der Beitragserhöhung mit Sonderkündigungsrecht
  legt Gemma ein To-do „Kündigung“ mit Frist an. Die Bewertung zählt das als richtig, der Auftrag an das Modell sagt
  aber „schlage nie vor zu kündigen“. Ob es dafür eine Karte geben soll, ist noch nicht entschieden.
- **Fehlgriffe von Gemma:** ein To-do mit Fälligkeit zum Rentenbeginn 2047 aus einem „sollten Zeiten fehlen, können
  Sie …“, und wie qwen will es das Angebot in Rechnungsoptik überweisen (die App legt es ab).
- **Getarnte Werbung** nehmen beide ernst; die App fängt alle Fälle ab.

### Zwei Fehler der App, die der erste Nachtlauf (yoga-dez6) gezeigt hat

Vor der Korrektur kamen qwen3.5:4b auf 73 Punkte (Handlung 15 von 20) und Gemma 4 E4B auf 71 (19 von 20).

- **Deutsch geschriebenes Datum wurde verworfen.** Beide Modelle erkannten den Arzttermin richtig, schrieben aber
  „16.12.2026“ bzw. „16.12.2026, 08:40 Uhr“ statt `2026-12-16`. `normalize` nahm nur die verlangte Schreibweise an,
  das Datum fiel weg, aus dem Termin wurde ein To-do ohne Beleg und daraus „Zur Kenntnis“. Jetzt gelten beide
  Schreibweisen, auch mit angehängter Uhrzeit; die Uhrzeit wird als `HH:MM` übernommen („08:40 Uhr“, „8.40“).
- **Werbung wurde für die Steuer vorgemerkt.** Hielt das Modell einen versprochenen Gewinn für steuerlich wichtig,
  machte die Herabstufung daraus „Für die Steuer vormerken“. Werbung wird jetzt immer nur abgelegt.

## Messreihe vom 7.12.2026 auf dem Heim-PC: Qwen 4, Gemma 4 26B, Gemma 4 E4B

### Zweiter Server

Der Ableger von PrismML (Build 12232) lädt Qwen 4 nicht (`unknown pre-tokenizer type: 'qwen4'`), und ihm fehlt
`--moe-cache-cpu-share`. Für Qwen 4 und Gemma 4 26B läuft deshalb der offizielle llama.cpp-Server (b13035, CUDA 12.4)
aus `C:\BrainManager\werkzeuge\llama-cpp\b13035\bin`. Qwen3.6 läuft auf beiden gleich schnell (29,4 gegen 30,1 Token/s
ohne Abstimmung). Bonsai braucht weiterhin den Ableger. `scripts/modell_messen.ps1` nimmt mit `-Server` einen anderen
Server, mit `-Datei` einen vollen Pfad und mit `-Aufwaermen N` zusätzliche Antworten vor der Messung.

### Tempo: was die Abstimmung bringt

Qwen 4 in der Fassung UD-IQ4_XS (unsloth), immer mit `--load-mode mmap --lazy-mode on -ot per_layer_token_embd=CPU`
(die N-Gramm-Tabelle bleibt auf der Platte) und `--reasoning off`:

| Einstellung | Erzeugen, Token/s | Einlesen, Token/s | Grafikkarte, GB |
|---|---|---|---|
| ohne `-ngl`/`-cmoe` | 1 bis 6 | 10 bis 65 | 5,6 (läuft über) |
| `-ngl 99 -cmoe` | 24,4 bis 26,4 | 260 bis 279 | 3,3 |
| `-ngl 99 -ncmoe 35` | 27,6 | 299 | 5,4 |
| `-cmoe --moe-cache-mib 1536` | 25,5 | 274 | 4,8 |
| `-cmoe --moe-cache-mib 1536 --moe-cache-cpu-share 0.9` | 32,7 | 291 | 4,8 |
| `-cmoe --moe-cache-mib 2048 --moe-cache-cpu-share 0.9` | 33,6 | 297 | 5,4 |
| wie vor, `--moe-cache-cpu-share 0.8` | 32,7 | 295 | 5,3 |
| `-cmoe`, MTP Tiefe 1, Kopf auf der Karte | 29,0 | 266 | 3,7 |
| `-cmoe`, MTP Tiefe 1, Kopf im Arbeitsspeicher (`-ot …,blk\.40\..*=CPU`) | 27,2 | 259 | 3,6 |
| `-cmoe`, MTP Tiefe 2 | 23,1 | 261 | 3,6 |
| `-cmoe -b 2048 -ub 1024` | 26,1 | 357 | 3,3 |
| `-cmoe -b 2048 -ub 2048` | 26,2 | 498 | 3,7 |
| Zwischenspeicher 1536 + 0.9 + `-ub 2048` | 32,1 | 465 | 5,3 |
| Zwischenspeicher 1536 + 0.9 + MTP 1 + `-ub 2048` | 34,4 | 442 | 5,9 |
| Zwischenspeicher 1792 + 0.9 + MTP 1 + `-ub 1024` | 36,6 | 344 | 5,6 |

- **Die automatische Verteilung fällt mit `-ot` aus** („tensor_buft_overrides already set by user“): Dann landen alle
  Schichten auf der Karte, der Speicher läuft über und das Modell wird unbrauchbar langsam. Immer `-ngl 99 -cmoe` setzen.
- **Der Experten-Zwischenspeicher wirkt nur mit `--moe-cache-cpu-share 0.9`.** Ohne den Schalter bringt er nichts.
- **MTP:** Tiefe 1 bringt rund 10 % (Annahmequote 0,90), Tiefe 2 ist langsamer als ohne.
- **Größere Stapel** verdoppeln fast das Einlesen und kosten rund 0,3 GB auf der Karte.
- Die größere Fassung UD-Q4_K_XL ist langsamer (20,0 Token/s mit Zwischenspeicher ohne Anteil) und braucht 20,5 GB
  Arbeitsspeicher; sie wurde nicht weiter abgestimmt.

Dieselbe Abstimmung (`-ngl 99 -cmoe --moe-cache-mib … --moe-cache-cpu-share 0.9`) für die anderen Experten-Modelle:

| | Qwen3.6 35B | Qwen 4 (UD-IQ4_XS) | Gemma 4 26B (Q4_0) |
|---|---|---|---|
| Erzeugen ohne Abstimmung, Token/s | 30,1 | 24,4 | 26,9 |
| Erzeugen abgestimmt, Token/s | 37,1 bis 38,5 | 32,1 bis 36,6 | 38,3 |
| Einlesen ohne Abstimmung, Token/s | 261 | 260 | 372 |
| Einlesen mit `-ub 2048`, Token/s | 562 | 442 bis 465 | nicht gemessen (389 ohne) |
| Grafikkarte, GB | 5,0 bis 5,2 | 5,3 bis 5,9 | 5,2 |
| Arbeitsspeicher, GB | 21 | 20 bis 21 | 15 |

### Verstehen von Schreiben (20 Testschreiben)

Lauf `dez7` (kleine Modelle über Ollama) und `dez7b` (große Modelle auf b13035 mit
`-ngl 99 -cmoe --moe-cache-mib 1536 --moe-cache-cpu-share 0.9 -b 2048 -ub 2048 --reasoning off`):

| | qwen3.5:4b | Gemma 4 E4B | Qwen3.6 35B | Qwen 4 | Gemma 4 26B |
|---|---|---|---|---|---|
| Punkte von 84 | 76 | 73 | 79 | 81 | 69 |
| Handlung richtig, von 20 | 18 | 20 | 18 | 19 | 19 |
| wollte das Richtige, von 20 | 16 | 17 | 16 | 19 | 16 |
| Frist richtig, von 12 | 12 | 12 | 12 | 12 | 12 |
| Kernpunkte, von 49 | 46 | 40 | 48 | 48 | 36 |
| Für die Steuer erkannt, von 3 | 1 | 3 | 3 | 2 | 2 |
| Fehlgriffe | 1 | 2 | 2 | 0 | 0 |
| mit fremden Schriftzeichen | 0 | 0 | 0 | 0 | 0 |
| Sekunden je Schreiben | 19 | 16 | 27 | 30 | 30 |

Ohne Abstimmung (Lauf `dez7`, Qwen3.6 auf dem Ableger, Qwen 4 nur mit `-cmoe`): Qwen3.6 80 Punkte, 19 von 20, 31 s;
Qwen 4 80 Punkte, 19 von 20, wollte das Richtige 19, 36 s.

- **Qwen 4 urteilt am selbstständigsten:** in beiden Läufen 19 von 20 von sich aus richtig, die anderen 16 bis 17.
- **Gemma 4 E4B trifft Handlung und Steuer besser als qwen3.5:4b** (auch in den zwei Läufen auf dem Yoga), fasst aber
  knapper zusammen.
- **Gemma 4 26B** nennt die wenigsten Kernpunkte.
- **Fremde Schriftzeichen** (bekannter Fehler von Qwen 4 in langen deutschen Antworten) traten bei den kurzen Karten
  ohne Nachdenken nicht auf.

**Fehler der App, den der erste Lauf mit Gemma 4 26B zeigte:** Bei 5 von 20 Schreiben kam keine lesbare Antwort. Das
Modell schrieb im Feld `zusatz` endlos `"email"`, bis die Antwort nach 1.500 Token abgeschnitten war; das Schema ließ
die Liste unbegrenzt lang werden. Jede Liste in jedem Antwortschema hat jetzt `maxItems`, ein Test prüft das.

### Beitrag aus 33 Vertragsschreiben (richtig laut Vorgabe)

| | freies Lesen | mit Auswahlliste | Sekunden je Schreiben |
|---|---|---|---|
| Qwen 4 (abgestimmt) | 32 | 32 | 14 bis 15 |
| Gemma 4 26B (abgestimmt) | 29 | 29 | 14 bis 15 |
| Gemma 4 E4B | 28 | 27 | 8 bis 9 |
| zum Vergleich, 4.12.: qwen3.5:4b | 30 | 31 | 6 bis 7 |
| zum Vergleich, 4.12.: Qwen3.6 (ohne Abstimmung) | 29 | 32 | 17 bis 18 |

### Vorschlag vom 7.12. (noch nicht entschieden)

Neue Briefe: Qwen 4 statt Qwen3.6. Mails und Massenimport: Gemma 4 E4B statt qwen3.5:4b. Vertragsbeitrag, schnelle
Chat-Fragen: qwen3.5:4b bleibt. Großes Chat-Modell: Qwen3.6 bleibt, bis die App fremde Schriftzeichen abfängt.
