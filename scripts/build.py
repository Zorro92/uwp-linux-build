#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.11"
# dependencies = []
# ///
"""Build and package a UWP app in transient systemd user services."""

from __future__ import annotations

import argparse
from collections.abc import Callable
from dataclasses import dataclass, replace
from datetime import datetime, timezone
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import secrets
import shlex
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import xml.etree.ElementTree as ET
from xml.sax.saxutils import quoteattr
from zipfile import ZipFile

from package_layout import FRAMEWORKS, stage_payload, write_manifest
from profile_config import BuildError, Profile, relative_path

SCRIPTS = Path(__file__).resolve().parent
MANAGED = [
    "-p:EnableMsixTooling=false",
    "-p:AppxGeneratePriEnabled=false", "-p:CsWinRTGenerateProjection=false",
]


def run(*args, **kwargs):
    return subprocess.run(args, check=True, **kwargs)


def capture(*args, **kwargs) -> bytes:
    return run(*args, stdout=subprocess.PIPE, **kwargs).stdout


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def write_json(path: Path, data) -> None:
    with tempfile.NamedTemporaryFile(mode="w", dir=path.parent, delete=False) as stream:
        temp = Path(stream.name)
        try:
            json.dump(data, stream, indent=2)
            stream.write("\n")
            stream.close()
            temp.replace(path)
        finally:
            temp.unlink(missing_ok=True)


def inside(path: Path, root: Path) -> None:
    # Resolve intermediate symlinks and reject a symlink at the deletion boundary.
    resolved = path.resolve()
    if path.is_symlink() or resolved == root or not resolved.is_relative_to(root):
        raise BuildError(f"Path {path} is outside its expected directory {root}")


def remove_tree(path: Path, root: Path) -> None:
    inside(path, root)
    if path.exists():
        shutil.rmtree(path)


def copy_tree(source: Path, dest: Path) -> None:
    dest.mkdir(parents=True, exist_ok=True)
    run("cp", "-a", "--reflink=auto", "--", f"{source}/.", f"{dest}/")


def load_config() -> None:
    # Shell syntax and defaults remain owned by common.sh, including config.env expansions.
    data = capture("bash", "-euo", "pipefail", "-c",
                   'source "$1"; set -a; load_config >&2; check_mount; env -0',
                   "build.py", SCRIPTS / "lib/common.sh")
    env = dict(os.fsdecode(entry).split("=", 1) for entry in data.split(b"\0") if entry)
    os.environ.update(env)
    config = Path(env.get("UWPLB_CONFIG") or SCRIPTS.parent / "config.env")
    if config.is_file():
        os.environ["UWPLB_CONFIG"] = str(config.resolve())


def check_version(version: str) -> None:
    if (not re.fullmatch(r"(0|[1-9][0-9]{0,4})(\.(0|[1-9][0-9]{0,4})){3}", version)
            or max(map(int, version.split("."))) > 65535):
        raise BuildError("Expected four valid MSIX version components")


def check_output(output: Path, loose: bool) -> None:
    for path in [output, output.with_name(output.name + "-b")] if loose else [output]:
        if os.path.lexists(path):
            raise BuildError(f"Output {path} already exists")


def check_tools(finish_only: bool, profile: Profile) -> None:
    commands = ["uv", "openssl", "python3", "systemd-run", "systemctl", "systemd-cat"]
    if profile.frameworks:
        commands += ["curl"]
    if launcher := shlex.split(os.environ.get("UWPLB_STAGE_LAUNCHER", "")):
        commands.append(launcher[0])
    if "winui" in profile.frameworks:
        commands += ["unzip"]
    files = {
        "UWPLB_SIGN_PFX": "signing certificate",
        "UWPLB_PRI": "pri; run scripts/setup/build-tools.sh",
        "UWPLB_MAKEMSIX": "makemsix",
        "UWPLB_OSSLSIGNCODE": "osslsigncode",
    }
    managed = not finish_only and profile.managed
    native_steps = not finish_only and any("script" in step for step in profile.build_steps)
    directories = {}
    if managed:
        commands += ["dotnet"]
        if profile.xaml:
            directories.update(UWPLB_KITS_DIR="", UWPLB_VS_DIR="MSBuild")
        if profile.embed_xbf:
            commands += ["fd"]
    cross = (managed or native_steps) and os.environ["UWPLB_CROSS"]
    if cross not in (False, "host", "podman"):
        raise BuildError(f"UWPLB_CROSS must be host or podman, not {cross!r}")
    if cross:
        commands += ["podman"] if cross == "podman" else ["unshare"]
        directories["UWPLB_XWIN_SYSROOT"] = "crt"
    if native_steps:
        commands += ["cargo", "rustc"]
    for key, suffix in directories.items():
        path = Path(os.environ[key]) / suffix
        if not path.is_dir():
            raise BuildError(f"Missing directory ({key}): {path}")
    for command in commands:
        if not shutil.which(command):
            raise BuildError(f"Missing command: {command}")
    for key, name in files.items():
        path = Path(os.environ[key])
        if not path.is_file():
            raise BuildError(f"Missing {name} ({key}): {path}")
    if cross == "podman":
        image = os.environ["UWPLB_XWIN_IMAGE"]
        if subprocess.run(["podman", "image", "exists", image]).returncode:
            raise BuildError(f"Missing podman image {image} (UWPLB_XWIN_IMAGE)")
    elif cross == "host":
        check_host_llvm()


def check_host_llvm() -> None:
    """UWPLB_CROSS=host: the LLVM tools exist, their version is the pinned one, and unshare works."""
    pin = os.environ["UWPLB_LLVM_VERSION"]
    if not pin:
        raise BuildError("UWPLB_CROSS=host (the default) needs UWPLB_LLVM_VERSION (e.g. 23.1.8) in config.env, "
                         "or set UWPLB_CROSS=podman; see docs/toolchain-setup.md")
    tools = Path(os.environ["UWPLB_LLVM_DIR"]) / "bin"
    for name in ("clang-cl", "lld-link", "llvm-lib"):
        if not os.access(tools / name, os.X_OK):
            raise BuildError(f"Missing {tools / name} (UWPLB_LLVM_DIR)")
    version = capture(str(tools / "clang-cl"), "--version").decode().splitlines()[0]
    if not version.startswith(f"clang version {pin} ") and version != f"clang version {pin}":
        raise BuildError(f"{tools / 'clang-cl'} is {version!r}, but UWPLB_LLVM_VERSION is {pin}")
    if subprocess.run(["unshare", "--net", "--map-current-user", "--", "true"]).returncode:
        raise BuildError("unshare --net --map-current-user failed; UWPLB_CROSS=host needs user namespaces")


