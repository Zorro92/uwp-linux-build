# uwp-linux-build

Builds and signs UWP (Xbox) app packages on Linux with no Windows machine and no Visual Studio.
Microsoft's Windows-only build tools are replaced by open-source ones (the open-source WinUI XAML
compiler in a UWP mode, XbfKit, pri-rs, makemsix, osslsigncode, lld-link, and clang-cl with an xwin
sysroot). App-specific paths, native build steps, and packaging hooks live in external
[app profiles](docs/profiles.md). [docs/architecture.md](docs/architecture.md) has the map.

> **Experimental.** This came out of a short experiment and has had limited testing: one app, one
> Linux machine (Fedora), one console. It worked there, but it may not work on other systems or for
> other apps without changes. Use it at your own risk, and keep a Windows build path for anything
> that matters (e.g. Store submissions).

## Supported app types

Profiles configure which build stages run (`app.managed`, `app.xaml`, `pri.embed_xbf`; see
[docs/profiles.md](docs/profiles.md)):

- **C# + XAML + NativeAOT** (`app.managed = true`, `app.xaml = true`): compiles XAML to C# and XBF,
  publishes a NativeAOT x64 executable, embeds XBF in `resources.pri` (or ships loose XAML), and
  packs and signs the MSIX.
- **Managed without XAML** (`app.managed = true`, `app.xaml = false`): compiles and publishes a
  NativeAOT x64 executable without the XAML compiler, indexes declared `pri.entries`, and packs and
  signs the MSIX.
- **Native executable packaging** (`app.managed = false`): runs optional cached native build steps
  from the profile, stages a supplied or built `.exe`, generates `resources.pri`, and packs and
  signs the MSIX.

**Status (December 2026):**

- Proven on a retail Xbox in Dev Mode with one C# XAML + NativeAOT x64 reference app (44 XAML
  files, .NET 10 and .NET 11, two Rust DLLs): Linux-built packages install and run with the same
  launch time as Windows CI builds. Two builds of the same commit produce 113 of 114 identical
  package parts (the NativeAOT `.exe` varies; see [docs/open-questions.md](docs/open-questions.md)).
- A Rust UWP app without XAML, packed and signed on Linux, also installs and runs on the console.
- Not yet tested on a console: the managed-without-XAML mode and the
  [examples/hello-native](examples/hello-native/README.md) example.

## Prerequisites

- .NET SDK 10 or 11 (for managed profiles), Rust with the `x86_64-pc-windows-msvc` target (for
  cached native steps), `uv`, `unshare` (util-linux) with user namespaces, git, jq, ripgrep, fd, curl, unzip, openssl, a C/C++ compiler,
  make, and the OpenSSL and libcurl development headers (for building the tools; CMake comes through
  `uv`).
- A running systemd user manager and systemd 254 or later for transient build services.
- Inputs prepared by you (step by step in [docs/toolchain-setup.md](docs/toolchain-setup.md)):
  - the Windows SDK and Visual Studio UWP XAML MSBuild files (extracted without an installer; needed
    for XAML profiles);
  - an xwin sysroot (Windows CRT/SDK headers and import libraries);
  - `clang-cl`, `lld-link` and `llvm-lib`: a pinned host LLVM release (the default; `UWPLB_LLVM_DIR`
    and `UWPLB_LLVM_VERSION`), or a podman image with them (`UWPLB_CROSS=podman`, `UWPLB_XWIN_IMAGE`);
  - a signing certificate (`.pfx`, `.pem`, and `.cer`) whose subject matches the manifest Publisher.
- About 10 GB of work space; put `UWPLB_HOME` on a scratch disk, not in the repo.

## Quick start

1. Configure paths and build the patched tools once:

```sh
cp config.example.env config.env       # set UWPLB_HOME, input paths, and optional UWPLB_PROFILE
scripts/setup/build-tools.sh           # fetch + patch XAML compiler and XbfKit; build pri-rs, makemsix, osslsigncode
scripts/setup/prepare-sdk.sh <kits-dir> <vs-dir>/MSBuild   # once per SDK extraction (case-alias links only)
```

2. Create a throwaway test signing certificate whose `CN=` subject matches your manifest's
`Identity Publisher`:

```sh
scripts/setup/make-test-cert.sh 'CN=Example Developer' /path/to/test-cert
```

