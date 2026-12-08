#!/usr/bin/env bash
set -euo pipefail

toolkit=${UWPLB_REPO:?run through the toolkit}
out=${UWPLB_RUN_NATIVE_OUTPUT:?run as a toolkit native step}
obj=${TMPDIR:?}/hello-native.obj
mkdir -p -- "$out"
"$toolkit/scripts/native/bin/clang-cl" /nologo /c /O2 /GS- /Zl \
  /clang:--target=x86_64-pc-windows-msvc "/Fo$obj" hello.c
"$toolkit/scripts/native/bin/lld-link" /nologo /nodefaultlib /machine:x64 \
  /subsystem:windows /entry:hello_start "/out:$out/Hello.Native.exe" "$obj" kernel32.lib