def cross_toolchain_id() -> bytes:
    """Identifies the cross tools for cache keys: the image ID, or the host LLVM's version and binaries."""
    if os.environ["UWPLB_CROSS"] == "podman":
        return capture("podman", "image", "inspect", "--format", "{{.Id}}",
                       os.environ["UWPLB_XWIN_IMAGE"]).rstrip(b"\n")
    tools = Path(os.environ["UWPLB_LLVM_DIR"]) / "bin"
    digest = hashlib.sha256(b"host-llvm\0" + capture(str(tools / "clang-cl"), "--version"))
    for name in ("clang-cl", "lld-link", "llvm-lib", "llvm-rc"):
        path = (tools / name).resolve()
        if path.is_file():
            digest.update(os.fsencode(name) + b"\0" + hashlib.sha256(path.read_bytes()).digest())
    return digest.hexdigest().encode()


def files_hash(root: Path, *paths: str) -> bytes:
    """Use the original GNU sha256sum stream format for existing cache entries."""
    existing = [path for path in paths if (root / path).exists()]
    if not existing:
        return b"none"
    names = capture("find", *existing, "-name", "target", "-prune", "-o", "-type", "f", "-print0",
                    cwd=root)
    ordered = b"".join(name + b"\0" for name in sorted(names.split(b"\0")[:-1]))
    sums = capture("xargs", "-0", "sha256sum", cwd=root, input=ordered)
    return hashlib.sha256(sums).hexdigest().encode()


def key_hash(*parts: bytes) -> bytes:
    return hashlib.sha256(b"\n".join(parts) + b"\n").hexdigest().encode()


def checksum(path: Path, digest: str) -> None:
    run("sha256sum", "--check", input=f"{digest}  {path}\n".encode())


def download(url: str, dest: Path) -> None:
    run("curl", "--fail", "--location", "--silent", "--show-error", "--retry", "2",
        "--max-time", "180", url, "-o", dest)


