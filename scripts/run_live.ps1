# Put Solwise live at https://solwise.org from this PC: starts Solwise (sign-in on, production cookies, behind
# Cloudflare) in its own window, then the named Cloudflare tunnel "solwise" (settings in %USERPROFILE%\.cloudflared\config.yml).
# The site is up only while this PC is on and awake. Stop with Ctrl+C here, and close the Solwise window.
$env:GAMBIT_TRUST_PROXY = "1"
$env:GAMBIT_ENV = "production"
$env:GAMBIT_PUBLIC_URL = "https://solwise.org"  # every emailed link (confirm, reset) points here, never to this PC
Start-Process powershell -ArgumentList "-NoProfile", "-ExecutionPolicy", "Bypass", "-NoExit", "-File", (Join-Path $PSScriptRoot "run_with_signin.ps1")
Start-Sleep -Seconds 4
& "C:\Program Files (x86)\cloudflared\cloudflared.exe" tunnel run solwise
