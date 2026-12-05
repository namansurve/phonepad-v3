# Security

PhonePad runs a small server on your home network, so its safety matters. How it protects you is explained in the [README](README.md#how-phonepad-keeps-you-safe).

## Reporting a problem

Please don't post security problems in public issues. Use GitHub's private **[Report a vulnerability](https://github.com/namansurve/phonepad-v3/security/advisories/new)** button instead. Include what you found, how to reproduce it and which version you tested.

## Supported versions

Only the latest release gets fixes. Installed copies are offered each new release through **Update now** in the control room.

## Checking a download

Each release publishes `SHA256SUMS.txt`. Compare it with `Get-FileHash .\PhonePad-Setup-x.y.z.exe` in PowerShell before installing.
