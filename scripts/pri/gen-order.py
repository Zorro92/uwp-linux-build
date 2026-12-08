#!/usr/bin/env python3
"""Write makepri's item order from MSBuild layout items and compiled XBF.

Pass --map LOCAL_ROOT CI_ROOT for each build root. MSBuild sorts by the
full source path, so map those paths to their CI equivalents before sorting.
"""
import argparse
import os
import re
import sys

# makepri qualifier names (and short forms) as they appear in file or folder names.
QUALIFIER = re.compile(
    r'^(scale|targetsize|altform|contrast|lang|language|theme|homeregion|layoutdir|layoutdirection'
    r'|dxfeaturelevel|dxfl|config|configuration|devicefamily)-[^_]+$', re.IGNORECASE)


def nls_key(path):
    """Approximates .NET's culture-sensitive string comparison on Windows (NLS, en-US), which
    Enumerable.OrderBy uses by default: case-insensitive, and hyphens and apostrophes carry no
    primary weight. Ties fall back to case-insensitive, then ordinal comparison."""
    low = path.lower()
    return (low.replace('-', '').replace("'", ''), low, path)


def is_qualifier(segment):
    return all(QUALIFIER.match(part) for part in segment.split('_'))


def item_name(package_path):
    """The PRI item a file belongs to: qualifier folders and name parts removed."""
    parts = package_path.replace('\\', '/').split('/')
    folders = [p for p in parts[:-1] if not is_qualifier(p)]
    name = parts[-1].split('.')
    if len(name) > 2:
        name = [name[0]] + [p for p in name[1:-1] if not is_qualifier(p)] + [name[-1]]
    return '/'.join(folders + ['.'.join(name)])


def ci_path(full, roots):
    full = os.path.normpath(full)
    for root, ci_root in roots:
        if full == root or full.startswith(root + os.sep):
            rel = os.path.relpath(full, root)
            return ci_root + '\\' + rel.replace('/', '\\')
    return None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('items')
    ap.add_argument('xbf')
    ap.add_argument('out')
    ap.add_argument('--map', action='append', nargs=2, required=True, metavar=('LOCAL_ROOT', 'CI_ROOT'))
    a = ap.parse_args()
    # Longest root first, so a nested mapped root wins.
    roots = sorted(((os.path.realpath(local), ci) for local, ci in a.map), key=lambda root: -len(root[0]))

    # 1. Embedded XBF: makepri numbers the EMBEDFILES items first, in the reverse of embed.resfiles' order
    #    (which the task sorts by ItemSpec, the .xbf path under obj/: the same as sorting the relative path).
    xbf = []
    for dirpath, _, files in os.walk(a.xbf):
        for f in files:
            rel = os.path.relpath(os.path.join(dirpath, f), a.xbf)
            xbf.append(rel.replace(os.sep, '\\'))
    if not xbf:
        sys.exit(f'gen-order: no files under {a.xbf}')
    order = [p.replace('\\', '/') for p in sorted(xbf, key=nls_key, reverse=True)]

    # 2. Layout files: filtered.layout.resfiles order (OrderBy full source path), one item per name.
    layout = []
    with open(a.items, encoding='utf-8-sig') as fh:
        for line in fh:
            line = line.rstrip('\r\n')
            if not line:
                continue
            full, target, exclude = (line.split('|') + ['', ''])[:3]
            if exclude.lower() == 'true':
                continue
            if target.lower().endswith('.xaml'):
                continue  # replaced by its .xbf (the targets' _LayoutFileXbfXaml)
            key = ci_path(full, roots)
            if key is None:
                sys.exit(f'gen-order: {full} is outside the mapped build roots; '
                         'its CI path (and so its place in the order) is unknown')
            layout.append((nls_key(key), target))
    if not layout:
        sys.exit(f'gen-order: no layout items in {a.items}')
    seen = set(i.lower() for i in order)
    for _, target in sorted(layout, key=lambda t: t[0]):
        name = item_name(target)
        if name.lower() not in seen:
            seen.add(name.lower())
            order.append(name)

    with open(a.out, 'w', encoding='utf-8', newline='\n') as fh:
        fh.write(''.join(i + '\n' for i in order))
    print(f'gen-order: {len(xbf)} embedded + {len(order) - len(xbf)} layout items -> {a.out}')


if __name__ == '__main__':
    main()
