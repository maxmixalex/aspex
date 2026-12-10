# Aspex Shell manual — 3.1 development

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
| SHIFT / F6 (`1/3 >`, `2/3 >`, `3/3 >`) | Next softkey page |
| DELETE | Confirm deletion of selection or marked items |
| ON/C | Exit Shell; cancel/back inside a modal operation |

The native small-font layout shows five file rows; the English ASCII fallback
shows seven. Both page through directories of any supported size. Sorting
always places directories first. Available orders are name, type, ascending size
and newest modification time.

## Six softkeys

| Page | F1 | F2 | F3 | F4 | F5 | F6 |
|---|---|---|---|---|---|---|
| 1 | OPEN / RUN / UPDATE | MARK | COPY | MOVE | MENU | `1/3 >` |
| 2 | PASTE | RENAME | DELETE | MKDIR | TREE | `2/3 >` |
| 3 | SORT | DETAIL | VIEW | DISK | SETUP | `3/3 >` |

MENU also exposes SETTINGS, REFRESH and EXIT, plus MARK ALL and CLEAR MARKS.
SETUP opens [language, status and sorting preferences](settings.md). Marks belong
to the current directory. COPY or MOVE captures the marked items, or the current
item when none are marked. Navigate to the destination and choose PASTE.
Existing destinations are retained and a collision is reported; there is no
silent overwrite. A failed recursive copy can leave a partial new destination,
while retaining its source. Inspect that destination before retrying.

DELETE asks for confirmation and includes folder contents. RENAME and MKDIR
open the name editor. Press ALPHA then a physical letter key, or type digits
directly. The visible grid offers common punctuation and letters: arrows choose,
ADD inserts, DEL removes, CASE changes letter case, CLEAR empties the name,
OK/ENTER accepts and BACK cancels. Existing Unicode names are preserved and DEL
removes one complete scalar. The editor currently enters ASCII; Chinese input
can be supplied through the USB host. FAT filename limits still apply.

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
VIEW previews UTF-8 text with pixel-width wrapping when the native text provider
is available. Missing glyphs and invalid/control bytes use `?`; tabs become
spaces and CR/LF delimit lines. The fallback replaces each non-ASCII scalar once.
Long names and paths use bounded ellipsis without changing the actual filename.
PREV/NEXT move through the preview, TOP returns to byte zero and BACK closes it.

## Disk and updates

DISK offers USB transfer, disk information, create, grow and, when native
migration is configured, RETRY DATA MIGRATION. Disk information has two pages:
Aspex FAT and original storage, each with used/total, used percentage and an
occupancy bar. Sizes use compact `B`, `K` (KiB) and `M` (MiB) units; the original
storage page also lists available category readings. PREV/NEXT or Left/Right
select the page; BACK closes it. Unknown readings show `--`.
See [storage accounting](files.md) before comparing the two views.

Genuine first use asks for a size and confirmation: 32 MiB by default, 16 MiB,
64 MiB or a custom whole-MiB value. Cancelling keeps RUN blocked until preparation
finishes, while file/disk tools remain available. Existing volumes are not
reformatted or enlarged automatically. Growth is explicit and preserves files;
insufficient space reports an error without claiming the requested capacity.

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
