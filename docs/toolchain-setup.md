# Setting up the toolchain from scratch

Everything the build needs that is not in this repo, how it was obtained on 2026-12-03, and where to
point the configuration (`config.example.env`). Nothing here is redistributable from this repo:
download it yourself.

**Licenses.** The Windows SDK, the Visual Studio packages, and the MSVC CRT come under Microsoft's
own license terms, which you accept by downloading and using them; read them yourself (the SDK's are
shipped as `sdk_license.txt` in the `microsoft.windows.sdk.buildtools.msix` NuGet package; xwin
shows the CRT/SDK terms and `--accept-license` accepts them on your behalf). This repo never contains
these files or text copied from them, and it describes Microsoft tools only through their
documentation and observable behaviour.

Host tested: Fedora 45 (Atomic). No system packages were installed; tools live in a scratch tools
directory, in podman images, or in `uv` environments.

## 1. Windows SDK and Visual Studio MSBuild files (no installer, no Wine)

Required for XAML profiles (`app.xaml = true`). Managed-without-XAML and native-only profiles do not
need `UWPLB_KITS_DIR` or `UWPLB_VS_DIR`.

### Manifest

```sh
git clone --depth 1 https://github.com/mstorsjo/msvc-wine          # used at 5dd11504
python3 -I msvc-wine/vsdownload.py --major 18 --save-manifest --print-version
# writes 18.12.1.manifest (VS 18.12.1, build 18.12.12412.261); downloads nothing else
```

### VS UWP/XAML MSBuild files (`UWPLB_VS_DIR`)

Four VSIX packages (all 18.12.12405.243), URLs taken from the manifest:

```sh
for id in Microsoft.VisualStudio.Windows.Build Microsoft.VisualStudio.Windows.Tools \
          Microsoft.VisualStudio.DesktopBridge.Build Microsoft.VisualStudio.Windows.Build.VcMeta; do
  url=$(jq -r --arg i "$id" 'first(.packages[]|select(.id==$i and (.language==null or .language=="neutral"))|.payloads[0].url)' 18.12.1.manifest)
  curl -sSL -o "vsix/$id.vsix" "$url" && mkdir -p "x/$id" && (cd "x/$id" && unzip -qo "../../vsix/$id.vsix")
done
mkdir -p vs && cp -r x/Microsoft.VisualStudio.Windows.Build/Contents/MSBuild vs/
cp -rn x/Microsoft.VisualStudio.DesktopBridge.Build/Contents/MSBuild/* vs/MSBuild/
```

Only Windows.Build and DesktopBridge.Build end up in `vs/MSBuild` (14 MB). The hook uses
`Microsoft/WindowsXaml/v18.0/8.21/*ModernNET*`, `Current/Imports/Microsoft.Common.Props/ImportBefore/`
and `Current/Microsoft.Common.Targets/ImportAfter/`.

### Windows SDK 10.0.26100 (`UWPLB_KITS_DIR`)

Manifest package `Win11SDK_10.0.26100` (10.0.26100.18). Download four MSIs and the cabs they reference:

```sh
jq -r '.packages[]|select(.id=="Win11SDK_10.0.26100")|.payloads[]|[.fileName,.url]|@tsv' 18.12.1.manifest > sdk/payloads.tsv
cd sdk
for m in "Windows SDK for Windows Store Apps Tools-x86_en-us.msi" "Windows SDK Modern Versioned Developer Tools-x86_en-us.msi" \
         "Windows SDK Modern Non-Versioned Developer Tools-x86_en-us.msi" "Windows SDK Signing Tools-x86_en-us.msi"; do
  url=$(awk -F'\t' -v f="Installers/$m" '$1==f{print $2}' payloads.tsv); curl -sSL -o "$m" "$url"
  for c in $(strings "$m" | rg -o '[0-9a-f]{32}\.cab' | sort -u); do
    u=$(awk -F'\t' -v f="Installers/$c" '$1==f{print $2}' payloads.tsv); [ -n "$u" ] && [ ! -f "$c" ] && curl -sSL -o "$c" "$u"
  done
done
# extract with msitools in a throwaway container (the host has no msiextract)
podman run --rm -v "$PWD:/w" -w /w docker.io/library/ubuntu:24.04 bash -c \
  'apt-get -qq update && apt-get -qq install -y msitools && mkdir -p out && for m in *.msi; do msiextract -C out "$m"; done'
mkdir -p kits && cp -r "out/Program Files/Windows Kits/10/." kits/
```