class Work:
    def __init__(self) -> None:
        self.profile = Profile(Path(os.environ["UWPLB_RUN_PROFILE"]))
        self.root = Path(os.environ["UWPLB_RUN_WORK"])
        self.source = Path(os.environ["UWPLB_RUN_SOURCE"])
        self.state = Path(os.environ["UWPLB_STATE_DIR"]).resolve()
        self.version = os.environ["UWPLB_RUN_VERSION"]
        self.output = Path(os.environ["UWPLB_RUN_OUTPUT"])
        self.prefix = Path(os.environ["STAGE_LOG_PREFIX"])
        self.loose = os.environ["UWPLB_RUN_LOOSE_XAML"] == "1"
        self.layout = self.root / "layout"
        self.index = self.root / "index"
        self.pri = os.environ["UWPLB_PRI"]
        self.vclibs = self.root / FRAMEWORKS["vclibs"][0]

    def prepare(self, original: Path) -> None:
        copy_tree(original, self.source)
        run("chmod", "-R", "u+rwX", "--", self.source)
        if not self.profile.managed:
            return
        if not (self.source / self.profile.project).is_file():
            raise BuildError(f"Profile project is missing: {self.source / self.profile.project}")
        if not self.profile.xaml:
            return
        hook = SCRIPTS.parent / "hook/hook.props"
        props = self.source / "Directory.Build.props"
        document = props.read_bytes() if props.is_file() else b"<Project>\n</Project>\n"
        before, closing, after = document.rpartition(b"</Project>")
        if not closing:
            raise BuildError(f"Could not add the hook import to {props}: missing </Project>")
        load_hook = f"  <Import Project={quoteattr(str(hook))} />\n".encode()
        if props.is_symlink():
            props.unlink()
        props.write_bytes(before + load_hook + closing + after)

    def hook(self, name: str, *, required: bool = False) -> None:
        action = self.profile.hook(name)
        if action is not None:
            action(self)
        elif required:
            raise BuildError(f"Missing {name} hook in {self.profile.directory / 'profile.py'}")

    def cache_key(self, step: dict) -> str:
        image = cross_toolchain_id()
        sysroot = hashlib.sha256((Path(os.environ["UWPLB_XWIN_SYSROOT"]) / "DONE").read_bytes())
        # Toolchain and project paths can reach the PDB and therefore the PE header.
        registry = Path(os.environ["UWPLB_CARGO_REGISTRY"]).resolve()
        rust = (capture("rustc", "-vV") + capture("cargo", "-V") + capture("rustc", "--print", "sysroot")
                + os.fsencode(registry))
        steps = {entry["name"]: entry for entry in self.profile.build_steps}

        def step_key(entry: dict) -> bytes:
            return key_hash(
                b"native-step-v1", image, sysroot.hexdigest().encode(), rust,
                os.fsencode(self.source), os.fsencode(self.state),
                json.dumps(entry, sort_keys=True).encode(),
                *(step_key(steps[name]) for name in entry.get("needs", ()) if "script" in steps.get(name, {})),
                files_hash(self.source, *entry.get("source_inputs", ())),
                files_hash(self.profile.directory, entry["script"], *entry.get("profile_inputs", ())),
                files_hash(SCRIPTS, "lib/common.sh", *entry.get("toolkit_inputs", ())),
                *(os.fsencode(os.environ.get(name, "")) for name in entry.get("settings", ())),
            )

        return step_key(step).decode()

    def cached(self, step: dict) -> None:
        name = step["name"]
        key = self.cache_key(step)
        output = self.state / relative_path(step["output"])
        inside(output, self.state)
        root = self.state / "cache" / name
        inside(root, self.state)
        entry = root / key
        inside(entry, root)
        reuse = os.environ["UWPLB_RUN_REBUILD"] != "1" and (entry / ".complete").is_file()
        remove_tree(output, self.state)
        if reuse:
            copy_tree(entry, output)
            (output / ".complete").unlink()
            entry.touch()
            result = "reused"
        else:
            # cc-rs can change cwd to the physical registry path while passing include paths
            # through a symlink. Mount both spellings and keep containers in the stage cgroup.
            self.use_podman_shim()
            registry = Path(os.environ["UWPLB_CARGO_REGISTRY"])
            if registry.resolve() != registry:
                os.environ["UWPLB_RUN_CARGO_ALIAS"] = str(registry.resolve())
            run(self.profile.directory / relative_path(step["script"]), cwd=self.source,
                env={**os.environ, "UWPLB_RUN_NATIVE_OUTPUT": str(output)})
            if not output.is_dir():
                raise BuildError(f"Native step {name} did not produce {output}")
            inside(output, self.state)
            temporary = entry.with_suffix(".tmp")
            remove_tree(temporary, root)
            copy_tree(output, temporary)
            (temporary / ".complete").touch()
            remove_tree(entry, root)
            temporary.rename(entry)
            newest = sorted((item for item in root.iterdir() if item.is_dir() and not item.is_symlink()),
                            key=lambda item: (item.stat().st_mtime_ns, os.fsencode(item)), reverse=True)
            for item in newest[8:]:
                remove_tree(item, root)
            result = "built"

        short_key = key[:12]
        print(f"{name}: {result} {short_key}")
        write_json(self.root / "tmp" / f"{name}-cache.json", {"result": result, "key": short_key})

    def msbuild_properties(self, overrides=None) -> list[str]:
        properties = {**self.profile.msbuild, **(overrides or {})}
        return [f"-p:{key}={value}" for key, value in properties.items()]

    def managed(self) -> list[str]:
        if self.loose or not self.profile.embed_xbf:
            return [*MANAGED, *self.msbuild_properties()]
        os.environ["UseManagedXbf"] = "true"
        task = Path(os.environ["UWPLB_MUXC_TASK_DIR"]) / "UwpLb.Uwp.Xaml.Markup.Compiler.dll"
        return [*MANAGED, *self.msbuild_properties(), "-p:DisableXbfGeneration=false", f"-p:UwpLbMuxcTaskAssembly={task}"]

    def compile_managed(self) -> None:
        run(SCRIPTS / "msbuild.sh", f"{self.prefix.name}-compile", "-r", "win-x64", *self.managed())

    def output_dir(self, kind: str) -> Path:
        base = self.source / self.profile.project.parent / kind / "x64/Release"
        found = [path for path in base.glob("*/win-x64") if path.is_dir()]
        if len(found) != 1:
            raise BuildError(f"Expected one {base}/<tfm>/win-x64, found {found}")
        return found[0]

    def collect_xbf(self) -> None:
        obj = self.output_dir("obj")
        remove_tree(self.root / "xbf", self.root)
        paths = capture("fd", "-0", "-e", "xaml", ".", cwd=obj).split(b"\0")
        n = 0
        for xaml in sorted(filter(None, paths)):
            rel = Path(os.fsdecode(xaml)).with_suffix(".xbf")
            xbf = obj / rel
            if not xbf.is_file():
                raise BuildError(f"no XBF for {os.fsdecode(xaml)}")
            output = self.root / "xbf" / rel
            output.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(xbf, output)
            n += 1
        if not n:
            raise BuildError("no .xbf files collected")
        print(f"collected {n} .xbf files")

    def use_podman_shim(self) -> None:
        if os.environ["UWPLB_CROSS"] != "podman":
            return
        podman = shutil.which("podman")
        if not podman:
            raise BuildError("Missing command: podman")
        bin_dir = Path(os.environ["UWPLB_RUN_TMP"]) / "bin"
        bin_dir.mkdir(exist_ok=True)
        shim = bin_dir / "podman"
        if not shim.exists():
            shim.symlink_to(SCRIPTS / "build.py")
        os.environ["UWPLB_RUN_PODMAN"] = podman
        os.environ["PATH"] = f"{bin_dir}:{os.environ['PATH']}"

    def aot(self) -> None:
        # Keep the linker container and monitor in this service cgroup. Plain podman run
        # would put the container in a separate systemd scope.
        self.use_podman_shim()
        run(SCRIPTS / "aot/publish.sh", f"{self.prefix.name}-publish", *self.managed())

    def pri_items(self) -> None:
        items = self.root / "pri-items.txt"
        items.unlink(missing_ok=True)
        if not self.loose:
            os.environ["UseManagedXbf"] = "true"
        run(SCRIPTS / "msbuild.sh", f"{self.prefix.name}-pri-items", "-r", "win-x64",
            "-t:UwpLbWritePriLayoutItems", f"-p:UwpLbPriItemsFile={items}",
            f"-p:UwpLbPriProject={self.source / self.profile.project}",
            *self.msbuild_properties(self.profile.pri.get("msbuild")))

    def restore_framework(self, id_: str, version: str, digest: str, directory: str, *members: str) -> None:
        dest = self.root / directory
        remove_tree(dest, self.root)
        archive = self.root / f"{id_}.{version}.nupkg"
        download(f"https://api.nuget.org/v3-flatcontainer/{id_}/{version}/{archive.name}", archive)
        checksum(archive, digest)
        run("unzip", "-q", archive, *members, "-d", dest)

    def winui(self) -> None:
        self.restore_framework("microsoft.ui.xaml", "2.8.7",
                               "79207b10fe243eb1a8dcdc29beceba2f472f145ed31f147f7ae3f43b0659c9f7", "winui",
                               "lib/uap10.0/Microsoft.UI.Xaml.winmd",
                               "tools/AppX/x64/Release/Microsoft.UI.Xaml.2.8.appx")

    def make_layout(self) -> None:
        remove_tree(self.layout, self.root)
        self.layout.mkdir()
        stage_payload(self)
        self.hook("layout")
        write_manifest(self)

    def make_index(self) -> None:
        remove_tree(self.index, self.root)
        self.index.mkdir()
        entries = [relative_path(name) for name in self.profile.pri.get("entries", ())]
        if entries:
            run("cp", "-al", "--parents", "--", *entries, self.index, cwd=self.layout)

    def identity(self) -> str:
        return ET.parse(self.layout / "AppxManifest.xml").find("{*}Identity").attrib["Name"]

    def dump_pri(self, label: str) -> None:
        with Path(f"{self.prefix}-pri-{label}.dump").open("wb") as dump:
            run(self.pri, "dump", self.layout / "resources.pri", stdout=dump)

    def generate_pri(self, label: str, *, include_xaml: bool = False) -> None:
        self.make_index()
        if include_xaml:
            for file in self.layout.rglob("*.xaml"):
                dest = self.index / file.relative_to(self.layout)
                if dest.exists() and dest.samefile(file):
                    continue
                dest.parent.mkdir(parents=True, exist_ok=True)
                os.link(file, dest)
        resources = self.layout / "resources.pri"
        run(self.pri, "new", self.index, "--index", "", "--name", self.identity(), "--out", resources)
        run(self.pri, "roundtrip", resources)
        self.dump_pri(label)

    def generate_xbf_pri(self) -> None:
        self.make_index()
        for file in self.layout.rglob("*.xaml"):
            if file.is_file() and not file.is_symlink():
                file.unlink()
        order = os.environ.get("PRI_ORDER")
        fallback = self.root / "pri-order-fallback"
        fallback.unlink(missing_ok=True)
        if not order and (roots := self.profile.pri.get("ci_roots")):
            order = self.root / "pri-order.txt"
            mappings = [arg for local, ci in roots.items()
                        for arg in ("--map", os.path.expandvars(local), ci)]
            completed = subprocess.run([
                "python3", "-I", SCRIPTS / "pri/gen-order.py", self.root / "pri-items.txt",
                self.root / "xbf", order, *mappings,
            ])
            if completed.returncode:
                fallback_order = self.profile.pri.get("fallback_order")
                if not fallback_order:
                    raise BuildError("Generating the PRI item order failed and the profile has no fallback_order")
                order = self.profile.directory / relative_path(fallback_order)
                if not order.is_file():
                    raise BuildError(f"Missing profile fallback PRI item order: {order}")
                border = "!" * 72
                print(border, f"WARNING: generating the PRI item order failed; falling back to {order}.",
                      "WARNING: resources.pri may not match CI byte for byte if the payload changed.",
                      border, sep="\n", file=sys.stderr)
                fallback.touch()
        print(f"PRI item order: {order or 'default'}")
        run(SCRIPTS / "pri/build-pri.sh", self.index, self.root / "xbf", self.layout / "resources.pri",
            env={**os.environ, "PRI": self.pri, "PRI_NAME": self.identity(), "PRI_ORDER": str(order or "")})
        self.dump_pri("xbf")

    def pack(self, directory: str) -> None:
        deploy = self.root / directory
        remove_tree(deploy, self.root)
        deps = deploy / "Dependencies/x64"
        deps.mkdir(parents=True)
        name = self.profile.package_filename(self.version)
        package = deploy / name
        run(SCRIPTS / "pkg/linux-pack.sh", self.layout, package, os.environ["UWPLB_SIGN_PFX"],
            env={**os.environ, "MAKEMSIX": os.environ["UWPLB_MAKEMSIX"],
                 "OSSLSIGNCODE": os.environ["UWPLB_OSSLSIGNCODE"]})
        run(os.environ["UWPLB_OSSLSIGNCODE"], "verify", "-CAfile", os.environ["UWPLB_SIGN_PEM"], "-in", package)
        cert = Path(os.environ["UWPLB_SIGN_CER"])
        shutil.copy(cert, deploy)
        for framework in self.profile.frameworks:
            shutil.copy(self.root / FRAMEWORKS[framework][0], deps)
        with ZipFile(package) as archive:
            if bad := archive.testzip():
                raise BuildError(f"Package CRC check failed for {bad}")
            identity = ET.fromstring(archive.read("AppxManifest.xml")).find("{*}Identity")
            if identity.get("Version") != self.version:
                raise BuildError(f"Package version is {identity.get('Version')}, expected {self.version}")
            footprint = {"AppxBlockMap.xml", "AppxSignature.p7x", "[Content_Types].xml"}
            payload = {p.relative_to(self.layout).as_posix() for p in self.layout.rglob("*") if p.is_file()}
            if set(archive.namelist()) - footprint != payload:
                raise BuildError("Package file list differs from the layout")
            for path in payload:
                if archive.read(path) != (self.layout / path).read_bytes():
                    raise BuildError(f"Package payload differs from layout: {path}")
        print(f"Verified version {self.version} and all {len(payload)} payload files")
        dependencies = sorted(path.relative_to(deploy) for path in deps.glob("*.appx"))
        run("sha256sum", "--", name, cert.name, *dependencies, cwd=deploy)

    def finish(self) -> None:
        check_output(self.output, self.loose)
        self.output.parent.mkdir(parents=True, exist_ok=True)
        packages = [(self.root / "deploy", self.output)]
        if self.loose:
            packages.append((self.root / "deploy-b", self.output.with_name(self.output.name + "-b")))
        for source, output in packages:
            run("mv", "-T", "--no-clobber", "--", source, output)
            if source.exists():
                raise BuildError(f"Output {output} already exists")


