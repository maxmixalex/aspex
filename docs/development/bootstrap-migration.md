# Bootstrap removal and persistent-object migration

Removing AXRT and removing the Bootstrap are different operations. A disabled
or absent Runtime leaves the permanent Bootstrap available to load native App
objects and display their `OFF` or `NO RT` state. Restoring the original system
image removes the native App class and four compiled command descriptors. Those
references must be migrated before the original OS reads the saved workspace.

The `migration` package implements the file-format transformation and recovery
archive. Physical Bootstrap removal has not passed device acceptance. Its model
receipt is a gate for a separately observed original-updater test; generating a
plan alone does not establish a successful uninstall.

## What is preserved

The input is an exact inventory of files read through the original filesystem,
including `calc.settings`, typed objects, AXRT and AXF banks, journals, shared
application files, and otherwise unrecognized resource files. A Connectivity
Kit/F9 object list is insufficient: it does not enumerate every persistent root
or every executable required by a deduplicated native App.

| Persistent content | Transformation |
| --- | --- |
| Native class-15 App | Replace its active object with an empty original Function workspace under the same filename; retain its numeric settings. Archive the complete native object, including workspace records and any distribution envelope. |
| Associated App Note and Program | Keep the files and association; migrate compiled command bindings in the Program as described below. |
| Compiled calls to `ASPEX`, `ASPEXCTL`, `ASPEXPUT`, `ASPEXRT` | Replace the bound descriptor with an ordinary identifier callee. Keep arguments, nested expressions, original Program source and symbol data. |
| History and Ans | Apply the same expression transformation inside the original settings records. |
| Original Apps, Programs and values with no native dependency | Keep their bytes unchanged after validating their supported typed layout. |
| AXRT/AXF banks, journals, private files and other resources | Keep their bytes unchanged as inert recovery data. Removing an execution dependency does not require deleting its data. |

A Function placeholder cannot execute the former native application or expose
its private workspace as Function data. The exact original bytes remain in the
recovery archive. A Program whose source calls Aspex still requires Aspex to
perform that operation; the migration makes its saved representation loadable
without a missing built-in descriptor. It does not rewrite user algorithms or
invent a stock implementation of the native function.

There are two distinct locations for native data after this operation. Separate
private files, such as `U00000005_page1.dat` and `U00000008_tally.dat`, remain
unchanged in the calculator's `A:\data` volume, alongside the inactive executable
banks. The original native `.hpapp` object itself is replaced in that volume;
its exact serialized workspace/WSF records survive in the external `recovery.axm`
archive under `sha256/<original-file-sha256>`, identified by the manifest's exact
UTF-16 filename. Reinstalling native execution alone does not restore those
replaced object records. Recovery must restore the archived original App object
with its matching private files and executable resources. Keep the archive
until that recovery has been verified. There is no second hidden on-device copy
of the replaced App object in this migration format.

No filename prefix proves ownership. A future optional purge must follow valid
package journals and explicit resource ownership, and preserve recoverable user
data until the owner chooses to remove it.

## Exact format boundary

The supported profile is the pinned original Rev 19148 ARM image, SHA-256
`1eed3bed373d8721d7ba79aa9d217a18fe40e475dff5395ccf532e0d15b26cc5`.
The planner obtains the original Function template and settings format tag from
that locally supplied image. No original template or firmware bytes are stored
in the source repository.

The host parser and target C converter walk the serialized expression graph;
they never search arbitrary bytes for command names. A string or an unrelated
Program named `ASPEX5` is not an extended command binding. Bounds, child counts,
UTF-16 command names and record lengths are checked before transformation.
Traversal uses explicit stacks rather than the host or target call stack.
Unrecognized object types, unknown App schemas, unresolved Catalog filenames,
and unclassified saved view/editor state block removal.

The original inactive Home view is a special fixed record: four `ff` bytes
followed by sixteen zero bytes. The classifier accepts that exact 20-byte
marker and preserves it unchanged; it does not treat arbitrary nonempty view
records as safe. Nonzero trailing words, different lengths and a saved editor
still block removal. This layout was observed in a complete original-filesystem
capture after ordinary Home navigation and normal save, and checked against the
original settings reader. Both the Python and target C implementations enforce
the same boundary.

