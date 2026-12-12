# Aspex 3.0 file services

Runtime API 1.7 uses one ordinary FAT volume for AXFs, documents, resources and
private application files. The Runtime keeps this mounted volume for the Shell
session; each application receives a child resource scope. Returning from an
application closes its remaining handles and releases its allocations without
closing the Shell's volume or unloading the resident Runtime.

## Namespaces

| C path | Location and meaning |
|---|---|
| `note.txt` | Private leaf `/Data/<8-digit uppercase hexadecimal app ID>/note.txt` |
| `ASPEX:/Documents/note.txt` | Public absolute FAT path |
| `aspex:/Documents/note.txt` | Same absolute FAT path; lowercase prefix accepted |
| `/Documents/note.txt` | Same absolute FAT path without a scheme |
| `workspace:note.txt` | Compatibility alias for the application's private leaf |
| `exchange:/Documents/note.txt` | Read/write compatibility alias for the public FAT path |

For app ID 8, the private `tally.dat` is `/Data/00000008/tally.dat`.
Renaming, moving or replacing its AXF does not move that data. Private paths are
leaves; separators and traversal are rejected. Public files are shared across
applications and USB access. The aliases do not introduce additional volumes or
per-Catalog-copy storage in 3.0.

Default directories are `/Apps`, `/Data`, `/Resources`, `/Documents`, `/System`
and `/System/Updates`. Direct execution accepts an ordinary AXF at any supported FAT
path; `/Apps` is the initial browsing convention. Metadata describes the selected
AXF directly and can return a bounded monochrome thumbnail. It does not install
or launch the file while inspecting it.

## Standard C and direct API

The SDK maps actual newlib stdio to the Runtime. `r`, `w`, `a`, `r+`, `w+`, `a+`
and their binary forms have their usual file-mode meaning. ABI 1.6 introduced
seek/size services and full update modes; inspect the version, table size,
capability and optional pointer before using a later extension from older code.
ABI 1.7 retains those prefixes and adds storage capacity queries/resizing and
metadata thumbnails.

The storage-management table is reserved for the resident Shell and is not
granted to ordinary AXFs. ABI 1.8 applications can query the optional read-only
system-information service (ID 4); a discovered API entry does not guarantee a
provider. See the [versioned service contract](../../sdk/native-services.md).

`fread` and `fwrite` may return partial results. Seek beyond EOF followed by a
write fills the gap with zeroes. `fflush` drains the C stream buffer; successful
writable close additionally requests the original storage barrier. Report a
failed close as an I/O error. A successful allocation or free-space query does
not guarantee a later write will succeed.

Absolute paths support `stat`, `mkdir`, `rename`, deletion, directory iteration
and exclusive creation. The private legacy open API does not support exclusive
creation. `aspex_opendir`, `aspex_readdir` and `aspex_closedir` expose
invocation-owned iterators; do not retain a directory entry or handle after its
scope ends. Close all FAT file and directory handles before volume ownership
changes, rename/unlink operations or resizing. The Shell follows this rule before
launch, USB transfer and mutations.

Raw API memory must be paired with raw API free/realloc. C allocations must be
paired with C free/realloc; the SDK's alignment metadata is part of that
allocation family. Remaining child resources are reclaimed on return, but
applications should still close files normally so errors can be reported.

## Capacity and USB ownership

A new volume defaults to 32 MiB. DISK offers 16/32/64 MiB or a custom MiB size.
Creation and growth are constrained by actual original-filesystem free space;
the calculator's nominal NAND size is not an available-space promise. Existing
legacy 4 MiB volumes are retained until explicitly grown. Compatible volumes
grow in place; legacy geometry may require a streamed replacement and space for
both the old and new containers. Failed growth retains the previous committed
volume. Shrinking is not provided.

USB MSC transfers ownership of the same volume to the host. Device FAT calls
are unavailable during that period. Safely eject on the host before returning
to Shell. No simultaneous host/device writable mount is supported. Host-library
fault tests do not establish real host USB or power-loss acceptance.

## Verification

These verification commands require the complete repository and its development
dependencies; they are not entry points in the extracted SDK source kit:

```sh
poetry run python sdk/check.py --out build/sdk-checks
poetry run python -m unittest tests.test_shell -v
```

The SDK checks include host real-FatFs streaming of a 1 MiB external resource,
I/O failure/full-storage paths and target ARM execution of pinned newlib stdio
modes across all accepted path forms. The Shell tests cover bounded paging,
streaming file operations, migration gating and return behavior. Their receipts
explicitly distinguish host contracts, ARM library execution and original-OS
execution. See [acceptance](../acceptance/3.0.0.md) for integrated status.
