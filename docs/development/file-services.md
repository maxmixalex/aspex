# File services and USB exchange

Runtime 2.2 extends the public SDK to ABI 1.6. Applications remain independent
AXF files. The Runtime owns original filesystem handles, the exchange volume,
USB callbacks and installation transactions; applications use the public API.
For the operating-system and physical-device acceptance boundary, see the
[compatibility table](../user/compatibility.md).

## Pick the data's owner

| C filename | Owner | Saved App copies | SEND/export |
| --- | --- | --- | --- |
| `settings.dat` | Application ID | Shared by every workspace of that application | Not copied automatically |
| `workspace:document.dat` | Selected original App object | SAVE starts an independent copy | Travels inside that App's workspace body |
| `exchange:/Resources/book.txt` | User's exchange volume | Shared explicitly by path | Copy or back up through USB file transfer |

Existing unprefixed names keep their application-private meaning. Names in the
first two rows are UTF-8 leaves: separators and traversal are rejected. Exchange
paths are absolute UTF-8 paths within one FAT volume. They never identify a stock
OS path, physical NAND page or internal Runtime bank. FAT filename comparison is
case insensitive; workspace names retain their existing exact-byte comparison.

An `ASPEX()` invocation from PPL has no selected App workspace. Check
`AX_CAP_WORKSPACE_FILES` before using `workspace:` in code that supports both
entry methods. Ordinary Catalog activation binds the actual selected App.

## Build for the services you use

Request `abi: 65542` and `min_core: 65542` for ABI 1.6. Add the capabilities to
those already needed by your program:

| Capability | Value | Purpose |
| --- | ---: | --- |
| `AX_CAP_FILE_SEEK` | 16384 | File size, random access, update and append modes |
| `AX_CAP_PATH_FILES` | 32768 | Exchange paths, directories, rename and removal |
| `AX_CAP_STORAGE_MANAGEMENT` | 65536 | Explicit volume creation, USB transfer screen and package installation |

The normal standard C port still needs `AX_CAP_MEMORY`, `AX_CAP_REALLOC`,
`AX_CAP_APP_FILES` and `AX_CAP_NAMED_FILES` (combined value 6912). Existing ABI 1.3,
1.4 and 1.5 applications remain loadable: their published 104-byte, 112-byte and
116-byte prefixes are unchanged. ABI 1.3 file slots 0–255 retain their original
application-ID filenames; ABI 1.4 named files remain shared by application ID,
and ABI 1.5 files remain owned by the selected workspace. The standard C entry
still requires the ABI 1.4 prefix and its baseline capabilities. A consumer must
check the required prefix rather than comparing an older minimum version with
the latest `sizeof(struct ax_api)`.

The ARM table appends `file_seek` and `file_size` at offsets 116 and 120, `paths`
at 124, and `storage` at 128. The complete ABI 1.6 table is 132 bytes. Extended
service tables have their own `size` member. All pointers, handles and directory
objects are borrowed or owned only for the current synchronous invocation.
Service handles and C descriptors are consumed by close, including a close that
reports failure. Do not retry close on the same handle. Runtime cleanup releases
remaining invocation resources before unloading the application; explicit close
lets the application report a write or durability failure itself.

## Standard C I/O

`fopen`, `fread`, `fwrite`, `fseek`, `ftell`, `fflush` and `fclose` use actual
newlib. On ABI 1.6, `r`, `w`, `a`, `r+`, `w+` and `a+` are supported in the
three namespaces, with their binary-mode equivalents. Earlier Runtimes retain
their published sequential read/write behavior and report unsupported modes.
Exclusive creation is supported on exchange paths; original private-file opens
do not have a verified exclusive-create primitive and reject `O_EXCL`.

```c
#include <stdio.h>

int update_document(void) {
  FILE* file = fopen("exchange:/Resources/example.txt", "w+");
  if (!file)
    return 1;
  int failed = fputs("Aspex\n", file) == EOF;
  if (!failed)
    failed = fseek(file, 0, SEEK_SET) != 0;
  char first[6] = {0};
  if (!failed)
    failed = fread(first, 1, 5, file) != 5;
  if (fclose(file) != 0)
    failed = 1;
  return failed;
}
```

Create the parent directory before this example. `mkdir`, `rename`, `remove` /
`unlink`, and path `stat` are available for exchange paths. Cross-namespace
rename is rejected; an explicit checked copy is needed. Hard links, processes,
wall-clock POSIX time and a terminal input stream remain unsupported.

