#!/usr/bin/env python3
"""compare-packages.py: compare two MSIX/APPX packages file by file.

usage: compare-packages.py [--keep DIR] [--pe-timestamps] <a.msix> <b.msix>

Unpacks both packages and compares every part byte for byte (the uncompressed content, so ZIP
timestamps, compression and entry order don't count). AppxSignature.p7x is skipped (it differs with
every signing). The package footprint (AppxBlockMap.xml, [Content_Types].xml,
AppxMetadata/CodeIntegrity.cat) is reported separately from the payload, because it changes whenever
the payload, its order or the packer does.

Prints one line per payload part that differs or exists on one side only, then a summary.
Exit status: 0 when every payload part is identical, 1 when not, 2 on bad input.
With --keep DIR, the unpacked trees are left in DIR/a and DIR/b for a closer look.
With --pe-timestamps, a PE file (.exe/.dll) that differs is compared again with its link time stamps
(COFF header and debug directory), header checksum and CodeView PDB GUID/age zeroed: lld-link stamps the wall-clock time unless
told otherwise, so two links of the same code differ there. Such files are reported as
"timestamp-only" and count as identical for the exit status; every other difference still fails.
"""
import argparse
import hashlib
import struct
import sys
import tempfile
import zipfile
from pathlib import Path

SIGNATURE = 'AppxSignature.p7x'
FOOTPRINT = ('AppxBlockMap.xml', '[Content_Types].xml', 'AppxMetadata/CodeIntegrity.cat')


def unpack(package, dest):
    """Extracts every file part; returns {part name: path}. Names are compared as stored (the
    packers write forward slashes; percent-encoding is left as is on both sides)."""
    parts = {}
    with zipfile.ZipFile(package) as archive:
        bad = archive.testzip()
        if bad is not None:
            sys.exit(f'{package}: CRC error in {bad}')
        for info in archive.infolist():
            if info.is_dir():
                continue
            name = info.filename
            if name in parts:
                sys.exit(f'{package}: duplicate part {name}')
            target = dest / name
            if not target.resolve().is_relative_to(dest.resolve()):
                sys.exit(f'{package}: part name leaves the folder: {name}')
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(archive.read(info))
            parts[name] = target
    return parts


def pe_without_timestamps(data):
    """The PE image with the COFF TimeDateStamp, the optional header CheckSum and every debug directory
    entry's TimeDateStamp set to zero; None if it isn't a PE image this understands."""
    try:
        if data[:2] != b'MZ':
            return None
        pe = struct.unpack_from('<I', data, 0x3c)[0]
        if data[pe:pe + 4] != b'PE\0\0':
            return None
        out = bytearray(data)
        coff = pe + 4
        sections, opt_size = struct.unpack_from('<H', data, coff + 2)[0], struct.unpack_from('<H', data, coff + 16)[0]
        struct.pack_into('<I', out, coff + 4, 0)
        opt = coff + 20
        magic = struct.unpack_from('<H', data, opt)[0]
        struct.pack_into('<I', out, opt + 64, 0)  # CheckSum
        dirs = opt + (96 if magic == 0x10b else 112)
        debug_rva, debug_size = struct.unpack_from('<II', data, dirs + 6 * 8)
        table = opt + opt_size
        for i in range(sections):
            va_size, va, raw_size, raw = struct.unpack_from('<IIII', data, table + 40 * i + 8)
            if debug_size and va <= debug_rva < va + max(va_size, raw_size):
                start = raw + debug_rva - va
                for entry in range(start, start + debug_size, 28):
                    struct.pack_into('<I', out, entry + 4, 0)
                    kind, size, pointer = struct.unpack_from('<III', data, entry + 12)[0], \
                        struct.unpack_from('<I', data, entry + 16)[0], struct.unpack_from('<I', data, entry + 24)[0]
                    # CodeView (RSDS): the PDB GUID and age are derived from the link, like the stamp.
                    if kind == 2 and size >= 24 and data[pointer:pointer + 4] == b'RSDS':
                        out[pointer + 4:pointer + 24] = bytes(20)
        return bytes(out)
    except struct.error:
        return None


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main():
    ap = argparse.ArgumentParser(description=__doc__.split('\n\n')[0])
    ap.add_argument('a', type=Path)
    ap.add_argument('b', type=Path)
    ap.add_argument('--keep', type=Path, help='leave the unpacked trees in KEEP/a and KEEP/b')
    ap.add_argument('--pe-timestamps', action='store_true',
                    help='report PE files that differ only in link time stamps as timestamp-only')
    args = ap.parse_args()
    for package in (args.a, args.b):
        if not zipfile.is_zipfile(package):
            print(f'{package}: not a ZIP package', file=sys.stderr)
            return 2

    with tempfile.TemporaryDirectory(prefix='compare-packages.') as tmp:
        root = args.keep or Path(tmp)
        for side in ('a', 'b'):
            if (root / side).exists():
                print(f'{root / side} already exists', file=sys.stderr)
                return 2
        a = unpack(args.a, root / 'a')
        b = unpack(args.b, root / 'b')

        skipped = {SIGNATURE} | set(FOOTPRINT)
        payload = sorted((a.keys() | b.keys()) - skipped)
        counts = {'identical': 0, 'timestamp-only': 0, 'different': 0, 'only in a': 0, 'only in b': 0}
        for name in payload:
            if name not in b:
                status = 'only in a'
            elif name not in a:
                status = 'only in b'
            elif a[name].read_bytes() == b[name].read_bytes():
                status = 'identical'
            else:
                status = 'different'
                if args.pe_timestamps and name.lower().endswith(('.exe', '.dll')):
                    left = pe_without_timestamps(a[name].read_bytes())
                    if left is not None and left == pe_without_timestamps(b[name].read_bytes()):
                        status = 'timestamp-only'
            counts[status] += 1
            if status == 'different':
                print(f'different\t{name}\t{a[name].stat().st_size} vs {b[name].stat().st_size} bytes\t'
                      f'{digest(a[name])[:16]} vs {digest(b[name])[:16]}')
            elif status != 'identical':
                print(f'{status}\t{name}')

        print(f'a: {args.a}\nb: {args.b}')
        print('Payload: ' + ', '.join(f'{k}={v}' for k, v in counts.items()) + f' (of {len(payload)} parts)')
        for name in FOOTPRINT:
            if name in a and name in b:
                state = 'identical' if a[name].read_bytes() == b[name].read_bytes() else 'different'
            elif name in a or name in b:
                state = 'only in a' if name in a else 'only in b'
            else:
                state = 'absent in both'
            print(f'Footprint {name}: {state}')
        print(f'{SIGNATURE}: not compared (present in a: {SIGNATURE in a}, b: {SIGNATURE in b})')
        if args.keep:
            print(f'Unpacked trees kept in {root}/a and {root}/b')
        ok = counts['identical'] + counts['timestamp-only'] == len(payload)
        if not ok:
            print('RESULT: payload differs')
        elif counts['timestamp-only']:
            print('RESULT: every payload file identical apart from PE link time stamps')
        else:
            print('RESULT: every payload file identical')
        return 0 if ok else 1


if __name__ == '__main__':
    sys.exit(main())
