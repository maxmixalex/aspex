# Aspex 3.0 Shell manual

Open the single **Aspex** item in the original Apps Catalog, or press
**ALPHA + APPS**. The Runtime stays resident while its Shell launches native
applications. An application's return restores the current directory and selection.
ON/C in the Shell exits the session and returns to the original OS.

## Display and navigation

The 256×127 managed display shows the title, available FAT space, `ASPEX:` path,
Name/Type/Size columns, file icons, selected row, marks and scrollbar.
Application metadata can provide the selected row's icon and a larger Details icon.

| Input | Action |
|---|---|
| Up / Down | Move selection; cross a page boundary when necessary |
| Left | Parent directory |
| Right / ENTER | Open directory, RUN AXF, UPDATE AXRT or preview another file |
| `+` / `−` | Next / previous page |
| ALPHA | Toggle the selected item's mark |
| SHIFT / F6 MORE | Next softkey page |
| DELETE | Confirm deletion of selection or marked items |
| ON/C | Exit Shell; cancel/back inside a modal operation |

The seven-row cache does not limit the number of directory entries. Sorting
always places directories first. Available orders are name, type, ascending size
and newest modification time.

## Six softkeys

| Page | F1 | F2 | F3 | F4 | F5 | F6 |
|---|---|---|---|---|---|---|
| 1 | OPEN / RUN / UPDATE | MARK | COPY | MOVE | MENU | MORE |
| 2 | PASTE | RENAME | DELETE | MKDIR | TREE | MORE |
| 3 | SORT | DETAIL | VIEW | DISK | EXIT | MORE |

MENU exposes the same operations plus MARK ALL and CLEAR MARKS. Marks belong
to the current directory. COPY or MOVE captures the marked items, or the current
item when none are marked. Navigate to the destination and choose PASTE.
Existing destinations are retained and a collision is reported; there is no
silent overwrite. A failed recursive copy can leave a partial new destination,
while retaining its source. Inspect that destination before retrying.

DELETE asks for confirmation and includes folder contents. RENAME and MKDIR
open the name editor. Press ALPHA then a physical letter key, or type digits
directly. The visible grid offers common punctuation and letters: arrows choose,
ADD inserts, DEL removes, CASE changes letter case, CLEAR empties the name,
OK/ENTER accepts and BACK cancels. FAT filename limits still apply.

TREE is a hierarchical directory picker. OPEN enters a branch, UP returns to
its parent, ROOT returns to `/`, PREV/NEXT pages folders and USE accepts the
shown directory. ON/C cancels the picker.

## Run, inspect and preview

RUN validates and loads the selected AXF directly. The file can be in any
accessible FAT directory. A normal return closes application handles and frees
application-owned allocations and image memory before the Shell resumes.
The Shell shows launch errors or a nonzero application return value.

DETAIL shows the actual file size, FAT modification time and available package
name, version, icon and requirements. An AXF is not executed merely to inspect it.
VIEW previews text with wrapped pages; non-ASCII bytes are shown as dots.
PREV/NEXT move through the preview, TOP returns to byte zero and BACK closes it.

## Disk and updates

DISK offers USB transfer, capacity information, original OS free space,
create, grow and, when native migration is configured, RETRY DATA MIGRATION.
Initial preparation defaults to 32 MiB. Existing volumes are not automatically
reformatted or enlarged. Growth is explicit and preserves files; insufficient
space reports an error without pretending the requested capacity was obtained.

USB transfers ownership of the FAT volume to the host. Safely eject it before
returning to calculator-side file operations. Dirty media must be checked and
repaired before normal writes resume.

Select an AXRT and confirm UPDATE to validate and transactionally commit the
inactive Runtime bank. The current session keeps its executing Runtime;
exit and reopen Aspex to activate the update. Bootstrap retains its immutable
recovery Runtime independently of mutable Runtime banks.

If preparation/migration fails, the Shell reports that originals remain and
blocks RUN. File and disk tools stay available. Retry through DISK, or grow/create
the volume successfully to trigger another attempt. See [deployment](../installation.md)
and the [current acceptance record](../acceptance/3.0.0.md).
