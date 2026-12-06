# Original environment to primary FAT

`ax_environment_migrate` is the bounded native writer for a read-only inventory
provided by the original-OS adapter. Its `next(index)` callback must be repeatable
from index zero, assign stable unique source IDs, and keep original files and
Catalog objects unchanged until verification completes. `read` accepts arbitrary
bounded offsets and returns zero at the declared EOF; `finish` closes the current
original source. The writer holds two 4096-byte buffers and one file at a time
apart from a manifest stream during the final read-only verification pass.

The adapter chooses exact destination paths. Executables are ordinary AXFs under
`/Apps`; stable private files belong under `/Data/<app-id>/`. Distinct original
workspaces require separate explicit `Legacy/<workspace-identity>/` paths where
private filenames conflict. Raw original App, Note, Program and settings backups
can be placed under `/System/Migration/Legacy/`. The writer does not guess which
conflicting workspace is the user's canonical data and never replaces an
existing target whose complete bytes differ from the source.

Each pending copy gets a per-source claim binding its original ID, byte count,
source CRC and destination path. Only a matching claim permits truncating the
owned staging file. The source is streamed, the completed stage is byte-compared
with the current original, and FAT rename publishes it only if the destination
is absent. A full-volume write can leave a claimed partial stage; after space is
made available, a retry replaces that stage and resumes the inventory. Existing
verified destination files are matched without being rewritten. A damaged or
incomplete claim is retained for explicit recovery rather than trusted as
permission to overwrite another file.

After all items exist, a second pass byte-compares every original and destination
and writes the complete ordered inventory to a pending manifest. Records include
source ID, exact path, byte count, content CRC and path CRC; the footer commits the
record count, total bytes and aggregate CRC. The manifest is closed before it is
renamed to `/System/Migration/manifest.bin`. An existing manifest must match the
actual inventory; it is never silently replaced. Managed claims, stages and the
pending manifest are implementation files in `/System/Migration`.

`ax_environment_verify` re-enumerates the current originals, byte-compares each
actual FAT destination, verifies every manifest record and footer, and rejects
trailing manifest bytes. Original Catalog retirement is a separate adapter
operation and is permitted only after this verification succeeds for the exact
inventory that will be removed. The writer itself has no original delete,
rename, install or registration callback. A receipt is evidence of verified
copies, not a substitute for validating a typed original object's deletion API.
CRCs detect accidental damage; they are not authentication. Exact byte comparison
establishes source/target equality while the originals remain available.

`ax_environment_verify_receipt` validates the complete committed manifest and
every current FAT target without re-enumerating original objects. It checks
path bounds, exact file lengths, content and path CRCs, record totals, footer,
and absence of trailing bytes, and returns the aggregate receipt CRC. The native
adapter compares that CRC with its protected original-file READY journal before
resuming an interrupted Catalog retirement. This is read-only recovery after an
earlier exact source verification; it must never replace that first verification
or authorize retirement using an arbitrary unbound FAT manifest. A missing,
modified or corrupt destination blocks recovery. A committed DONE journal is
independent of later intentional user changes to FAT files.

`storage/check.py` includes the production writer with real FatFs and exercises
3 MiB streaming migration, full-volume failure and retry, empty and UTF-8 files,
idempotence, complete receipt verification, source changes and target conflicts.
These tests establish the writer contract. They do not establish that a specific
Rev19148 Catalog enumeration or deletion binding is correct; that adapter needs
its own original-OS and cold-restart evidence.
