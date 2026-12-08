#!/usr/bin/env bash
# Pack the staged UWP payload and sign it with a matching PKCS#12 test cert.
set -euo pipefail
umask 077

fail() {
    printf '%s\n' "$*" >&2
    exit 1
}

[[ $# == 3 ]] || fail "Usage: $0 <unpacked-dir> <out.msix> <cert.pfx>"
layout=$(realpath -e -- "$1")
output=$(realpath -m -s -- "$2")
pfx=$(realpath -e -- "$3")
[[ -f "$layout/AppxManifest.xml" && -f "$layout/resources.pri" ]] ||
    fail 'The unpacked directory must contain AppxManifest.xml and resources.pri.'
[[ "$output" == *.msix && ! -e "$output" && ! -L "$output" ]] ||
    fail 'The output must be a new .msix file.'
output_dir=$(realpath -e -- "$(dirname -- "$output")")
output="$output_dir/$(basename -- "$output")"
[[ "$output" != "$layout/"* ]] || fail 'Place the output outside the unpacked directory.'

makemsix=${MAKEMSIX:-makemsix}
signer=${OSSLSIGNCODE:-osslsigncode}
work=$(mktemp -d -- "$output_dir/.linux-pack.XXXXXXXX")
trap 'rm -f -- "$work/unsigned.msix" "$work/signed.msix" "$work/signer.pem"; rmdir -- "$work"' EXIT

openssl_password=( -passin pass: )
signer_password=( -pass '' )
if [[ -n "${MSIX_PFX_PASSWORD_FILE:-}" ]]; then
    openssl_password=( -passin "file:$MSIX_PFX_PASSWORD_FILE" )
    signer_password=( -readpass "$MSIX_PFX_PASSWORD_FILE" )
fi
openssl pkcs12 -in "$pfx" "${openssl_password[@]}" -clcerts -nokeys -out "$work/signer.pem"
publisher=$(python3 - "$layout/AppxManifest.xml" <<'PY'
import sys
import xml.etree.ElementTree as ET

package = ET.parse(sys.argv[1]).getroot()
identity = package.find("{http://schemas.microsoft.com/appx/manifest/foundation/windows10}Identity")
print(identity.attrib["Publisher"])
PY
)
subject=$(openssl x509 -in "$work/signer.pem" -noout -subject -nameopt RFC2253)
[[ "${subject#subject=}" == "$publisher" ]] ||
    fail "The certificate subject must match the manifest Publisher ($publisher)."

# makemsix adds files ordered by mtime (whole seconds), ties in readdir order, so the entry order of
# [Content_Types].xml and AppxBlockMap.xml would follow file creation. Give every file a distinct
# mtime in sorted path order (from 2000-01-01 on) so the order is the sorted path order.
python3 -I - "$layout" <<'PY'
import os
import sys
from pathlib import Path

root = Path(sys.argv[1])
for i, path in enumerate(sorted(p.relative_to(root).as_posix() for p in root.rglob('*') if p.is_file())):
    os.utime(root / path, (946684800 + i, 946684800 + i), follow_symlinks=False)
PY
"$makemsix" pack -d "$layout" -p "$work/unsigned.msix"
"$signer" sign -pkcs12 "$pfx" "${signer_password[@]}" -h sha256 \
    -in "$work/unsigned.msix" -out "$work/signed.msix"
"$signer" verify -CAfile "$work/signer.pem" -in "$work/signed.msix"
ln -T -- "$work/signed.msix" "$output"
printf 'Signed package written to %s\n' "$output"
