# Private application data in Aspex 3.0

A standalone AXF has a stable application ID. Its relative C filenames resolve
to `/Data/<8-digit uppercase hexadecimal ID>/` on the same FAT volume used by
Shell. For example, Tally has ID 8 and its private `tally.dat` resolves to
`/Data/00000008/tally.dat`; its separate shared counter is
`/Documents/tally.dat`.

Moving or renaming the AXF leaves private data in place. Two AXFs with the same
ID share the same private directory. An update should retain the ID and provide
any application-specific file-format migration it needs. Removing an AXF leaves
its data available for backup, inspection or later use.

`workspace:leaf` remains a compatibility alias to the same private namespace.
It no longer selects a distinct named original App copy. New source should use a
plain private leaf or an explicit `ASPEX:/` shared path. Old Catalog workspace
records and bank-backed files are migration inputs; the native migration adapter
preserves originals and blocks AXF launch until preparation succeeds. Shell disk
and file tools remain accessible if preparation fails.

See [file services](file-services.md) for stdio and ownership and
[historical ABI 1.5 workspaces](../history/2.x/development/workspace-storage-2.x.md) for the previous record
format. Back up both `/Data` and any public documents/resources needed by an app;
copying only the AXF copies executable code, not the user's files.
