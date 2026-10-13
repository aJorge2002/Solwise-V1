# Test Solwise from your phone: starts Solwise (sign-in on, behind an HTTPS tunnel) and a free Cloudflare quick
# tunnel to it. The tunnel prints a https://....trycloudflare.com address: open it on your phone. The address changes
# every time this runs. Stop both with Ctrl+C (and close the Solwise window that opens).
# Needs cloudflared (winget install --id Cloudflare.cloudflared).
$env:GAMBIT_TRUST_PROXY = "1"
$root = Split-Path $PSScriptRoot -Parent
Start-Process powershell -ArgumentList "-NoProfile", "-ExecutionPolicy", "Bypass", "-NoExit", "-File", (Join-Path $PSScriptRoot "run_with_signin.ps1")
Start-Sleep -Seconds 3
$tunnel = (Get-Command cloudflared -ErrorAction SilentlyContinue).Source
if (-not $tunnel) { $tunnel = "C:\Program Files (x86)\cloudflared\cloudflared.exe" }
& $tunnel tunnel --url http://127.0.0.1:5000
