#!/usr/bin/env bash
# make-test-cert.sh 'CN=Example' <new-directory>
set -euo pipefail
umask 077

if [[ $# != 2 || $1 != CN=?* || $1 == *[/\\]* ]]; then
  printf 'Usage: %s %s <new-directory>\n' "$0" "'CN=Example'" >&2
  exit 2
fi
subject=$1
out=$(realpath -m -s -- "$2")
if [[ -e $out || -L $out ]]; then
  printf 'Certificate output already exists: %s\n' "$out" >&2
  exit 1
fi
work=$(mktemp -d -- "$(dirname -- "$out")/.uwplb-cert.XXXXXXXX")
cleanup() {
  if [[ -d $work ]]; then
    rm -f -- "$work"/{key.pem,test.pfx,test.pem,test.cer}
    rmdir -- "$work"
  fi
}
trap cleanup EXIT

openssl genpkey -quiet -algorithm RSA -pkeyopt rsa_keygen_bits:2048 -out "$work/key.pem"
openssl req -new -x509 -sha256 -days 30 -key "$work/key.pem" -out "$work/test.pem" \
  -subj "/$subject" -addext 'basicConstraints=critical,CA:FALSE' \
  -addext 'keyUsage=critical,digitalSignature' -addext 'extendedKeyUsage=codeSigning'
actual=$(openssl x509 -in "$work/test.pem" -noout -subject -nameopt RFC2253)
if [[ ${actual#subject=} != "$subject" ]]; then
  printf 'Use the certificate subject spelling %s\n' "${actual#subject=}" >&2
  exit 1
fi
openssl x509 -in "$work/test.pem" -outform DER -out "$work/test.cer"
openssl pkcs12 -export -inkey "$work/key.pem" -in "$work/test.pem" -passout pass: -out "$work/test.pfx"
rm -- "$work/key.pem"
mv -T --no-clobber -- "$work" "$out"
if [[ -d $work ]]; then
  printf 'Certificate output already exists: %s\n' "$out" >&2
  exit 1
fi
printf 'Test signing certificate written to %s\n' "$out"
