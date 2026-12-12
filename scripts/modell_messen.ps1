<#
Misst ein GGUF-Modell mit dem llama.cpp-Server (Ableger von PrismML, mit -Server ein anderer) in einer Einstellung: Ladezeit, Speicher,
Tempo beim Erzeugen und beim Einlesen, jeweils direkt nach dem Laden (kalt) und danach. Ein Aufruf ist ein Lauf; das Ergebnis steht als eine Zeile auf dem Schirm
und als JSON-Zeile in messreihe.jsonl im Modellordner.

  powershell -ExecutionPolicy Bypass -File scripts\modell_messen.ps1 -Datei Qwen3.6-35B-A3B-Q4_K_M.gguf -Name moe-alle -Zusatz "-ngl 99 -cmoe"
  powershell -ExecutionPolicy Bypass -File scripts\modell_messen.ps1 -Datei ... -Name auto          (ohne -Zusatz: der Server verteilt selbst)

Der Messserver lauscht auf einem eigenen Port (9932), damit BrainManager ihm keine Anfragen schickt. Beendet wird nur
der Server, den dieser Lauf gestartet hat. Die Modell-Server (9931, 9933) sollten waehrenddessen aus sein, sonst teilen
sich zwei Modelle die Grafikkarte:  scripts\modellserver_starten.ps1 -Stoppen   und danach wieder   -Waechter
#>
param(
  [string]$Ordner = "C:\BrainManager\werkzeuge\prismml",
  [Parameter(Mandatory = $true)][string]$Datei,   # Dateiname im Ordner oder ein vollstaendiger Pfad
  [string]$Server = "",          # anderer llama-server.exe (z. B. der offizielle Build fuer Qwen 4); leer = der Ableger im Ordner
  [string]$Name = "lauf",
  [string]$Zusatz = "",          # weitere Schalter fuer den Server, z. B. "-ngl 99 -ncmoe 36 -t 8"
  [int]$Port = 9932,
  [int]$Kontext = 8192,
  [int]$Token = 200,             # so viele Token erzeugt die erste Anfrage
  [int]$Aufwaermen = 0,          # so viele zusaetzliche Antworten vor der Messung (ein Experten-Zwischenspeicher wirkt erst warm)
  [int]$Warten = 420             # Sekunden, bis das Modell geladen sein muss
)
$exe = if ($Server) { $Server } else { Join-Path $Ordner "llama\llama-server.exe" }
$modell = if ([IO.Path]::IsPathRooted($Datei)) { $Datei } else { Join-Path $Ordner $Datei }
if (-not (Test-Path $exe)) { throw "llama-server.exe fehlt unter $exe" }
if (-not (Test-Path $modell)) { throw "Modelldatei fehlt: $modell" }
$log = Join-Path $Ordner "mess-$Name.log"
$a = @("-m", $modell, "-fa", "on", "-c", "$Kontext", "-np", "1", "--host", "127.0.0.1", "--port", "$Port", "--temp", "0", "--min-p", "0")
if ($Zusatz.Trim()) { $a += $Zusatz.Trim() -split "\s+" }
$frei = [int]((Get-CimInstance Win32_OperatingSystem).FreePhysicalMemory / 1024)
$andere = @(Get-Process llama-server -ErrorAction SilentlyContinue).Count
$p = Start-Process $exe -ArgumentList $a -WindowStyle Hidden -RedirectStandardError $log -RedirectStandardOutput "$log.out" -PassThru
$ok = $false; $t0 = Get-Date
while (((Get-Date) - $t0).TotalSeconds -lt $Warten) {
  Start-Sleep 2; if ($p.HasExited) { break }
  try { if ((Invoke-RestMethod "http://127.0.0.1:$Port/health" -TimeoutSec 2).status -eq "ok") { $ok = $true; break } } catch { }
}
$lade = [int]((Get-Date) - $t0).TotalSeconds
$zeile = [ordered]@{ zeit = (Get-Date -Format "s"); modell = (Split-Path $Datei -Leaf); server = $(if ($Server) { Split-Path (Split-Path $Server -Parent) -Leaf } else { "prismml" }); name = $Name; zusatz = $Zusatz; kontext = $Kontext; ram_frei_vorher_mb = $frei; andere_server = $andere; laden_s = $lade }
function Fertig($text) {
  if (-not $p.HasExited) { $p | Stop-Process -Force }
  ($zeile | ConvertTo-Json -Compress) | Add-Content -Path (Join-Path $Ordner "messreihe.jsonl") -Encoding UTF8
  $text
}
if (-not $ok) {
  $zeile.fehler = "nicht gestartet (beendet: $($p.HasExited)): " + ((Get-Content $log -Tail 3 -ErrorAction SilentlyContinue) -join " | ")
  Fertig ("{0,-14} NICHT GESTARTET nach {1} s: {2}" -f $Name, $lade, $zeile.fehler.Substring(0, [Math]::Min(260, $zeile.fehler.Length))); return
}
$zeile.vram_mb = [int](((nvidia-smi --query-gpu=memory.used --format=csv,noheader,nounits) | Select-Object -First 1).Trim())
$p.Refresh(); $zeile.ram_server_mb = [int]($p.WorkingSet64 / 1MB)
$zeile.schichten = "" + (Select-String -Path $log -Pattern "offloaded \d+/\d+ layers" | Select-Object -Last 1).Matches.Value
function Frage($text, $max) {
  $body = @{ messages = @(@{ role = "user"; content = $text }); max_tokens = $max; temperature = 0; cache_prompt = $false } | ConvertTo-Json -Depth 5
  Invoke-RestMethod "http://127.0.0.1:$Port/v1/chat/completions" -Method Post -ContentType "application/json; charset=utf-8" -Body ([Text.Encoding]::UTF8.GetBytes($body)) -TimeoutSec 1200
}
try {
  $absatz = "Sehr geehrter Herr Mustermann, wir bestaetigen den Eingang Ihres Schreibens vom 3. November. Der Jahresbeitrag Ihrer Hausratversicherung betraegt ab dem 1. Januar 184,20 Euro und wird zum Monatsersten von Ihrem Konto abgebucht. Die Kuendigungsfrist betraegt drei Monate zum Ende des Versicherungsjahres. Bitte pruefen Sie die beigefuegte Aufstellung und melden Sie Aenderungen bis zum 15. Dezember. "
  $brief = { param($nr) "Hier ist Brief Nummer ${nr}:`n" + ($absatz * 14) + "`nNenne in einem Satz Anliegen, Betrag und Frist." }
  # 1. Kalt: der erste lange Brief direkt nach dem Laden. Ein Modell, das groesser ist als die Grafikkarte, holt dabei
  #    noch Teile von der Platte; so fuehlt sich die erste Anfrage nach einer Ruhepause an.
  $k = Frage (& $brief 1) 40
  $zeile.einlesen_kalt_tok_s = [Math]::Round($k.timings.prompt_per_second, 1); $zeile.erzeugen_kalt_tok_s = [Math]::Round($k.timings.predicted_per_second, 2)
  # 1b. Aufwaermen: wechselnde Fragen, damit ein Experten-Zwischenspeicher (--moe-cache-mib) sich fuellen kann
  if ($Aufwaermen -gt 0) {
    $themen = "Hausratversicherung", "Nebenkostenabrechnung", "Kfz-Steuer", "Riester-Rente", "Grundsteuer", "Stromtarif", "Mietvertrag", "Krankenkasse", "Steuerbescheid", "Kindergeld", "Bausparvertrag", "Rundfunkbeitrag"
    $verlauf = @()
    foreach ($i in 1..$Aufwaermen) {
      $w = Frage ("Erklaere in etwa 100 Woertern auf Deutsch, worauf man bei folgendem Thema achten sollte: " + $themen[($i - 1) % $themen.Count] + ".") 130
      $verlauf += [Math]::Round($w.timings.predicted_per_second, 1)
    }
    $zeile.aufwaermen_tok_s = ($verlauf -join " ")
  }
  $io0 = (Get-CimInstance Win32_Process -Filter "ProcessId=$($p.Id)").ReadTransferCount
  # 2. Erzeugen: kurze Frage, laengere Antwort
  $r = Frage "Erklaere in etwa 150 Woertern auf Deutsch, was eine Berufsunfaehigkeitsversicherung ist und worauf man beim Beitrag achten sollte." $Token
  $zeile.erzeugen_tok_s = [Math]::Round($r.timings.predicted_per_second, 2); $zeile.erzeugt = $r.timings.predicted_n
  $zeile.gelesen_mb_beim_erzeugen = [int](((Get-CimInstance Win32_Process -Filter "ProcessId=$($p.Id)").ReadTransferCount - $io0) / 1MB)   # Lesezugriffe auf die Platte (Tabelle von Qwen 4)
  $m = $r.choices[0].message; $antwort = "" + $m.content; if (-not $antwort.Trim()) { $antwort = "[denkt] " + $m.reasoning_content }
  $zeile.antwort = $antwort.Substring(0, [Math]::Min(120, $antwort.Length)).Replace("`n", " ")
  # 3. Einlesen: ein anderer langer Brief, kurze Antwort (so sehen die Auftraege von BrainManager aus)
  $r2 = Frage (& $brief 2) 60
  $zeile.einlesen_tok_s = [Math]::Round($r2.timings.prompt_per_second, 1); $zeile.eingelesen = $r2.timings.prompt_n; $zeile.erzeugen2_tok_s = [Math]::Round($r2.timings.predicted_per_second, 2)
  $zeile.vram_nachher_mb = [int](((nvidia-smi --query-gpu=memory.used --format=csv,noheader,nounits) | Select-Object -First 1).Trim())
  $p.Refresh(); $zeile.ram_server_nachher_mb = [int]($p.WorkingSet64 / 1MB)
  $entwurf = Select-String -Path $log -Pattern "draft acceptance|accept(ed)? rate|n_accept" | Select-Object -Last 1
  if ($entwurf) { $zeile.entwurf = $entwurf.Line.Trim().Substring(0, [Math]::Min(160, $entwurf.Line.Trim().Length)) }
  Fertig ("{0,-15} laden {1,3} s | VRAM {2,5} MB | RAM {3,6} MB | erzeugen {4,5:N1} Tok/s | einlesen {5,4:N0} Tok/s | kalt: {6,4:N0} und {7,5:N1} | {8}" -f $Name, $lade, $zeile.vram_nachher_mb, $zeile.ram_server_nachher_mb, $zeile.erzeugen_tok_s, $zeile.einlesen_tok_s, $zeile.einlesen_kalt_tok_s, $zeile.erzeugen_kalt_tok_s, $Zusatz)
} catch {
  $zeile.fehler = "Anfrage fehlgeschlagen: $($_.Exception.Message) | " + ((Get-Content $log -Tail 3 -ErrorAction SilentlyContinue) -join " | ")
  Fertig ("{0,-14} ANFRAGE FEHLGESCHLAGEN: {1}" -f $Name, $zeile.fehler.Substring(0, [Math]::Min(260, $zeile.fehler.Length)))
}
