# aot

**Scripts:** `scripts/aot/publish.sh`, `scripts/aot/lld-link`

Runs for managed profiles (`app.managed = true`). Executes NativeAOT `dotnet publish -r win-x64 -c
Release` of the profile's project. ILC runs on Linux (`IlcUseEnvironmentalTools=true`,
`DisableUnsupportedError=true`); native linking goes to `CppLinker=scripts/aot/lld-link`, which runs
`lld-link` from `$UWPLB_LLVM_DIR` (`UWPLB_CROSS=host`, without network access) or from
`$UWPLB_XWIN_IMAGE`, with the xwin import libraries. Output:
`bin/x64/Release/<tfm>/win-x64/native/<output_name>.exe`.

Gotchas:

- With `UWPLB_CROSS=podman`, the linker container mounts `UWPLB_WORK_DIR` and `UWPLB_NUGET_DIR` (the NativeAOT runtime
  libraries) at their host paths; anything ILC passes from elsewhere would be missing.
- No ReadyToRun, no native debug symbols, no PRI (`AppxGeneratePriEnabled=false`).
- `UWPLB_MUXC_STACK=1` enables full exception messages from the patched XAML compiler.
- The link passes `/Brepro`. The NativeAOT `.exe` can still differ between runs because its managed
  input does: CsWinRT's AOT source generator is non-deterministic (see
  [../open-questions.md](../open-questions.md), Reproducibility). ILC itself is deterministic,
  including multithreaded.
- Library names are resolved case-insensitively: ILC in .NET 11 asks for `Synchronization.lib`,
  which xwin has as `synchronization.lib`/`SYNCHRONIZATION.lib`; the wrapper links the requested
  spelling into `$UWPLB_WORK_DIR/lib-alias`.
