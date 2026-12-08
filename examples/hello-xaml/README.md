# Hello.Xaml

A .NET 11 UWP app with a single XAML page. The profile compiles its XAML to
XBF, publishes a NativeAOT executable, and embeds the XBF in `resources.pri`.

With the toolkit configured, run from the repository root.

```sh
scratch=$(mktemp -d)
scripts/setup/make-test-cert.sh 'CN=uwp-linux-build example' "$scratch/cert"
UWPLB_SIGN_PFX="$scratch/cert/test.pfx" \
UWPLB_SIGN_PEM="$scratch/cert/test.pem" \
UWPLB_SIGN_CER="$scratch/cert/test.cer" \
scripts/build-all.sh --profile examples/hello-xaml/profile \
  examples/hello-xaml 1.2.3.4 "$scratch/package"
```

The build writes `Hello.Xaml_1.2.3.4_x64.msix` and the public signing certificate
to the package directory. The private signing material stays in `$scratch/cert`.
