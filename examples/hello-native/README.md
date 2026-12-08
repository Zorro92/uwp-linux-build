# Hello.Native

A packaging example that builds a small x64 Windows-subsystem executable from
C using the toolkit's xwin wrappers. Its profile builds the executable in a
cached step, stages the logos, and generates a PRI from those assets. The
executable exits immediately. This example has not been tested on a console.

With the toolkit configured, run from the repository root.

```sh
scratch=$(mktemp -d)
scripts/setup/make-test-cert.sh 'CN=uwp-linux-build example' "$scratch/cert"
UWPLB_SIGN_PFX="$scratch/cert/test.pfx" \
UWPLB_SIGN_PEM="$scratch/cert/test.pem" \
UWPLB_SIGN_CER="$scratch/cert/test.cer" \
scripts/build-all.sh --profile examples/hello-native/profile \
  examples/hello-native 1.2.3.4 "$scratch/package"
```

The build writes `Hello.Native_1.2.3.4_x64.msix` and the public signing certificate
to the package directory. The private signing material stays in `$scratch/cert`.
