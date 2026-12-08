# Xbox deployment notes (tested on a retail console in Dev Mode, 2026-12-03/04)

## What the console accepts

- **No code-integrity catalog needed.** Microsoft's Linux `makemsix` does not write
  `AppxMetadata/CodeIntegrity.cat`. Packages without it install and launch on Dev Mode consoles.
  Both the reference C# XAML + NativeAOT app and a Rust app without XAML, packed with `makemsix` and
  signed with `osslsigncode` on Linux, install and run without it.
- **Self-signed test certificate.** A self-signed code-signing certificate whose subject matches the
  manifest's `Identity Publisher` works when its public `.cer` is uploaded with the package (Device
  Portal trusts it). Signed with `osslsigncode`, no timestamp. Generate one with
  `scripts/setup/make-test-cert.sh 'CN=...' <new-dir>` or the `openssl` commands in
  [findings/packaging-signing.md](findings/packaging-signing.md). Keep the private key out of git.
- **Dependencies:** selected x64 framework packages (such as `Microsoft.UI.Xaml.2.8` and
  `Microsoft.VCLibs.x64.14.00`) go next to the package under `Dependencies/x64/`.

## Versions and upgrades

- Install over an existing app as an upgrade: pick a version **just above** the installed one (for
  example, bumping the fourth component by 1). Avoid jumping far ahead if a CI pipeline still needs
  to install newer builds over it.
- Avoid uninstalling an app just to test a new package if you want to preserve its local data and
  sign-in state; bump the version instead.
- After testing an older-commit build, reinstall the current release at a bumped version.

## Tested configurations

Tested on a retail Xbox in Dev Mode using the reference C# XAML + NativeAOT app (44 XAML files, two
Rust DLLs):

| Build | Result |
|---|---|
| Windows CI payload, repacked and signed on Linux | installs, launches |
| Linux-built NativeAOT `.exe` + CI PRI and DLLs | launches |
| + Linux-built native Rust DLLs (clang-cl + xwin) | launches, native rendering and font tests pass |
| 100% Linux build, loose XAML, pri-rs PRI | UI, themes, and fonts render; 195 ms launch-to-route (CI 176 ms, one sample) |
| 100% Linux build, embedded XBF (.NET 10) | renders like CI; 176 ms launch-to-route = CI |
| 100% Linux build, embedded XBF (.NET 11 upgrade over .NET 10 CI) | renders like CI; 176 ms launch-to-first-page = CI |

Separately, a Rust app without XAML, packed with `makemsix` and signed with `osslsigncode` on Linux,
installed and ran on the same console (2026-12-04).

Not yet tested on a console: managed-without-XAML profiles (`app.xaml = false`) and
[examples/hello-native](../examples/hello-native/README.md).

## Testing on a shared console

If several people or projects share one console, agree on who installs what and when, and announce
each test install. Follow an older-commit test build by reinstalling the current release at a bumped
version.

## Store submissions

This toolkit builds development packages for sideloading. The Microsoft Store signs every MSIX
submitted through Partner Center itself, so the test certificate above plays no part there. A Store
submission needs the identity (`Name` and `CN=…` `Publisher`) that Partner Center reserves for the
app, preferably an `.msixupload` (package plus symbols), and Native AOT for managed apps. The
Windows App Certification Kit runs only on Windows. Building a Store package on Linux is an open
question ([open-questions.md](open-questions.md)).
