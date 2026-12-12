# Erzeugt einen Zufallsschluessel fuer die Datei mit den Zugangsdaten (Tab "Konten") und traegt ihn
# in die .env ein. Der Schluessel wird nicht angezeigt. Danach:  docker compose up -d
# Ist schon ein Schluessel eingetragen, passiert nichts: Ein neuer Schluessel wuerde die
# vorhandene Datei unlesbar machen.

$envFile = Join-Path (Split-Path $PSScriptRoot -Parent) '.env'
if (-not (Test-Path $envFile)) { Write-Host "Keine .env gefunden unter $envFile"; exit 1 }
$lines = [IO.File]::ReadAllLines($envFile)
$set = $lines | Where-Object { $_ -match '^BM_KONTEN_SCHLUESSEL=.+' }
if ($set) { Write-Host 'In der .env steht schon ein BM_KONTEN_SCHLUESSEL. Nichts geaendert.'; exit 0 }
$bytes = New-Object byte[] 32
[Security.Cryptography.RandomNumberGenerator]::Create().GetBytes($bytes)
$key = [Convert]::ToBase64String($bytes).Replace('+', '-').Replace('/', '_')
$kept = @($lines | Where-Object { $_ -notmatch '^BM_KONTEN_SCHLUESSEL=' })
$kept += "BM_KONTEN_SCHLUESSEL=$key"
[IO.File]::WriteAllLines($envFile, $kept, (New-Object Text.UTF8Encoding($false)))
Write-Host 'Schluessel eingetragen. Jetzt:  docker compose up -d'
Write-Host 'Tipp: Sichere die .env getrennt vom Datenordner. Ohne den Schluessel musst du die Zugaenge neu eintragen.'
