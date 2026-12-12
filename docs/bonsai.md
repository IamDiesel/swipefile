# Bonsai 2.5 27B als zweites lokales Modell

Ternary Bonsai 2.5 27B (PrismML) ist ein 27B-Modell in rund 6 GB. BrainManager bietet es im
Gespräch und für jede Aufgabe als Alternative an, sobald der dazugehörige Server läuft.

## Was gemessen wurde (RTX 2060, 6 GB)

| Fassung | Erzeugen | Einlesen |
|---|---|---|
| PrismML-Ableger, PTQ1_0, automatische Aufteilung | 8,5 Tok/s | 60 Tok/s |
| PrismML-Ableger, alles auf die Karte gezwungen (`-ngl 99`) | 6,4 Tok/s | 20 Tok/s |
| PrismML-Ableger mit MTP-Zusatzkopf | 4,9 Tok/s | 34 Tok/s |
| Ollama 0.40.19 mit der Q2_0-Datei | lädt nicht | |

Vertragsschreiben lesen (8 Schreiben): Bonsai 2.5 7 von 8 richtig bei rund 50 s je Schreiben,
`qwen3.5:4b` 8 von 8 bei rund 6 s. Aufwand im Gespräch (eine Rechenfrage): aus 6 s, mittel 16 s,
hoch 26 s.

## Einrichten

1. Ableger laden: `github.com/PrismML-Eng/llama.cpp`, Release, `…-bin-win-cuda-12.4-x64.zip` und
   `cudart-llama-bin-win-cuda-12.4-x64.zip`, beides nach `<Ordner>\llama` entpacken.
2. Modell laden: `huggingface.co/prism-ml/Ternary-Bonsai-2.5-27B-GGUF`, Datei
   `Ternary-Bonsai-2.5-27B-PTQ1_0.gguf` nach `<Ordner>`.
3. Server einrichten und starten: siehe [lokale-modelle.md](lokale-modelle.md). Bonsai läuft auf dem
   Server „bonsai“ (Port 9931); seine Einstellungen stehen in `scripts/modellserver/bonsai.ini`.

## Besonderheiten

- Aufwand: „Denken: aus“ (Vorgabe), „mittel“, „hoch“. Eine niedrige Stufe kennt das Modell nicht.
- Bilder: Mit der Zeile `mmproj` in `bonsai.ini` lädt der Server zusätzlich den Bildteil
  (`Ternary-Bonsai-2.5-27B-mmproj-Q8_0.gguf`, 0,6 GB); dann sieht das Modell angehängte Bilder
  direkt. Ohne sie bekommt es nur den Text aus der lokalen Texterkennung.
- Bonsai liest gründlich, braucht aber rund 50 s je Schreiben statt 6 s. Seit der Messreihe vom
  7.12.2026 ist Qwen 4 für neue Schreiben und das Gespräch voreingestellt; Bonsai bleibt wählbar.
