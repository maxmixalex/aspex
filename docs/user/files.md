# Ordinary files and storage

The Runtime contains the file Shell; it is not a separately installed Files
application. AXFs are ordinary FAT files. Copying or inspecting one does not
execute it, and RUN does not register a per-application original App object.

| Location | Contents |
|---|---|
| `/Apps` | AXF applications |
| `/Data/XXXXXXXX` | Private data for a stable eight-digit hexadecimal app ID |
| `/Resources` | External application assets |
| `/Documents` | Shared documents and public example data |
| `/System` | Native environment state |
| `/System/Settings` | Saved Shell language, status and sorting preferences |
| `/System/Updates` | Default AXRT Runtime update location; other folders work too |

The SDK accepts `ASPEX:/Documents/file.txt`, `aspex:/Documents/file.txt` and
`/Documents/file.txt` as the same path. A relative leaf such as `note.txt` uses
the current app's private data directory. Renaming or moving an AXF does not
change its ID or this directory. Reusing an ID intentionally shares its data.

## Transfer and capacity

Use **DISK → USB TRANSFER**, copy files with the host's normal USB Mass Storage
support, then safely eject. The host and calculator cannot write the same FAT
volume at the same time. Model USB behavior and physical-device/host acceptance
are recorded separately in [compatibility](compatibility.md).

Genuine first use asks you to select and confirm a volume size: 32 MiB by
default, 16 MiB, 64 MiB or a custom whole-MiB value. Cancelling leaves file/disk
tools available but keeps RUN blocked until preparation completes. An existing
volume is never silently replaced. Existing or damaged migration/cleanup records
also block CREATE; recover the original volume and retry. The backend checks
actual representation and available space for creation and growth.

**Disk → Disk information** has separate pages for the Aspex FAT volume and
original storage. Both show used/total, the used percentage and an occupancy
bar; PREV/NEXT or Left/Right changes page. The Aspex page also shows free space
and filesystem state. Used is the valid total minus its own free count. Unknown
readings show `--`; they are not zero. Compact sizes use `B` for bytes, `K` for
whole KiB and `M` for MiB rounded down to one decimal place. These are
filesystem/allocator counts, not the physical NAND capacity.

| Storage category | Meaning |
|---|---|
| Active Aspex volume | Its total/free describe space inside the current FAT container. Deleting an ordinary file frees FAT space inside it. |
| Current container in original storage | The container itself occupies original storage, including FAT space that is free inside it. The two views overlap and must not be added. |
| Historical/inactive containers | Migration or replacement growth may retain old or pending container files outside the active FAT volume. They consume original storage separately. |
| Migration originals/backups | Preserved original files and backups may coexist with migrated copies. Their retention is part of the migration/recovery procedure. |
| Original-system reserve/metadata | Protected reserve, when reported, is included in original free space. It is not additional space or separately classified NAND metadata. |

The original-storage page lists the active Aspex container, old containers and
backups, other data, free space including reserve, and protected reserve. These
rows require provider readings; an unavailable category shows `--`. A segmented
bar appears only when all occupied categories reconcile with the allocator's
used total. Protected reserve is a subset of free space and must not be added
again. Keep recovery artifacts until the corresponding migration/cleanup
operation has been validated. Deleting files inside Aspex does not automatically
shrink the outer container or reclaim old containers.

Compatible new geometry can grow in place. A legacy volume may need an inactive
replacement copy, requiring space for that copy while retaining the old volume.
If a grow operation fails, follow its error and verify the current capacity;
no successful growth is reported until the backend commits it.

[Settings](settings.md) controls the capacity status bar. A normal AXRT update
keeps this ordinary file volume, including `/System/Settings`. The preference
format and write-failure behavior are documented there.

## File operations

Select/mark items, COPY or MOVE, enter the target directory and PASTE. Files are
streamed in bounded buffers; folder traversal uses heap frames. Destination
collisions keep the existing file. A mid-copy failure may leave a partial new
folder; sources are retained. DELETE requires confirmation and removes folder
contents. See the [complete controls](manual.md).

For AXRT updates, inspect the selected file and confirm UPDATE. This commits a
validated inactive Runtime bank. Exit and reopen Aspex to activate it. Ordinary
AXF changes do not use the Runtime update protocol.

Old `exchange:` and `workspace:` SDK prefixes remain compatibility aliases.
Historical `.axapp`, `.hpapp` and Program carrier tools are retained for migration
and old-format analysis, not as the normal 3.0 distribution path.
