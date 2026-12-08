# Setup: tools, SDK, and test certificate

**Scripts:** `scripts/setup/build-tools.sh`, `scripts/setup/prepare-sdk.sh`,
`scripts/setup/make-test-cert.sh`

**`build-tools.sh`** fetches each upstream tool at the base commit in
[patches/README.md](../../patches/README.md), applies the patches, and builds into
`$UWPLB_TOOLS_DIR`:

- `muxc/`: microsoft-ui-xaml, blob-less sparse clone (`src/XamlCompiler`, `eng`).
  `linux-bootstrap.diff` stays uncommitted (`git apply --binary`); branch `main` = UWP retarget,
  branch `xbfkit` = + in-process XBF. The task itself is compiled during builds (`xbf-task` stage).
- `XbfKit/`, `pri-rs/` (built, `target/release/pri`), `msix-packaging/` +
  `msix-build/bin/makemsix`, `osslsigncode/` + `osslsigncode-build/osslsigncode`.

Gotchas:

- A finished tool has `.uwplb-built` in its folder and is skipped next time; a folder without it
  stops the script (delete it to rebuild).
- `makemsix`: the option is `USE_VALIDATION_PARSER` (the upstream README says `..._PARSE`);
  `SKIP_BUNDLES=ON` avoids the ICU dependency. CMake comes from `uv tool run --from cmake==4.5.1`;
  the host compiler (not the repo's clang toolchain file) is used.
- `git am` commits use a neutral identity.

**`prepare-sdk.sh <kits-dir> <vs-dir>/MSBuild`** (idempotent, required for XAML profiles) makes a
plain SDK/VS extraction usable:

- Leaves the SDK as extracted. The XAML compiler task is swapped in by `hook/hook.props`: it
  registers `CompileXaml` and `AddDefaultXamlLinkMetadata` by their short names from
  `$(UwpLbMuxcTaskAssembly)`; the SDK registers them namespace-qualified, and MSBuild prefers the
  exact-name registration (a `-v:diag` log shows
  `Using "CompileXaml" task from assembly ".../UwpLb.Uwp.Xaml.Markup.Compiler.dll"`).
- Stops with an error if `bin/*/XamlCompiler/Microsoft.Windows.UI.Xaml.Common.targets` was patched
  by an older setup, and warns about leftover files from older setups that are no longer needed.
- Adds lowercase-extension symlinks in `Microsoft/WindowsXaml/v18.0/8.21` (`X.targets -> X.Targets`,
  `X.props -> X.Props`): the targets import each other with the other spelling.

**`make-test-cert.sh 'CN=Example' <new-directory>`** creates a throwaway 30-day self-signed
code-signing certificate (`test.pfx`, `test.pem`, `test.cer`) in a new directory with `umask 077`.
The `CN=` subject must match the manifest's `Identity Publisher`. Keep the `.pfx` private.
