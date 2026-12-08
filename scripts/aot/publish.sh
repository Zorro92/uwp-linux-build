#!/usr/bin/env bash
# publish.sh <logname> [extra MSBuild arguments]
#
# NativeAOT `dotnet publish` of the profile project for win-x64. ILC runs on Linux; the native link runs through
# ./lld-link (lld-link in the xwin podman image against the xwin sysroot).
set -euo pipefail
here=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd -P)
# shellcheck source=SCRIPTDIR/../lib/common.sh
source "$here/../lib/common.sh"
load_config
dotnet_env
log=$1
shift
cd "${UWPLB_RUN_SOURCE:?set UWPLB_RUN_SOURCE to the source tree (build-all.sh does)}"
mkdir -p -- "$UWPLB_LOG_DIR" "$UWPLB_STATE_DIR/dotnet-home"
export UWPLB_MUXC_STACK=1 NUGET_PACKAGES=$UWPLB_NUGET_DIR DOTNET_CLI_HOME=$UWPLB_STATE_DIR/dotnet-home
exec timeout -s KILL 900 dotnet publish "${UWPLB_RUN_PROJECT:?select an app profile}" --nologo -v:n \
  --disable-build-servers -nodeReuse:false -p:UseSharedCompilation=false -r win-x64 -c Release \
  -p:EnableWindowsTargeting=true -p:Platform=x64 -p:CsWinRTGenerateProjection=false \
  -p:NuGetLockFilePath="${UWPLB_RUN_LOCK_FILE:-$UWPLB_RUN_SOURCE/packages.lock.json}" -p:RestoreLockedMode=false \
  -p:TreatWarningsAsErrors=false -p:AppxGeneratePriEnabled=false \
  -p:DisableUnsupportedError=true -p:IlcUseEnvironmentalTools=true -p:CppLinker="$here/lld-link" \
  -p:PublishReadyToRun=false -p:NativeDebugSymbols=false -p:CopyOutputSymbolsToPublishDirectory=false \
  "$@" > "$UWPLB_LOG_DIR/$log.log" 2>&1
