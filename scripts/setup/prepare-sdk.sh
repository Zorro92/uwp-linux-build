#!/usr/bin/env bash
# prepare-sdk.sh <kits-dir> <vs-msbuild-dir>
#
# Makes a plain extraction of the Windows SDK and the Visual Studio UWP XAML build files usable on
# Linux. Safe to run again. Microsoft's files stay as extracted; this only adds links next to them.
#
# - <vs-msbuild-dir>/Microsoft/WindowsXaml/v18.0/8.21/: lowercase-extension symlinks
#   (X.targets -> X.Targets, X.props -> X.Props), because the targets import each other with the other
#   spelling and Linux file names are case-sensitive.
# - <kits-dir>: only checked. The XAML compiler task is swapped in by hook/hook.props (UsingTask), not
#   by editing the SDK's targets; an extraction whose bin/*/XamlCompiler/Microsoft.Windows.UI.Xaml.Common.targets
#   was patched by an older version of this repo is reported, and the script stops.
#
# <kits-dir> is what UWPLB_KITS_DIR points at; <vs-msbuild-dir> is $UWPLB_VS_DIR/MSBuild.
set -euo pipefail
[[ $# == 2 ]] || { echo "Usage: $0 <kits-dir> <vs-msbuild-dir>" >&2; exit 2; }
kits=$(realpath -e -- "$1")
vs=$(realpath -e -- "$2")
name=Microsoft.Windows.UI.Xaml.Common.targets

shopt -s nullglob
targets=("$kits"/bin/*/XamlCompiler/"$name")
[[ ${#targets[@]} -gt 0 ]] || { echo "No bin/*/XamlCompiler/$name under $kits" >&2; exit 1; }
patched=0
for file in "${targets[@]}"; do
  # These literal prefixes are from an older setup and only used to detect its SDK modifications.
  legacy=Ba'le'
  if grep -q -e "${legacy}MuxcTaskAssembly" -e "${legacy}.XamlTaskWrap" "$file"; then
    echo "ERROR: $file contains an older setup's markers." >&2
    echo "ERROR: Restore Microsoft's original (e.g. from $name.orig next to it, or" >&2
    echo "ERROR: extract the SDK again); hook/hook.props now registers the XAML compiler task itself." >&2
    patched=1
  fi
  for extra in "${legacy}.XamlTaskWrap.dll" Tasks.orig.dll "$name.pre-muxc"; do
    if [[ -e $(dirname -- "$file")/$extra ]]; then
      echo "WARNING: leftover $(dirname -- "$file")/$extra from an older setup; the build doesn't use it." >&2
    fi
  done
done
[[ $patched == 0 ]] || exit 1
echo "SDK XAML targets untouched: ${#targets[@]} file(s) checked"

xaml=$vs/Microsoft/WindowsXaml/v18.0/8.21
[[ -d $xaml ]] || { echo "Missing $xaml" >&2; exit 1; }
links=0
for f in "$xaml"/*.Targets "$xaml"/*.Props; do
  base=$(basename -- "$f")
  case $base in
    *.Targets) lower=${base%.Targets}.targets ;;
    *) lower=${base%.Props}.props ;;
  esac
  if [[ -L $xaml/$lower && $(readlink -- "$xaml/$lower") == "$base" ]]; then
    continue
  fi
  [[ ! -e $xaml/$lower ]] || { echo "$xaml/$lower exists and is not a link to $base" >&2; exit 1; }
  ln -s -- "$base" "$xaml/$lower"
  links=$((links + 1))
done
echo "case-alias links: $links new in $xaml"