# How long a stage may wait in UWPLB_STAGE_LAUNCHER's queue before systemd stops it.
LAUNCHER_QUEUE_SECONDS = 7200


def stage_launcher(stage) -> list[str]:
    """UWPLB_STAGE_LAUNCHER as a command prefix for a stage with a memory size, else []."""
    template = os.environ.get("UWPLB_STAGE_LAUNCHER", "")
    if not template or not stage.memory:
        return []
    try:
        return [part.format(mem=stage.memory, name=f"uwplb-{stage.name}") for part in shlex.split(template)]
    except (ValueError, KeyError, IndexError) as error:
        raise BuildError(f"Invalid UWPLB_STAGE_LAUNCHER ({error}); placeholders are {{mem}} and {{name}}") from error


def current_cgroup() -> str:
    """This process's cgroup v2 path, or "" if it cannot be read."""
    try:
        return Path("/proc/self/cgroup").read_text().strip().splitlines()[-1].split("::", 1)[1]
    except (OSError, IndexError):
        return ""


def check_launcher_nesting() -> None:
    """Refuse to run the whole build inside the queue that its own stages wait in.

    Only for the coordinator: the stages it starts belong in that slice.
    """
    launcher = os.environ.get("UWPLB_STAGE_LAUNCHER", "").strip()
    slice_name = os.environ.get("UWPLB_STAGE_LAUNCHER_SLICE", "")
    if launcher and slice_name and slice_name in current_cgroup().split("/"):
        raise BuildError(
            f"This build is already running inside the stage launcher's queue ({slice_name}). Its stages queue "
            "themselves through UWPLB_STAGE_LAUNCHER and could wait on the outer job forever. "
            "Run the build directly, without the outer launcher.")


