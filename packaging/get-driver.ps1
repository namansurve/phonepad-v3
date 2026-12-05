# Downloads the official ViGEmBus 1.22.0 installer and refuses to continue unless
# it is byte-for-byte the published file AND carries a valid digital signature.
$ErrorActionPreference = "Stop"
$url      = "https://github.com/nefarius/ViGEmBus/releases/download/v1.22.0/ViGEmBus_1.22.0_x64_x86_arm64.exe"
# Published in the winget and Chocolatey package manifests for ViGEmBus 1.22.0
$expected = "89220A7865076B342892F98865F3499FB7C4CFD673159E89D352C360FD014C6A"
$out      = Join-Path $PSScriptRoot "..\driver\ViGEmBus_1.22.0_x64_x86_arm64.exe"

New-Item -ItemType Directory -Force -Path (Split-Path $out) | Out-Null
if (-not (Test-Path $out)) {
    Write-Host "Downloading ViGEmBus 1.22.0 from GitHub..."
    [Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12
    Invoke-WebRequest -Uri $url -OutFile $out -UseBasicParsing
}

$hash = (Get-FileHash -Path $out -Algorithm SHA256).Hash
if ($hash -ne $expected) {
    Remove-Item $out -Force
    throw "SAFETY CHECK FAILED: the driver file doesn't match the published checksum. It was deleted and nothing was built."
}

$sig = Get-AuthenticodeSignature -FilePath $out
if ($sig.Status -ne "Valid") {
    Remove-Item $out -Force
    throw "SAFETY CHECK FAILED: the driver file's digital signature is $($sig.Status). It was deleted and nothing was built."
}
Write-Host "Driver verified. SHA-256 matches, signed by: $($sig.SignerCertificate.Subject)"
