# GraphPad 2.x workflow (historical)

GraphPad is an independent native sketch sheet for short diagrams, pixel drawings and persistent visual notes. Its source is `apps/src/graphpad.c`; it uses the same public service table available to third-party applications.

## Controls

| Key | Action |
|---|---|
| Arrow keys | Move one cell; draw or erase while that mode is active |
| F1 — DRAW | Toggle drawing mode; marks the current cell when enabled |
| F2 — ERASE | Toggle erasing mode |
| F3 — UNDO | Swap with the previous stroke or clear operation; press again to redo |
| F4 — CLEAR | Clear the page; undo remains available |
| F5 — SAVE | Save and read back a complete new page |
| F6 — EXIT, or ON/C | Return to the original operating system |

The page is 120 × 48 monochrome cells, displayed at twice that size on the original G0 surface. The header shows the current mode and whether the drawing has unsaved changes. Exit does not silently overwrite the saved page: press SAVE to keep a change.

The Rev 19148 key codes were observed through ordinary front-panel input and read-only entry/return tracing in the original OS: F1–F6 are 0–5, Up is 9, Right 10, Left 14, Down 15 and ON/C 46. The public ABI names these codes.

## Persistence

The app owns two private named files, `page0.dat` and `page1.dat`. Each contains a format/version marker, sequence, dimensions, cursor position, pixels and CRC32. Startup selects the newest complete valid page. Save writes the other bank and verifies it by reopening and reading it before recording success. A failed save leaves the previous bank available.

Application updates preserve its numeric identity and private file namespace. Disabling or removing the application does not delete these page files; reinstalling the same identity recovers the saved drawing. User Programs and original Function data are separate from this namespace.

## Build and install

Build with `apps/build.py`. The manifest declares a GUI entry, ABI 1.4, display name, description and 16 × 16 icon. `make_installer.py` packages the AXF as ordinary Program source for the original USB Program receiver:

```sh
python apps/tools/make_installer.py dist/apps/graphpad-1.0.0.axf \
  --name AXCHUNK --stream --out dist/installers
```

After the original Program installation flow completes, use the original Apps Catalog to start GraphPad. See [installation](../../../installation.md) for the verified model workflow and [acceptance](../acceptance/2.0.3.md) for run-specific results.
