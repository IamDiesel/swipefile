<#
Startet die llama.cpp-Server mit den grossen lokalen Modellen fuer BrainManager.

  powershell -ExecutionPolicy Bypass -File scripts\modellserver_starten.ps1              (startet beide Server)
  powershell -ExecutionPolicy Bypass -File scripts\modellserver_starten.ps1 -Waechter    (bleibt laufen und startet einen Server nach einem Absturz neu)
  powershell -ExecutionPolicy Bypass -File scripts\modellserver_starten.ps1 -Stoppen     (beendet Server und Waechter, z. B. vor einer Messung)
  powershell -ExecutionPolicy Bypass -File scripts\modellserver_starten.ps1 -Nur gross   (nur einen der beiden)

Zwei Server, beide im Verteiler-Betrieb: Jeder bietet seine Modelle an und laedt das verlangte auf
Zuruf. Es ist je Server hoechstens ein Modell geladen. Wann es Grafikkarte und Arbeitsspeicher wieder
freigibt, bestimmt BrainManager (drei Minuten nach Hintergrundarbeit, nach einem Gespraech die dort
eingestellte Bereitzeit); laeuft die App nicht, tut es der Server nach -Ruhe Sekunden selbst.

  gross   Port 9933  offizieller llama.cpp-Server: Qwen 4, Qwen3.6, Gemma 4 26B, Ornith
  bonsai  Port 9931  Ableger von PrismML: Ternary Bonsai 2.5 27B (nur er kann diese Fassung laden)

Welche Modelle mit welchen Einstellungen laufen, steht in scripts\modellserver\<Name>.ini. Liegt unter
<Werkzeuge>\modellserver-<Name>.ini eine eigene Fassung, hat sie Vorrang (anderer Rechner, andere Pfade).
Ein Server, dessen Programm fehlt, wird uebersprungen.

Die Server lauschen nur auf diesem Rechner (127.0.0.1). BrainManager findet sie ueber LLAMACPP_URL in
der .env, beide Adressen durch Komma getrennt:
  LLAMACPP_URL=http://host.docker.internal:9933,http://host.docker.internal:9931
Laeuft ein Server nicht, fehlen seine Modelle in der Auswahl, und die Aufgaben uebernimmt das Standardmodell.
#>
param(
  [string]$Werkzeuge = "C:\BrainManager\werkzeuge",   # auf der SSD: Die Modelle laden nach jeder Ruhepause neu von der Platte
  [int]$Ruhe = 2400,   # Sekunden; nur das Netz darunter. Im Betrieb entlaedt BrainManager die Modelle selbst (Einstellungen, "Gespraech hat Vorrang")
  [ValidateSet("", "gross", "bonsai")][string]$Nur = "",
  [switch]$Waechter,
  [switch]$Stoppen
)
$alle = @(
  @{ Name = "gross";  Port = 9933; Exe = Join-Path $Werkzeuge "llama-cpp\b13035\bin\llama-server.exe" },
  @{ Name = "bonsai"; Port = 9931; Exe = Join-Path $Werkzeuge "prismml\llama\llama-server.exe" }
)
$server = @($alle | Where-Object { -not $Nur -or $_.Name -eq $Nur })
$merker = Join-Path $Werkzeuge "modellserver-waechter.pid"
$tagebuch = Join-Path $Werkzeuge "modellserver-waechter.log"

# Ein laufender Waechter wuerde die Server sofort wieder starten: zuerst ihn beenden, dann die Server.
# Auch der fruehere Starter (bonsai_starten.ps1) wird so abgeloest.
foreach ($datei in @($merker, (Join-Path $Werkzeuge "prismml\waechter.pid"))) {
  if (-not (Test-Path $datei)) { continue }
  $alt = Get-CimInstance Win32_Process -Filter "ProcessId = $([int](Get-Content $datei -First 1))" -ErrorAction SilentlyContinue
  if ($alt -and $alt.Name -like "powershell*" -and $alt.CommandLine -match "modellserver_starten|bonsai_starten" -and $alt.ProcessId -ne $PID) { Stop-Process -Id $alt.ProcessId -Force }
  Remove-Item $datei -ErrorAction SilentlyContinue
}
# Die Server samt den Modellen, die sie geladen haben (eigene Prozesse desselben Programms)
foreach ($s in $server) {
  Get-CimInstance Win32_Process -Filter "Name = 'llama-server.exe'" | Where-Object { $_.ExecutablePath -eq $s.Exe } | ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }
}
if ($Stoppen) { "Modell-Server beendet."; return }

