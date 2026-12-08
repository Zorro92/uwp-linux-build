#!/usr/bin/env bash
# build-task.sh: builds XbfKit and the patched XAML compiler task (with XbfKit's in-process XBF writer)
# into $UWPLB_MUXC_TASK_DIR. It compiles a temporary copy of muxc's Linux.csproj (net10.0, own obj dir
# under the state dir, plus muxc-xbfkit.targets); the two XBF sources come from the muxc checkout's
# "xbfkit" branch (scripts/setup/build-tools.sh creates it), so the checkout itself stays on "main".
set -euo pipefail
here=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd -P)
# shellcheck source=SCRIPTDIR/../lib/common.sh
source "$here/../lib/common.sh"
load_config
dotnet_env
M=$UWPLB_MUXC_DIR/src/XamlCompiler
X=$UWPLB_STATE_DIR/xbf
need_file 'muxc Linux.csproj (UWPLB_MUXC_DIR; run scripts/setup/build-tools.sh)' "$M/Linux.csproj"
need_file 'XbfKit project (UWPLB_XBFKIT_DIR)' "$UWPLB_XBFKIT_DIR/XbfKit/XbfKit.csproj"
export NUGET_PACKAGES=$UWPLB_NUGET_DIR
mkdir -p -- "$X" "$UWPLB_LOG_DIR"
timeout -s KILL 600 dotnet build "$UWPLB_XBFKIT_DIR/XbfKit/XbfKit.csproj" -nodeReuse:false -p:UseSharedCompilation=false \
  --nologo -v:q -clp:ErrorsOnly -c Release > "$UWPLB_LOG_DIR/build-xbfkit.log" 2>&1 ||
  { cat "$UWPLB_LOG_DIR/build-xbfkit.log"; exit 1; }
srcs=$X/obj-muxc/xbfkit-src
mkdir -p -- "$srcs"
for f in XbfGenerator.cs ManagedXbfWriter.cs; do
  git -C "$UWPLB_MUXC_DIR" show "xbfkit:src/XamlCompiler/BuildTasks/Microsoft/Xaml/XBF/$f" > "$srcs/$f"
done
proj=$M/Linux.XbfKit.tmp.csproj
trap 'rm -f -- "$proj"' EXIT
sed -e "s|<Project Sdk=\"Microsoft.NET.Sdk\">|<Project><PropertyGroup><BaseIntermediateOutputPath>$X/obj-muxc/</BaseIntermediateOutputPath></PropertyGroup><Import Project=\"Sdk.props\" Sdk=\"Microsoft.NET.Sdk\" />|" \
  -e "s|<TargetFrameworks>net8.0</TargetFrameworks>|<TargetFrameworks>net10.0</TargetFrameworks>|" \
  -e "s|^</Project>|<Import Project=\"$here/muxc-xbfkit.targets\" /><Import Project=\"Sdk.targets\" Sdk=\"Microsoft.NET.Sdk\" /></Project>|" \
  "$M/Linux.csproj" > "$proj"
timeout -s KILL 900 dotnet build "$proj" -nodeReuse:false -p:UseSharedCompilation=false --nologo -v:q -c Release \
  -p:SignAssembly=false -p:CopyLocalLockFileAssemblies=true \
  -p:XbfKitMuxcSources="$srcs" -p:XbfKitAssembly="$UWPLB_XBFKIT_DIR/XbfKit/bin/Release/net10.0/XbfKit.dll" \
  -o "$UWPLB_MUXC_TASK_DIR" > "$UWPLB_LOG_DIR/build-muxc-task.log" 2>&1 ||
  { rg -n 'error' "$UWPLB_LOG_DIR/build-muxc-task.log" | sort -u | head -30; exit 1; }
# MSBuild supplies these at run time; a private copy would clash with the host's.
cd "$UWPLB_MUXC_TASK_DIR"
rm -f Microsoft.Build.dll Microsoft.Build.Framework.dll Microsoft.Build.Utilities.Core.dll System.Collections.Immutable.dll \
  System.Runtime.InteropServices.RuntimeInformation.dll System.Runtime.Serialization.Primitives.dll System.Threading.dll \
  System.Threading.Thread.dll System.Text.Encoding.CodePages.dll
echo "task built: $UWPLB_MUXC_TASK_DIR"
