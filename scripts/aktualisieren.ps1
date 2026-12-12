# Holt den neuesten Stand von GitHub und startet den Dienst neu.
#
#   scripts\aktualisieren.cmd              holen, neu starten, warten bis der Dienst antwortet (umgeht die Skriptsperre)
#   .\scripts\aktualisieren.ps1            dasselbe, wenn PowerShell-Skripte erlaubt sind
#   .\scripts\aktualisieren.ps1 -Pruefen   danach die Ablauftests im Container (eigene Testdatenbank, keine echten Daten)
#
# Bricht ab, wenn im Ordner nicht eingecheckte Aenderungen liegen: Die wuerde ein Update sonst ueberdecken.
param([switch]$Pruefen)
$ErrorActionPreference = "Stop"
Set-Location (Split-Path $PSScriptRoot -Parent)

$offen = git status --porcelain
if ($offen) { Write-Host "Im Ordner liegen Aenderungen, die nicht eingecheckt sind:" -ForegroundColor Yellow; $offen; exit 1 }
$vorher = git rev-parse --short HEAD
git pull --ff-only
if ($LASTEXITCODE -ne 0) { Write-Host "Holen fehlgeschlagen." -ForegroundColor Red; exit 1 }
$nachher = git rev-parse --short HEAD

docker compose up -d --build --force-recreate brainmanager
if ($LASTEXITCODE -ne 0) {
    # Kurz nach dem Hochfahren des Rechners ist das Netz fuer Docker manchmal noch nicht bereit: einmal warten und wiederholen.
    Write-Host "Erster Versuch gescheitert, zweiter Versuch in 20 Sekunden ..." -ForegroundColor Yellow
    Start-Sleep -Seconds 20
    docker compose up -d --build --force-recreate brainmanager
}
if ($LASTEXITCODE -ne 0) {
    Write-Host "Das Abbild liess sich nicht bauen oder der Dienst nicht starten. Der bisherige Dienst laeuft weiter, falls er lief." -ForegroundColor Red
    Write-Host "Beim Bauen braucht Docker Internet (nur wenn sich die Paketliste geaendert hat). Verbindung pruefen und noch einmal starten."
    exit 1
}

Write-Host "Warte auf den Dienst ..." -NoNewline
$laeuft = $false
foreach ($i in 1..90) {
    try { Invoke-WebRequest -Uri "http://localhost:8020/health" -UseBasicParsing -TimeoutSec 3 | Out-Null; $laeuft = $true; break }
    catch { if ($_.Exception.Response) { $laeuft = $true; break }; Write-Host "." -NoNewline; Start-Sleep -Seconds 2 }
}
Write-Host ""
if (-not $laeuft) { Write-Host "Der Dienst antwortet nicht. Protokoll: docker compose logs --tail 50 brainmanager" -ForegroundColor Red; exit 1 }

if ($vorher -eq $nachher) { Write-Host "Es gab nichts Neues. Stand: $nachher. Der Dienst wurde neu gestartet." }
else { Write-Host "Aktualisiert: $vorher -> $nachher"; git log --oneline "$vorher..$nachher" }

if ($Pruefen) {
    docker compose exec -T brainmanager python scripts/pruefen.py
    if ($LASTEXITCODE -ne 0) { Write-Host "Die Pruefung ist nicht bestanden." -ForegroundColor Red; exit 1 }
}
