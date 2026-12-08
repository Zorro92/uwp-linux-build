"""Read the data and optional Python hooks for a trusted app profile."""

from __future__ import annotations

import importlib.util
import os
from pathlib import Path
import re
import subprocess
import sys
import tomllib


class BuildError(Exception):
    pass


def relative_path(value: str) -> Path:
    path = Path(value)
    if path.is_absolute() or not path.parts or ".." in path.parts or value.startswith("-"):
        raise BuildError(f"Expected a relative path in the profile: {value!r}")
    return path


class Profile:
    def __init__(self, directory: Path) -> None:
        self.directory = directory
        with (directory / "profile.toml").open("rb") as stream:
            data = tomllib.load(stream)
        app = data.get("app", {})
        self.managed = app.get("managed", True)
        self.xaml = app.get("xaml", self.managed)
        self.pri = data.get("pri", {})
        self.embed_xbf = self.pri.get("embed_xbf", self.xaml)
        if not all(isinstance(value, bool) for value in (self.managed, self.xaml, self.embed_xbf)):
            raise BuildError("app.managed, app.xaml and pri.embed_xbf must be booleans")
        if self.xaml and not self.managed:
            raise BuildError("app.xaml requires app.managed to use the toolkit's XAML compiler")
        if self.embed_xbf and not self.xaml:
            raise BuildError("pri.embed_xbf requires app.xaml")
        if self.pri.get("ci_roots") and not self.embed_xbf:
            raise BuildError("pri.ci_roots requires pri.embed_xbf")
        try:
            self.project = relative_path(data["project"]) if self.managed else None
            self.executable = None if self.managed else app["executable"]
            self.output_name = data["output_name"]
            self.package_name = data["package_name"]
            self.manifest = data["manifest"]
            relative_path(self.manifest["source"])
        except KeyError as error:
            raise BuildError(f"Missing profile key {error} in {directory / 'profile.toml'}") from error
        if not self.managed and not self.executable:
            raise BuildError("app.executable is required when app.managed is false")
        self.manifest_base = self.manifest.get("base", "obj" if self.managed else "source")
        if self.manifest_base not in ("source", "obj") or (self.manifest_base == "obj" and not self.managed):
            raise BuildError("manifest.base must be source, or obj for a managed build")
        if not self.output_name or relative_path(self.output_name).name != self.output_name:
            raise BuildError("Profile output_name must be a filename stem")
        self.msbuild = data.get("msbuild", {})
        self.settings = data.get("settings", {})
        self.environment = data.get("environment", {})
        self.frameworks = tuple(data.get("frameworks", ()))
        if len(self.frameworks) != len(set(self.frameworks)) or set(self.frameworks) - {"winui", "vclibs"}:
            raise BuildError("Profile frameworks may include winui and vclibs once each")
        self.build_steps = data.get("build_steps", ())
        self.finish_steps = data.get("finish_steps", ())
        self._module = None

    def package_filename(self, version: str) -> str:
        name = self.package_name.replace("{version}", version)
        if relative_path(name).name != name or not name.endswith(".msix"):
            raise BuildError("Profile package_name must expand to an .msix filename")
        return name

    def commit(self) -> str | None:
        result = subprocess.run(
            ["git", "-C", self.directory, "rev-parse", "HEAD"], capture_output=True, text=True,
        )
        return result.stdout.strip() if result.returncode == 0 else None

    def export_settings(self) -> None:
        for name, default in self.settings.items():
            if not re.fullmatch(r"UWPLB_(?!RUN_)[A-Z0-9_]+", name):
                raise BuildError(f"Invalid profile setting name: {name}")
            os.environ.setdefault(name, os.path.expandvars(default))

    def export_environment(self) -> None:
        for name, value in self.environment.items():
            if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", name) or name.startswith("UWPLB_"):
                raise BuildError(f"Invalid profile environment variable: {name}")
            os.environ[name] = os.path.expandvars(value)

    def hook(self, name: str):
        script = self.directory / "profile.py"
        if not script.is_file():
            return None
        if self._module is None:
            spec = importlib.util.spec_from_file_location("uwplb_app_profile", script)
            module = importlib.util.module_from_spec(spec)
            sys.modules[spec.name] = module
            sys.dont_write_bytecode = True
            spec.loader.exec_module(module)
            self._module = module
        return getattr(self._module, name, None)
