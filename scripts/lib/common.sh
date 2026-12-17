# shellcheck shell=bash
# common.sh: shared setup for the build scripts. Source it; don't run it.
#
# Loads the configuration (config.env in the repo root, or the file named by UWPLB_CONFIG; variables
# already set in the environment win), fills in the documented defaults (config.example.env) and
# exports everything the stages read. Also provides stage(), need_file(), need_dir() and need_cmd().

UWPLB_REPO=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/../.." && pwd -P)
export UWPLB_REPO

load_config() {
  local config=${UWPLB_CONFIG:-$UWPLB_REPO/config.env} line name
  if [[ -f $config ]]; then
    # Keep values given in the environment: remember them, source the file, then restore them.
    local -A keep=()
    while IFS= read -r line; do
      [[ $line =~ ^[[:space:]]*(export[[:space:]]+)?([A-Za-z_][A-Za-z0-9_]*)= ]] || continue
      name=${BASH_REMATCH[2]}
      if [[ -n ${!name+set} ]]; then keep[$name]=${!name}; fi
    done < "$config"
    # shellcheck disable=SC1090
    source "$config"
    for name in "${!keep[@]}"; do printf -v "$name" '%s' "${keep[$name]}"; done
  elif [[ -n ${UWPLB_CONFIG:-} ]]; then
    echo "Config file $config does not exist" >&2
    return 1
  fi

  # Defaults: keep in sync with config.example.env.
  : "${UWPLB_HOME:=${XDG_CACHE_HOME:-$HOME/.cache}/uwp-linux-build}"
  : "${UWPLB_TOOLS_DIR:=$UWPLB_HOME/tools}"
  : "${UWPLB_STATE_DIR:=$UWPLB_HOME/state}"
  : "${UWPLB_WORK_DIR:=$UWPLB_HOME/work}"
  : "${UWPLB_LOG_DIR:=$UWPLB_HOME/logs}"
  : "${UWPLB_KITS_DIR:=$UWPLB_HOME/kits}"
  : "${UWPLB_VS_DIR:=$UWPLB_HOME/vs}"
  : "${UWPLB_NUGET_DIR:=$UWPLB_HOME/nuget}"
  : "${UWPLB_XWIN_SYSROOT:=$UWPLB_HOME/xwin}"
  : "${UWPLB_XWIN_IMAGE:=localhost/uwplb-xwin:latest}"
  : "${UWPLB_CROSS:=podman}"
  : "${UWPLB_LLVM_DIR:=$UWPLB_HOME/llvm}"
  : "${UWPLB_LLVM_VERSION:=}"
  : "${UWPLB_CARGO_REGISTRY:=${CARGO_HOME:-$HOME/.cargo}/registry}"
  : "${UWPLB_SIGN_PFX:=$UWPLB_HOME/test-cert/test.pfx}"
  : "${UWPLB_SIGN_PEM:=${UWPLB_SIGN_PFX%.pfx}.pem}"
  : "${UWPLB_SIGN_CER:=${UWPLB_SIGN_PFX%.pfx}.cer}"
  : "${UWPLB_REQUIRE_MOUNT:=}"
  : "${UWPLB_DOTNET_LD_LIBRARY_PATH:=}"
  : "${UWPLB_STAGE_LAUNCHER:=}"
  : "${UWPLB_STAGE_LAUNCHER_SLICE:=}"

  # Tools built by scripts/setup/build-tools.sh (each can be overridden on its own).
  : "${UWPLB_MUXC_DIR:=$UWPLB_TOOLS_DIR/muxc}"
  : "${UWPLB_XBFKIT_DIR:=$UWPLB_TOOLS_DIR/XbfKit}"
  : "${UWPLB_PRI:=$UWPLB_TOOLS_DIR/pri-rs/target/release/pri}"
  : "${UWPLB_MAKEMSIX:=$UWPLB_TOOLS_DIR/msix-build/bin/makemsix}"
  : "${UWPLB_OSSLSIGNCODE:=$UWPLB_TOOLS_DIR/osslsigncode-build/osslsigncode}"

  # Persistent per-machine state the stages reuse between builds.
  UWPLB_MUXC_TASK_DIR=$UWPLB_STATE_DIR/xbf/muxc-task

  export UWPLB_HOME UWPLB_TOOLS_DIR UWPLB_STATE_DIR UWPLB_WORK_DIR UWPLB_LOG_DIR UWPLB_KITS_DIR UWPLB_VS_DIR \
    UWPLB_NUGET_DIR UWPLB_XWIN_SYSROOT UWPLB_XWIN_IMAGE UWPLB_CARGO_REGISTRY UWPLB_SIGN_PFX UWPLB_SIGN_PEM \
    UWPLB_SIGN_CER UWPLB_REQUIRE_MOUNT UWPLB_MUXC_DIR UWPLB_XBFKIT_DIR UWPLB_PRI UWPLB_MAKEMSIX \
    UWPLB_OSSLSIGNCODE UWPLB_MUXC_TASK_DIR UWPLB_DOTNET_LD_LIBRARY_PATH UWPLB_STAGE_LAUNCHER \
    UWPLB_STAGE_LAUNCHER_SLICE UWPLB_CROSS UWPLB_LLVM_DIR UWPLB_LLVM_VERSION
}

