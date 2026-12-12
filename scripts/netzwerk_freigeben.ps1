# Erlaubt den Zugriff auf Paperless (8010) und BrainManager (8020) aus dem Heimnetz.
# Als Administrator ausfuehren. Die Regel gilt nur fuer Geraete im selben Subnetz,
# nicht fuer das Internet.  Rueckgaengig:  Remove-NetFirewallRule -DisplayName 'BrainManager Heimnetz'

$name = 'BrainManager Heimnetz'
if (Get-NetFirewallRule -DisplayName $name -ErrorAction SilentlyContinue) {
    Write-Host "Regel '$name' existiert bereits."
} else {
    New-NetFirewallRule -DisplayName $name -Direction Inbound -Action Allow -Protocol TCP `
        -LocalPort 8010, 8020 -RemoteAddress LocalSubnet -Profile Any | Out-Null
    Write-Host "Regel '$name' angelegt: TCP 8010 und 8020, nur aus dem eigenen Subnetz."
}
