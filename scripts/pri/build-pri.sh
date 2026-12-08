#!/usr/bin/env bash
# build-pri.sh <layout-dir> <xbf-dir> <out.pri>
#
# Writes resources.pri for the files under <layout-dir> (every file, as AsciiPath candidates,
# the way finish-linux-build.sh indexes its index folder) plus the files under <xbf-dir>
# embedded as data, named by their path inside it (Files/App.xbf, Files/Controls/X.xbf), as
# makepri's EmbedFiles indexer does for compiled XAML.
#
# With an empty or missing <xbf-dir>, it runs exactly today's plain command
# (`pri new <layout-dir> --index ''`), so the output is the plain-XAML PRI, byte for byte.
#
# Environment:
#   PRI            the pri binary (patched pri-rs; default: $UWPLB_PRI from the config)
#   PRI_NAME       the package Identity Name passed to `pri new --name` (default: none; pri-rs then uses its own default)
#   PRI_ORDER      optional file of file or item paths, one per line, in makepri's item
#                  order (e.g. CI's); items not listed follow sorted by path
#   PRI_DEFAULT_SCALE  the scale that scores best (default 200)
set -euo pipefail

if [[ $# -ne 3 ]]; then
  echo "usage: $0 <layout-dir> <xbf-dir> <out.pri>" >&2
  exit 2
fi
layout=$1
xbf=$2
out=$3
here=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd -P)
if [[ -z ${PRI:-} ]]; then
  # shellcheck source=SCRIPTDIR/../lib/common.sh
  source "$here/../lib/common.sh"
  load_config
  PRI=$UWPLB_PRI
fi
pri=$PRI

if [[ ! -x $pri ]]; then
  echo "$0: no pri binary at $pri (run scripts/setup/build-tools.sh, or set PRI)" >&2
  exit 1
fi
if [[ ! -d $layout ]]; then
  echo "$0: $layout is not a folder" >&2
  exit 1
fi

name_args=()
if [[ -n ${PRI_NAME:-} ]]; then
  name_args=(--name "$PRI_NAME")
fi

if [[ -d $xbf ]] && [[ -n $(find "$xbf" -type f -print -quit) ]]; then
  args=(--embed "$xbf" --default-scale "${PRI_DEFAULT_SCALE:-200}")
  if [[ -n ${PRI_ORDER:-} ]]; then
    args+=(--order "$PRI_ORDER")
  fi
  "$pri" new "$layout" --index '' "${name_args[@]}" "${args[@]}" --out "$out"
else
  "$pri" new "$layout" --index '' "${name_args[@]}" --out "$out"
fi
"$pri" roundtrip "$out"
