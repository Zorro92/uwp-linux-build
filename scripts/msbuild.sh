#!/usr/bin/env bash
# msbuild.sh <logname> [extra MSBuild arguments]
#
# Runs `dotnet build` of the profile project in $UWPLB_RUN_SOURCE with the Linux settings
# (Windows targeting, x64 Release, no build servers). Output goes to $UWPLB_LOG_DIR/<logname>.log.
set -euo pipefail
here=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd -P)
# shellcheck source=SCRIPTDIR/lib/common.sh
source "$here/lib/common.sh"
load_config
dotnet_env
log=$1
shift
cd "${UWPLB_RUN_SOURCE:?set UWPLB_RUN_SOURCE to the source tree (build-all.sh does)}"
mkdir -p -- "$UWPLB_LOG_DIR" "$UWPLB_STATE_DIR/dotnet-home"
export NUGET_PACKAGES=$UWPLB_NUGET_DIR DOTNET_CLI_HOME=$UWPLB_STATE_DIR/dotnet-home
exec timeout -s KILL 900 dotnet build "${UWPLB_RUN_PROJECT:?select an app profile}" --nologo -v:n \
  --disable-build-servers -nodeReuse:false -p:UseSharedCompilation=false \
  -p:EnableWindowsTargeting=true -p:Platform=x64 -p:Configuration=Release \
  -p:NuGetLockFilePath="${UWPLB_RUN_LOCK_FILE:-$UWPLB_RUN_SOURCE/packages.lock.json}" \
  -p:RestoreLockedMode=false -p:TreatWarningsAsErrors=false \
  "$@" > "$UWPLB_LOG_DIR/$log.log" 2>&1
