# MSIX packaging and signing on Linux

Microsoft's open-source `makemsix` (`msix-packaging`) and `osslsigncode` pack and sign a UWP MSIX
on Linux. The first test (2026-12-03) repacked Windows CI's payload unchanged; full Linux builds
pack the Linux-built layout the same way (`scripts/pkg/linux-pack.sh`). The Xbox accepts the result
([../xbox.md](../xbox.md)).

## Reference package (Windows CI)

Measured against a Windows CI Release x64 UWP package for the reference C# XAML + NativeAOT app
(40,416,887 bytes), built with MSBuild, package signing enabled, and a throwaway certificate whose
subject matches the manifest Publisher:

- Target device family `Windows.Xbox`, x64, minimum OS `10.0.19041.0`.
- x64 dependencies: `Microsoft.UI.Xaml.2.8.appx` (manifest minimum `8.2501.31001.0`) and
  `Microsoft.VCLibs.x64.14.00.appx` (minimum `14.0.33519.0`).
- 114 payload parts: Native AOT `.exe`, 13 native and library DLLs, 7 import libraries, 57 PNGs,
  fonts, licences, metadata, `AppxManifest.xml`, and `resources.pri`. No loose XAML or XBF:
  compiled XAML is embedded in `resources.pri` (values like `Files/App.xbf`).
- Footprint: block map, OPC content types, signature, and a 4,559-byte code-integrity catalog
  (`AppxMetadata/CodeIntegrity.cat`).

## Repack of CI's payload

```sh
MAKEMSIX=… OSSLSIGNCODE=… scripts/pkg/linux-pack.sh <layout-dir> <out.msix> <cert.pfx>
```

The script checks that the certificate subject equals the manifest Publisher, normalizes file mtimes
in sorted path order for reproducible footprint ordering, packs, signs, and verifies against the
public certificate before moving the package into place. `MSIX_PFX_PASSWORD_FILE` supplies a
password for a protected PFX.

- All 114 payload files matched CI byte for byte, including the manifest and PRI, with the same MIME
  types. ZIP CRCs and all 1,619 SHA-256 block-map hashes checked out
  (`scripts/pkg/verify-package.py`).
- Changed footprint parts, as expected: `AppxBlockMap.xml`, `[Content_Types].xml`,
  `AppxSignature.p7x`.
- Missing: `AppxMetadata/CodeIntegrity.cat`. The Linux packer does not write it; it is optional and
  the Xbox installs packages without it.
- `osslsigncode verify` checks the data, central directory, content types, block-map digests, and the
  signature against the test certificate. No timestamp is applied. `makemsix unpack` with signature
  checking (unknown origin allowed) also accepts the package.
- The schema-validating packer accepts the unchanged manifest and rejects an invalid Identity
  version.

## Building makemsix

[msix-packaging](https://github.com/microsoft/msix-packaging) at `25a65f5c`, built with
`LINUX=ON MSIX_PACK=ON USE_VALIDATION_PARSER=ON SKIP_BUNDLES=ON MSIX_TESTS=OFF MSIX_SAMPLES=OFF
CMAKE_BUILD_TYPE=Release` (`scripts/setup/build-tools.sh`).

- The upstream README says `USE_VALIDATION_PARSE`; the CMake option is `USE_VALIDATION_PARSER`.
- With bundles enabled the build needs ICU development headers; `SKIP_BUNDLES=ON` avoids that and
  is enough for a single package.

## Other packers tried

[openappx](https://github.com/gianlucamazza/openappx) (`openappx pack`) rejected the CI layout
(qualified asset paths, an EntryPoint/WinMD heuristic, shipped import libraries). With
`--allow-missing` it produced a signable package. Its inspector flagged a missing PE AppContainer
bit in CI's own package too, and its MIME check assumed a fixed XML attribute order, so neither
check told the packages apart. `makemsix` was kept.

## PRI

[pri-rs](https://github.com/iSimonWeb/pri-rs) reads and rewrites CI's `resources.pri` exactly
(`pri roundtrip`: identical). Plain `pri new` builds an index without embedded XBF (5,544 bytes and
25 items vs CI's 392,928 bytes and 97 items on the reference app); the `embed-data` patches added
embedded data (see [pri-order.md](pri-order.md)).

## Test certificate

The certificate subject must equal the manifest `Identity Publisher`. Generate a throwaway 30-day
certificate with:

```sh
scripts/setup/make-test-cert.sh 'CN=Example Developer' /path/to/test-cert
```

Or create one manually with `openssl`:

```sh
umask 077
openssl req -new -x509 -newkey rsa:3072 -noenc -sha256 -days 365 \
  -subj '/CN=Example Developer' \
  -addext 'basicConstraints=critical,CA:FALSE' \
  -addext 'keyUsage=critical,digitalSignature' \
  -addext 'extendedKeyUsage=codeSigning' \
  -keyout test.key -out test.pem
openssl pkcs12 -export -inkey test.key -in test.pem -out test.pfx -passout pass:
openssl x509 -in test.pem -outform DER -out test.cer
```

Keep the key and PFX private. The `.cer` goes next to the package so the Device Portal can trust it.
