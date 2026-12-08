"""Compare extracted payloads and independently verify both MSIX block maps."""
import base64
import hashlib
from pathlib import Path
import struct
import sys
import xml.etree.ElementTree as ET
import zipfile

FOOTPRINT = {
    "AppxBlockMap.xml", "AppxSignature.p7x", "[Content_Types].xml",
    "AppxMetadata/CodeIntegrity.cat",
}
BLOCK_SIZE = 65536

def verify(path, unpack_dir):
    with zipfile.ZipFile(path) as package, open(path, "rb") as raw:
        assert package.testzip() is None, path
        names = {i.filename for i in package.infolist() if not i.is_dir()}
        assert len(names) == sum(not i.is_dir() for i in package.infolist())
        types = ET.fromstring(package.read("[Content_Types].xml"))
        defaults = {n.attrib["Extension"].lower(): n.attrib["ContentType"] for n in types.findall("{*}Default")}
        overrides = {n.attrib["PartName"].removeprefix("/"): n.attrib["ContentType"] for n in types.findall("{*}Override")}
        content_types = {}
        for name in names - {"[Content_Types].xml"}:
            extension = Path(name).suffix.removeprefix(".").lower()
            content_types[name] = overrides.get(name) or defaults.get(extension)
            assert content_types[name], name
        payload = names - FOOTPRINT
        blockmap = ET.fromstring(package.read("AppxBlockMap.xml"))
        assert blockmap.attrib["HashMethod"] == "http://www.w3.org/2001/04/xmlenc#sha256"
        listed = set()
        block_count = 0
        for file in blockmap.findall("{*}File"):
            name = file.attrib["Name"].replace("\\", "/")
            assert name not in listed, name
            listed.add(name)
            member = package.getinfo(name)
            data = package.read(member)
            assert len(data) == int(file.attrib["Size"]), name
            raw.seek(member.header_offset)
            header = raw.read(30)
            assert header.startswith(b"PK\x03\x04")
            assert int(file.attrib["LfhSize"]) == 30 + sum(struct.unpack_from("<HH", header, 26)), name
            expected = [node.attrib["Hash"] for node in file.findall("{*}Block")]
            actual = [
                base64.b64encode(hashlib.sha256(data[i:i+BLOCK_SIZE]).digest()).decode()
                for i in range(0, len(data), BLOCK_SIZE)
            ]
            if not data and expected:
                actual = [base64.b64encode(hashlib.sha256(b"").digest()).decode()]
            assert expected == actual, name
            block_count += len(expected)
            extracted = unpack_dir / name
            assert data == extracted.read_bytes(), name
        assert listed == payload, (listed - payload, payload - listed)
        print(f"{path}: {len(names)} parts, {len(payload)} payload parts, {block_count} SHA-256 blocks")
        return payload, names, content_types

old, rebuilt, old_tree, rebuilt_tree = map(Path, sys.argv[1:])
old_payload, old_names, old_types = verify(old, old_tree)
rebuilt_payload, rebuilt_names, rebuilt_types = verify(rebuilt, rebuilt_tree)
assert old_payload == rebuilt_payload, (old_payload - rebuilt_payload, rebuilt_payload - old_payload)
for name in sorted(old_payload):
    assert (old_tree / name).read_bytes() == (rebuilt_tree / name).read_bytes(), name
print("All payload files match byte-for-byte.")
print("Parts present only in CI:", sorted(old_names - rebuilt_names))
print("Parts present only in rebuild:", sorted(rebuilt_names - old_names))
with zipfile.ZipFile(old) as a, zipfile.ZipFile(rebuilt) as b:
    print("Changed shared footprint parts:", sorted(n for n in FOOTPRINT & old_names & rebuilt_names if a.read(n) != b.read(n)))
print("Changed resolved payload MIME types:", [(n, old_types[n], rebuilt_types[n]) for n in sorted(old_payload) if old_types[n] != rebuilt_types[n]])