A successful seek beyond EOF changes the logical cursor without allocating
storage. A later write fills the gap with zero bytes. Appends always target the
current end, even after an earlier seek. Sizes, offsets and counts use the
original signed 31-bit representation; available original heap and free storage
are the practical constraints. A successful short write remains visible to the
caller. Always check write counts and the final close result.

If an exchange-volume write fills the remaining space, a positive partial count
is returned for the bytes actually saved. The next nonempty write that makes no
progress reports `AX_E_NO_SPACE`, mapped to `ENOSPC` by the standard C port.
Exhaustion while zero-filling a gap also reports `ENOSPC`. The file may already
have grown by the zeros written before the error; those zeros are not counted as
bytes from the caller's buffer, and the failed operation does not roll them back.
Allocation failure remains `AX_E_RESOURCE` / `ENOMEM`; an I/O or durability
failure remains `AX_E_IO` / `EIO`. Do not infer available storage from a memory
allocation failure or assume that a successful buffered `fwrite` has committed
its data before checking `fflush` and `fclose`.

Direct service calls return negative `AX_E_*` statuses. The standard C adapters
return their C failure value and set `errno` as follows:

| Service status | C `errno` |
| --- | --- |
| `AX_E_ARGUMENT` | `EINVAL` |
| `AX_E_HANDLE` | `EBADF` |
| `AX_E_RESOURCE` | `ENOMEM` |
| `AX_E_UNAVAILABLE` | `ENOTSUP` |
| `AX_E_BUSY` | `EBUSY` |
| `AX_E_RANGE` | `EOVERFLOW` |
| `AX_E_NOT_FOUND` | `ENOENT` |
| `AX_E_EXISTS` | `EEXIST` |
| `AX_E_NOT_DIR` | `ENOTDIR` |
| `AX_E_READ_ONLY` | `EROFS` |
| `AX_E_NO_SPACE` | `ENOSPC` |
| `AX_E_IO`, `AX_E_DIRTY` and other service errors | `EIO` |

This mapping applies when the backend provides a classified status. Original
private-file open/read/write errors without a verified classification remain
`AX_E_IO`; a failed original open does not establish `ENOENT`. The C adapter also
reports its own argument, descriptor and unsupported-operation errors. For
example, seeking through an older service table reports `ESPIPE`, and a
cross-namespace rename reports `EXDEV`.

`fflush` drains newlib's buffer. `fclose` additionally closes the service handle
and runs its durability operation. Workspace drafts replace their previous blob
only after a successful write/close sequence. Ordinary FAT writes are not an
application-level journal: applications that need document transactions should
write a new temporary file, close it, and manage replacement/recovery explicitly.
A rename does not promise atomic replacement of an existing destination.

## Directory iteration

Directory reads fill caller-owned storage. The `aspex_readdir` SDK wrapper
returns 1 for an entry, 0 for end, or -1 with `errno` for failure. A direct
`api->paths->dir_read` call instead returns its negative `AX_E_*` status on error.

```c
#include "aspex_sdk.h"
#include <stdio.h>

int count_resources(void) {
  struct aspex_directory* dir = aspex_opendir("exchange:/Resources");
  if (!dir)
    return -1;
  struct ax_directory_entry entry;
  int count = 0, result;
  while ((result = aspex_readdir(dir, &entry)) > 0)
    if (!(entry.info.attributes & AX_PATH_DIRECTORY))
      ++count;
  int closed = aspex_closedir(dir);
  return result < 0 || closed != 0 ? -1 : count;
}
```

The 768-byte UTF-8 name buffer follows FAT's maximum 255 UTF-16 code units;
it is not an arbitrary resource-count limit. Directory/file handles have no
fixed SDK quota. Runtime cleanup closes both kinds before unmounting their
volume and releasing invocation allocations. Close your own handles explicitly
so that your application can report failures.

## Ownership during USB transfer

The exchange disk is a fixed-size original-OS file, `ASPEXUSB.DAT`. The host sees
512-byte sectors inside that file, after Aspex's private ownership headers. It
cannot address the original data drive, system replicas, mapper metadata or
recovery areas. The underlying original allocator and NAND mapper retain
ownership of those physical resources.

Before host ownership, Aspex requires all device-side exchange files and
directories to be closed, unmounts FatFs, commits a dirty generation and flushes
the original storage. While the PC owns the volume, calculator-side path calls
fail with `AX_E_BUSY`. A successful SCSI eject drains outstanding transfers and
commits the clean generation before device access resumes.

A disconnected cable or an interrupted transfer leaves the volume marked for
recovery. Device-side writes remain disabled. Re-enter USB mode to copy out
important files and run the host's filesystem check, then eject normally. The
Runtime does not silently reformat a damaged volume or claim that a safe eject
alone proves all files are intact.

