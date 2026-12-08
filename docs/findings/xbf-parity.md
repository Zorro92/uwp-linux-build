# XBF parity with Windows CI

## Result

The XAML compiler with the XbfKit port (`patches/muxc/xbfkit/`, `patches/xbfkit/`) compiles all 44
XBF files of the reference C# XAML + NativeAOT app on Linux. **40 of 44 are byte-identical to
Windows CI's.** The other 4 differ by 10–12 bytes each because CI's `genxbf.dll` adds one extra
entry to `SeenNameDirectives` (`"6"`, `"15"`, or `"2"`).

In those 4 files, CI's `VisualStateGroupCollection` runtime data lists the first group's
`x:ConnectionId` value as a name. `SeenNameDirectives` only pre-registers names for deferred lookup,
and nothing looks up `"6"`, `"15"`, or `"2"`, so the entry is harmless. The XbfKit port writes the
clean list.

## Why byte identity with CI is impossible there

CI's `genxbf.dll` adds that stray entry **at random per run**: two Windows CI runs of the reference
app differed from each other on those 4 pages even though their XAML did not change between the two
commits. No deterministic emulation exists. Compare XBF against CI with that entry in mind (40/44
was the expected result on the reference app).

## PRI

Given CI's XBF, `pri-rs` with the generated item order rebuilt CI's `resources.pri` byte for byte
(392,928 bytes, 97 items) on two commits of the reference app. With Linux-compiled XBF,
`resources.pri` differed only in those 4 embedded values. Rule and proof:
[pri-order.md](pri-order.md).

## Coverage limits

The port covers the XAML features used by the reference app. Anything the XBF writer does not
implement stops the build with a `GenXbfException`, reported as a build error rather than silently
wrong output. Untested features: see [../open-questions.md](../open-questions.md).
