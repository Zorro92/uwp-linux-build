"""Stage a UWP payload and write its package manifest."""

import os
from pathlib import Path
import re
import shutil
import xml.etree.ElementTree as ET
from zipfile import ZipFile

from profile_config import BuildError, relative_path


FRAMEWORKS = {
    "winui": ("winui/tools/AppX/x64/Release/Microsoft.UI.Xaml.2.8.appx",
              "Microsoft.UI.Xaml.2.8", "8.2501.31001.0"),
    "vclibs": ("Microsoft.VCLibs.x64.14.00.appx", "Microsoft.VCLibs.140.00", "14.0.33519.0"),
}
FOUNDATION = "http://schemas.microsoft.com/appx/manifest/foundation/windows10"
UAP = "http://schemas.microsoft.com/appx/manifest/uap/windows10"
RESTRICTED = FOUNDATION + "/restrictedcapabilities"


def stage_payload(work):
    name = work.profile.output_name
    if work.profile.managed:
        stage_managed(work, name)
    else:
        exe = Path(os.path.expandvars(work.profile.executable))
        if not exe.is_absolute():
            exe = work.source / relative_path(str(exe))
        shutil.copyfile(exe, work.layout / f"{name}.exe")
    if "winui" in work.profile.frameworks:
        winmd = "Microsoft.UI.Xaml.winmd"
        shutil.copyfile(work.root / "winui/lib/uap10.0" / winmd, work.layout / winmd)
    if work.profile.xaml:
        stage_xaml(work)


def stage_managed(work, name):
    bin_dir = work.output_dir("bin")
    for directory in ("Assets", "Licenses"):
        if (bin_dir / directory).is_dir():
            shutil.copytree(bin_dir / directory, work.layout / directory)
    shutil.copyfile(bin_dir / "native" / f"{name}.exe", work.layout / f"{name}.exe")
    for suffix in ("runtimeconfig.json", "deps.json"):
        metadata = f"{name}.{suffix}"
        shutil.copyfile(bin_dir / metadata, work.layout / metadata)


def stage_xaml(work):
    obj = work.output_dir("obj")
    project = work.source / work.profile.project.parent
    uris = set()
    for path in obj.rglob("*.g*.cs"):
        uris.update(re.findall(r'ms-appx:///([^"]+\.xaml)"', path.read_text(encoding="utf-8-sig")))
    xaml = {path.relative_to(obj).as_posix() for path in obj.rglob("*.xaml")}
    if "App.xaml" not in xaml or not uris:
        raise BuildError("Expected compiled application XAML and page URIs")
    if missing := uris - xaml:
        raise BuildError(f"Missing compiler outputs: {missing}")
    for name in sorted(xaml):
        original = project / name
        processed = obj / name
        parsed = ET.parse(processed)
        for dictionary in parsed.iter("{http://schemas.microsoft.com/winfx/2006/xaml/presentation}ResourceDictionary"):
            reference = dictionary.get("Source", "")
            if reference.startswith("ms-appx:///") and reference.removeprefix("ms-appx:///") not in xaml:
                raise BuildError(f"Missing XAML resource dictionary: {reference}")
        dest = work.layout / name
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(processed, dest)
        provenance = "verbatim" if original.read_bytes() == processed.read_bytes() else "processed"
        root_name = parsed.getroot().tag.rsplit("}", 1)[-1]
        usage = "LoadComponent" if name in uris else root_name
        print(f"{name}\t{provenance}\t{usage}")


def write_manifest(work):
    config = work.profile.manifest
    ET.register_namespace("", FOUNDATION)
    ET.register_namespace("uap", UAP)
    ET.register_namespace("rescap", RESTRICTED)
    base = work.source if work.profile.manifest_base == "source" else work.output_dir("obj")
    manifest = ET.parse(base / config["source"])
    identity = manifest.find("{*}Identity")
    application = manifest.find(".//{*}Application")
    if identity is None or application is None:
        raise BuildError("Expected Identity and Application elements in the manifest")
    identity.set("Version", work.version)
    identity.set("ProcessorArchitecture", "x64")
    application.set("Executable", f"{work.profile.output_name}.exe")
    if language := config.get("language"):
        resource = manifest.find(".//{*}Resource")
        if resource is None:
            raise BuildError("Expected a Resource element for manifest.language")
        resource.set("Language", language)
    capabilities = {item.get("Name") for item in manifest.iter(f"{{{RESTRICTED}}}Capability")}
    missing = set(config.get("required_restricted_capabilities", ())) - capabilities
    if missing:
        raise BuildError(f"Manifest is missing restricted capabilities: {', '.join(sorted(missing))}")

    dependencies = manifest.find("{*}Dependencies")
    for framework in work.profile.frameworks:
        filename, name, minimum = FRAMEWORKS[framework]
        path = work.root / filename
        with ZipFile(path) as archive:
            dep = ET.fromstring(archive.read("AppxManifest.xml")).find("{*}Identity")
        if dep.get("Name") != name or dep.get("ProcessorArchitecture") != "x64":
            raise BuildError(f"Unexpected dependency identity in {path}")
        if tuple(map(int, dep.get("Version").split("."))) < tuple(map(int, minimum.split("."))):
            raise BuildError(f"Expected {name} version {minimum} or newer in {path}")
        ET.SubElement(dependencies, f"{{{FOUNDATION}}}PackageDependency",
                      Name=name, MinVersion=minimum, Publisher=dep.get("Publisher"))
    manifest.write(work.layout / "AppxManifest.xml", encoding="utf-8", xml_declaration=True)
