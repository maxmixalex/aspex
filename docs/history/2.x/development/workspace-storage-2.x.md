> Historical Aspex 2.x format and migration reference. Normal Aspex 3.0 applications are ordinary FAT AXFs launched by the resident Shell. See [workspace-storage](../../../development/workspace-storage.md) for the current contract.

# Application files and App workspaces

Aspex 2.1 added a workspace file service to public ABI 1.5. Existing ABI 1.0–1.4
applications and their filenames remain compatible. An application chooses the
storage scope that matches its data; the Runtime does not silently reinterpret
an existing `fopen` or slot file as workspace data. This page describes the
original ABI 1.5 leaf service; [ABI 1.6 file services](../../../development/file-services.md) also
provide explicit shared, workspace and exchange paths with seek and append.

## Choose the owner of the data

| Service | Owner | Stock SAVE | Stock DELETE |
| --- | --- | --- | --- |
| `fopen`, `file_open_named` | Installed application ID | All copies continue using the same named files | Removing a Catalog copy does not erase the shared files |
| `file_open` | Installed application ID and numeric slot | All copies continue using the same slot files | Shared files remain available for reinstall/recovery |
| `file_open_workspace` | Selected original App object | The saved App starts with a copy of the data; later changes are independent | The selected App's body and its workspace data are removed together |

Use application files for shared preferences, a common library or totals that
should be visible in every copy. Use workspace files for the document or state
that should travel with a saved App. These are two explicit services, not two
spellings of the same path. There is no display-name hash, global workspace ID
counter or filename collision between two copies of one application.

A workspace belongs to the original App selected for activation. The Runtime
checks that the borrowed pointer still belongs to the original Apps directory
and that its application ID matches the package about to run. It binds that
owner only for the synchronous invocation. `ASPEX()` calls made from PPL have
no selected App owner: their API table omits `AX_CAP_WORKSPACE_FILES`, and
opening a workspace file returns `AX_E_UNAVAILABLE`.

The original App body is pointer-free and is serialized as a complete byte
sequence. Original SAVE copies that sequence. A copied or renamed App therefore
keeps its data without relying on a mutable directory name. The same body is
part of the original SEND payload. This format property is not evidence of a
completed calculator-to-calculator transfer: live SEND/receive interoperability
and physical-device persistence require their own acceptance tests. The receiver
needs a compatible Bootstrap and Runtime. Runtime 2.2 reconstructs a complete
executable-bearing App for SEND/F8, so that receiver does not need the independent
AXF preinstalled. Its first START installs the supplied code and preserves the
received workspace. Older workspace-only exports require an installed AXF. See
[native App distribution](../../../development/native-app-distribution.md) for validation, retry and
code deduplication details.

## Public ABI 1.5

The first 112 bytes of the ARM service table remain the ABI 1.4 prefix. The
following pointer is appended at offset 112, making the ABI 1.5 32-bit table
116 bytes:

```c
ax_i32 (*file_open_workspace)(void* context, const char* leaf, ax_u32 mode);
```

A workspace-enabled manifest requests `abi: 65541`, `min_core: 65541` and
`AX_CAP_WORKSPACE_FILES` (`8192`) in addition to its other capabilities. For an
optional workspace feature, check the table before reading its appended slot:

```c
if (api->minor >= 5 && api->size >= AX_API_V1_5_BYTES &&
    (api->capabilities & AX_CAP_WORKSPACE_FILES) && api->file_open_workspace) {
  /* Workspace storage is available for this invocation. */
}
```

For newly built standard C applications using only ABI 1.4, the SDK still
requires exactly the 112-byte compatible prefix. Adding this service does not
make their manifest's minimum version inaccurate.

Names follow the existing strict UTF-8 leaf rules: nonempty, no embedded NUL,
no path separators, no `.` or `..`, and no characters rejected by the named-file
service. Names are stored as UTF-8 bytes and compared exactly. There is no
Unicode normalization or case folding. Modes are `AX_FILE_READ` and
`AX_FILE_WRITE`; existing `file_read`, `file_write` and `file_close` operate on
the returned invocation-owned handle.

```c
ax_i32 file = api->file_open_workspace(api->context, "document.bin", AX_FILE_WRITE);
if (file < 0)
  return file;

ax_i32 written = api->file_write(api->context, file, data, bytes);
ax_status closed = api->file_close(api->context, file);
if (written < 0 || (ax_u32)written != bytes || closed != AX_OK)
  return AX_E_IO;
```

Always close a handle, including after a failed write. Runtime cleanup also
closes remaining handles before unloading the application. The public service
is available through the API table; standard newlib `fopen` retains its existing
shared application namespace.

### Read and write semantics

A read handle owns a snapshot of the named blob. Replacing a workspace body
while a read handle is open does not invalidate its buffer or change the bytes
it will read. End-of-file returns zero. Opening a missing blob reports I/O
failure; the present ABI does not distinguish missing from other backend I/O
errors. Applications should not overwrite unreadable data automatically.

A write handle starts a new draft. The old blob remains unchanged until close.
Writes append sequentially; there is no seek, append-to-existing or random-access
mode. Closing an unwritten write handle deliberately commits an empty blob.
A failed write poisons that draft. Closing it, including automatic cleanup,
releases resources and reports failure without replacing the old blob.

