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

Bootstrap ABI 1.2 supplies the permanent workspace, complete-App transfer and
Runtime-update callbacks used by this development branch. It requires Runtime
2.2.0 or later and checks that floor during installation, active selection and
rollback. This is a Runtime compatibility floor, not a requirement that every
installed AXF be rebuilt for the newest SDK ABI.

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

Neither module may persist a pointer into its temporary image in a saved App or
file, or leave a callback behind after unloading. Persistent native App objects
retain only the permanent class pointer and serialized package identity and
metadata. During an active Files USB session the Runtime remains resident while
the original USB task invokes its adapter. The adapter must stop that task,
quiesce the endpoints and restore original USB ownership before releasing its
buffers or returning through the Runtime unload boundary.

## Original App objects and views

The compatibility profile extends the original class dispatch table with native
type 15. Original built-in initialization loops retain their original extent;
the existing Function, Geometry and Statistics classes are not replaced.
Native App files use the original `.hpapp` typed file path and App registration
mechanism. Their body contains scalar identity, version and state fields plus
bounded metadata, without process-specific pointers.

A complete `.axapp` is an original App message containing its name, typed App
body, Note, linked Program and an independently validated AXF. It adds a bounded
distribution envelope to the native body; it does not introduce another
executable format or link application code into Runtime. A `.hpapp` file alone
contains only the typed body, with no outer name, Note or Program message fields.

Files inspects that complete message and commits the package only after user
confirmation. The original SEND/receive path retains embedded code for the
receiving App's first START. A same-name update keeps the receiver's workspace
and personal fields; a new App name can create a separate workspace sharing the
installed package. Original SEND reconstructs the message from the verified
installed AXF and current workspace, Note and Program. A permanent Bootstrap
allocation owns the outgoing message after temporary Runtime code returns.
Runtime itself and shared application-private files are outside that message.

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
original Clear All remove all relevant copies. Named private SDK files remain
scoped to the package ID. Workspace files are serialized inside each original
App body: SAVE copies their current bytes and subsequent changes remain
independent. The application chooses which scope owns its data.

Full Bootstrap removal requires transforming the saved native class and command
references before booting stock firmware. The migration creates ordinary
Function placeholders and retains shared private files on the data volume.
Exact replaced native App bodies, including their workspace-file records, are
held in the verified external recovery archive. A stock Function cannot execute
the former native program or recover those records by itself. Archive integrity
is checked before applying changes; keep it until restoration of the native
objects and their resources is verified. See
[persistent-object migration](development/bootstrap-migration.md).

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

## Files and the exchange volume

Aspex Files is an ordinary independent AXF using the public service table. It
provides file browsing, package inspection and explicit install confirmation;
applications continue to launch from the original Apps Catalog. PC Manager and
bounded original Program streams remain optional provisioning, diagnostic and
recovery tools. The checked Windows Connectivity Kit has no App-file import UI.

The exchange volume is a FAT image stored in an owned file in the original
filesystem. Files initially offers a 4 MiB volume. It neither reformats nor
exports raw NAND, and the calculator's physical flash capacity is not a claim
about available exchange capacity. Application-private files, original-workspace
files and exchange paths remain separate API scopes. Exchange resources are
addressed through explicit paths and capabilities.

USB mode temporarily gives the host exclusive access to that volume through
standard Mass Storage and the original USB controller and BOT task. Calculator
exchange operations are blocked while the host owns it. The adapter presents
file-backed sectors; it does not install a second USB controller or expose the
original vendor NAND/updater commands. Owned DMA storage keeps CPU virtual
addresses distinct from controller physical addresses, checks the translated
page extent and performs the required directional cache maintenance. The
original controller driver retains ownership of transfer descriptors.

Safe eject commits the exchange data and completes the command's original USB
status phase before normal shutdown restores the original HID interface. An
unexpected disconnect leaves a recovery state and blocks calculator-side
writes. Reconnection permits copying out data and checking FAT before a clean
eject; no failure path silently formats the volume. An observed filesystem or
USB success does not by itself guarantee survival of arbitrary power loss.

## ABI, resources and limits

The versioned service table begins with a stable prefix. Applications declare
their required major/minor ABI and capabilities; the loader rejects an
incompatible requirement before entry. ABI 1.4 added named private files and
realloc; ABI 1.5 added original-workspace files; ABI 1.6 adds random access,
path-based operations and exchange-volume services. Each retains the preceding
table prefix. Existing ABI 1.0–1.5 applications still use their declared minimum
Core, firmware and capability requirements.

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

For MSC, USB/IP connects the maintained controller model to a real host kernel;
the calculator still executes the original ARM USB task and storage services.
Record successful copy, safe eject, reconnect and calculator-side readback with
their exact model, firmware, Runtime and application identities. A Linux result
does not establish Windows, macOS or physical-controller acceptance. The known
Rev 17818 device's original HID backup is a separate baseline, and its native
address profile remains unaccepted. See the
[host and device table](user/compatibility.md#usb-host-acceptance) for current
results rather than inferring them from the protocol design.
