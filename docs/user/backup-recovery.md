# Back up files, update safely and recover

Back up before changing application versions or Runtime. An AXF is executable
code; its private data lives separately under `/Data/<app-id>/`. Keep the matching
application version with the data if its format may change.

## Ordinary files and Runtime updates

1. Return from the application to Shell. Open **More → More → Disk → USB transfer**.
2. On the computer, copy the ordinary volume to a new dated folder. Include
   `/Data`, `/Documents`, `/Resources`, applications and both Settings files.
   Keep any maintenance archives already on the volume. Check the copy before
   considering the backup complete; a copy remaining on the same volume is not
   an independent backup.
3. Use an `.axrt` for this firmware revision with a newer Runtime version; normal
   **Update** rejects the installed version and downgrades. Copy it into
   `/System/Updates`, safely eject on the computer, return to Shell, select that
   exact package and confirm **Update**.
4. Wait for the result. Exit and reopen Aspex to activate the committed Runtime.
   Files and saved Settings remain in the ordinary FAT volume.

Only the inactive Runtime bank is replaced during an ordinary update. A rejected
package or failed commit does not mean the new Runtime became active. Reopen
Details or the displayed version before deciding what to retry. The permanent
Bootstrap carries an independent recovery Runtime; copying an AXRT does not
replace Bootstrap or install firmware.

For ordinary document/resource or private application-file restoration, first
back up the current files, close the application, and use USB to copy the chosen
backup files back. Resolve existing-name replacements deliberately. Restore a
compatible application/data pair; do not copy an old system or maintenance
directory wholesale over current metadata. Reopen the application and inspect
the actual restored data. This does not restore original-OS Programs or settings.

## Save maintenance history before replacing a helper

If this calculator already has a maintenance/archive helper, save its ownership
history **before selecting a replacement helper in Shell or confirming its
startup archive prompt**. Arming a helper changes its intent records. Runtime
updates and archive export do not automatically preserve older helper history.

Use a separately reviewed kit that explicitly enables **Save maintenance history
before update** for this calculator. Open its **Start.cmd** and wait for
**Current loading results selected**. The launcher handles the fixed Loader when
needed; a continuation kit reuses this connection's results without loading again.
Choose **Save maintenance history** once. Keep Manager
running and the calculator connected until the reading session has closed and
the saved output is complete. Follow the kit's return and power instructions in the
[short Windows guide](windows-readonly.md). Confirm normal original-system startup
before continuing on the calculator.

Retain `maintenance-history.json`, the complete output and trace folders, and
the loading results with your external backup. Only then select or arm the new
helper. This small file records the original intent and matching helper bytes;
it is not another full NAND backup and grants no update or deletion permission.
A first deployment with no previous maintenance helper does not need an invented
empty history file.

If capture fails, the helper differs, or the later backup/removal preparation
cannot verify the old helper's ownership, stop and preserve the files and logs.
Do not delete the old helper, edit the history, substitute another calculator's
artifact, or confirm another startup archive prompt to clear the error. History
cannot override conflicting current records. Selecting the helper on the
calculator is not automatically blocked by a missing PC artifact: complete this
step first.

## Saved original data and the FAT tree

Before replacing an existing helper, complete the maintenance-history step above.
The separate archive helper captures saved original-system files plus the
ordinary FAT tree. In a compatible environment, copy the supplied
`aspex-original-archive.axf`, safely eject and select it in Shell. Confirm the
startup archive prompt, return to the original OS and complete **normal OFF**.
At the next startup choose **EXPORT**, retain the exact capture directory name,
then enter its USB mode.

The packaged Manager offers **Saved original files and shared-volume backup**
with the same mount, capture and output fields. Use that page for the copy and
verification; the commands below are optional maintainer equivalents, not extra
steps or hashes that an ordinary user must enter:

```sh
AspexManager archive-copy --mount /mounted/calculator \
  --capture System/Maintenance/EXACT-CAPTURE-NAME --out /external/new-backup
AspexManager archive-verify /external/new-backup \
  --receipt-sha256 EXACT-LOWERCASE-64-DIGIT-HASH
```

On Windows, use `AspexManager.exe` and quote paths containing spaces. The Manager
uses the same copy/verify implementation and needs no separate Python install.
These commands read the mounted calculator volume, write the external backup,
and verify it; their receipt does not authorize conversion, unlink or firmware
installation. The device-side EXPORT step above is still required.

From the package's `maintenance/host` directory, with Python 3.12 or newer:

```sh
python -S -m migration.msc_archive copy --mount /mounted/calculator \
  --capture System/Maintenance/EXACT-CAPTURE-NAME --output /external/new-backup
python -S -m migration.msc_archive verify /external/new-backup \
  --receipt-sha256 EXACT-HASH-REPORTED-BY-COPY
```

Use the actual paths and reported hash. The output must be a **new directory on
a different filesystem**. The tools verify completion, copied payloads and a
second source-tree read; a read or flush error fails the operation and leaves
the partial output for diagnosis. Keep the helper/build identity and receipt
with the archive. [The full archive guide](../../migration/ARCHIVE_USER.md)
explains guarantees and host-specific durability reporting.