def record_memory_peak(work, stage) -> None:
    """Write the peak memory of this stage's cgroup (cgroup v2 memory.peak, page cache included)."""
    try:
        peak = int((Path("/sys/fs/cgroup") / current_cgroup().lstrip("/") / "memory.peak").read_text())
        write_json(work.root / "tmp" / f"{stage.name}-memory.json", {"peak": peak})
    except (OSError, ValueError, IndexError):
        pass


@dataclass(frozen=True)
class Stage:
    name: str
    action: Callable[[Work], None]
    limit: int = 300
    detail: str | None = None
    optional: bool = False
    needs: tuple[str, ...] = ()
    cached: bool = False
    packaging: bool = False
    # Expected peak memory (e.g. "4G"). Only stages with a size go through UWPLB_STAGE_LAUNCHER.
    memory: str | None = None


def profile_stage(step: dict, *, packaging: bool = False) -> Stage:
    name = step.get("name", "")
    if not re.fullmatch(r"[a-z0-9][a-z0-9-]*", name):
        raise BuildError(f"Invalid profile stage name: {name}")
    cached = "script" in step
    if cached == ("hook" in step) or (cached and packaging):
        raise BuildError(f"Stage {name} must declare a hook or, in build_steps, a cached script")
    if cached:
        if "output" not in step:
            raise BuildError(f"Native stage {name} needs an output directory")
        relative_path(step["script"])
        relative_path(step["output"])
        for key in ("source_inputs", "profile_inputs", "toolkit_inputs"):
            for value in step.get(key, ()):
                relative_path(value)
    return Stage(
        name, (lambda w: w.cached(step)) if cached else (lambda w: w.hook(step["hook"], required=True)),
        step.get("timeout", 300), needs=tuple(step.get("needs", ())), cached=cached,
        memory=step.get("memory"),
    )


def build_stages(profile: Profile, loose: bool) -> dict[str, Stage]:
    build_steps = tuple(map(profile_stage, profile.build_steps))
    before_layout = tuple(profile_stage(step, packaging=True) for step in profile.finish_steps)
    embed_xbf = profile.embed_xbf and not loose
    stages = [
        Stage("restore", lambda w: w.hook("restore"), 1200),
        *build_steps,
    ]
    app_needs = tuple(step.name for step in build_steps)
    if profile.managed:
        compile_needs = app_needs
        if profile.xaml and not loose:
            stages.append(Stage("xbf-task", lambda w: run("bash", SCRIPTS / "xbf/build-task.sh"), 1600,
                                memory="1G"))
            compile_needs += ("xbf-task",)
        compile_name = "xaml-csharp" if profile.xaml else "managed-build"
        stages.append(Stage(compile_name, Work.compile_managed, 950, detail="compile", needs=compile_needs,
                            memory="2G"))
        aot_needs = (compile_name,)
        if embed_xbf:
            stages.append(Stage("xbf-collect", Work.collect_xbf, needs=(compile_name,)))
            aot_needs += ("xbf-collect",)
        stages.append(Stage("aot", Work.aot, 950, detail="publish", needs=aot_needs, memory="4G"))
        app_needs = ("aot",)
    if embed_xbf and profile.pri.get("ci_roots"):
        stages.append(Stage("pri-items", Work.pri_items, 950, detail="pri-items", optional=True,
                            memory="2G"))
    frameworks = profile.frameworks
    finish = [
        *([Stage("winui", Work.winui, needs=app_needs)] if "winui" in frameworks else []),
        *before_layout,
        *([Stage("vclibs", lambda w: run(SCRIPTS / "pkg/restore-vclibs.sh", w.vclibs))]
          if "vclibs" in frameworks else []),
        Stage("layout", Work.make_layout, needs=(*app_needs, *frameworks, *(step.name for step in before_layout))),
    ]
    if loose:
        finish.extend([
            Stage("pri-a", lambda w: w.generate_pri("a"), needs=("layout",)),
            Stage("pack-a", lambda w: w.pack("deploy"), needs=("pri-a",)),
            Stage("pri-b", lambda w: w.generate_pri("b", include_xaml=True), needs=("pack-a",)),
            Stage("pack-b", lambda w: w.pack("deploy-b"), needs=("pri-b",)),
            Stage("finish", Work.finish, needs=("pack-b",)),
        ])
    else:
        pri = (Stage("pri-xbf", Work.generate_xbf_pri, needs=("layout", "xbf-collect")) if embed_xbf
               else Stage("pri", lambda w: w.generate_pri("plain", include_xaml=profile.xaml), needs=("layout",)))
        finish.extend([
            pri,
            Stage("pack", lambda w: w.pack("deploy"), needs=(pri.name,)),
            Stage("finish", Work.finish, needs=("pack",)),
        ])
    ordered = {}
    for stage in (*stages, *(replace(stage, packaging=True) for stage in finish)):
        if stage.name in ordered:
            raise BuildError(f"Duplicate stage name: {stage.name}")
        if missing := set(stage.needs) - ordered.keys():
            raise BuildError(f"Stage {stage.name} requires earlier stages: {', '.join(sorted(missing))}")
        ordered[stage.name] = stage
    return ordered


def stage_log(work: Work, stage: Stage) -> Path:
    return Path(f"{work.prefix}-{stage.name}.log")


def detail_log(work: Work, stage: Stage) -> Path | None:
    return Path(f"{work.prefix}-{stage.detail}.log") if stage.detail else None


def replay_log(work: Work, stage: Stage) -> int:
    log = stage_log(work, stage)
    detail = detail_log(work, stage)
    if detail and detail.exists() and not detail.samefile(log):
        with log.open("ab") as output, detail.open("rb") as source:
            shutil.copyfileobj(source, output)
    # ExecStopPost still runs in the stage service, so journal entries carry its unit name.
    os.execvp("systemd-cat", ["systemd-cat", "cat", "--", str(log)])


