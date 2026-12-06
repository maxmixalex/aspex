# Ordinary files in Aspex 3.0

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

Initial native preparation creates a 32 MiB volume when no volume exists and
space is available. DISK displays the FAT capacity and free space, plus the
original filesystem's available space. Create/grow supports 16/32/64 MiB choices
and a custom whole-MiB value. The backend checks actual representation and space
limits. It never treats all physical NAND capacity as free user storage.

Compatible new geometry can grow in place. A legacy volume may need an inactive
replacement copy, requiring space for that copy while retaining the old volume.
If a grow operation fails, follow its error and verify the current capacity;
no successful growth is reported until the backend commits it.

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
