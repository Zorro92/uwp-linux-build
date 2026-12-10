# App profiles

A profile is a directory with a `profile.toml` file and, when needed, a `profile.py`
module and helper files. Use a profile you trust. The runner executes its Python hooks
and scripts with your user account.

```sh
scripts/build-all.sh --profile "$app_profile" "$source" 1.0.0.0 "$output"
scripts/pkg/finish-linux-build.sh --profile "$app_profile" 1.0.0.0 "$output" "$work"
```

Set `UWPLB_PROFILE` in `config.env` or in the environment to omit `--profile`.
The flag takes precedence. Relative profile paths are resolved from the invoking
directory. Run JSON records the absolute `profile` path and its Git `profile_commit`.
The commit is null if Git cannot identify a HEAD. The `enabled_stages` array lists
the stages available for this profile and run mode. `--from` and `--only` accept
those names. Select the same profile when resuming kept work.

For packaging alone, keep the prepared `source/` tree and the profile's executable
and inputs under their configured paths. A managed profile uses the existing
managed and NativeAOT outputs. XBF embedding uses the collected `xbf/` files and,
for CI order generation, the `pri-items.txt` from the build.

## App build stages

- `app.managed` defaults to `true` and enables the toolkit's .NET build and
  NativeAOT publish. With `false`, omit `project` and set `app.executable` to
  the executable built by your own step or supplied with your source. The path
  supports environment expansion, for example
  `"${UWPLB_STATE_DIR}/native/myapp/MyApp.exe"`. Relative paths start at the
  copied source root. The runner stages it as `<output_name>.exe`.
- `app.xaml` defaults to the value of `app.managed`. It enables the toolkit's
  UWP XAML compiler and requires a managed build. A managed app with
  `app.xaml = false` uses the `managed-build` and `aot` stages.
- `pri.embed_xbf` defaults to the value of `app.xaml`. Set it to `false` to use
  the ordinary `pri` stage. A XAML profile in this mode packages and indexes the
  loose markup. A profile with no XAML indexes its `pri.entries` only.
  `--loose-xaml` is available for XAML profiles and produces the two loose-markup
  comparison variants.

Manifest processing, framework dependencies, and signing are available in each
mode. See [Hello.Xaml](../examples/hello-xaml/README.md) and
[Hello.Native](../examples/hello-native/README.md) for working profiles.

## TOML

```toml
project = "src/MyApp/MyApp.csproj"
output_name = "MyApp"
package_name = "MyApp_{version}_x64.msix"
frameworks = ["winui", "vclibs"]

[app]
managed = true
xaml = true

[manifest]
source = "Package.appxmanifest"
language = "en-US"

[msbuild]
SomeAppProperty = "true"

[settings]
UWPLB_MYAPP_JOBS = "4"

[environment]
MYAPP_NATIVE_DIR = "${UWPLB_STATE_DIR}/native/myapp"

[pri]
embed_xbf = true
entries = ["Assets", "Licenses", "myapp.dll"]
fallback_order = "ci-order.txt"

[pri.ci_roots]
"${UWPLB_RUN_SOURCE}" = 'D:\a\myapp\myapp'
"${UWPLB_NUGET_DIR}" = 'D:\a\myapp\myapp\.nuget\packages'
"${MYAPP_NATIVE_DIR}" = 'D:\a\myapp\myapp\.native'
```

- For a managed build, `project` is relative to the source root. The runner looks for its outputs under
  `obj/x64/Release/<tfm>/win-x64` and `bin/x64/Release/<tfm>/win-x64` beside the project.
  `output_name` is the executable stem and, for managed builds, the stem of the
  runtimeconfig and deps files as well.
  The runner replaces `{version}` in `package_name` with the build version.
- `frameworks` optionally selects WinUI 2.8 and VCLibs. The runner restores the
  selected frameworks, adds their manifest dependencies in the listed order and
  includes their packages in `Dependencies/x64`.
