# Patches to upstream tools

Local changes to upstream tools, kept here so they survive without the original checkouts. Nothing here
has been sent upstream yet (see `docs/open-questions.md`).

| Tool | Upstream | Base commit | Files | Apply |
|---|---|---|---|---|
| XAML compiler | github.com/microsoft/microsoft-ui-xaml (MIT), sparse checkout of `src/XamlCompiler`, `--filter=blob:none` | `d95334333f76de860636e50816f389eee138b400` | `muxc/linux-bootstrap.diff` (uncommitted: Linux.csproj, Directory.Build.*, nuget.config, case-fix symlinks, `eng/winui-version.props`), then `muxc/main/*.patch` (UWP retarget), then `muxc/xbfkit/*.patch` (in-process XBF via XbfKit) | `git apply --binary muxc/linux-bootstrap.diff`, then `git am muxc/main/*.patch muxc/xbfkit/*.patch` |
| XbfKit | github.com/0x5bfa/XbfKit (MIT) | `7502f1e045d50c82577d73e63f9a633052274656` | `xbfkit/*.patch` (branch `genxbf-port`: GenXbf-compatible XBF 2.1 compiler with a metadata provider) | `git am xbfkit/*.patch` |
| pri-rs | github.com/iSimonWeb/pri-rs (MIT) | `eea5e17c69496443b7e8f3f9206da0b48f96d556` | `pri-rs/*.patch` (branch `embed-data`: `--index ''`, embedded data/compiled XAML, extract, compare) | `git am pri-rs/*.patch` |
| msix-packaging (makemsix) | github.com/microsoft/msix-packaging | `25a65f5c1690930813bcc10cdf1d59fa865f2bb1` | no source change; CMake settings only, see `docs/toolchain-setup.md` | — |
| osslsigncode | github.com/mtrojnar/osslsigncode | `0df442e75c8330756682f06373b218f6312d598d` | no source change | — |

Note: the case-fix entries in `linux-bootstrap.diff` are symlinks (`MS -> ms`, `ms/internal -> Internal`,
`utilities -> Utilities`, `targets -> Targets`), needed because the Windows sources mix case in paths.

## Licenses

The patches modify, and in places copy (e.g. the project file in `muxc/linux-bootstrap.diff`), code of
the upstream projects, which stays under their MIT licenses:

- microsoft-ui-xaml: Copyright (c) Microsoft Corporation.
- XbfKit: Copyright (c) 0x5BFA.
- pri-rs: Copyright (c) 2026 Simone Lazzari.

No copyright is claimed for the changes themselves; they are dedicated to the public domain under CC0
1.0 (`../LICENSE`). Upstream code they contain or modify remains under the licenses above.