def service_environment(path: Path) -> None:
    with path.open("w", encoding="utf-8") as stream:
        for key, value in sorted(os.environ.items()):
            if not re.fullmatch(r"[A-Za-z_][A-Za-z_0-9]*", key):
                continue
            if key in {"PWD", "OLDPWD", "INVOCATION_ID", "JOURNAL_STREAM", "NOTIFY_SOCKET",
                       "LISTEN_FDS", "LISTEN_PID", "LISTEN_FDNAMES", "SYSTEMD_EXEC_PID"}:
                continue
            # systemd EnvironmentFile double quotes allow embedded newlines and escaped quotes.
            value = value.replace("\\", "\\\\").replace('"', '\\"')
            stream.write(f'{key}="{value}"\n')


class Signals:
    received = 0

    def install(self) -> None:
        for signum in (signal.SIGINT, signal.SIGTERM):
            signal.signal(signum, self.receive)

    def receive(self, signum, _frame) -> None:
        self.received = self.received or signum

    def check(self) -> None:
        if self.received:
            raise BuildError(f"Build interrupted by {signal.Signals(self.received).name}")


class Build:
    def __init__(self, args, work: Work, signals: Signals) -> None:
        self.work = work
        self.signals = signals
        self.stages = build_stages(work.profile, work.loose)
        self.completed: set[str] = set()
        self.run_id = secrets.token_hex(6)
        self.record = {
            "version": work.version,
            "source_dir": str(args.source or work.source),
            "source_commit": args.commit,
            "profile": str(work.profile.directory),
            "profile_commit": work.profile.commit(),
            "enabled_stages": list(self.stages),
            "output": str(work.output),
            "rebuild": os.environ["UWPLB_RUN_REBUILD"] == "1",
            "loose_xaml": work.loose,
            # The configuration this build used (config.env plus environment overrides).
            "settings": {key: value for key, value in sorted(os.environ.items())
                         if key.startswith("UWPLB_") and not key.startswith("UWPLB_RUN_")},
            "result": "failed",
            "stages": [
                {"name": stage.name, "start": None, "duration": None, "exit_code": None,
                 "result": "skipped", "unit": None, "memory": stage.memory, "memory_peak": None}
                for stage in self.stages.values()
            ],
        }
        self.record_path = Path(f"{work.prefix}-run-{self.run_id}.json")
        self.timings = Path(f"{work.prefix}-timings.tsv")
        self.identity = self.work.root / ".uwplb-work.json"
        self.metadata = {
            "version": work.version, "source_dir": self.record["source_dir"],
            "commit": args.commit, "loose_xaml": work.loose,
            "profile": self.record["profile"], "profile_commit": self.record["profile_commit"],
        }
        self.standalone = args.standalone
        self.units: dict[str, subprocess.Popen] = {}

    def select(self, args) -> set[str]:
        enabled = list(self.stages)
        start, only = args.from_stage, args.only
        requested = start or only
        if requested and requested not in self.stages:
            raise BuildError(f"Stage {requested} is unavailable. Enabled stages: {', '.join(enabled)}")
        packaging = {stage.name for stage in self.stages.values() if stage.packaging}
        if self.standalone or only == "finish" or start == "finish":
            return packaging
        if only:
            return {only}
        return set(enabled[enabled.index(start):] if start else enabled)

    def read_work(self) -> None:
        try:
            previous = json.loads(self.identity.read_text())
        except (OSError, ValueError) as error:
            raise BuildError(f"No kept build at {self.work.root}. Run first with UWPLB_KEEP_WORK=1.") from error
        if not isinstance(previous, dict) or not isinstance(previous.get("completed"), list):
            raise BuildError(f"Invalid kept build metadata: {self.identity}")
        if self.metadata["commit"] is None:
            self.metadata["commit"] = previous.get("commit")
        for key, value in self.metadata.items():
            if previous.get(key) != value:
                raise BuildError(f"Kept build at {self.work.root} has a different {key}")
        if not self.work.source.is_dir():
            raise BuildError(f"Kept build source directory is missing: {self.work.source}")
        self.completed.update(name for name in previous["completed"] if isinstance(name, str))

    def save_work(self) -> None:
        if not self.standalone:
            write_json(self.identity, {**self.metadata, "completed": sorted(self.completed)})

    def stop(self, unit: str, process: subprocess.Popen) -> None:
        # The client may still be submitting StartTransientUnit when the signal arrives.
        # Let it reach systemd before trying to stop the unit.
        while True:
            state = capture("systemctl", "--user", "show", "-p", "LoadState", "--value", unit,
                            start_new_session=True).strip()
            if state != b"not-found":
                status = subprocess.run(["systemctl", "--user", "stop", unit],
                                        capture_output=True, start_new_session=True)
                if status.returncode and capture(
                    "systemctl", "--user", "show", "-p", "LoadState", "--value", unit, start_new_session=True,
                ).strip() != b"not-found":
                    sys.stderr.buffer.write(status.stderr)
                    status.check_returncode()
                break
            if process.poll() is not None:
                break
            try:
                process.wait(timeout=0.15)
            except subprocess.TimeoutExpired:
                pass
        process.wait()
        self.units.pop(unit, None)

    def service(self, stage: Stage, unit: str, environment: Path) -> int:
        log = stage_log(self.work, stage)
        log.write_bytes(b"")
        if detail := detail_log(self.work, stage):
            if detail != log:
                detail.unlink(missing_ok=True)
        # Quote the fixed command fields for systemd's ExecStopPost syntax.
        replay = " ".join(json.dumps(str(arg), ensure_ascii=False).replace("%", "%%")
                          for arg in (sys.executable, SCRIPTS / "build.py", "--_replay", stage.name))
        command = [sys.executable, "-u", SCRIPTS / "build.py", "--_stage", stage.name]
        runtime = stage.limit
        if launcher := stage_launcher(stage):
            # The launcher may queue the stage; the stage's own limit starts when it runs.
            command = [*launcher, "timeout", "--kill-after=15", f"{stage.limit}s", *command]
            runtime = stage.limit + LAUNCHER_QUEUE_SECONDS
        with log.open("ab") as output:
            process = subprocess.Popen([
                "systemd-run", "--user", f"--unit={unit}", "--wait", "--collect", "--quiet",
                "--expand-environment=no", "-p", f"RuntimeMaxSec={runtime}s",
                "-p", "TimeoutStopSec=15s", "-p", "KillMode=control-group",
                "-p", f"WorkingDirectory={Path.cwd()}", "-p", f"EnvironmentFile={environment}",
                "-p", f"StandardOutput=append:{log}", "-p", "StandardError=inherit",
                "-p", "LogRateLimitIntervalSec=0", "-p", f"ExecStopPost=-{replay}",
                "--", *command,
            ], start_new_session=True, stdout=output, stderr=output)
            self.units[unit] = process
            while not self.signals.received:
                try:
                    status = process.wait(timeout=0.25)
                except subprocess.TimeoutExpired:
                    continue
                self.stop(unit, process)
                return status
            self.stop(unit, process)
            return 128 + self.signals.received

    def check_prerequisites(self, stage: Stage, completed: set[str]) -> None:
        if self.standalone:
            return
        missing = [name for name in stage.needs if name not in completed]
        if missing:
            raise BuildError(f"Stage {stage.name} requires kept work from {', '.join(missing)}")

    def invoke(self, stage: Stage, entry: dict, environment: Path) -> None:
        self.check_prerequisites(stage, self.completed)
        self.signals.check()
        self.completed.discard(stage.name)
        self.save_work()
        unit = f"uwplb-{self.run_id}-{stage.name}.service"
        started = time.monotonic()
        entry.update(start=utc_now(), unit=unit, result="failed")
        write_json(self.record_path, self.record)
        cache_record = self.work.root / "tmp" / f"{stage.name}-cache.json"
        if stage.cached:
            cache_record.unlink(missing_ok=True)
        memory_record = self.work.root / "tmp" / f"{stage.name}-memory.json"
        memory_record.unlink(missing_ok=True)
        status = self.service(stage, unit, environment)
        try:
            entry["memory_peak"] = json.loads(memory_record.read_text())["peak"]
            memory_record.unlink()
        except (OSError, ValueError, KeyError):
            entry["memory_peak"] = None
        duration = time.monotonic() - started
        result = "failed" if status else "built"
        message = f"{int(duration)} s\texit {status}"
        if not status and stage.cached:
            cache = json.loads(cache_record.read_text())
            result, key = cache["result"], cache["key"]
            cache_record.unlink()
            if result == "reused":
                message = f"0 s\treused {key}"
            else:
                print(f"{stage.name}: built {key}", flush=True)
        entry.update(duration=round(duration, 3), exit_code=status, result=result)
        write_json(self.record_path, self.record)
        line = f"{stage.name}\t{message}"
        with self.timings.open("a") as timings:
            print(line, file=timings)
        print(line, flush=True)
        if status:
            print(f"Stage {stage.name} failed; see {stage_log(self.work, stage)}", file=sys.stderr)
            if stage.name == "pri-items":
                (self.work.root / "pri-items.txt").unlink(missing_ok=True)
            self.signals.check()
            if not stage.optional:
                raise subprocess.CalledProcessError(status, stage.name)
        else:
            self.completed.add(stage.name)
            self.save_work()
        if stage.name == "pri-xbf" and (self.work.root / "pri-order-fallback").exists():
            print("WARNING: resources.pri used the profile's fallback item order; "
                  f"see {stage_log(self.work, stage)}", file=sys.stderr)

    def execute(self, selected: set[str]) -> None:
        with tempfile.TemporaryDirectory(prefix="runner-", dir=self.work.root / "tmp") as temporary:
            environment = Path(temporary) / "environment"
            environment.touch(mode=0o600)
            os.environ["UWPLB_RUN_TMP"] = temporary
            service_environment(environment)
            try:
                for entry in self.record["stages"]:
                    name = entry["name"]
                    if name in selected:
                        self.invoke(self.stages[name], entry, environment)
                self.signals.check()
                self.record["result"] = "built"
            finally:
                try:
                    for unit, process in list(self.units.items()):
                        self.stop(unit, process)
                    if self.signals.received:
                        self.record["result"] = "interrupted"
                finally:
                    write_json(self.record_path, self.record)