This proves the checked saved-file capture, not every previously unsaved edit,
a raw NAND clone or permission to convert/delete original files. The narrower
[read-only USB object backup](windows-readonly.md) is also available for original
Rev17818 calculators. Completing an independent backup of the active shared-volume
container uses the separately reviewed Windows procedure below.

## Complete original data backup in Windows

Use this procedure only with a **data-backup kit reviewed for this calculator**.
Its supplied launcher opens **Create a complete backup** with the existing
original NAND backup and verified v4 archive already selected. Current-connection
kits obtain the actual USB connection from this session's fully checked Loader
results; they do not permanently lock the backup to one PC socket. The
ordinary Manager launcher and a system-image inspection kit do not enable this
operation. Keep the supplied kit together; no Python installation or manual
permission-file editing is needed.

1. Open the supplied **Start.cmd** and follow its connection instructions.
   If this is a continuation package for the current session, it reuses the
   selected loading results without running the Loader again.
2. Wait for **Current loading results selected**. Manager checks those exact
   files and the actual connection before device reads. If selection is missing,
   stop and report it; do not find an older result folder yourself.
3. Select **Create complete backup** once. A kit that also selected a reviewed
   removal program instead shows **Create backup and removal preparation files**.
   Keep Manager running and the calculator connected until the final status.
4. Retain the complete output and trace folders. Follow the supplied return
   instructions. For USB-only operation, a confirmed successful return and
   worker exit are followed by disconnecting USB, reinstalling the batteries
   with the calculator off and pressing ON/C; do not wait for battery-powered
   Home while the batteries are absent. If return or worker state is unknown,
   keep the connection and do not repeat the request.

Manager independently reads the original logical data volume and checks its
file contents and directory identities against the verified v4 archive. It
also saves the complete active `ASPEXUSB.DAT` container. The archive running
inside that container excludes its own backing file to avoid recursive capture.
This does not take another raw NAND dump or replace the retained original backup.
The original acquisition port and device-instance records remain unchanged;
Manager still verifies the complete local raw backup and restoration proof.
Changing sockets does not turn missing acquisition logs or two-pass evidence
into proven evidence. Legacy fixed-port kits keep their existing restriction;
do not edit a permit to change it.

Keep any required verified pre-update maintenance history with the existing v4
archive, original backup and the following new outputs:

- `capture/census/active-container.dat`, the file inventory and census report;
- `capture/container-recovery.zip`, independently reopened and checked against
  the archived shared-volume files;
- the top-level `result.json`, loader results and separate trace folder. When
  selected by the supplied launcher, `cleanup/` also contains local removal
  preparation files; nothing is sent to the calculator for removal.

Only Manager's completed status and the **top-level** `result.json` confirm the
whole operation, including closure of the reading session. Partial capture files
are not a completed backup. On interruption, preserve both output folders. If
Manager is waiting for the USB worker to exit, or its browser page loses contact,
keep the Manager process running and the calculator connected; do not start
another operation. Wait for explicit worker-exit confirmation before closing or
reopening Manager, then follow the kit's recovery instructions.

The PC sends reads, not firmware-installation or deletion commands. The original
updater may nevertheless maintain internal storage during startup or return.
Successful backup and local preparation do not establish physical installation,
uninstallation or restoration acceptance.

For later removal preparation, use a reviewed complete-backup/removal kit whose
launcher explicitly selects your saved `maintenance-history.json` and binds its
independently retained digest. These selections are fixed by the launcher; the
page cannot replace them. Keep that file with the kit and backup; the ordinary
launcher does not search for it. Manager checks the history against the
newly read census before preparing removal. A missing, mismatched or conflicting
history stops preparation without deleting anything. Do not edit a permit to
force acceptance or treat a helper filename as ownership evidence.

## Verify saved removal proof and prepare the continuation

Complete removal has a fixed order: retain the verified external archive and
complete container backup; run the reviewed first removal stage and collect its
USB proof; use the separately prepared continuation and collect the final proof;
then use **Restore original system** with the retained complete original system
copies. Use the supplied package for each stage. Creating a continuation file on
the PC does not run that stage, and removing the Apps Catalog entry alone does not
uninstall Aspex. Keep the shared-volume backup outside the calculator: removing
the Aspex container also removes its applications and private data from the device.

When a reviewed kit offers **Collect USB proof** for an already-running finalizer,
do not run the Loader again. In current-connection mode, Manager finds exactly
one trusted finalizer HID endpoint and checks its full profile, INFO and
transaction identity while retaining the same handle. Preserve the connection
until proof collection and worker closure complete. The Loader procedure applies
when separately entering the original updater, not to this resident HID stage.


Manager's **Verify saved removal proof** section connects the existing two-stage
removal evidence workflow. Ordinary users use the supplied reviewed removal
launcher and retain the saved proof and complete external backup; do not create
review hashes or edit permits. The optional saved-file commands below are for
maintainers using the exact reviewed image and its independently retained digest. The image directory must contain `candidate.json`,
`admission.bin` and the reviewed SB; the USB output directory must retain all
five files produced by the proof reader.

