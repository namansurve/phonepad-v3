# Builds the PhonePad installer on a GitHub Windows machine (used by the release
# and monthly health-check workflows). Same steps as build.bat, no questions asked.
$ErrorActionPreference = "Stop"
Set-Location (Join-Path $PSScriptRoot "..")

function Step($text) { Write-Host "`n=== $text ===" }
function Run($exe, [string[]]$argv) { & $exe @argv; if ($LASTEXITCODE -ne 0) { throw "$exe failed ($LASTEXITCODE)" } }

Step "Build tool (uv), checked against a pinned hash"
Run python @("-m", "pip", "install", "--quiet", "--disable-pip-version-check", "--require-hashes", "-r", "packaging\build-tools.lock")

Step "Clean Python 3.13 with hash-pinned packages"
Run python @("-m", "uv", "venv", ".build-venv", "--python", "3.13", "--quiet", "--allow-existing")
Run python @("-m", "uv", "pip", "sync", "--python", ".build-venv\Scripts\python.exe", "--require-hashes", "packaging\requirements-app.lock")
$py = ".build-venv\Scripts\python.exe"

Step "Security tests"
Run $py @("tests\security.py")

Step "Controller driver (checksum and signature verified)"
& powershell -NoProfile -ExecutionPolicy Bypass -File packaging\get-driver.ps1
if ($LASTEXITCODE -ne 0) { throw "driver check failed" }

$version = (& $py packaging\set_version.py).Trim()
Step "Packing PhonePad $version"
Run $py @("-m", "PyInstaller", "--noconfirm", "--clean", "--log-level", "WARN", "--distpath", "dist", "--workpath", ".build-work", "packaging\phonepad.spec")

Step "Installer"
$iscc = @("${env:ProgramFiles(x86)}\Inno Setup 6\ISCC.exe", "$env:ProgramFiles\Inno Setup 6\ISCC.exe") | Where-Object { Test-Path $_ } | Select-Object -First 1
if (-not $iscc) {
    Run choco @("install", "innosetup", "-y", "--no-progress")
    $iscc = @("${env:ProgramFiles(x86)}\Inno Setup 6\ISCC.exe", "$env:ProgramFiles\Inno Setup 6\ISCC.exe") | Where-Object { Test-Path $_ } | Select-Object -First 1
}
Run $iscc @("/Q", "/DAppVersion=$version", "packaging\phonepad.iss")

$setup = "dist\PhonePad-Setup-$version.exe"
$hash = (Get-FileHash $setup -Algorithm SHA256).Hash.ToLower()
"$hash  PhonePad-Setup-$version.exe" | Out-File -Encoding ascii dist\SHA256SUMS.txt
Write-Host "Built $setup  sha256 $hash"
if ($env:GITHUB_OUTPUT) { "version=$version" | Out-File -Append -Encoding utf8 $env:GITHUB_OUTPUT }
