# Linux (open-source WinUI compiler, UWP mode) vs CI (SDK UWP compiler): generated-code diff

Compared the open-source WinUI 3 XAML compiler (`patches/muxc/`, UWP mode) against the Visual Studio
UWP XAML compiler on the reference C# XAML + NativeAOT app (44 XAML files, Release x64, 2026-12-03).
The CI artifact was a debug-server build and the Linux output was a shipping build of the same
commit, so a few debug-only differences were expected.

The first comparison found three issues that would break at runtime; Round 3 (below) fixed all
three, and packages built with this compiler's output run on the Xbox ([../xbox.md](../xbox.md)).

## First comparison: must fix (all fixed in Round 3)

1. **Sync context:** CI's generated `Main` installs
   `new global::Windows.System.DispatcherQueueSynchronizationContext(global::Windows.System.DispatcherQueue.GetForCurrentThread())`
   inside `Application.Start`. The initial Linux patch removed the WinUI version without emitting
   the `Windows.System` one.
2. **Paths flattened:** CI keeps the source subfolder (`Controls/Example.g.i.cs`,
   `ms-appx:///Controls/Example.xaml`); the initial Linux run wrote `Example.g.i.cs` and
   `ms-appx:///Example.xaml`, so `LoadComponent` would not find the XAML in the package.
3. **`XamlTypeInfo.g.cs` bloat:** CI emitted 3,896 lines / 131 type names; the initial Linux run
   emitted 18,297 lines / 1,017 type names, including ~900 system `Windows.UI.Xaml` types that UWP
   leaves to the OS metadata provider.

## Minor observations

- The initial Linux `Main` called `global::WinRT.ComWrappersSupport.InitializeComWrappers()`; CI
  did not.
- **CsWinRT projection:** CI produced only `Generated Files/CsWinRT/WinRTEventHelpers.cs` (12 lines,
  namespace `WinRT`) plus `.rsp` files, so `CsWinRTGenerateProjection=false` lost nothing the
  reference app used.
- CI wraps `Program` in `#if !DISABLE_XAML_GENERATED_MAIN`; WinUI used the alternative-Main pattern.

## Round 3 fixes

- **Fixed generated `Main`:** `CSharpAppPass1` installs
  `Windows.System.DispatcherQueueSynchronizationContext` inside `Application.Start` and assigns it
  to the current thread. `Program` is guarded by `!DISABLE_XAML_GENERATED_MAIN`, there is no
  explicit `ComWrappers` initialization, and UWP pass 2 has no alternate application constructor
  shim. The UWP template also omits the WinUI resource-diagnostic event and explicit
  `Application.LoadComponent` call from `App.InitializeComponent`, matching CI (UWP loads app
  resources through its startup path; see
  [UWP application resource loading](https://learn.microsoft.com/en-us/uwp/api/windows.ui.xaml.application.resources)).
- **Fixed output paths and URI resolution:** `CompileXamlInternal` used a literal backslash when
  checking whether a source was inside the project. On Linux it therefore treated project files as
  external and fell back to their basenames. It now uses the host's directory separator and the
  matched relative tail, keeping subfolder paths and `ms-appx:///Controls/...` URIs intact.
- **Reduced framework metadata:** `DirectUIXamlType` treats types in `Windows.UI.Xaml` as
  OS-provided in UWP mode. App and library metadata still emits system base/member-type entries
  where needed, and non-XAML platform types retain their return-type stubs. `TypeInfoCollector`
  leaves Windows XAML types referenced by type-valued markup properties to the OS. UWP
  `XamlUserType` implements `IXamlType2` and uses the same 32-bit enum conversion as CI.
- **Matched page connector interfaces:** UWP C# pass 2 declares
  `Windows.UI.Xaml.Markup.IComponentConnector2` alongside `IComponentConnector`, implemented by the
  existing generated `GetBindingConnector`.

## Metadata measurement (`XamlTypeInfo.g.cs`)

| Measurement | Baseline Linux | Round 3 Linux | Windows CI |
| --- | ---: | ---: | ---: |
| Source lines | 18,297 | 3,661 | 3,896 |
| Unique names in `_typeNameTable` | 355 | 109 | 113 |
| App type entries | 52 | 52 | 52 |
| `Windows.UI.Xaml.*` entries | 219 | 16 | 17 |
| `Windows.UI.Xaml.*` entries expanded as `XamlUserType` | 219 | 0 | 0 |

The four CI-only entries are `Microsoft.UI.Xaml.Controls.IconSource`,
`Microsoft.UI.Xaml.Controls.TreeViewNode`, `IList<Microsoft.UI.Xaml.Controls.TreeViewNode>`, and
`Windows.UI.Xaml.Media.Brush` (the declared type of `IconSource.Foreground`), present because CI's
debug variant referenced WinUI 2 controls. Linux had no extra type names.

## File-by-file summary (95 generated paths)

After normalizing BOM, line endings, blank lines, trailing whitespace, pragma checksums, compiler
attribute identity, machine-specific paths, and XAML path separators in location comments:

- **76 `.g.cs` / `.g.i.cs` files** matched CI identically after normalization.
- **14 `.g.cs` files** differed only in two harmless binding-helper patterns: a null check when
  detaching an event from an expired weak target, and a nested connector method that always returns
  null. Live-target binding logic and page-level connector dispatch matched CI.
- **3 CI-only CsWinRT projection files** (`WinRTEventHelpers.cs`, `cswinrt.rsp`,
  `cswinrt_internal.rsp`) were omitted because `CsWinRTGenerateProjection=false`.
- **2 debug-variant differences** (`XamlTypeInfo.g.cs` and `IIDOptimizer/cswinrt_iidoptimizer.rsp`),
  where CI's debug build included WinUI 2 and WebView2 projection references.

## Verification

A full build ran both XAML passes and compiled the reference app's C# with zero errors.
(`-t:Compile` alone is not a valid check: it skips the UWP XAML passes.) Packages built with this
compiler's output render and run like CI on a retail Xbox in Dev Mode ([../xbox.md](../xbox.md)).