- `manifest.source` is required. `manifest.base` can be `source` for the copied
  source root or `obj` for the managed build's intermediate output above. Managed
  builds default to `obj`, and other builds default to `source`. The
  runner sets the version, x64 architecture, first application's executable, and,
  with `language`, the first resource's language. An optional
  `required_restricted_capabilities` array checks names in the restricted-capability namespace.
- `msbuild` maps property names to strings for the app's build and publish.
  Use `[pri.msbuild]` to override individual properties when collecting PRI items.
- `settings` declares string defaults for profile-specific `UWPLB_*` variables.
  Configuration and environment values take precedence over defaults. All resolved
  `UWPLB_*` settings appear in the run record. `environment` adds app variables for
  the worker stages. Both tables allow `$VAR` and `${VAR}` expansion.
- `pri.entries` lists paths relative to the package layout for indexing. With
  `ci_roots` and XBF embedding enabled, the runner collects MSBuild's layout items and maps build paths to
  Windows CI roots before sorting. The local root keys are expanded from the
  worker environment. If order generation fails, `fallback_order` selects a
  file relative to the profile and the runner prints a warning. Without
  `ci_roots`, the PRI tool uses its default order. `PRI_ORDER` can supply the
  full order directly.

## Hooks and native steps

The runner loads `profile.py` when it needs a hook. Optional `restore(work)` and
`layout(work)` run before compilation and after the common payload is copied,
respectively. Layout hooks copy additional app files into `work.layout` before
the runner writes the manifest and indexes the package. The context provides
`work.root`, `work.source`, `work.state`, `work.layout`, `work.version`,
`work.profile.directory`, and `work.output_dir("obj")` or `work.output_dir("bin")`.
A hook raises an exception to fail its stage. `work.restore_framework(id, version, sha256, directory, *members)`
downloads a pinned NuGet package and extracts selected members into a work subdirectory.

Use `[[build_steps]]` to add named stages between restore and compilation.
Use `[[finish_steps]]` to add named hooks before layout, including when packaging
existing work. Both lists run in declaration order. A hook stage sets `name` and
`hook`, the function in `profile.py` to call with the same work context. Each step's
optional `needs` lists earlier stage names, `timeout` sets its time limit in
seconds (default 300), and `memory` (e.g. `"4G"`) its expected peak memory, which
sends it through `UWPLB_STAGE_LAUNCHER` when that is set. Profile stages are available to `--only` and `--from`.

```toml
[[build_steps]]
name = "myapp-native"
script = "build-native.sh"
output = "native/myapp"
source_inputs = ["native", "scripts/native-tool.json"]
profile_inputs = ["native-config.ini"]
toolkit_inputs = ["native/bin"]
settings = ["UWPLB_MYAPP_COMPILER"]
needs = ["restore"]
timeout = 1800
memory = "4G"
```

A cached native build step has an executable `script` relative to the profile
instead of a `hook`. Its current directory is the copied source. It writes its
artifacts into `UWPLB_RUN_NATIVE_OUTPUT`, the declared `output` directory under
`UWPLB_STATE_DIR`. The runner replaces that directory on each build or cache hit.
Scripts can use the toolkit via `UWPLB_REPO`, for example to source
`scripts/lib/common.sh` or use the cross-compiler wrappers in `scripts/native/bin/`.

The cache keys include the script, declared source, profile and toolkit input paths
(relative to their respective roots), the values of listed environment settings,
and the keys of cached prerequisites. Directory inputs are recursive and skip
`target` directories. The cross-compile image ID, xwin's `DONE` marker, Rust and
Cargo versions, Rust sysroot, physical Cargo registry path, and source and state
paths are also included. Cache entries live in `UWPLB_STATE_DIR/cache/<name>/<key>`.
The runner keeps the eight most recently used entries per stage. `--rebuild` bypasses
reuse and refreshes the selected native steps.
