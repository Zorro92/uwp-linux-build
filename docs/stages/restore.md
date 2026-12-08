# restore

**Hook:** optional `restore(work)` function in the app profile's `profile.py`

Runs first in a build (1200 s timeout). If the profile does not define `restore`, the stage succeeds
as a no-op.

Use `restore(work)` to fetch or stage prebuilt dependencies the app expects before native build
steps or `dotnet build` run (for example, pinned release assets or local NuGet feeds). Verify
downloads against pinned SHA-256 digests and cache them under `$UWPLB_STATE_DIR/downloads/` so
rebuilds need no network and survive upstream server outages. For pinned NuGet packages, hooks can
call `work.restore_framework(id, version, sha256, directory, *members)` (see
[../profiles.md](../profiles.md)).
