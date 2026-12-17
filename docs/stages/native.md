# Profile build steps (`[[build_steps]]`)

**Wrappers:** `scripts/native/bin/` (`clang-cl`, `lld-link`, `llvm-lib`)

App-specific native builds (C, C++, Rust, or custom asset steps) are declared as `[[build_steps]]`
in the app's `profile.toml` ([../profiles.md](../profiles.md)). Each entry runs either a Python
`hook` from `profile.py` or a cached executable `script` relative to the profile directory.

A cached native step runs with the copied source tree as its current directory and writes its
outputs to `UWPLB_RUN_NATIVE_OUTPUT` (a directory under `UWPLB_STATE_DIR` declared by `output`).
Scripts can source `$UWPLB_REPO/scripts/lib/common.sh` and use the cross-compiler wrappers in
`$UWPLB_REPO/scripts/native/bin/`:

- `clang-cl` and `llvm-lib` run from `$UWPLB_LLVM_DIR` without network access (`UWPLB_CROSS=host`)
  or inside `$UWPLB_XWIN_IMAGE`, with `$UWPLB_XWIN_SYSROOT` headers and import libraries.
- Profile scripts that call other host tools can use `offline CMD...` from `common.sh` (an empty
  network namespace, like the image's `--network=none`).
- `lld-link` invokes the Rust toolchain's `rust-lld -flavor link` with the xwin library paths.

## Gotchas

- Clear `RUSTC_WRAPPER` in native build scripts so `cc-rs` does not send the wrapped `clang-cl`
  through a host `sccache`.
- With `UWPLB_CROSS=podman`, the wrappers mount `UWPLB_WORK_DIR`, `UWPLB_STATE_DIR`, `UWPLB_XWIN_SYSROOT` (read-only),
  and `UWPLB_CARGO_REGISTRY` (read-only) at their host paths. If the Cargo registry is a symlink,
  the runner also mounts its physical path so `cc-rs` can start in the working directory Cargo gives
  it.
- If a script reuses a Cargo `target/` directory across builds, touch the crate source files before
  running `cargo build`: a `git archive` export carries the commit's older mtimes, which can cause
  Cargo to keep a stale artifact from an earlier build.
- Reproducible links: `scripts/native/bin/lld-link` passes `/Brepro` (time stamp and PDB GUID become
  a hash) and copies rustc's random temp folder of linker inputs (`<out>/rustcXXXXXX`) to
  `<out>/rustc-link`, because `lld` records its command line in the PDB, which feeds that hash. Use
  a fixed intermediate build directory under `$UWPLB_STATE_DIR` for C/C++ builds for the same
  reason.
- Panic locations in Rust DLLs contain the Cargo registry and Rust sysroot paths; moving either
  directory changes the output, so both are part of the cache key.

## Build cache

For each cached `[[build_steps]]` entry, the runner checks `$UWPLB_STATE_DIR/cache/<name>/<key>` and
reuses the output when inputs are unchanged. It prints `reused <key12>` or `built <key12>` and
records the result in the run JSON.

The cache key hashes inputs by content (not mtime):

- the step definition, script file, declared `source_inputs`, `profile_inputs`, and `toolkit_inputs`
  (recursively, skipping `target/` directories), plus `scripts/lib/common.sh`;
- the values of declared `settings` environment variables;
- the cache keys of any cached prerequisites listed in `needs`;
- the cross tools: the `$UWPLB_XWIN_IMAGE` ID, or with `UWPLB_CROSS=host` the LLVM version and the
  hashes of its `clang-cl`, `lld-link`, `llvm-lib` and `llvm-rc` binaries;
- the xwin sysroot `DONE` file, `rustc -vV`, `cargo -V`, the Rust
  sysroot path, the physical Cargo registry path, and the source and state directory paths.

The runner keeps the 8 most recently used entries per stage. `--rebuild` bypasses reuse and
refreshes the selected native steps.

Measured on the reference app with two cached native steps (2026-12-04, not re-checked after the
profile rework): 320 s with both built, 193 s with both reused; the two resulting packages had 113
of 114 parts identical (only the NativeAOT `.exe` differed).
