# Aspex 3.0 architecture

Aspex 3.0 creates a resident native session inside the original Rev 19148 ARM
OS. One permanent original App entry and ALPHA+APPS reach the same Runtime
Shell. Applications are ordinary FAT AXF files loaded from the selected path.

Both entry routes first use the original OS's normal navigation service to
leave the current view for Home. Exiting the Aspex session redraws that Home
view; it does not resume a retained editor widget or Symbolic View. Shell state
is preserved across AXF calls within the session. These are separate lifetimes:
the original view's widgets are not kept alive by the application resource scope.

```mermaid
flowchart TB
    OS["Original OS entry / ALPHA+APPS"] --> Boot["Permanent Bootstrap"]
    Boot --> Runtime["Resident AXRT Runtime"]
    Runtime --> Shell["Built-in Shell"]
    Shell --> App["Independent AXF"]
    App -->|return and cleanup| Shell
    Shell --> FAT["Aspex FAT volume"]
    App --> FAT
```

## Independent components and lifetime

Bootstrap ABI 1.4 owns permanent hooks, the single stock Aspex entry, mutable
Runtime-bank selection and recovery. The build first links the independent
Runtime, then embeds its exact AXRT container as immutable recovery **data**
in Bootstrap. Bootstrap does not link Runtime implementation objects into its
own executable. Its receipt binds the payload size and hash; the platform
packager also checks that those exact bytes are present in the binary.
Ordinary Runtime sessions still accept the ABI 1.3 prefix. The 1.4 tail adds
transactional staging and cancellation for a dedicated startup diagnostics
image; it is not a general application-launch service.

Bootstrap loads and relocates Runtime once for a Shell session. Runtime owns
the Shell, services and FAT adapter until that session returns to the original
OS. Launching an application does not recurse through Bootstrap or create a
second Runtime. A launch uses a child resource scope, validated AXF image,
declared BSS and a private ARM stack. On return, the loader verifies its return
boundary, closes child handles, frees child allocations and image memory,
then restores the Shell scope and managed graphics.

The Shell's path, selected name, sorting, clipboard and menu state survive
ordinary application calls. A child can change directory contents, so the
Shell rescans before drawing. The seven-row cache is independent of directory
size; sorted next/previous pages scan the directory without an entry ceiling.
Recursive copy/delete uses heap frames rather than recursive ARM call frames.

No pointer into a temporary application image is retained after return. Native
code still shares the original address space; resource scoping is ownership and
cleanup, not an MMU security sandbox or a separate operating-system process.

## Files and ownership

| Path | Meaning |
|---|---|
| `/Apps` | Ordinary executable AXFs; other folders can contain runnable AXFs too |
| `/Data/XXXXXXXX` | Private file namespace for the stable hexadecimal app ID |
| `/Resources` | Shared external assets, independent of executable size |
| `/Documents` | User-visible public documents |
| `/System` | Runtime-owned native environment data |
| `/System/Updates` | Default location for AXRT update files; other folders work too |

The FAT volume is backed by the original OS filesystem. It defaults to 32 MiB
and grows explicitly according to real available space. New geometry reserves
metadata for supported in-place growth. Legacy geometry can require a verified
replacement copy, so required temporary space may exceed the size increase.
Neither opening a missing volume nor reading a damaged one silently reformats it.
Preparation creates missing standard directories on existing and already-migrated
volumes too. Existing files are retained; a regular file occupying a required
directory reports a conflict. A historical `/Updates` directory is left intact.

Applications use relative private leaves or explicit `ASPEX:/`, `aspex:/` and
absolute FAT paths. `exchange:` and `workspace:` remain compatibility aliases.
Moving an AXF does not change its application ID or private data path.
The original stock filesystem is not exposed as a general public file namespace.

During USB transfer, the host owns the FAT volume and normal device-side access
is blocked. Shell file/directory handles close before ownership transfer.
USB teardown stops active callbacks and endpoints before Runtime can return.
A dirty/disconnected volume remains a recovery case requiring explicit repair.

## Update and migration

AXF copy/move/delete is ordinary file management. There is no new per-app
original Catalog object, installed package bank or PPL wrapper in the normal
3.0 path. Legacy format readers and test fixtures remain for migration and
regression coverage.

AXRT update uses the permanent Bootstrap transaction service: validate, write
the inactive bank, read back and verify, then publish a checksummed journal.
The running image stays resident; activation occurs on a later Aspex session.
The immutable recovery Runtime remains available independently of mutable banks.

Before normal AXF execution, an optional native preparation/migration callback
prepares the volume and preserves legacy data. Failure leaves the Shell's disk
and file tools available, reports that originals remain, and blocks RUN.
DISK provides an explicit retry; successful create/grow retries preparation.
This avoids running applications while their legacy data migration is incomplete.

Startup diagnostics use a separate protected image and alternating intent records.
The Shell stages a verified diagnostic AXF, releases its session and asks for
normal OFF followed by ON. Bootstrap consumes the intent at the primary restore
boundary before dispatching the dedicated archive-only operation. The recorded
origin identifies the call path; it does not prove a physical cold boot or that
every edit made before OFF was saved. Historical `AXUN` uninstall binaries cannot
run through the 3.0 Shell. The current `AXDG` diagnostic path is archive-only;
ordinary applications cannot request it. Hardware backup transport and complete
conversion/removal remain separate acceptance work, described in
[uninstall development](development/uninstall-3.0.md).

## Evidence boundaries

Host tests verify resource cleanup, FAT operations, migration failure behavior,
Shell navigation and update protocols. ARM newlib tests execute real target
library code with controlled service fixtures. Original-OS emulator operations,
USB-host behavior and physical durability require separate exact-build receipts.
See [3.0 acceptance](acceptance/3.0.0.md) and [compatibility](user/compatibility.md).
