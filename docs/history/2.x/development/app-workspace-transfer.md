# Native App workspace transfer

For executable-bearing distributions introduced with Runtime 2.2, see
[Native App distribution](../../../development/native-app-distribution.md). This page also documents
the older workspace-only format, which remains useful for data backups.

The original OS exports an App as three independent length-delimited sections:
its typed `.hpapp` body, its Note, and its associated Program source. The F8/F7
wire contract is described in [the USB reference](../../../hardware/usb-contract.md).
The original F9 directory does not enumerate Apps; a complete existing-name
inventory is required before requesting an App through F8.

## Scope and data ownership

A resolved class-15 Aspex workspace body contains an `AXCA` schema-1 record followed by
application metadata and optional Catalog-owned `WSF1` workspace records. The
original SAVE/SEND serializer copies these bytes with the workspace. Separate
application-level files remain outside that App export. A legacy workspace-only
export therefore preserves its embedded private blobs, Note and Program, and
requires an already installed AXF. Runtime 2.2 reconstructs an executable-bearing
distribution for original SEND/F8, without permanently duplicating the code in
each installed workspace. Neither format copies every application-level file.

The shared [transfer parser](../../../../aspex_manager/app_transfer.py) validates the
outer object, all three section extents, the original typed-file header, the
Catalog body and every metadata record. It reuses the SDK metadata validator,
checks workspace record lengths and duplicate names, and preserves opaque
workspace data. A renamed transfer changes only the outer App name and
initializes the original sender's undefined header byte 9 to zero.

## Model restore preflight

`emulator/usb_import.py --restore-app` is a model-only acceptance tool. It requires
the exact Bootstrap build receipt and the current Rev 19148 integration profile.
Legacy workspace-only inputs require Bootstrap ABI 1.1 or later and an already
installed matching native application. Inputs carrying an AXF require Bootstrap
ABI 1.2 and Runtime 2.2 or later, and can introduce a previously absent application
ID. This restore command refuses to overwrite an existing App; package updates
use the distinct same-name receive contract described in the distribution guide.

Original App lookup has more aliases than the displayed name. Its matcher ignores
one leading `&` and equates spaces with underscores; built-in Apps also match
seven localized names. The [model adapter](../../../../emulator/app_restore.py) verifies
the original lookup functions by fingerprints and reads the resource tables to
include those aliases in collision detection. It does not call an original
function through the debugger. Immutable names are read from the same verified
boot image: the OS can leave their resource pages unmapped, and a debugger read
must not force a guest page-in. Live Catalog names and class pointers still come
from the running original OS.

After preflight, the tool sends the complete F7 App message once. It checks that
the original Catalog registered the new class-15 workspace before requesting F8
for that name: the stock type-2 sender does not safely handle a missing App.
All three sections must match, excluding only undefined wire header byte 9.
The adapter then rereads every preexisting native workspace and checks that its
content is unchanged. Normal original OFF/save follows; cold persistence needs
a separate fresh process.

For example, with an existing profile-gated model environment:

```sh
poetry run python emulator/usb_import.py \
  --out build/workspace-restore \
  --seed private/nand-checkpoint.bin.gz \
  --firmware private/aspex-runtime-rev19148.sb \
  --binary private/emugii/bin/qemu-system-arm \
  --binary-receipt private/emugii/build-receipt.json \
  --build-dir build/reproduced/bootstrap \
  --restore-app private/tally-export.f7 \
  --app-name TallyCopy
```

The paths above are local inputs, not files distributed in Git. Export an existing
workspace with the same runner's `--read-app Tally` mode. Keep the full `.f7`
response as the restore input, rather than only its `.body.bin` section.

This interface is not exposed as a physical-device restore operation. Host parser
tests alone do not establish original-OS import, cold-load or application-specific
data restoration; each requires actual model acceptance.

## Runtime 2.1 original-OS transfer record

The Rev 19148 model with Runtime 2.1.0 exported two previously saved Tally
workspaces through original F8. `Tally` contained a private count of 3;
`TALLYCOPY` contained 2. Both exported a 196-byte body, a 390-byte Note, and an
empty associated Program. The different `tally.dat` values occupied their own
`WSF1` records inside the App body.

The original F7 receiver then imported `TALLYCOPY` under the absent name
`TallyUSB`. Its F8 readback preserved all three sections, including the private
count of 2. The tool independently reread GraphPad, Tally, TALLYCOPY and Hello
World and found every preexisting native workspace unchanged. A normal original
OFF reached the verified save boundary with successful flush returns. The
application-level shared counter is not part of the App export; its separate
persistence and cold application launch need their own check.
