# Dead ends and routes not taken

What was tried before the working route, and why it was dropped. Dates are from the 2026-12-03
experiment on the reference C# XAML + NativeAOT app.

## Windows SDK UWP XAML compiler under Wine: dead

The UWP XAML compiler that ships with Visual Studio (the `Microsoft.Windows.UI.Xaml.*` MSBuild task)
produces the generated C# and the compiled XAML, and the C# compile needs both.

- It is a .NET Framework task, and it depends on Windows-only native components (the SDK's XBF
  writer among them). Run by MSBuild on Linux .NET it fails at once:
  `error WMC9999: Unable to load shared library 'kernel32' or one of its dependencies`.
- Stubbing Windows APIs is not enough: the task relies on .NET Framework-only runtime services, so it
  needs a real .NET Framework, which means Wine.
- .NET Framework 4.8 in a Wine prefix: Wine 11.21 staging, fresh prefix, offline `ndp48.exe /q`. Two
  attempts of about 7 and 9 minutes produced nothing and hung. This matches
  [Wine bug 57690](https://bugs.winehq.org/show_bug.cgi?id=57690): the .NET 4.8 installer hangs in
  `RtlpWaitForCriticalSection` since Wine 9.17. Untried: winetricks' `dotnet48` recipe, a virtual
  display, Windows 7 mode.

**Replaced by:** Microsoft's open-source WinUI 3 XAML compiler (microsoft-ui-xaml `src/XamlCompiler`,
MIT), built for .NET with a UWP mode (`patches/muxc/`). See
[findings/xaml-compiler-vs-ci.md](findings/xaml-compiler-vs-ci.md).

## makepri.exe under Wine: failed, then made unnecessary

- `makepri dump` on CI's `resources.pri` under Wine 9.0 fails:
  `msxml:SAXErrorHandler_fatalError "Not implemented"` → `PRI175 0x80004001`. Wine's built-in msxml
  can't parse the XML makepri needs (it validates against built-in XSD schemas).
- Not tried: native msxml6 via winetricks, or a newer Wine. Third-party notes say only the 32-bit
  makepri survives even then.

**Replaced by:** pri-rs (Rust, MIT) with the `embed-data` patches (`patches/pri-rs/`), which writes
project PRIs with embedded XBF byte-identical to makepri. See
[findings/pri-order.md](findings/pri-order.md).

## genxbf.dll under Wine: not needed

The SDK's `genxbf.dll` is a native DLL with only ordinary system DLL dependencies, and the open-source
compiler already has an interface for calling it. Running it under Wine on the Windows .NET 8/10
runtime (not .NET Framework, so bug 57690 does not apply) looked feasible, with COM callbacks as the
risk. Not pursued, because the XbfKit port (`patches/xbfkit/`) gave 40/44 byte-identical XBF natively
(see [findings/xbf-parity.md](findings/xbf-parity.md)).

## Shipping loose XAML instead of XBF: works, kept as an option

UWP still loads plain `.xaml` from the package (`ms-appx:///…xaml`). A loose-XAML build of the
reference app with a pri-rs PRI ran on the Xbox (launch-to-route 195 ms vs CI 176 ms, one sample).
`build-all.sh --loose-xaml` (and `pri.embed_xbf = false` in a profile) keeps this route. Embedded
XBF is the default for XAML profiles because it matches CI.

## openappx as packer: rejected

`openappx pack` rejected the CI layout (qualified asset paths, an EntryPoint/WinMD heuristic, shipped
import libraries). With `--allow-missing` it produced a signable package, but Microsoft's Linux
`makemsix` accepts the layout unchanged and was kept. Its inspector also flagged a missing PE
AppContainer bit in both CI's and the Linux package, so that check does not tell them apart. See
[findings/packaging-signing.md](findings/packaging-signing.md).

## pri-rs `pri new` without embedded data: not enough for XBF

Plain `pri new` built a 25-item index without the XBF values that CI's 97-item PRI embedded on the
reference app. It is only enough for loose-XAML or non-XAML packages. Extending pri-rs (`embed-data`)
fixed this.

## MSBuild's own PRI/MSIX steps on Linux: bypassed

With MSIX tooling on, the build tries to start Windows `MakePri.exe` (`MSB6003`), then fails in
manifest generation (`APPX2101`). The build therefore compiles with `EnableMsixTooling=false`
`AppxGeneratePriEnabled=false` and does layout, PRI, and packing in its own stages. When matching
Windows CI's PRI item order, the item list is collected in a separate MSBuild run with CI's defaults
([findings/pri-order.md](findings/pri-order.md)).