Point `UWPLB_SIGN_PFX`, `UWPLB_SIGN_PEM`, and `UWPLB_SIGN_CER` in `config.env` (or the environment)
at `test.pfx`, `test.pem`, and `test.cer` in that directory. Keep the private `.pfx` out of git.

3. Build an app with its profile:

```sh
scripts/build-all.sh [--profile DIR] <src-dir> <version> <out-dir>
```

`<out-dir>` receives the signed `<package_name>` MSIX, the public `.cer`, and any selected
framework packages under `Dependencies/x64/*.appx`, ready for the Xbox Device Portal. Stage logs,
timings, and a per-run JSON record go to `$UWPLB_LOG_DIR/all-linux-<version>-*`.

### Flags

- `--profile DIR`: app profile directory (overrides `UWPLB_PROFILE`).
- `--commit SHA`: records the source revision in the run JSON and kept-work metadata.
- `--loose-xaml`: for XAML profiles, skips XBF embedding and produces two loose-markup packages
  (`<out-dir>` and `<out-dir>-b`).
- `--rebuild`: bypasses the profile's native build cache and refreshes selected native steps.
- `--from STAGE` / `--only STAGE`: resumes from a stage or runs one stage against kept work
  (`UWPLB_KEEP_WORK=1`, same source, profile, version, and XAML mode, fresh output directory). See
  [docs/stages/README.md](docs/stages/README.md).

`scripts/compare/compare-packages.py a.msix b.msix` compares two packages part by part. To upgrade
an installed app on a console, use a version just above the installed one
([docs/xbox.md](docs/xbox.md)).

## Examples

Two self-contained example apps and profiles ship under `examples/`:

- [examples/hello-xaml](examples/hello-xaml/README.md): a .NET 11 UWP app with one XAML page
  (compiles XAML to XBF, publishes NativeAOT, embeds XBF in `resources.pri`).
- [examples/hello-native](examples/hello-native/README.md): a minimal C Windows-subsystem
  executable built via a cached native step and packaged with a PRI (not tested on a console).

Build either example from the repository root after configuring the toolkit:

```sh
scratch=$(mktemp -d)
scripts/setup/make-test-cert.sh 'CN=uwp-linux-build example' "$scratch/cert"
UWPLB_SIGN_PFX="$scratch/cert/test.pfx" \
UWPLB_SIGN_PEM="$scratch/cert/test.pem" \
UWPLB_SIGN_CER="$scratch/cert/test.cer" \
scripts/build-all.sh --profile examples/hello-xaml/profile \
  examples/hello-xaml 1.2.3.4 "$scratch/package"
```

Replace `examples/hello-xaml` with `examples/hello-native` for the native packaging example.

## Documentation

- [docs/profiles.md](docs/profiles.md): app profile format, stage toggles, hooks, and cached native steps.
- [docs/architecture.md](docs/architecture.md): which Windows tool each stage replaces and data flow.
- [docs/toolchain-setup.md](docs/toolchain-setup.md): setting up every input from scratch.
- [docs/stages/README.md](docs/stages/README.md): per-stage documentation, logs, and resuming builds.
- `docs/findings/`: [XAML compiler vs CI](docs/findings/xaml-compiler-vs-ci.md),
  [XBF parity](docs/findings/xbf-parity.md), [PRI item order](docs/findings/pri-order.md),
  [packaging and signing](docs/findings/packaging-signing.md).
- [docs/xbox.md](docs/xbox.md): what the console accepts and deployment notes.
- [docs/dead-ends.md](docs/dead-ends.md), [docs/open-questions.md](docs/open-questions.md).
- [patches/README.md](patches/README.md): changes to upstream tools, base commits, and licenses.

Glossary: **XBF**, compiled binary XAML; **PRI**, the package resource index (`resources.pri`);
**muxc**, microsoft-ui-xaml, whose XAML compiler is used here; **xwin**, a tool that downloads the
Windows CRT and SDK headers and libraries for cross-compiling.

## License

This project's own work is dedicated to the public domain under CC0 1.0 ([LICENSE](LICENSE)): no
copyright is claimed and no conditions apply. The patches under `patches/` change upstream projects
whose code stays under their authors' MIT licenses (see [patches/README.md](patches/README.md)).
