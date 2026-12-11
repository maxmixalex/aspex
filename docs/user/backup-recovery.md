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
3. Copy the intended `.axrt` update into `/System/Updates`. Safely eject on the
   computer, return to Shell, select that exact package and confirm **Update**.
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

## Saved original data and the FAT tree

The separate archive helper captures saved original-system files plus the
ordinary FAT tree. In a compatible environment, copy the supplied
`aspex-original-archive.axf`, safely eject and select it in Shell. Confirm the
startup archive prompt, return to the original OS and complete **normal OFF**.
At the next startup choose **EXPORT**, retain the exact capture directory name,
then enter its USB mode.

The packaged Manager offers **Saved original files and shared-volume backup**
with the same mount, capture and output fields. Its command-line equivalents are:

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
a raw NAND clone or permission to convert/delete original files. Windows users
on an original Rev17818 calculator instead have the narrower
[read-only USB object backup](windows-readonly.md).

## Recovery boundaries

| Situation | Supported next step |
|---|---|
| Application error | Return to Shell, retain the exact AXF/version and reported status; inspect its private files before replacement |
| Preparation/migration error | Originals remain; Run stays blocked. Inspect Disk and free space, then use Retry data migration when its prerequisite is fixed |
| Missing volume with migration/retirement records | Preserve the records and recover the existing volume; Create must not replace it with a new empty disk |
| Dirty or interrupted USB session | Keep evidence and inspect/repair the volume through the documented storage path; do not format merely to dismiss the error |
| Complete uninstall / pure original firmware | Native two-stage removal and exact-stock restoration have passed on the Rev 19148 model. The packaged Manager currently exposes archive copy/verify; physical removal additionally requires the supported updater transport, resident proofs and device admission |

[The native removal evidence](../development/finalizer-native-terminal-evidence.md)
binds the external backup, immutable stages, terminal controls and interruption
recovery. It does not make the read-only archive helper an uninstaller.

A full model NAND checkpoint restores the checkpoint's **old data timestamp**.
It is a maintenance recovery technique, not a lossless removal of Aspex from a
later live calculator. Initial Bootstrap setup and recovery belong to the
[maintainer deployment workflow](../installation.md); physical native deployment
still needs separate device acceptance.

[Quick start](quickstart.md) · [Files](files.md) · [简体中文](../zh-CN/backup-recovery.md)
