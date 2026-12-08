# pri-items, pri-xbf / pri

**Scripts:** `scripts/pri/gen-order.py`, `scripts/pri/build-pri.sh`, target
`UwpLbWritePriLayoutItems` in `hook/hook.targets`

The PRI stages run according to `pri.embed_xbf`, `app.xaml`, and `--loose-xaml`:

- **`pri-items`** (optional; runs when `pri.embed_xbf = true`, not `--loose-xaml`, and
  `[pri.ci_roots]` is set): runs only `UwpLbWritePriLayoutItems` (without
  `EnableMsixTooling=false`, so MSBuild's item list matches Windows CI's defaults) and writes
  `work/pri-items.txt` with `FullPath|TargetPath|ExcludeFromResourceIndex` for every
  `@(ContentWithTargetPath)`.
- **`pri-xbf`** (embedded XBF mode): deletes loose `.xaml` files from `work/layout/`, stages
  `pri.entries` into `work/index/`, and runs `scripts/pri/build-pri.sh` (`pri new --embed work/xbf
  --default-scale 200` + `pri roundtrip`). If `PRI_ORDER` is set, that file supplies the item order;
  otherwise if `[pri.ci_roots]` is set, `gen-order.py` generates `work/pri-order.txt` (embedded XBF
  first in reverse NLS order, then layout items sorted by mapped CI source path); without
  `[pri.ci_roots]`, `pri-rs` uses its default order.
- **`pri`** (when `pri.embed_xbf = false`, including managed-without-XAML and native-only profiles):
  indexes `pri.entries` (plus loose `.xaml` files if `app.xaml = true`) with `pri new` and checks
  `pri roundtrip`.
- **`pri-a` / `pri-b`** (`--loose-xaml` on a XAML profile): `pri-a` indexes `pri.entries` without
  `.xaml`; `pri-b` also indexes the loose `.xaml` files.

Gotchas:

- Details and evidence for CI item ordering: [../findings/pri-order.md](../findings/pri-order.md).
- If `pri-items` or `gen-order.py` fails, `pri-xbf` falls back to the profile's `pri.fallback_order`
  file with a banner in the `pri-xbf` log and a warning on stderr (or fails if no `fallback_order`
  is configured).