def parse_args() -> argparse.Namespace:
    standalone = sys.argv[1:2] == ["--_finish"]
    parser = argparse.ArgumentParser(
        prog="finish-linux-build.sh" if standalone else "build-all.sh",
        description="Build in transient systemd user services and package the result.",
    )
    parser.add_argument("--profile", type=Path, metavar="DIR")
    if standalone:
        parser.add_argument("version")
        parser.add_argument("output", type=Path)
        parser.add_argument("work", type=Path)
        args = parser.parse_args(sys.argv[2:])
        args.source = args.commit = args.from_stage = args.only = None
        args.rebuild = args.loose_xaml = False
    else:
        parser.add_argument("--loose-xaml", action="store_true")
        parser.add_argument("--rebuild", action="store_true")
        parser.add_argument("--commit", metavar="SHA")
        selection = parser.add_mutually_exclusive_group()
        selection.add_argument("--from", dest="from_stage", metavar="STAGE")
        selection.add_argument("--only", metavar="STAGE")
        parser.add_argument("source", type=Path)
        parser.add_argument("version")
        parser.add_argument("output", type=Path)
        args = parser.parse_args()
    args.standalone = standalone
    return args


def locked_build(args, work: Work, work_base: Path, signals: Signals) -> None:
    check_output(work.output, work.loose)
    signals.check()
    build = Build(args, work, signals)
    selected = build.select(args)
    keep = os.environ.get("UWPLB_KEEP_WORK") == "1"
    resume = args.from_stage or args.only
    if resume:
        build.read_work()
        expected = build.completed.copy()
        for stage in build.stages.values():
            if stage.name in selected:
                build.check_prerequisites(stage, expected)
                expected.add(stage.name)
    print(f"Run record: {build.record_path}", flush=True)
    write_json(build.record_path, build.record)
    try:
        if args.standalone:
            (work.root / "tmp").mkdir(exist_ok=True)
        else:
            build.timings.write_bytes(b"")
        if not args.standalone and not resume:
            remove_tree(work.root, work_base)
            work.root.mkdir()
            (work.root / "tmp").mkdir()
            work.prepare(args.source)
            build.save_work()
        build.execute(selected)
    finally:
        if signals.received:
            build.record["result"] = "interrupted"
            write_json(build.record_path, build.record)
        if not args.standalone:
            if keep:
                print(f"Work folder kept: {work.root}", file=sys.stderr)
            else:
                remove_tree(work.root, work_base)


