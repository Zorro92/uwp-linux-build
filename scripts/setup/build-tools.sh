#!/usr/bin/env bash
# build-tools.sh [--jobs N]
#
# Fetches the upstream tools at the base commits in patches/README.md, applies this repo's patches and
# builds them into $UWPLB_TOOLS_DIR (from config.env):
#
#   muxc/                 microsoft-ui-xaml, sparse (src/XamlCompiler, eng), branches main (UWP retarget)
#                         and xbfkit (+ in-process XBF); scripts/xbf/build-task.sh compiles the task
#   XbfKit/               XbfKit + GenXbf patches (compiled by scripts/xbf/build-task.sh)
#   pri-rs/               pri-rs + patches, built: pri-rs/target/release/pri
#   msix-packaging/       Microsoft MSIX SDK source; msix-build/bin/makemsix
#   osslsigncode/         osslsigncode source; osslsigncode-build/osslsigncode
#
# A tool whose folder already holds a finished build (marker file .uwplb-built) is skipped; delete the
# folder to rebuild it. Needs git, dotnet, cargo, uv (for CMake), a C/C++ compiler, make, and the
# OpenSSL and libcurl development headers. The extracted Windows SDK/VS files, the NuGet cache, the
# xwin sysroot and the podman image are not built here; config.env points at them.
set -euo pipefail
here=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd -P)
# shellcheck source=SCRIPTDIR/../lib/common.sh
source "$here/../lib/common.sh"
load_config
check_mount
patches=$UWPLB_REPO/patches
jobs=$(nproc)
if [[ ${1:-} == --jobs ]]; then jobs=$2; shift 2; fi
[[ $# == 0 ]] || { echo "Usage: $0 [--jobs N]" >&2; exit 2; }

MUXC_BASE=d95334333f76de860636e50816f389eee138b400
XBFKIT_BASE=7502f1e045d50c82577d73e63f9a633052274656
PRI_RS_BASE=eea5e17c69496443b7e8f3f9206da0b48f96d556
MSIX_BASE=25a65f5c1690930813bcc10cdf1d59fa865f2bb1
OSSLSIGNCODE_BASE=0df442e75c8330756682f06373b218f6312d598d
CMAKE_VERSION=4.5.1

need_cmd git dotnet cargo uv make cc c++
T=$UWPLB_TOOLS_DIR
mkdir -p -- "$T" "$UWPLB_LOG_DIR"
log=$UWPLB_LOG_DIR/build-tools.log
: > "$log"
echo "Building tools into $T (log: $log)"

# Commits made by `git am` get a fixed, neutral identity.
git_am() {
  local dir=$1
  shift
  git -C "$dir" -c user.name=uwp-linux-build -c user.email=uwp-linux-build@localhost.invalid \
    -c commit.gpgsign=false am --quiet --committer-date-is-author-date "$@"
}
# fetch_commit <dir> <url> <commit>: a fresh repo in <dir> at <commit> (depth 1).
fetch_commit() {
  local dir=$1 url=$2 commit=$3
  git init --quiet -- "$dir"
  git -C "$dir" remote add origin "$url"
  git -C "$dir" fetch --quiet --depth 1 origin "$commit"
  git -C "$dir" checkout --quiet -B main FETCH_HEAD
}
# begin <name>: 0 when the tool must be built; refuses a half-built folder.
begin() {
  local dir=$T/$1
  if [[ -e $dir/.uwplb-built ]]; then
    echo "$1: already built (delete $dir to rebuild)"
    return 1
  fi
  if [[ -e $dir ]]; then
    echo "$1: $dir exists without a finished build; delete it and run again" >&2
    exit 1
  fi
  echo "$1: building"
}
done_tool() { date -u +%FT%TZ > "$T/$1/.uwplb-built"; }
cmake() { uv tool run --quiet --from "cmake==$CMAKE_VERSION" cmake "$@"; }

if begin muxc; then
  m=$T/muxc
  git clone --quiet --filter=blob:none --no-checkout https://github.com/microsoft/microsoft-ui-xaml "$m"
  git -C "$m" sparse-checkout set --cone src/XamlCompiler eng
  git -C "$m" fetch --quiet --filter=blob:none origin "$MUXC_BASE"
  git -C "$m" checkout --quiet -B main "$MUXC_BASE"
  # Linux bootstrap (project file, case-fix symlinks, version props) stays uncommitted, as upstream
  # files the patches never touch. (The diff copies an upstream project file with trailing whitespace.)
  git -C "$m" apply --binary --whitespace=nowarn "$patches/muxc/linux-bootstrap.diff"
  git_am "$m" "$patches"/muxc/main/*.patch
  git -C "$m" checkout --quiet -b xbfkit
  git_am "$m" "$patches"/muxc/xbfkit/*.patch
  git -C "$m" checkout --quiet main
  done_tool muxc
fi

if begin XbfKit; then
  fetch_commit "$T/XbfKit" https://github.com/0x5bfa/XbfKit "$XBFKIT_BASE"
  git_am "$T/XbfKit" "$patches"/xbfkit/*.patch
  done_tool XbfKit
fi

if begin pri-rs; then
  fetch_commit "$T/pri-rs" https://github.com/iSimonWeb/pri-rs "$PRI_RS_BASE"
  git_am "$T/pri-rs" "$patches"/pri-rs/*.patch
  (cd -- "$T/pri-rs" && CARGO_TARGET_DIR=$T/pri-rs/target cargo build --release --locked) >> "$log" 2>&1 ||
    { echo "pri-rs build failed; see $log" >&2; exit 1; }
  test -x "$T/pri-rs/target/release/pri"
  done_tool pri-rs
fi

if begin msix-packaging; then
  fetch_commit "$T/msix-packaging" https://github.com/microsoft/msix-packaging "$MSIX_BASE"
  rm -rf -- "${T:?}/msix-build"
  # Settings from the experiment (docs/findings/packaging-signing.md): the README's USE_VALIDATION_PARSE
  # is spelled USE_VALIDATION_PARSER here; bundles need ICU and aren't used.
  {
    cmake -S "$T/msix-packaging" -B "$T/msix-build" -G 'Unix Makefiles' -DLINUX=ON -DMSIX_PACK=ON \
      -DUSE_VALIDATION_PARSER=ON -DSKIP_BUNDLES=ON -DMSIX_TESTS=OFF -DMSIX_SAMPLES=OFF -DCMAKE_BUILD_TYPE=Release
    make -C "$T/msix-build" -j "$jobs"
  } >> "$log" 2>&1 || { echo "makemsix build failed; see $log" >&2; exit 1; }
  test -x "$T/msix-build/bin/makemsix"
  done_tool msix-packaging
fi

if begin osslsigncode; then
  fetch_commit "$T/osslsigncode" https://github.com/mtrojnar/osslsigncode "$OSSLSIGNCODE_BASE"
  rm -rf -- "${T:?}/osslsigncode-build"
  {
    cmake -S "$T/osslsigncode" -B "$T/osslsigncode-build" -G 'Unix Makefiles' -DCMAKE_BUILD_TYPE=Release
    make -C "$T/osslsigncode-build" -j "$jobs"
  } >> "$log" 2>&1 || { echo "osslsigncode build failed; see $log" >&2; exit 1; }
  "$T/osslsigncode-build/osslsigncode" --version >> "$log" 2>&1
  done_tool osslsigncode
fi

cat << EOF
Tools ready in $T:
  UWPLB_MUXC_DIR=$T/muxc
  UWPLB_XBFKIT_DIR=$T/XbfKit
  UWPLB_PRI=$T/pri-rs/target/release/pri
  UWPLB_MAKEMSIX=$T/msix-build/bin/makemsix
  UWPLB_OSSLSIGNCODE=$T/osslsigncode-build/osslsigncode
EOF