The Python classifier validates the complete immutable inventory before the C
converter is used. The C converter is the bounded target implementation of the
approved transformations; it is not an alternative, less strict classifier of
untrusted native metadata.

## Recovery archive and plan

An observer capture uses `AXMFILE1`: exact original UTF-16 filename code units,
FAT attributes, lengths and file contents. Its separate capture receipt records
successful directory termination and exact file reads. It is a recovery input,
not another application or distribution format.

Given a completed capture and the pinned locally obtained stock image:

```sh
poetry run python -m migration plan capture/snapshot.bin \
  --stock-image /path/to/original/firmware.sb \
  --capture-receipt capture/capture-receipt.json \
  --output recovery.axm
poetry run python -m migration inspect recovery.axm
```

The planner also writes an archive when classification is incomplete, then exits
with status 2. Such an archive is useful for recovery and further inspection;
it cannot authorize a Bootstrap-removal update. Existing output archives are
never silently replaced.

The ZIP archive stores each original and proposed replacement by SHA-256,
deduplicates identical blobs, and includes an exact manifest. Reopening an
archive validates its complete member set, hashes, raw names, profile and every
transformation against the current parser. It preserves resources even when a
native workspace no longer contains an embedded executable. Keep recovery
archives private: they contain user data and locally extracted original-system
template bytes.

## Model removal gate

Before a system-image change, `migration.receipt` requires:

1. The pre-migration capture exactly matches every original file in the archive.
2. Every persistent typed root is classified and every proposed transformation
   has been applied exactly; no file was added, omitted or unexpectedly changed.
3. A complete post-migration inventory contains zero native class-15 objects and
   zero bound extended-command descriptors.
4. Both original cache and media flushes succeed.
5. The model is stopped without a later ordinary save rewriting old live state.
6. The archive, both captures, closed NAND, base image and original target image
   match the receipt's hashes.

The last save condition matters: transforming files while the original OS still
holds earlier objects in memory is not sufficient. Normal shutdown can serialize
those earlier objects again. The controlled migration must flush its verified
file changes, stop that session, and cold-boot the intended system without an
intervening normal save.

Receipts are integrity and reproducibility records, not signed authorization or
physical-device evidence. A NAND copy used to reproduce this model experiment
does not replace the file-level recovery archive or establish that a hardware
update preserves data.

`tools/model_deploy.py` continues to reject Bootstrap-to-stock updates without
that complete evidence. Its model-only removal invocation adds four paths to
the existing deployment command:

```sh
poetry run python tools/model_deploy.py \
  --base /path/to/current-aspex.sb \
  --target /path/to/original/firmware.sb \
  --updater /path/to/original/updater.sb \
  --binary /path/to/qemu-system-arm \
  --binary-receipt /path/to/build-receipt.json \
  --seed /path/to/stopped-migrated-nand.bin \
  --migration-receipt /path/to/removal-receipt.json \
  --migration-archive /path/to/recovery.axm \
  --migration-before /path/to/before/snapshot.bin \
  --migration-after /path/to/after/snapshot.bin \
  --out /path/to/new-removal-run
```

These paths are explicit local evidence, not downloadable project fixtures.
The tool revalidates the archive and both inventories, checks the closed raw
NAND geometry and hashes, then checks the installer's actual copied-medium hash
again before its first original system-sector write. It creates a new working
NAND and leaves the supplied stopped seed unchanged. There is no force option
that replaces these checks. A successful system-drive readback still requires
subsequent original-OS cold-boot and user-content acceptance.

## Validation

```sh
poetry run python -m unittest tests.test_migration tests.test_migration_c
```

These tests compare the Python and production C transformations, exercise
nested expressions, malformed records and allocation failures, and check exact
archive round trips. The target C converter releases all owned allocations on
failure and emits no partial successful result. Whole-system boot and hardware
acceptance must be recorded separately from these format contracts.

## Recorded model acceptance, 6 December 2026

