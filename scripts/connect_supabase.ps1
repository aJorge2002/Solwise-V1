# Connect Solwise to your Supabase project (sign-in). Run in PowerShell; it asks for two values from
# Supabase > Project Settings > API. They are saved as your Windows user settings, never printed.
$url = (Read-Host "Paste your Supabase Project URL (https://....supabase.co)").Trim().TrimEnd('/')
$key = (Read-Host "Paste your Supabase publishable (anon public) key").Trim()
if ($url -notmatch '^https://[a-z0-9-]+\.supabase\.co$') { Write-Host "Not saved: the URL should look like https://abcdxyz.supabase.co"; exit 1 }
if ($key.Length -lt 20 -or $key -match 'service_role') { Write-Host "Not saved: paste the publishable / anon public key (not the service_role key)."; exit 1 }
$bytes = New-Object byte[] 48
[Security.Cryptography.RandomNumberGenerator]::Create().GetBytes($bytes)
[Environment]::SetEnvironmentVariable("SUPABASE_URL", $url, "User")
[Environment]::SetEnvironmentVariable("SUPABASE_PUBLISHABLE_KEY", $key, "User")
[Environment]::SetEnvironmentVariable("GAMBIT_FLASK_SECRET_KEY", [Convert]::ToBase64String($bytes), "User")
[Environment]::SetEnvironmentVariable("GAMBIT_AUTH_ENABLED", "1", "User")
Write-Host "Saved. Now fully close and reopen Claude so Solwise can see the new settings."
