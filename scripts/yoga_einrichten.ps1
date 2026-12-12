# Richtet eine Testinstanz von BrainManager auf diesem Rechner ein (z. B. Laptop "Yoga").
# Aufruf im Projektordner:
#   powershell -ExecutionPolicy Bypass -File scripts\yoga_einrichten.ps1
# Voraussetzungen: Docker Desktop laeuft; fuer die lokale KI zusaetzlich Ollama mit den Modellen
# qwen3.5:4b und bge-m3. Das Skript kann beliebig oft laufen; es veraendert nur die Testinstanz
# unter dem Ordner aus BM_DATA_DIR in der Datei .env.

$ErrorActionPreference = "Stop"
Set-Location (Split-Path $PSScriptRoot -Parent)

function Step($text) { Write-Host ""; Write-Host "== $text" -ForegroundColor Cyan }
function EnvValue($name) {
    $line = Get-Content .env | Where-Object { $_ -match "^$name=" } | Select-Object -First 1
    if ($line) { return $line.Substring($name.Length + 1) } else { return "" }
}

if (-not (Test-Path .env)) { Write-Host "Die Datei .env fehlt."; exit 1 }
$dataDir = EnvValue "BM_DATA_DIR"
if ($dataDir -like "D:*") { Write-Host "Die .env zeigt auf den Desktop ($dataDir). Abbruch."; exit 1 }

Step "Docker pruefen"
docker info *> $null
if ($LASTEXITCODE -ne 0) { Write-Host "Docker Desktop laeuft nicht. Bitte starten und erneut aufrufen."; exit 1 }

Step "Dienste starten (beim ersten Mal werden die Abbilder geladen, das dauert einige Minuten)"
docker compose up -d
if ($LASTEXITCODE -ne 0) { Write-Host "Die Dienste konnten nicht gestartet werden."; exit 1 }

Step "Auf Paperless warten"
$ready = $false
for ($i = 0; $i -lt 120; $i++) {
    try { Invoke-WebRequest -UseBasicParsing "http://localhost:8010/api/" -TimeoutSec 5 | Out-Null; $ready = $true; break }
    catch { if ($_.Exception.Response) { $ready = $true; break }; Start-Sleep -Seconds 5 }
}
if (-not $ready) { Write-Host "Paperless antwortet nicht. Siehe: docker compose logs paperless"; exit 1 }

Step "Zugang fuer BrainManager zu Paperless (Token)"
$token = EnvValue "PAPERLESS_API_TOKEN"
if (-not $token) {
    $admin = EnvValue "PAPERLESS_ADMIN_USER"
    $out = docker compose exec -T paperless python3 manage.py drf_create_token $admin
    $match = $out | Select-String -Pattern "[0-9a-f]{40}" | Select-Object -First 1
    if (-not $match) { Write-Host "Token konnte nicht erzeugt werden: $out"; exit 1 }
    $token = $match.Matches[0].Value
    $lines = Get-Content .env | ForEach-Object { if ($_ -match "^PAPERLESS_API_TOKEN=") { "PAPERLESS_API_TOKEN=$token" } else { $_ } }
    Set-Content -Path .env -Value $lines -Encoding ascii
    docker compose up -d brainmanager
    Write-Host "Token erzeugt und in .env eingetragen."
} else { Write-Host "Token ist schon vorhanden." }

Step "Tabellen anlegen"
Start-Sleep -Seconds 20   # der Container installiert beim Start seine Pakete
for ($i = 0; $i -lt 12; $i++) {
    docker compose exec -T brainmanager python scripts/schema_anlegen.py
    if ($LASTEXITCODE -eq 0) { break }
    Start-Sleep -Seconds 10
}

Step "Beispielbriefe einspielen"
$headers = @{ Authorization = "Token $token" }
$count = (Invoke-RestMethod -Headers $headers "http://localhost:8010/api/documents/").count
if ($count -eq 0) {
    $consume = Join-Path $dataDir "paperless\consume"
    New-Item -ItemType Directory -Force -Path $consume | Out-Null
    Copy-Item tests\beispielbriefe\*.pdf $consume
    docker compose exec -T paperless python3 manage.py document_consumer --oneshot
    for ($i = 0; $i -lt 60; $i++) {
        $count = (Invoke-RestMethod -Headers $headers "http://localhost:8010/api/documents/").count
        Write-Host "  Dokumente im Archiv: $count"
        if ($count -ge 4) { break }
        Start-Sleep -Seconds 10
    }
} else { Write-Host "Im Archiv liegen schon $count Dokumente; es wird nichts eingespielt." }

Step "Steckbriefe mit der lokalen KI erzeugen (ohne Grafikkarte dauert das einige Minuten)"
try { Invoke-WebRequest -UseBasicParsing "http://localhost:11434/api/version" -TimeoutSec 5 | Out-Null; $ollama = $true } catch { $ollama = $false }
if ($ollama) {
    docker compose exec -T brainmanager python scripts/steckbriefe.py
    if ($LASTEXITCODE -ne 0) { Write-Host "Steckbriefe fehlgeschlagen. Erreicht der Container Ollama? Siehe Hinweis in der Ausgabe oben." }
} else { Write-Host "Ollama laeuft nicht; die Steckbriefe werden uebersprungen. Die Oberflaeche funktioniert trotzdem." }

Step "Fertig"
Write-Host "BrainManager:  http://localhost:8020"
Write-Host "Paperless:     http://localhost:8010"
Write-Host "Anmeldung: Benutzer und Passwort stehen in der Datei .env (PAPERLESS_ADMIN_USER, PAPERLESS_ADMIN_PASSWORD)."