# offline CMD...: runs a host tool in a new, empty network namespace as the same user (no root), the
# host counterpart of the containers' --network=none.
offline() {
  unshare --net --map-current-user -- "$@"
}

# dotnet_env: environment for dotnet. UWPLB_DOTNET_LD_LIBRARY_PATH (a folder with OpenSSL 3's
# libssl.so.3/libcrypto.so.3) goes first in LD_LIBRARY_PATH, for hosts where dotnet otherwise stops
# with "No usable version of libssl was found".
dotnet_env() {
  if [[ -n ${UWPLB_DOTNET_LD_LIBRARY_PATH:-} ]]; then
    export LD_LIBRARY_PATH=$UWPLB_DOTNET_LD_LIBRARY_PATH${LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH}
  fi
}

# check_mount: when UWPLB_REQUIRE_MOUNT names a path (e.g. /dev/disk/by-label/<label> of an external
# drive), stop unless it exists, so nothing is written into an empty mount point.
check_mount() {
  if [[ -n ${UWPLB_REQUIRE_MOUNT:-} && ! -e $UWPLB_REQUIRE_MOUNT ]]; then
    echo "Required device $UWPLB_REQUIRE_MOUNT is missing (UWPLB_REQUIRE_MOUNT)" >&2
    return 1
  fi
}

need_file() {
  local what=$1 path=$2
  [[ -f $path ]] || { echo "Missing $what: $path" >&2; return 1; }
}
need_dir() {
  local what=$1 path=$2
  [[ -d $path ]] || { echo "Missing $what: $path" >&2; return 1; }
}
need_cmd() {
  local cmd
  for cmd in "$@"; do
    command -v "$cmd" > /dev/null || { echo "Missing command: $cmd" >&2; return 1; }
  done
}

# stage <name> <command...>: runs the command with its output in "$STAGE_LOG_PREFIX-<name>.log" and
# appends "<name> <seconds> s exit <status>" to "$STAGE_LOG_PREFIX-timings.tsv" (and stdout).
stage() {
  local name=$1 start=$SECONDS status=0
  shift
  set +e
  (set -e; "$@") > "$STAGE_LOG_PREFIX-$name.log" 2>&1
  status=$?
  set -e
  printf '%s\t%s s\texit %s\n' "$name" "$((SECONDS - start))" "$status" | tee -a "$STAGE_LOG_PREFIX-timings.tsv"
  if [[ $status != 0 ]]; then
    echo "Stage $name failed; see $STAGE_LOG_PREFIX-$name.log" >&2
  fi
  return "$status"
}