A successful close writes the entire candidate App body through the original
typed-file service, reads the stored bytes back, closes the handles, and calls
the existing cache and media barriers. Only then does it replace the live App's
owned body. If writing, closing, verification or a barrier fails, the old live
body is retained and restoration of its previous serialized file is attempted.
The error is returned even when restoration succeeds. If the underlying device
continues failing, restoration cannot be guaranteed.

This is checked replacement with recovery on reported failure. It does not
claim power-loss atomicity of the original `.hpapp` replacement operation. Do
not disconnect power while saving. Two different files, including one shared
file and one workspace blob, do not form one atomic transaction. Applications
must report partial failure honestly.

No fixed blob count, workspace count or blob-size policy limit is introduced.
The representable body length is bounded by the original signed 32-bit byte
count, and all additions and allocations are checked. Available original heap
and storage impose much lower practical limits. Peak memory includes the old
body, a complete replacement body, each open read snapshot and each write
draft. Large documents should plan for that cost.

## Example: Tally

[`apps/src/tally.c`](../../../../apps/src/tally.c) is an independently built graphical
standard C application with ID 8. Its manifest requests ABI 1.5 and capability
mask `16162`. It displays a shared count and the selected workspace's count.

- **F1** increments the shared count.
- **F2** increments the current workspace count.
- **F5** explicitly saves both counts and reports success or partial failure.
- **F6** or **ON/C** exits. Unsaved changes are not written on exit.

Save one Tally workspace in the original Apps Catalog under another name. Both
rows initially contain the same workspace count. Change and save the first
row: the second row keeps its own workspace count, while both see the latest
shared count on their next launch. The maintained example never silently wraps
a counter past `UINT32_MAX`. A missing or unreadable saved record is identified
on screen; replacing it requires an explicit F5 action.

The regular platform build produces `apps/tally-1.0.2.axf` under its output
root. It can be installed with the same AXF Program transport as Hello World
and GraphPad; it is never linked into Bootstrap or Runtime.

## Serialized Catalog extension

The original App class and Catalog body remain schema 1. The header is still
eight little-endian `u32` fields; `metadata_bytes` now includes the package's
AXF metadata followed by Catalog-owned workspace records. The permanent class
reader/writer copies the full body. Existing icon readers skip unfamiliar TLVs.
No Runtime address, heap pointer or handle is stored in the body.

The reserved TLV type is `0xA501`, flags zero, with normal four-byte zero padding:

| Payload offset | Type | Meaning |
| --- | --- | --- |
| 0 | `u32` | `0x31465357`, ASCII `WSF1` |
| 4 | `u32` | Nonzero UTF-8 name byte count |
| 8 | `u32` | Data byte count, possibly zero |
| 12 | bytes | Name, immediately followed by data; no terminator |

The ordinary TLV `value_bytes` equals `12 + name_bytes + data_bytes`. The
Catalog adapter checks record bounds, reserved fields, lengths and padding
before using data. A replacement removes the prior record for that exact name
and appends the new record. A malformed matching record or duplicate matching
name produces an error rather than choosing an arbitrary value.

The C AXF loader and Python packer/parser reject tag `0xA501` in application
packages. Other unknown zero-flag AXF extensions remain forward-compatible.
Package metadata must not be able to supply or overwrite a user's private
workspace records. Catalog reconciliation preserves existing private records
when applying package updates, disable/enable operations or metadata changes.
Each named copy receives its own allocated body; original names, notes, Programs
and numeric settings retain their established ownership.

## Bootstrap and Runtime compatibility

Runtime 2.0.3 does not know that Catalog metadata can contain user-owned
workspace records. Allowing it to reconcile newer bodies could discard them.
Aspex 2.1 therefore requires **Bootstrap ABI 1.1**, which advertises the
workspace-preserving deployment contract. Runtime 2.1 rejects an older
Bootstrap before dispatch or management changes.

The new Bootstrap accepts AXRT modules with `module_version >= 0x00020100`.
This is enforced by the shared module validation used for staging SEAL, active
selection, automatic fallback and explicit rollback. A usable old bank is not
a permissible fallback under the new Bootstrap. Supported newer banks can still
fall back or roll back to another supported version.

The first upgrade from 2.0.3 needs the matching Bootstrap upgrade. Later Runtime
updates remain independent AXRT installations. AXRT format 1 and the existing
journal layouts do not change; inspection tools may still parse historical
2.0.3 packages, while the installation gate rejects executing them. Do not
reinstall an older Bootstrap over workspace-bearing user state. Full stock
recovery must migrate or remove custom App objects before removing their class.
These compatibility rules are not a claim that physical flashing has passed
hardware acceptance.

## Regression boundaries

`poetry run poe cpp-test` runs the native ownership/loader contracts and ARM
adapter tests, including:

- Existing ABI 1.4 prefix acceptance and ABI 1.5 size/capability rejection.
- Independent workspace snapshots, aborted drafts and cleanup after allocation
  or replacement failure, including more than a small fixed number of handles.
- Production ARM Catalog code with serialized copy/rename fixtures, update and
  disable/enable preservation, lazy reload and selected-copy DELETE.
- Reported write, readback, close, allocation and synchronization failure paths
  retaining the old body, file and unrelated App state.
- Production ARM Bootstrap SEAL, selection, fallback and rollback gates,
  including its ABI 1.1 handoff to a supported module.

The ARM adapter tests replace original-OS boundaries with fault-injecting host
fixtures. They substantiate parsing, ownership and error handling; they are
separate from running Tally in EmuGII's original operating system or on a real
calculator. See the release's acceptance evidence for those execution results.