`api->storage->transfer(context)` is a synchronous operation with its own LCD
screen. The module remains resident until USB teardown finishes. A normal return
restores the original USB configuration. If the caller draws again, reacquire
its managed surface because this operation restores the original display scope.

The bundled [Aspex Files](../../apps/src/files.c) application exercises this
public interface. It is an independently built AXF, not special application code
linked into Bootstrap. Its explicit creation action allocates a 4 MiB exchange
file; this is an initial user choice, not a claim that all 128 MiB of physical
NAND are available. The storage API accepts other representable sizes and lets
the original filesystem determine whether the allocation succeeds.

Storage status reports capacity and free space in 512-byte sectors. A
`free_sectors` value of `AX_STORAGE_UNKNOWN_FREE` means free space could not be
inspected; do not render it as a capacity. A valid exchange container with an
unmountable FAT remains exportable over USB for host repair. Opening that
container does not require a successful calculator-side FAT mount.

## Package installation from a file

The storage table's `inspect` and `install` methods accept an absolute exchange
path and return `ax_install_info`. Inspection validates package identity and
content without running its code. The caller presents a clear confirmation
before installation; entering USB mode alone never installs arbitrary files.

The original 24-byte storage-table prefix and 20-byte installation receipt are
unchanged. Check `storage->size >= AX_STORAGE_DESCRIPTION_BYTES` before calling
`describe`, which fills a caller-owned `ax_package_info` initialized with
`.size = sizeof(info)`. It reports the package name, version, installed application
version and declared ABI, Core, capability and Bootstrap requirements. A
compatibility failure still rejects installation; any returned requirements
describe the rejected input and do not establish that its remaining content has
passed validation. The UI can show the filename when metadata is unavailable.

Check `storage->size >= AX_STORAGE_PROGRESS_BYTES` before using
`install_progress`. Its synchronous callback reports checking, copying,
committing, Catalog coordination and successful completion. A zero total means
that the current phase has no byte count. The callback may draw progress, but
must not recursively install, change the source file or change volume ownership.
No callback or application pointer is retained after the call returns. Older
ABI 1.6 clients can continue to use `inspect` and `install` without the extension.

AXF installation streams into an inactive staging bank, checks the complete
readback, and publishes one staging transaction. It then uses the existing AXF
validator, bank selection and install journal. It preserves application-private
files and existing workspaces. Exact same-version files are checked byte for
byte; conflicting same-version content and downgrades are refused.

If the code transaction commits but Catalog coordination fails, the call reports
the error. Retrying the exact same file re-runs Catalog coordination without
rewriting or advancing the committed code transaction. A successful retry does
not require increasing the package version or deleting a workspace.

The `.axapp` format is the complete original USB App message: its original name,
typed body, Note and associated Program travel together, with the independent
AXF embedded in the native App body. A `.hpapp` contains only the typed body;
Files derives its Catalog name from the UTF-8 filename. Confirming either package
in Files imports the original object and completes the usual first-START
installation transaction immediately. The regular native USB receive path still
defers code installation until START. Existing same-ID workspaces retain their
recipient-owned data and attachments; unrelated name/identity conflicts fail.
See [native App distribution](native-app-distribution.md) for the exact format.

AXRT installation copies into the existing Runtime staging file. Bootstrap's
ABI 1.2 callback validates and publishes it through the existing recovery banks.
The current invocation finishes using its already loaded module; the new Runtime
is selected on the next invocation. The callback validates and copies the full
AXRT with bounded buffers, without allocating a second Runtime execution image
or its BSS. It preserves the bank actually loaded for the caller, including
across repeated updates. Installation success establishes package integrity;
the next invocation still needs enough original heap memory and retains the
normal load/fallback checks. Bootstrap installation/removal remains a separate
firmware operation.

Direct AXF and AXRT copies use bounded reads rather than a whole-file transport
buffer. AXF preview checks metadata, CRC and relocations without allocating the
application's executable image or stack. Installation still uses the established
loader and therefore needs memory for a checked image and its declared stack.
Original `.axapp` / `.hpapp` parsing additionally needs a contiguous original App
object because the original object serializer operates on that representation.
Large App containers can consequently exhaust memory before an equivalent direct
AXF does. A failed allocation returns an error and leaves the source file
available; it does not invoke the original system's fatal allocation path.

Aspex Files itself is an AXF and requires a working compatible Runtime. A Catalog
`NO RT` state cannot be repaired by launching Files. Restore a compatible AXRT
through Bootstrap's recovery/install path, then use Files for ordinary updates.
The [Files user guide](../user/files.md) describes the controls and recovery flow.