def configure(args) -> tuple[Work, Path]:
    check_version(args.version)
    load_config()
    check_launcher_nesting()
    selection = args.profile or os.environ.get("UWPLB_PROFILE")
    if not selection:
        raise BuildError("App profile required. Pass --profile DIR or set UWPLB_PROFILE.")
    profile_dir = Path(selection).resolve()
    profile = Profile(profile_dir)
    profile.package_filename(args.version)
    if args.loose_xaml and not profile.xaml:
        raise BuildError("--loose-xaml requires a profile with app.xaml enabled")
    work_base = Path(os.environ["UWPLB_WORK_DIR"]).resolve()
    root = args.work.resolve(strict=True) if args.standalone else work_base / "build"
    if args.standalone:
        if not root.is_dir() or root == root.parent:
            raise BuildError(f"Expected a packaging work directory: {root}")
        source = Path(os.environ.get("UWPLB_RUN_SOURCE") or root / "source").resolve()
    else:
        inside(root, work_base)
        args.source = args.source.resolve(strict=True)
        if not args.source.is_dir() or args.source.is_relative_to(root) or root.is_relative_to(args.source):
            raise BuildError(f"Expected a source directory separate from the build work directory: {args.source}")
        source = root / "source"
    output = args.output.resolve()
    if output == output.parent or output.is_relative_to(root):
        raise BuildError(f"Choose an output directory outside {root}")
    # Per-build choices are flags only, so they show in the command and the run record.
    if os.environ.get("UWPLB_REBUILD", "") not in ("", "0"):
        raise BuildError("UWPLB_REBUILD is no longer read; pass --rebuild instead (and unset UWPLB_REBUILD)")
    loose = "1" if args.loose_xaml else "0"
    check_output(output, loose == "1")
    check_tools(args.standalone, profile)
    logs = Path(os.environ["UWPLB_LOG_DIR"]).resolve()
    # Worker scripts can change cwd before reading these values.
    for key in ("UWPLB_HOME", "UWPLB_WORK_DIR", "UWPLB_TOOLS_DIR", "UWPLB_LOG_DIR",
                "UWPLB_STATE_DIR", "UWPLB_MUXC_TASK_DIR", "UWPLB_KITS_DIR",
                "UWPLB_VS_DIR", "UWPLB_XWIN_SYSROOT", "UWPLB_CARGO_REGISTRY", "UWPLB_NUGET_DIR",
                "UWPLB_MUXC_DIR", "UWPLB_XBFKIT_DIR", "UWPLB_PRI", "UWPLB_MAKEMSIX",
                "UWPLB_OSSLSIGNCODE", "UWPLB_SIGN_PFX", "UWPLB_SIGN_PEM", "UWPLB_SIGN_CER"):
        os.environ[key] = os.path.abspath(os.environ[key])
    os.environ.update({
        "UWPLB_RUN_WORK": str(root), "UWPLB_RUN_VERSION": args.version, "UWPLB_RUN_OUTPUT": str(output),
        "UWPLB_RUN_REBUILD": "1" if args.rebuild else "0",
        "UWPLB_BUILD_WORK": str(root), "UWPLB_RUN_SOURCE": str(source), "UWPLB_RUN_LOOSE_XAML": loose,
        "UWPLB_RUN_LOCK_FILE": str(root / "packages.lock.json"),
        "UWPLB_RUN_PROJECT": str(profile.project) if profile.managed else "",
        "UWPLB_RUN_PROFILE": str(profile_dir),
        "TMPDIR": str(root / "tmp"), "STAGE_LOG_PREFIX": str(logs / f"all-linux-{args.version}"),
        "NUGET_PACKAGES": os.environ["UWPLB_NUGET_DIR"],
        "MSBUILDDISABLENODEREUSE": "1", "DOTNET_CLI_USE_MSBUILD_SERVER": "0", "UseSharedCompilation": "false",
    })
    profile.export_settings()
    profile.export_environment()
    directories = [work_base, logs, Path(os.environ["UWPLB_STATE_DIR"])]
    if profile.managed and not args.standalone:
        directories.append(Path(os.environ["UWPLB_NUGET_DIR"]))
    for path in directories:
        path.mkdir(parents=True, exist_ok=True)
    inside(root / "tmp", root)
    return Work(), work_base


def main() -> int:
    signals = Signals()
    try:
        # Internal entry points run under systemd's default signal handling.
        if Path(sys.argv[0]).name == "podman" and "UWPLB_RUN_PODMAN" in os.environ:
            podman = os.environ["UWPLB_RUN_PODMAN"]
            arguments = sys.argv[1:]
            if arguments[:1] == ["run"]:
                flags = []
                if not any(arg == "--cgroups" or arg.startswith("--cgroups=") for arg in arguments):
                    flags.append("--cgroups=disabled")
                if (registry := os.environ.get("UWPLB_RUN_CARGO_ALIAS")) and any(
                    entry in arguments for entry in ("/usr/bin/clang-cl", "/usr/bin/llvm-lib")
                ):
                    flags.extend(("-v", f"{registry}:{registry}:ro"))
                arguments[1:1] = flags
            os.execv(podman, [podman, *arguments])
        if sys.argv[1:2] in (["--_stage"], ["--_replay"]):
            work = Work()
            stage = build_stages(work.profile, work.loose)[sys.argv[2]]
            if sys.argv[1] == "--_replay":
                return replay_log(work, stage)
            try:
                stage.action(work)
            finally:
                record_memory_peak(work, stage)
            return 0

        args = parse_args()
        signals.install()
        work, work_base = configure(args)
        lock_path = work.state / ".build-all.lock"
        with lock_path.open("a") as lock:
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError as error:
                raise BuildError(f"Another build holds {lock_path}") from error
            locked_build(args, work, work_base, signals)
        return 0
    except subprocess.CalledProcessError as error:
        if not isinstance(error.cmd, str):
            print(error, file=sys.stderr)
        return 128 + signals.received if signals.received else error.returncode
    except (BuildError, OSError, ValueError) as error:
        print(error, file=sys.stderr)
        return 128 + signals.received if signals.received else 1


if __name__ == "__main__":
    sys.exit(main())
