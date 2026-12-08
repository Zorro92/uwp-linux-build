#!/usr/bin/env bash
set -euo pipefail
# Microsoft Store's signed framework, mirrored byte-for-byte at an immutable Git commit.
url=https://raw.githubusercontent.com/M1k3G0/Win10_LTSC_VP9_Installer/1e9dc2df28527df2de01786148690966e0596799/Microsoft.VCLibs.140.00_14.0.33519.0_x64__8wekyb3d8bbwe.Appx
curl --fail --location --silent --show-error --retry 2 --max-time 180 "$url" -o "$1"
printf '%s  %s\n' 9c17b521f9d690a1f504da5108ed6eec5669eb3a8fd1331eef43e40d84e74283 "$1" | sha256sum --check
unzip -tq "$1"
