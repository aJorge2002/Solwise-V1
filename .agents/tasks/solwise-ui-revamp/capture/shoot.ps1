# Screenshots of the captured HTML with the Chrome already on this PC (headless). No new dependency.
# Usage: powershell -File shoot.ps1 [-Dir html] [-Out ..\screens\before]
param([string]$Dir = "$PSScriptRoot\html", [string]$Out = "$PSScriptRoot\..\screens\before", [int]$Height = 1500)
$chrome = "C:\Program Files\Google\Chrome\Application\chrome.exe"
New-Item -ItemType Directory -Force -Path $Out | Out-Null
$Out = (Resolve-Path $Out).Path
$profile = Join-Path $env:TEMP "solwise-shoot-profile"
foreach ($f in Get-ChildItem $Dir -Filter *.html) {
    $uri = ([Uri]$f.FullName).AbsoluteUri
    foreach ($size in @(@{n = "desktop"; w = 1280}, @{n = "phone"; w = 390})) {
        $png = Join-Path $Out ("{0}-{1}.png" -f $f.BaseName, $size.n)
        & $chrome --headless=new --disable-gpu --hide-scrollbars --no-first-run --user-data-dir="$profile" `
            --allow-file-access-from-files --window-size="$($size.w),$Height" --screenshot="$png" $uri 2>$null | Out-Null
    }
}
Get-ChildItem $Out -Filter *.png | Measure-Object | Select-Object -ExpandProperty Count
