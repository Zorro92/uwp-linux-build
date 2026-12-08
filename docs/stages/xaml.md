# xbf-task, xaml-csharp / managed-build, xbf-collect

**Scripts:** `scripts/xbf/build-task.sh` (+ `muxc-xbfkit.targets`), `scripts/msbuild.sh`,
`collect_xbf()` in `scripts/build.py`, `hook/hook.props`, `hook/hook.targets`

These stages run for managed profiles (`app.managed = true`).

- **`xbf-task`** (XAML profiles when not using `--loose-xaml`): builds XbfKit and the patched
  open-source XAML compiler task (a temporary `net10.0` copy of `muxc/src/XamlCompiler/Linux.csproj`
  with its own `obj` dir, plus the two XBF sources from the `xbfkit` branch) into
  `$UWPLB_STATE_DIR/xbf/muxc-task/UwpLb.Uwp.Xaml.Markup.Compiler.dll`. MSBuild's own assemblies are
  deleted from the output so the host's are used.
- **`xaml-csharp`** (or **`managed-build`** when `app.xaml = false`): runs `dotnet build` of the
  profile's project (`x64` Release, `EnableWindowsTargeting`, `EnableMsixTooling=false`,
  `AppxGeneratePriEnabled=false`, `CsWinRTGenerateProjection=false`, plus `[msbuild]` properties
  from `profile.toml`). When embedding XBF, it passes `UwpLbMuxcTaskAssembly`,
  `DisableXbfGeneration=false`, and `UseManagedXbf=true`: the XAML compiler writes the generated C#
  and `.xbf` files in one pass.
- **`xbf-collect`** (when `pri.embed_xbf = true` and not `--loose-xaml`): copies every
  `obj/x64/Release/<tfm>/win-x64/**/*.xbf` that has a `.xaml` beside it into `work/xbf/`.

Gotchas:

- For XAML profiles, `hook/hook.props` registers `CompileXaml` and `AddDefaultXamlLinkMetadata` from
  `$(UwpLbMuxcTaskAssembly)` by short name, which wins over the SDK's namespace-qualified
  registration; the SDK files stay untouched.
- The hook points `WindowsKitsPath` and the UWP XAML props/targets at the extracted SDK/VS files
  (`UWPLB_KITS_DIR`, `UWPLB_VS_DIR`, read from the environment) and empties
  `GetInstalledSDKLocations` and `ResolveSDKReferences`.
- `IIDOptimizer.exe` is a Windows apphost; the hook runs `IIDOptimizer.dll` through `dotnet`
  instead.
- No build servers: `--disable-build-servers`, `-nodeReuse:false`, `UseSharedCompilation=false`.
- See [../findings/xaml-compiler-vs-ci.md](../findings/xaml-compiler-vs-ci.md) for how the
  generated code compares with Windows CI.
