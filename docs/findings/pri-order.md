# resources.pri item order (makepri)

`pri-rs` numbers PRI items in the order given by `--order`. To match Windows CI's `makepri.exe`
output byte for byte, that order must match `makepri`'s. This note gives the rule, the evidence for
it, and how the Linux build produces the list (`scripts/pri/gen-order.py`, no CI input required).

## The rule

1. **Embedded XBF first, in descending order.** Every compiled XAML file (`Files/<path>.xbf`, the
   `EMBEDFILES` index) comes first, in the *reverse* of `embed.resfiles` order. `embed.resfiles` is
   sorted ascending by `ItemSpec` (the `.xbf` path under `obj/`), so the XBF entries come out sorted
   descending by relative path (for example `Views/SecondPage.xbf` … `App.xbf`).
2. **Then the layout files, in `filtered.layout.resfiles` order**, one item per name: the first file
   of an item fixes its place (for example `Assets/SplashScreen.scale-100.png` places
   `Assets/SplashScreen.png`). The `.xaml` files that have an `.xbf` are not in the layout.
3. `filtered.layout.resfiles` is **sorted by the full source path** of each `Content` item (not the
   package path), with .NET's default culture-sensitive string comparer **on Windows**. That comparer
   ignores case and gives hyphens and apostrophes no weight, so
   `PlusJakartaSans.ttf` < `PlusJakartaSans-OFL.txt` while `Inter-OFL.txt` < `InterTight-Black.ttf`.
4. **Full paths are the Windows CI paths.** When a profile wants byte-identical PRI ordering against
   Windows CI, it declares `[pri.ci_roots]` mapping local build roots (source tree, NuGet cache,
   native build outputs) to their Windows CI workspace equivalents (for example
   `D:\a\myapp\myapp\.nuget\packages`, `D:\a\myapp\myapp\.native`, `D:\a\myapp\myapp`). Sorting by
   mapped full path reproduces CI's exact item numbering.

## Evidence

- **Layout list:** the PRI targets of the `microsoft.windows.sdk.buildtools.msix` NuGet package
  (1.7.20250806.1) build the layout list from the PRI outputs of the content and packaging output
  groups, drop the `.xaml` behind each `.xbf`, and hand the list to the task that writes the
  resfiles.
- **The items' `ItemSpec` is the full source path:** `Microsoft.Common.CurrentVersion.targets` (SDK
  10.0.404, line 6710):
  `ContentFilesProjectOutputGroupOutput Include="@(ContentWithTargetPath->'%(FullPath)')"`.
- **The sort (black-box):** the task's own output, not its code, shows how it sorts. Its
  `filtered.layout.resfiles` lists each item's `TargetPath`, ordered by that item's full source path:
  - CI's order (the `pri dump` item numbering of CI's `resources.pri`) follows the full source paths
    under the CI workspace, not the package paths, and compares case-insensitively with hyphens and
    apostrophes ignored — the behaviour of .NET's default culture-sensitive string comparison on
    Windows.
  - The same task run on Linux (in an earlier experiment with MSIX tooling enabled) wrote the same
    item set in ordinal order (hyphen before dot, and local cache paths sorted by Linux path), as
    .NET's default comparison behaves there.
  - `embed.resfiles` is ordered ascending by the `.xbf` path.
  - The rule is confirmed by its result: on two commits of the reference app, the generated order
    matched CI's order and rebuilt CI's PRI byte for byte (Proof, below).
- **Assets glob:** the UWP XAML tools' default items add every file under `Assets/` as `Content`,
  but only when MSIX tooling is on. Because `build-all.sh` compiles with `EnableMsixTooling=false`,
  the item list is collected in a separate MSBuild run with CI's defaults (stage `pri-items`).
- **XBF descending:** the MSBuild targets do not explain this; it is `makepri`'s own behaviour (the
  `EMBEDFILES` index is the last one in `priconfig.xml`, yet its items get the lowest numbers, in
  reverse order). It was observed on two CI runs (44 XBF files), not derived from `makepri` code.

## Implementation

- `hook/hook.targets`, target `UwpLbWritePriLayoutItems` (runs when `UwpLbPriItemsFile` is set, for
  the project selected by `UwpLbPriProject`):
  - Writes `@(ContentWithTargetPath)` as `FullPath|TargetPath|ExcludeFromResourceIndex` lines.
  - Depends on `AssignTargetPaths` only, so nothing is compiled.
- `scripts/build.py`, stage `pri-items` (runs when `pri.embed_xbf` is enabled and `[pri.ci_roots]`
  is configured):
  - Runs `scripts/msbuild.sh … -t:UwpLbWritePriLayoutItems -p:UwpLbPriItemsFile=$work/pri-items.txt
    -p:UwpLbPriProject=<project-path>` without the `EnableMsixTooling=false` flags, so the item set
    matches CI's.
  - Takes about 2 s. A failure is optional and does not stop the build.
- `scripts/pri/gen-order.py <items> <xbf-dir> <out> --map <local-root> <ci-root> …`:
  - Rewrites each source path to its CI path. A path outside the configured roots is an error.
  - Applies the rule above and strips qualifiers (`scale-`, `targetsize-`, `altform-`, `lang-`, … in
    names and folders) to get item names.
- `scripts/build.py`, `generate_xbf_pri`:
  - `PRI_ORDER=<file>` overrides order generation.
  - Otherwise, if `[pri.ci_roots]` is set, it runs `gen-order.py` to produce `$work/pri-order.txt`.
    If that fails, it falls back to the profile's `pri.fallback_order` file with a banner in the
    `pri-xbf` log and a warning on stderr (or fails if no fallback is configured).
  - Without `[pri.ci_roots]`, `pri-rs` uses its default order.

## Proof (2026-12-03)

Tested on two commits of the reference C# XAML + NativeAOT app (44 XBF files, 97 PRI items):

- On both commits, the generated 97-item order matched CI's `pri dump` item numbering identically.
- Rebuilding `resources.pri` from CI's layout files, CI's XBF, and the generated order produced a
  byte-identical 392,928-byte `resources.pri` (`cmp` exit 0) on both commits.
- In a full Linux build, the generated order matched CI; `resources.pri` differed only in the 4
  embedded XBF values that CI's `genxbf.dll` emits non-deterministically
  ([xbf-parity.md](xbf-parity.md)).

## Limits

- The comparer is an approximation of Windows NLS: lowercase, `-` and `'` removed, then ties broken
  by case-insensitive and ordinal comparison. Paths with non-ASCII characters or other punctuation
  whose NLS weights differ from ASCII order (for example `_` vs `.` in the same position, `+`, `~`)
  may sort differently.
- Content from a location outside the configured `[pri.ci_roots]` mappings makes `gen-order.py` fail
  (falling back with a warning if `fallback_order` is set) until a root mapping is added.
- Not covered: localized resources (`.resw`/`resources.resfiles`, `lang-xx` folders), other PRIs
  (`pri.resfiles`), `CustomOutputGroupForPackaging` items, and items with
  `ExcludeFromResourceIndex`. The item list is skipped for those, but where `makepri` places their
  items relative to the layout is untested.
- The descending XBF order is empirical (observed on two CI runs of one app, 44 XBF files).
