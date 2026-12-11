# Build stages

`scripts/build-all.sh` starts `scripts/build.py` with `uv run --script`. The runner holds
`$UWPLB_STATE_DIR/.build-all.lock` and launches each stage in a transient systemd user service with
a per-stage time limit (`RuntimeMaxSec`). systemd stops the stage's processes (`KillMode=control-group`),
including detached build servers, before the runner moves on or releases the lock. The runner copies
the source into the fixed path `$UWPLB_WORK_DIR/build/source` for reproducible PDBs and DLLs and,
for XAML profiles, adds the `hook/hook.props` import to `Directory.Build.props`.

Each executed stage writes `$UWPLB_LOG_DIR/all-linux-<version>-<stage>.log` and a line in
`all-linux-<version>-timings.tsv`. When the stage stops, its log is also sent to the unit's journal;
use `journalctl --user -u <unit>` with the unit name from the run record.

The `all-linux-<version>-run-<id>.json` record contains:

- `version`, `source_dir`, `source_commit`, `profile`, `profile_commit`, `enabled_stages`, `output`;
- the per-build flags (`rebuild`, `loose_xaml`);
- `settings`: every `UWPLB_*` setting the build used (excluding internal `UWPLB_RUN_*` variables);
- `result` (`built`, `failed`, or `interrupted`) and `stages` (each stage's `name`, `start`,
  `duration`, `exit_code`, `result`, `unit`, `memory`, and `memory_peak`).

`memory` is the stage's declared size (`1G` for the XAML task, `2G` for compile and PRI items, `4G` for
AOT, a profile step's `memory`, or null). `memory_peak` is the peak of the stage's cgroup in bytes
(cgroup v2 `memory.peak`, page cache included, so it overstates what the stage needs).

`UWPLB_STAGE_LAUNCHER` (see `config.example.env`) runs every stage with a size through a command
prefix such as a shared memory queue, e.g. `my-queue --mem {mem} --name {name} --`. With a
launcher, the stage's time limit starts when the launcher runs it, and the unit allows up to 2 h of
waiting before that.

Don't start the whole build through the launcher: it would hold a place in the queue while its stages
wait there. `UWPLB_STAGE_LAUNCHER_SLICE` names the systemd slice the launcher uses, so the runner can
refuse such a build before any stage.

Per-build choices are flags only (`--profile`, `--commit`, `--loose-xaml`, `--rebuild`, `--from`,
`--only`). A set `UWPLB_REBUILD` is refused with an error pointing to `--rebuild`.

Set `UWPLB_KEEP_WORK=1` to keep the work directory after a build. To resume, use the same source
directory, profile, version, and XAML mode with a fresh output directory. Pass `--from <stage>` to
run from that stage onward or `--only <stage>` to run one stage (`enabled_stages` in the run JSON
lists valid names for the profile). Selecting `finish` runs all packaging steps. The runner checks
the kept work metadata (`.uwplb-work.json`) and records omitted stages as skipped.

| Stage | Page |
|---|---|
| tools, SDK prep, test cert (once) | [setup.md](setup.md) |
| `restore` | [restore.md](restore.md) |
| profile `[[build_steps]]` (native steps & hooks) | [native.md](native.md) |
| `xbf-task`, `xaml-csharp` / `managed-build`, `xbf-collect` | [xaml.md](xaml.md) |
| `aot` | [aot.md](aot.md) |
| `pri-items`, `pri-xbf` / `pri` / `pri-a`, `pri-b` | [pri.md](pri.md) |
| `winui`, `vclibs`, `[[finish_steps]]`, `layout`, `pack`, `finish` | [package.md](package.md) |
| comparing results | [compare.md](compare.md) |
