# Open questions

Contributions upstream are proposals: the maintainers are asked before anything is opened.

## XAML features not yet exercised

The XbfKit port and the UWP compiler mode cover what the reference C# XAML app uses (44 XAML files).
Anything the XBF writer does not know stops the build with a `GenXbfException`. Untested:

- `x:Load` / `x:DeferLoadStrategy`;
- conditional XAML (`xmlns:x="…?IsApiContractPresent(…)"`);
- `x:Uid` (also needs localized resources, below);
- text content in elements other than `x:Double`-style ones;
- an explicit `ResourceDictionary` with both keyed items and `MergedDictionaries`;
- implicit styles in a `Resources` property, default `VisualTransitions`, `ThemeResource` inside styles;
- XBF line info (never written; matches CI's `DisableXbfLineInfo`).

The generated C# was compared with CI only for the reference app's pages
([findings/xaml-compiler-vs-ci.md](findings/xaml-compiler-vs-ci.md)); 14 `.g.cs` files differ in two
binding-helper patterns judged harmless, and `XamlTypeInfo.g.cs` differs by WinUI 2 types attributed
to CI's debug variant (unverified against a shipping-variant CI artifact).

## Localized resources

`.resw` files, `resources.resfiles`, `lang-xx` folders, and `x:Uid` are not handled. Where makepri
puts those items relative to the layout and XBF items is unknown, and `gen-order.py` has no rule for
them ([findings/pri-order.md](findings/pri-order.md), Limits). Other PRIs (`pri.resfiles`),
`CustomOutputGroupForPackaging` items, and `ExcludeFromResourceIndex` items are also untested. The
NLS sort approximation in `gen-order.py` is unverified for non-ASCII paths and punctuation like `_`,
`+`, `~`.

## App types and coverage

- **C++/WinRT apps:** need `midl`/`cppwinrt`/`mdmerge` and the C++ XAML code generator path; none of
  this is covered (other people report `midlrt.exe /no_cpp` and `cppwinrt.exe` working under Wine).
- **.NET Native (UWP `net native` toolchain) apps:** not covered; managed profiles assume modern .NET
  with Native AOT (`ILCompiler` + `lld-link`).
- **Managed without XAML (`app.xaml = false`)** and **`examples/hello-native`**: not yet tested on a
  console.
- Only x64 and only the Xbox device family have been built and tested.

## Toolkit questions

- Is the descending XBF order in `resources.pri` (observed on two CI runs of the reference app) true
  for other apps?
- `makepri`'s duplicate-value merging and scale scores beyond 2x and 4x are inferred from one app's
  PRI.

## Upstream candidates

- **pri-rs** (github.com/iSimonWeb/pri-rs, MIT): branch `embed-data` (`--index ''`, embedded data,
  extract, compare). Ask the maintainer whether they want it before opening anything.
- **XbfKit** (github.com/0x5bfa/XbfKit, MIT): branch `genxbf-port`, a GenXbf-compatible XBF 2.1
  compiler with a metadata provider. Ask the maintainer first.
- **msix-packaging README typo:** the README says `USE_VALIDATION_PARSE`; the CMake option is
  `USE_VALIDATION_PARSER`. A one-line docs fix.
- The microsoft-ui-xaml UWP mode is a local patch only; upstreaming a UWP target is unlikely to be
  wanted, so it stays here.

## Supply-chain items

- VCLibs Store appx comes from a third-party GitHub mirror (sha256 equals CI's copy); find an
  official source.
- The example xwin Containerfile uses `fedora:latest`; pin a digest or a Fedora release for
  reproducible clang.
- The minimum subset of the extracted Windows SDK (`kits/`) is untested; probably only
  `bin/10.0.26100.0/XamlCompiler/`.

## Reproducibility (2026-12-03/04)

Two full runs of `scripts/build-all.sh` on one export of the reference app (same commit and version)
give 113 of 114 payload parts byte-identical with no normalization, the same `[Content_Types].xml`,
and an `AppxBlockMap.xml` whose only differing entry is the NativeAOT `.exe`. What made the
difference:

- **Native DLLs:** `/Brepro` in both linker wrappers (time stamp and PDB GUID become a hash), plus
  fixed paths for everything the PDB records: the build work folder (`$UWPLB_WORK_DIR/build`, was a
  random `build.XXXXXXXX`), fixed native output directories under `$UWPLB_STATE_DIR`, and rustc's
  random temp folder of linker inputs (`<out>/rustcXXXXXX`, copied to `<out>/rustc-link` by
  `scripts/native/bin/lld-link`, because lld writes its command line into the PDB).
- **Footprint order:** `makemsix` adds files ordered by mtime (whole seconds), ties in readdir order
  (`DirectoryObject::GetFilesByLastModDate`). `scripts/pkg/linux-pack.sh` gives the layout files
  distinct mtimes in sorted path order first.
- **The NativeAOT `.exe` is still not reproducible.** ILC is not the cause: on the same input it
  gives the same `.obj` single- and multi-threaded (ILC alone: 87/170 s single-threaded, 69/52 s
  default, on a loaded machine), so `IlcSingleThreaded` was dropped again. The managed `.dll`
  already differs: CsWinRT 2.2.0's `WinRTAotSourceGenerator` (from `microsoft.windows.sdk.net.ref`
  10.0.26100.57) writes different `*.WinRTVtable.g.cs` per run (e.g. which page's
  `...WinRTTypeDetails` a shared vtable entry names, and whether
  `XamlSystemBaseType.WinRTVtable.g.cs` is emitted), even when the logged `csc` command is rerun
  directly with `/parallel-`. Fixing it needs a change in CsWinRT's generator (likely hash-ordered
  symbol sets) or a pinned, patched generator; open. Whether CI's Windows builds show the same is
  unchecked.
- The `--loose-xaml` mode was not re-run on a console after the profile rework.

## CsWinRT IIDOptimizer on Linux

In the `xaml-csharp` stage the IIDOptimizer (run through `dotnet` by the hook) prints
`0 IID calculations/fetches patched` and exits with code 255; MSBuild continues and the app works on
the Xbox. Unknown: whether 255 is its normal "nothing to do" result or a failure, whether Windows CI
builds patch any IIDs, and whether a skipped optimization costs startup time. Compare with a Windows
CI build log before relying on it.

## Store packages from Linux

Not attempted: a production variant (no debug code, Partner Center identity) and an `.msixupload`
built on Linux. Unknown whether Store ingestion accepts a package without
`AppxMetadata/CodeIntegrity.cat` (the Xbox accepts it for sideloading). The Windows App
Certification Kit runs only on Windows, so that check stays on a Windows machine or CI.

## .NET 11 (tested 2026-12-04, Linux build and one console run)

The reference C# XAML app builds and packages with .NET SDK 11.0.100 (ILCompiler 11.0.0) after
switching its target frameworks and `global.json`. Two toolkit fixes were needed and are in: the
target framework folder is derived from `obj`/`bin`, and `scripts/aot/lld-link` resolves library
names case-insensitively (for ILC's `Synchronization.lib`). XAML output, XBF, and `resources.pri`
were identical to the .NET 10 build.

On the console (retail Xbox, Dev Mode), the .NET 11 build installed as an upgrade over a .NET 10 CI
build and passed the app's checks with the same launch-to-first-page time as CI (176 ms, one sample
each) and no errors in the app log. After updating its own code for the newer Windows SDK projection
(`.87`), the app built unchanged on the toolkit. Open: Store ingestion of a .NET 11 package.
