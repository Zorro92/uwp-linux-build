# Comparing results

- `scripts/compare/compare-packages.py [--keep DIR] a.msix b.msix`: unpacks both packages and
  compares every part byte for byte, skipping `AppxSignature.p7x`; reports `AppxBlockMap.xml`,
  `[Content_Types].xml`, and `AppxMetadata/CodeIntegrity.cat` separately. Exits 0 only if every
  payload part is identical.
- `scripts/pkg/verify-package.py a.msix b.msix a-tree b-tree`: checks ZIP CRCs, block-map hashes,
  and payload files across two packages.
