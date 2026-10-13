# Start Solwise with sign-in on, reading the Supabase and Groq settings saved as your Windows user settings
# (so you do not have to restart anything after scripts\connect_supabase.ps1). Values are never printed.
foreach ($name in 'GAMBIT_AUTH_ENABLED', 'SUPABASE_URL', 'SUPABASE_PUBLISHABLE_KEY', 'GAMBIT_FLASK_SECRET_KEY', 'GROQ_API_KEY') {
    $value = [Environment]::GetEnvironmentVariable($name, 'User')
    if ($value) { Set-Item -Path "Env:$name" -Value $value } else { Write-Host "Missing setting: $name" }
}
Set-Location (Split-Path $PSScriptRoot -Parent)
python run.py