function Start-Modellserver($s) {
  $eigene = Join-Path $Werkzeuge "modellserver-$($s.Name).ini"
  $modelle = if (Test-Path $eigene) { $eigene } else { Join-Path $PSScriptRoot "modellserver\$($s.Name).ini" }
  $a = @("--models-preset", $modelle, "--models-max", "1", "--host", "127.0.0.1", "--port", "$($s.Port)", "--sleep-idle-seconds", "$Ruhe")
  $log = Join-Path $Werkzeuge "modellserver-$($s.Name).log"
  Start-Process $s.Exe -ArgumentList $a -WindowStyle Hidden -PassThru -RedirectStandardError $log -RedirectStandardOutput ([IO.Path]::ChangeExtension($log, ".out"))
}

$da = @($server | Where-Object { Test-Path $_.Exe })
foreach ($s in $server) { if (-not (Test-Path $s.Exe)) { "Uebersprungen ($($s.Name)): $($s.Exe) fehlt." } }
if (-not $da) { throw "Kein llama-server.exe gefunden unter $Werkzeuge" }

if ($Waechter) {
  # Bleibt laufen: startet die Server und startet einen neu, wenn er sich beendet. Das Protokoll des
  # beendeten Laufs bleibt als modellserver-<Name>-absturz-<Zeit>.log liegen (die letzten fuenf je Server).
  Set-Content $merker $PID
  foreach ($s in $da) { $s.Prozess = Start-Modellserver $s; $null = $s.Prozess.Handle; $s.Start = Get-Date; $s.Kurz = 0 }
  while ($true) {
    Start-Sleep 10
    foreach ($s in $da) {
      if ($s.Aufgegeben -or -not $s.Prozess.HasExited) { continue }
      $dauer = [int]((Get-Date) - $s.Start).TotalSeconds
      Add-Content $tagebuch "$(Get-Date -Format s) $($s.Name): Server beendet nach $dauer s (Code $($s.Prozess.ExitCode)); Neustart"
      $log = Join-Path $Werkzeuge "modellserver-$($s.Name).log"
      Copy-Item $log (Join-Path $Werkzeuge "modellserver-$($s.Name)-absturz-$(Get-Date -Format yyyyMMdd-HHmmss).log") -ErrorAction SilentlyContinue
      Get-ChildItem $Werkzeuge -Filter "modellserver-$($s.Name)-absturz-*.log" | Sort-Object LastWriteTime -Descending | Select-Object -Skip 5 | Remove-Item -ErrorAction SilentlyContinue
      if ($dauer -lt 60) { $s.Kurz++ } else { $s.Kurz = 0 }
      if ($s.Kurz -ge 5) {   # startet gar nicht erst (Datei fehlt, Port belegt): nicht endlos weiterversuchen
        Add-Content $tagebuch "$(Get-Date -Format s) $($s.Name): fuenf Fehlstarts in Folge, der Waechter gibt diesen Server auf. Siehe modellserver-$($s.Name)-absturz-*.log"
        $s.Aufgegeben = $true; continue
      }
      $s.Prozess = Start-Modellserver $s; $null = $s.Prozess.Handle; $s.Start = Get-Date
    }
    if (-not ($da | Where-Object { -not $_.Aufgegeben })) { Remove-Item $merker -ErrorAction SilentlyContinue; return }
  }
}
foreach ($s in $da) { $null = Start-Modellserver $s }
foreach ($s in $da) {
  $ok = $false
  for ($i = 0; $i -lt 30 -and -not $ok; $i++) { Start-Sleep 1; try { $ok = (Invoke-RestMethod "http://127.0.0.1:$($s.Port)/health" -TimeoutSec 2).status -eq "ok" } catch { } }
  if ($ok) { "Modell-Server $($s.Name) laeuft auf Port $($s.Port)." } else { "Der Server $($s.Name) antwortet nicht. Siehe $(Join-Path $Werkzeuge "modellserver-$($s.Name).log")." }
}
