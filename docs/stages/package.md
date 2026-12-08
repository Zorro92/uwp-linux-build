# winui, vclibs, `[[finish_steps]]`, layout, pack, finish

The Python runner starts each packaging step as a transient systemd user service.
`scripts/pkg/finish-linux-build.sh [--profile DIR] <version> <out-dir> <work-dir>` runs just the
packaging stages against an existing work directory. Use the same toolkit configuration and profile
as the build.

**Workers:** `scripts/package_layout.py`, `scripts/pkg/restore-vclibs.sh`,
`scripts/pkg/linux-pack.sh`

- **`winui`** (when `"winui"` is in `frameworks`): downloads `Microsoft.UI.Xaml` 2.8.7 (`.winmd`
  and x64 framework `.appx`) from nuget.org, SHA-256 checked.
- **`vclibs`** (when `"vclibs"` is in `frameworks`): downloads the Store-signed
  `Microsoft.VCLibs.140.00` x64 framework from a pinned mirror via `restore-vclibs.sh`, SHA-256
  checked.
- **`[[finish_steps]]`**: optional profile hooks in `profile.py` that run before `layout` (for
  example, downloading extra framework packages with `work.restore_framework(...)`).
- **`layout`**: `scripts/package_layout.py` stages the common payload (for managed builds:
  `<output_name>.exe`, `.runtimeconfig.json`, `.deps.json`, `Assets/`, `Licenses/`, and processed
  `.xaml` if `app.xaml = true`; for native builds: `app.executable` as `<output_name>.exe`; plus
  `Microsoft.UI.Xaml.winmd` if `"winui"` is selected), runs the profile's optional `layout(work)`
  hook, and writes `AppxManifest.xml` with the requested version, `x64` architecture, executable
  name, optional language, and selected framework dependencies.
- **`pack`** (or `pack-a` and `pack-b` in `--loose-xaml` mode): `linux-pack.sh` checks the
  certificate subject against the manifest Publisher, normalizes file mtimes in sorted path order,
  packs with `makemsix`, signs with `osslsigncode` (SHA-256), and verifies. The runner then verifies
  ZIP CRCs, manifest version, and every payload file byte for byte against `work/layout/`, and
  stages the public certificate (`UWPLB_SIGN_CER`) and `Dependencies/x64/*.appx`.
- **`finish`**: moves the staged package directory to `<out-dir>` (and `<out-dir>-b` in
  `--loose-xaml` mode).

Gotchas: see [../findings/packaging-signing.md](../findings/packaging-signing.md). The package has
no timestamp and no `CodeIntegrity.cat`. Because `makemsix` orders entries by file mtime (ties in
readdir order), `linux-pack.sh` assigns distinct mtimes in sorted path order so
`[Content_Types].xml` and `AppxBlockMap.xml` list entries in the same order on every run.
`scripts/pkg/verify-package.py` independently checks two packages' block maps and payloads.