```sh
AspexManager finalizer-verify --image /reviewed/image --image-sha256 REVIEWED-SB-SHA256 \
  --usb-output /saved/usb-output --backup /external/verified-backup
AspexManager finalizer-continue --image /reviewed/image --image-sha256 REVIEWED-SB-SHA256 \
  --usb-output /saved/usb-output --backup /external/verified-backup \
  --out /external/new-continuation.bin
```

The verifier reopens the actual image and embedded admission, every backup
payload, and both recorded USB reads. A successful first-stage check reports
`sealed-before-control-removal`; only that stage can prepare a new continuation.
The output is a new immutable package for the existing image builder, not an SB
firmware image. Existing output files are refused. A successful final-stage
check reports `controls-removed` and directs you to retain the evidence for the
separate original-firmware restoration gate.

These Manager actions operate on saved files. They do not start an updater,
connect to a running finalizer or install firmware. Actual physical activation
and restoration still require a separately accepted device/firmware profile
and complete backup admission. Rev17818 physical finalizer admission remains pending.
[The complete native USB model result](../development/finalizer-output-model-evidence.md)
records the two stages and the Manager check using their actual exported files.

## Recovery boundaries

System-firmware installation, updates and stock restoration use the
complete-copy candidate path described in
[Windows system transactions](../installation.md#reviewed-windows-updater-transaction).
Final physical acceptance is still pending. Ordinary Shell AXRT updates and
shared-volume file recovery remain as described above.

Keep the first installation's complete original system copies, the raw NAND
backup, every transaction and all attempt logs. These are separate from the
current user-data archive. Each system copy includes its full capacity and
original tail; later update preimages must not replace those first originals.
After removal, stock restoration must reproduce those complete originals, not
only the original SB prefix with an assumed FF suffix.

A reviewed system transaction checks the protected copies before erasing the
selected copy, then writes and reads back that copy in full before advancing.
The supplied launcher selects the exact inputs and permission; ordinary users
do not enter internal identifiers or edit configuration. A read-only backup
or a completed removal proof does not grant firmware-write permission.

If a system operation fails, keep USB connected and Manager open. Preserve the
entire transaction, saved originals and logs; do not delete pending records,
rerun the Loader or press Install/Resume again. Unknown worker state also means
stop and retain the connection. Only use a new recovery package reviewed for
the actual failure. That attempt rechecks the protected copies, then performs a
fresh erase and complete write from the beginning of the selected copy. It
cannot resume a partly programmed copy at the old sector cursor or silently
reuse the old permission. The former V1 `updater-recover` recipe is disabled.

Follow the package's explicit completion instructions. A successful readback or
accepted return request does not by itself prove normal startup or permission
to unplug. Do not automatically send another return or reset.

| Situation | Supported next step |
|---|---|
| Application error | Return to Shell, retain the exact AXF/version and reported status; inspect its private files before replacement |
| Preparation/migration error | Originals remain; Run stays blocked. Inspect Disk and free space, then use Retry data migration when its prerequisite is fixed |
| Missing volume with migration/retirement records | Preserve the records and recover the existing volume; Create must not replace it with a new empty disk |
| Dirty or interrupted USB session | Use the recovery steps below; preserve files and existing migration records |
| Complete uninstall / pure original firmware | Native two-stage removal and exact-stock restoration have passed on the Rev 19148 model. Manager exposes archive copy/verify, saved USB proof verification and continuation-package preparation; physical removal additionally requires the supported updater transport and actual device admission |

## Recover an interrupted USB session

Entering USB mode marks the disk as host-owned until safe eject completes. An
interruption can therefore show **Disk needs repair** even before a file copy
starts. Older builds show **Data migration incomplete**, error **12**, for this
same condition. This message alone does not mean the migration records are lost.

1. Choose **BACK**, then **MORE** until **DISK** appears. Open **DISK → USB
   transfer**. File and disk tools remain available while RUN is blocked.
2. On the computer, preserve accessible files and use its filesystem check/repair
   tool on the **Aspex USB volume**. Do not format the volume or delete migration
   records to clear the message.
3. When checking/repair finishes, safely eject that volume on the computer and
   wait for the calculator to return to its file browser.
4. Select **DISK → RETRY DATA MIGRATION**. Successful recovery shows **Data
   migration complete** in the browser. If an error remains, retain the files
   and exact error instead of creating a replacement empty disk.

[The native removal evidence](../development/finalizer-native-terminal-evidence.md)
binds the external backup, immutable stages, terminal controls and interruption
recovery. It does not make the read-only archive helper an uninstaller.

A full model NAND checkpoint restores the checkpoint's **old data timestamp**.
It is a maintenance recovery technique, not a lossless removal of Aspex from a
later live calculator. Initial Bootstrap setup and recovery belong to the
[maintainer deployment workflow](../installation.md); physical native deployment
still needs separate device acceptance.

[Quick start](quickstart.md) · [Files](files.md) · [简体中文](../zh-CN/backup-recovery.md)
