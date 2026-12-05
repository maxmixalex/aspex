# Architecture

Aspex extends the original HP 39gII operating system. It does not replace the
system scheduler, file store, App manager or graphical environment. Native code
executes synchronously in the original address space and returns through the
original call boundary.

## Three independently built layers

The permanent bootstrap keeps only the functionality that saved original-system
objects must be able to find after a reboot: extended command descriptors, the
native App class and stable proxy callbacks. It also validates, relocates and
calls an external AXRT module. The initial bootstrap installation changes the
system image; a Runtime or application update does not.

The Runtime implements AXF validation and relocation, package transactions,
Catalog reconciliation, original-service adaptation and resource scopes. Its
image is linked at zero, copied to an original heap allocation and relocated
for each synchronous entry. It has no linked application code. The bootstrap
scrubs and releases that allocation after return.

Applications link against the public ABI, their own implementation and optional
standard C support. They contain no Runtime implementation objects. The Runtime
allocates the declared image, BSS and stack, validates the package against the
available ABI and capabilities, publishes executable bytes through the original
cache-maintenance service and calls the package entry. It releases the image and
all resources owned by that invocation afterward.

Neither module may persist a pointer into its temporary image in an original
App, callback or file. Persistent native App objects retain only the permanent
class pointer and serialized package identity/metadata.

## Original App objects and views

The compatibility profile extends the original class dispatch table with native
type 15. Original built-in initialization loops retain their original extent;
the existing Function, Geometry and Statistics classes are not replaced.
Native App files use the original `.hpapp` typed file path and App registration
mechanism. Their body contains scalar identity, version and state fields plus
bounded metadata, without process-specific pointers.

Installation reconciles the committed package directory with these original
App objects. A Catalog activation reaches an ordinary original App class
callback. The permanent proxy first selects the original Home view, then asks
the independently loaded Runtime to run the selected application. Returning to
Home before calling temporary code also establishes a valid view when Runtime
is absent or disabled. The application owns a managed graphical surface during
its invocation; cleanup releases it and redraws the original view.

`ASPEX(id,a,b)` remains the separate native-function interface for HP PPL.
Graphical Catalog entries use zero-argument GUI entry semantics. Original
numeric-object returns have their original dispatcher ownership rules; a GUI
activation cannot transfer an unrooted expression object to a nonexistent
expression caller.

## Transactions and persistence

Runtime and application packages use independent two-bank publication protocols.
A transfer first builds staging state. SEAL validates the complete container,
writes a bank that is not the currently usable version, verifies its contents
and commits it through the original cache and NAND-mapping services before
publishing a checksummed journal. A failure before publication leaves the
previous installed version selected. Recovery validates actual bank contents;
it does not assume that the newest journal necessarily references usable code.

Disabling Runtime publishes a tombstone, so automatic fallback cannot silently
reactivate it. Purging truncates only the owned Runtime payload and staging
files. The permanent compatibility class, ordinary user data, installed AXF
packages and application-private data remain available for a later reinstall.
Full NAND rollback is a separate disaster-recovery operation with an older data
timestamp; it is not the Runtime uninstall path.

Application removal commits its directory state before reconciling the original
Catalog. A later bank-cleanup error does not undo the committed removal. Private
application data is associated with the stable application identifier, allowing
reinstallation to recover its own files. Applications must not reuse another
publisher's identifiers.

Original SAVE copies are separate named App objects with the same package ID.
Each owns its metadata body and its original note, Program and settings. Runtime
reconciliation updates all copies without renaming them or replacing user
content. Catalog Delete removes only the selected copy while another exists;
the last copy triggers package removal. Explicit PPL package removal and
original Clear All remove all relevant copies. Native SDK files remain scoped
to the package ID, rather than to an App display name.

Rev 19148's data-drive `DriveFlush` handler does not commit its NAND mapping.
An ordinary OFF can therefore complete the original save path while a later
cold file lookup still resolves older physical pages. Bootstrap and Runtime
share an adapter that first flushes the original filesystem/cache and then
calls the original non-destructive NSSM/mapper flush routine. The two phases
leave drives initialized; the adapter never calls filesystem shutdown.

The integration image also corrects the original empty zone-map constructor's
starting block. In the observed system-first NAND layout, that constructor
otherwise selects unused space in a system region, which the mapper later
rejects when retiring the old map. An exact two-byte Thumb substitution uses
the data/hidden-region map reserve already computed by the original initializer.
It leaves the original scan, metadata, erase/write and error checks in place.
The builder checks the original instruction and surrounding code before making
this change; the installation runner requires the repaired image. This does
not change the NAND partition layout or format the data volume.

The bank is committed before its journal is published. A final barrier follows
the journal and Catalog reconciliation, and write-mode SDK file close also
runs that barrier. Scope cleanup uses the same close path. The controlled USB
stream receipt executes bootstrap operation `ASPEXRT(7,0,0)` to commit the
ordinary Program source transferred after the last SEAL. This operation remains
available even when Runtime is absent or its journals are unreadable.

The adapter preserves the first exposed nonzero original status. A management
failure after publication does not imply rollback: callers must inspect the
committed package state before retrying. The original NSSM helper itself does
not propagate every internal merge error, and a zero status is not a guarantee
against arbitrary media failures. Cold file recovery and physical flash
durability remain separate from an observed successful call. See the
version-bound results in [Acceptance](acceptance.md).

## ABI, resources and limits

The versioned service table begins with a stable prefix. Applications declare
their required major/minor ABI and capabilities; the loader rejects an
incompatible requirement before entry. ABI 1.4 extends the original table with
named private files and realloc while retaining its earlier prefix.

Memory allocations and file handles are tracked in an invocation-owned linked
resource set. The dynamic package directory, streaming staging copy and actual
file/allocator contracts replace the earlier four-application, eight-kilobyte
package and fixed resource-array limits. Arithmetic overflow, malformed metadata,
relocation bounds and the original signed I/O count remain checked. Available
calculator memory and original file-store capacity still bound usable workloads.

Capabilities describe API availability; they do not isolate native code.
Applications execute in the OS address space with the same cooperative failure
model as other native extensions. Returning normally allows deterministic
resource cleanup. Arbitrary memory corruption, a nonreturning application or an
unhandled CPU exception cannot be recovered as if it were a protected process.

## Version profiles and evidence

Original function addresses and structure layouts belong to the Rev 19148
adapter. Firmware preparation requires an exact stock image hash, then verifies
the affected original instructions, descriptors, class table and pager bounds.
An unknown displayed revision does not select a guessed address map.

Host tests validate container and transaction contracts. Original-OS acceptance
uses the pinned EmuGII model, the original updater, ordinary USB transfers and
front-panel events. After functional ROM boot, observers prohibit guest register,
code and forced-resume mutations. Dynamic evidence binds relocated Runtime and
AXF bytes to their independently built containers. Those distinctions are
essential to interpreting [acceptance](acceptance.md) and
[physical-device compatibility](compatibility.md).