`kits/` is 261 MB, but build logs only ever read `kits/bin/10.0.26100.0/XamlCompiler/` (8 MB).
The rest (Redist, Catalogs, other bin versions) is probably unused; not verified by deleting it.

### Local additions (required)

Microsoft's files are used exactly as extracted. After extraction, run
`scripts/setup/prepare-sdk.sh <kits-dir> <vs-msbuild-dir>`. It only adds case-alias symlinks in
`vs/MSBuild/Microsoft/WindowsXaml/v18.0/8.21/` (`*.targets -> *.Targets`, `*.props -> *.Props`): the
files import lower-case names, and Linux is case-sensitive. It stops if it finds a targets file
patched by an older setup.

The open-source XAML compiler is swapped in by `hook/hook.props`: it registers `CompileXaml` and
`AddDefaultXamlLinkMetadata` by their short names from `$(UwpLbMuxcTaskAssembly)`. MSBuild prefers
that exact-name registration over the SDK's namespace-qualified one (confirmed in a `-v:diag` log:
`Using "CompileXaml" task from assembly "…/UwpLb.Uwp.Xaml.Markup.Compiler.dll"`).

## 2. NuGet packages (`UWPLB_NUGET_DIR`, exported as `NUGET_PACKAGES`)

A dedicated cache directory so nothing lands in `~/.nuget`. Packages come from nuget.org (plus any
local feeds an app's `NuGet.Config` and `restore` hook populate). Tested with ILCompiler 10.0.15 and
11.0.0 (`runtime.win-x64`/`runtime.linux-x64` ILCompiler and `runtime.nativeaot.win-x64`),
`microsoft.windows.sdk.buildtools` 10.0.26100.4654, `microsoft.windows.sdk.buildtools.msix`
1.7.20250806.1, and `microsoft.windows.cswinrt` 2.2.0. The build passes its own lock file path and
`RestoreLockedMode=false`, so the app's `packages.lock.json` is never rewritten.

## 3. .NET SDK

.NET SDK 10 or 11 (tested with 10.0.404 and 11.0.100; the app's `global.json` picks the SDK). On
Fedora 45, which ships only OpenSSL 4, .NET 10 aborts with `No usable version of libssl was found`:
put OpenSSL 3 `libssl.so.3` and `libcrypto.so.3` in a directory and set
`UWPLB_DOTNET_LD_LIBRARY_PATH` (prepended to `LD_LIBRARY_PATH`).

## 4. Cross-compilers: host LLVM (or podman image), and xwin sysroot

Required for NativeAOT linking (`app.managed = true`) and for profiles with cached native build
steps. `UWPLB_CROSS` picks where `clang-cl`, `lld-link` and `llvm-lib` run: `host` (the default, an
LLVM install on this machine) or `podman` (the image below).

### Host LLVM (`UWPLB_CROSS=host`, default)

Unpack an official LLVM release (tested: 23.1.8, `LLVM-23.1.8-Linux-X64.tar.xz` from the
llvm-project GitHub releases) into its own versioned directory and point `UWPLB_LLVM_DIR` at it. Set
`UWPLB_LLVM_VERSION` to the same version: the runner compares it with `clang-cl --version` before
any stage runs and stops on a mismatch, so a different LLVM can't slip into a build unnoticed. Keep
each version in its own directory rather than upgrading one in place.

The wrappers run the host tools through `unshare --net --map-current-user` (the same user, in an
empty network namespace), like the image's `--network=none`; the runner checks that user
namespaces work. The native step cache key uses the LLVM version string and the hashes of the
`clang-cl`, `lld-link`, `llvm-lib` and `llvm-rc` binaries instead of the image ID.

### Cross-compile container image (`UWPLB_CROSS=podman`, `UWPLB_XWIN_IMAGE`)

Optional: only needed if you set `UWPLB_CROSS=podman` instead of using a host LLVM.

Build a podman image from this Containerfile (`podman build -t localhost/uwplb-xwin:latest .`, the
default `UWPLB_XWIN_IMAGE`), or point `UWPLB_XWIN_IMAGE` at another tag in `config.env`:

```Dockerfile
FROM registry.fedoraproject.org/fedora:latest
RUN dnf install -y clang lld llvm clang-devel python3-pip nasm && dnf clean all && pip install cargo-xwin==0.23.1
```

This provides `clang-cl` and `lld-link` (23.1.5 when tested), `llvm-lib`, `llvm-rc`, `llvm-readobj`,
`nasm` (3.02), and `ninja` (`/usr/local/bin/ninja`, installed as a dependency of `cargo-xwin`). It
has no Rust; the host's cargo registry is mounted when needed. `fedora:latest` drifts, so pin a
digest or release for reproducible clang. Pass `-e RUSTC_WRAPPER=` to runs that mount the host's
cargo config so the host's `sccache` does not see the containerized compiler.

### xwin sysroot (`UWPLB_XWIN_SYSROOT`, 1.2 GB)

The cache `cargo-xwin` 0.23.1 creates on its first run (`~/.cache/cargo-xwin/xwin`, about 10 min),
copied to scratch. Its `DONE` file lists MSVC CRT 14.44.17.14 and Windows SDK 10.0.26100 (xwin's
defaults). The wrappers use `crt/include`, `crt/lib/x86_64`, `sdk/include/{ucrt,shared,um,winrt}`,
and `sdk/lib/{ucrt,um}/x86_64`. Re-creating it: run any
`cargo xwin build --target x86_64-pc-windows-msvc` in the image with the cache mounted (the exact
first invocation was not recorded).

### Rust (for profiles with cached native steps)

Stable Rust (1.100.0 used) with target `x86_64-pc-windows-msvc`. Native Rust libraries link with the
toolchain's `rust-lld -flavor link` through `scripts/native/bin/lld-link`; C/C++ code goes through
`scripts/native/bin/clang-cl` (host LLVM or the image).

App-specific tools (such as meson or a Wine-wrapped shader compiler) are managed by the app's own
profile.

## 5. Patched tools (`UWPLB_TOOLS_DIR`)

`scripts/setup/build-tools.sh` builds them from upstream plus `patches/` (see
[patches/README.md](../patches/README.md)):

- XAML compiler task sources (microsoft-ui-xaml `src/XamlCompiler` + XbfKit): fetched and patched
  here; `scripts/xbf/build-task.sh` compiles the task during builds that use XBF.
- `pri-rs`, built with cargo.
- `makemsix` from `msix-packaging`: CMake (4.5.1 from a `uv` venv; the host has no cmake) with
  `LINUX=ON MSIX_PACK=ON USE_VALIDATION_PARSER=ON SKIP_BUNDLES=ON MSIX_TESTS=OFF MSIX_SAMPLES=OFF
  CMAKE_BUILD_TYPE=Release`. The upstream README's `USE_VALIDATION_PARSE` is a typo. Bundle support
  needs ICU headers and is skipped.
- `osslsigncode` (2.17-dev), CMake Release, linked against the system OpenSSL.

## 6. Framework packages

When selected in a profile's `frameworks` list (`["winui", "vclibs"]`), downloaded by the packaging
stages and SHA-256 checked:

- `Microsoft.UI.Xaml.2.8.appx` from NuGet `microsoft.ui.xaml` 2.8.7 (`tools/AppX/x64/Release/`).
- `Microsoft.VCLibs.140.00` 14.0.33519.0 x64 Store appx. No official direct download was found
  (`aka.ms` links gave the Desktop variant or an HTML page, `store.rg-adguard.net` returned 403, the
  VS manifest's CRT redists contain no appx). `scripts/pkg/restore-vclibs.sh` takes it from a
  third-party GitHub mirror at a fixed commit and checks its SHA-256, which equals the Windows CI
  copy. It is Microsoft-signed. Replacing the mirror with an official source is an open item.

Additional app-specific framework or library packages can be downloaded in a profile's `finish_steps`
hook with `work.restore_framework(...)` ([profiles.md](profiles.md)).

## 7. Test signing certificate (`UWPLB_SIGN_PFX`)

Self-signed, subject equal to the manifest `Identity Publisher`. Generate a throwaway 30-day
certificate with:

```sh
scripts/setup/make-test-cert.sh 'CN=Example Developer' /path/to/test-cert
```

This writes `test.pfx`, `test.pem`, and `test.cer` (see also
[findings/packaging-signing.md](findings/packaging-signing.md) for manual `openssl` commands). Keep
the private `.pfx` out of git.
