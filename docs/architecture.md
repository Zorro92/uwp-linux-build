# Architecture

The toolkit builds and signs x64 UWP (Xbox) MSIX packages on Linux, with no Windows machine and no
Visual Studio. App-specific settings, native build steps, and extra layout files live in an external
app profile ([profiles.md](profiles.md)). Each Windows-only tool of a Visual Studio UWP build is
replaced:

| Windows build step | Windows tool | Linux replacement |
|---|---|---|
| XAML → generated C# | VS UWP XAML compiler (.NET Framework task) | microsoft-ui-xaml `src/XamlCompiler` (MIT) built for .NET with a UWP mode: `patches/muxc/` |
| XAML → XBF | `genxbf.dll` | XbfKit (MIT) GenXbf port, called in-process by the compiler task: `patches/xbfkit/`, `patches/muxc/xbfkit/` |
| C# compile, CsWinRT, ILC | MSBuild + .NET SDK | the same, on Linux .NET (`EnableWindowsTargeting=true`), with the extracted SDK/VS MSBuild files |
| Native AOT link | `link.exe` | `lld-link` from a host LLVM or a podman image + xwin sysroot (`scripts/aot/lld-link`) |
| App native DLLs / exes (C/C++/Rust) | MSVC | profile `[[build_steps]]` using `scripts/native/bin/` (`clang-cl`, `lld-link`, `llvm-lib`) + xwin sysroot |
| `resources.pri` | `makepri.exe` | pri-rs (MIT) with embedded-data support: `patches/pri-rs/`, item order from `scripts/pri/gen-order.py` |
| Pack MSIX | `makeappx.exe` | Microsoft msix-packaging `makemsix` built for Linux (`SKIP_BUNDLES=ON`) |
| Sign | `signtool.exe` | `osslsigncode` |

## Data flow

Stages are enabled according to the profile (`app.managed`, `app.xaml`, `pri.embed_xbf`) and flags
(`--loose-xaml`). A full C# + XAML + NativeAOT profile with embedded XBF runs:

```
source directory
  ├─ restore ──────────── optional profile hook (restore(work) in profile.py)
  ├─ [[build_steps]] ──── optional profile hooks and cached native build scripts
  ├─ xbf-task ─────────── builds the patched XAML compiler task (+ XbfKit)
  ├─ xaml-csharp ──────── dotnet build with the hook: XAML passes 1+2, C# compile, .xbf next to .g.cs
  ├─ xbf-collect ──────── copies the .xbf tree out of obj/
  ├─ aot ──────────────── dotnet publish, ILCompiler, lld-link → <output_name>.exe
  ├─ pri-items ────────── optional MSBuild run (when pri.ci_roots is set), writes FullPath|TargetPath list
  └─ packaging stages (also runnable standalone via finish-linux-build.sh):
       winui, vclibs ──── optional selected framework packages
       [[finish_steps]] ─ optional profile hooks before layout
       layout ─────────── package layout tree, optional layout(work) hook, processed AppxManifest.xml
       pri-xbf ────────── gen-order.py → order (if ci_roots set); pri-rs → resources.pri with embedded XBF
       pack ───────────── makemsix pack, osslsigncode sign + verify, deploy folder with .cer and Dependencies/
       finish ─────────── moves the staged output directory into place
```

Variations:

- With `app.managed = true` and `app.xaml = false`, `xbf-task`, `xbf-collect`, and `pri-items` are
  omitted; `managed-build` replaces `xaml-csharp`, and `pri` replaces `pri-xbf`.
- With `app.managed = false`, the managed and XAML stages are omitted; `layout` stages
  `app.executable` as `<output_name>.exe` and `pri` indexes `pri.entries`.
- With `pri.embed_xbf = false` on a XAML profile, `pri` indexes the loose `.xaml` files alongside
  `pri.entries`.
- With `--loose-xaml` on a XAML profile, `xbf-task`, `xbf-collect`, and `pri-items` are skipped, and
  packaging produces two variants: `pri-a`/`pack-a` (excluding `.xaml` from the PRI) and
  `pri-b`/`pack-b` (indexing `.xaml` in the PRI, output to `<out>-b`).

Typical stage times measured on the reference C# XAML + NativeAOT app with 44 XAML files and two
Rust DLLs (2026-12-03, not re-checked after the profile rework): restore 5 s, native steps ~100 s
cold (0 s cached), xbf-task 12 s, xaml-csharp 95 s, aot 86 s, pri-items 2 s, packaging ~15 s; about
5 min cold or ~3 min with cached native steps.

## Integration with the app's MSBuild

The app's source directory is never modified in place. The runner copies the source into
`$UWPLB_WORK_DIR/build/source` and, for XAML profiles, appends an import of `hook/hook.props` to the
copy's `Directory.Build.props`. The hook:

- points the UWP XAML targets at the extracted VS MSBuild files and Windows Kits;
- registers the patched XAML compiler task assembly;
- runs `IIDOptimizer.dll` through `dotnet` instead of the Windows apphost;
- adds the `UwpLbWritePriLayoutItems` target used by the `pri-items` stage.

MSBuild's own MSIX and PRI steps stay off (`EnableMsixTooling=false`,
`AppxGeneratePriEnabled=false`, `CsWinRTGenerateProjection=false`); layout, PRI, and packing run as
separate stages.

## Process hygiene

`scripts/build.py` holds `$UWPLB_STATE_DIR/.build-all.lock` and runs each stage inside a transient
systemd user service (`systemd-run --user --unit=uwplb-<id>-<stage>.service --wait --collect`) with
`KillMode=control-group` and a per-stage `RuntimeMaxSec`. systemd terminates all stage processes,
including detached build servers and containerized compilers, before the next stage starts or the
lock is released. Build servers and node reuse are also disabled (`MSBUILDDISABLENODEREUSE=1`,
`DOTNET_CLI_USE_MSBUILD_SERVER=0`, `UseSharedCompilation=false`).

## Parity with Windows CI

Measured on the reference C# XAML + NativeAOT app (44 XAML files):

- Package payload: same files as CI's package.
- XBF: 40/44 byte-identical; the other 4 differ by a stray entry CI adds at random
  ([findings/xbf-parity.md](findings/xbf-parity.md)).
- PRI: byte-identical to CI given CI's XBF ([findings/pri-order.md](findings/pri-order.md)).
- Generated C#: matches after normalization except two harmless binding-helper patterns
  ([findings/xaml-compiler-vs-ci.md](findings/xaml-compiler-vs-ci.md)).
- On the Xbox: renders like CI with the same launch-to-route time ([xbox.md](xbox.md)).

Per-stage details: [stages/README.md](stages/README.md). Toolchain setup:
[toolchain-setup.md](toolchain-setup.md).