The populated, previously accepted Runtime 2.1 model workspace passed the
complete removal sequence with the production C converter. The captured
extended inventory contained 152 files, five native workspaces, their Notes, Programs,
settings/history, private Tally and GraphPad data, and installed AXRT/AXF banks.
The host classified every file, wrote and flushed the recovery archive, then
reopened it and revalidated every original before a normal model F1 key permitted
target migration. The target changed 13 typed files; the second complete inventory
matched every planned byte and attribute, with zero native App classes and zero
remaining bound native commands. All 62 Program/App-Program source and symbol records were
preserved. Original cache and media flushes returned zero, then the model was
stopped without an intervening ordinary save.

The original updater read the accepted base before writing 151 changed sectors
on each of the three system-tagged drives. Complete readback matched the pinned
original SB on every drive. It issued no user-data-drive writes and did not
format that volume. A fresh process booted the byte-exact original Rev 19148
image, loaded all 20 Catalog entries and opened migrated GraphPad through the
original Function class. The original USB sender exported each of the five
migrated Apps twice: every body matched its planned placeholder and every Note
matched its pre-migration bytes. Home evaluated `7*6` as `42`; the ordinary save
passed the live original-code/flush observer, and another fresh process retained
that history and the selected workspace. The original Program Catalog remained
usable. An ordinary `ASPEX5` Program was installed and saved before migration;
its entire typed file remained byte-identical, and normal RUN under pristine
stock displayed `5` for its `2+3` calculation. The migrated GraphPad placeholder
accepted `F1(X)=X` and plotted the straight line through the original Function
implementation. Its existing native private page file remained unchanged in
the migration inventory.

The private acceptance bundle records source, compiler, emulator, firmware,
archive and NAND hashes, full wire traces, both inventories and screenshots.
Its exact before/after file verification covers private resources; subsequent
stock USB readback covers the five Apps and Notes. This fixture does not claim
that every possible saved view or arbitrary application layout is classified,
or that an unknown physical firmware is compatible. Rev 17818 hardware still
needs its own verified ARM image and recovery acceptance.


## Populated 2.2 exchange-state acceptance

A separate final run began with the immutable Runtime 2.2.3 / Files 1.0.1
common base. Its original-updater inventory contained 182 files, including the
4,198,400-byte exchange container and two still-pending complete App objects.
The experiment added 11 explicitly identified helper/control files. The five
changed setup files were the original settings and installer staging/journals;
all other 177 original files remained byte-identical at that boundary.

The verified pre-migration archive held 193 files. The target C converter applied
15 transformations: ten native workspaces, including its own helper workspace,
and five compiled command bindings. A complete after-inventory matched the
plan, all native dependencies were absent, and original cache/media flushes
returned zero. One original long-name API truncated an unusual UTF-16 filename;
the capture bound its original raw directory name to the short alias, attributes,
length and exact content hash before the archive was approved. No file was
identified from its contents alone. The archive SHA-256 is
`b97fa36edc17a65295cc49110fef738f45e829060da69adc0ed90e519afb5f27`.

The original updater restored the pinned stock system, followed by two
independent stock cold boots with normal OFF between them. The explicitly added
ordinary `ASPEX5` control returned 5. A migrated GraphPad entry opened the
original Function application and plotted `F1(X)=X`. The second process was
closed without a subsequent normal SAVE; persistence of that newly entered
formula is not claimed.

A final independent logical-volume readback contained all 193 expected files
and four additional empty original Program companions. Of the 193, 191 were
byte-identical. Parsing the other two established that `calc.settings` retained
its fixed configuration, App/Program name sets, history, Ans and remaining
records; only the App and Program ordering changed. `ASPEX5` retained exact
source/symbol data and expression-tree semantics; six serialized child-pointer
addresses were regenerated with the same presence structure. Each extra
30-byte companion parsed as an empty original Program. Their unusual names
were retained as observed; their cause remains unresolved.

The entire exchange container retained SHA-256
`cc3bcd7741c2a5597527f37adc6424448e1210f2ba3a21d1a09da61d026cd09e`,
and all separate private resources remained exact. The final inventory had
zero native execution dependencies. As above, converted App workspace bodies
and embedded private records survive in the external recovery archive, while
separate private files remain on the original volume. This result covers this
precise 2.2.3 branch; it is independent of subsequent 2.2.4 USB tests and does
not establish physical removal or restoration on Rev 17818.
