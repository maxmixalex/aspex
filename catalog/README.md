# Original Apps Catalog integration

This adapter registers GUI AXF packages as original Rev 19148 App objects.
The original Apps catalog enumerates, sorts, selects and starts them. A GUI
package has `entry_kind=1` and receives an application call with `argc=0`.
Legacy two-argument native functions remain available through the command ABI;
they do not publish a START row. Synchronization removes any legacy row created
by an earlier Runtime without removing its AXF or application data.

## Permanent class and owned data

Class 15 extends the original 15-class table to 16 entries. The built-in creation
loop still creates exactly the original 15 applications. The exact supported
instruction and callback changes are in `tools/build_hooks.py`; firmware
construction verifies every original byte before replacement.
The permanent built-in predicate returns false for class 15 and preserves the
original path for stock classes. Native names such as `XFunction`, including
localized stock-name suffixes, therefore retain ordinary Delete semantics.

`shim_class.c` and `shim_ui.c` belong to the permanent bootstrap. Their class,
read/write, activation, row-drawing and Delete callbacks remain valid after an
external Runtime image is unloaded. `stock_catalog.c` and `runtime_catalog.c`
belong to the external Runtime. No Runtime or application pointer is stored in
a persistent App object.

The original type 2 file API supplies the `.hpapp` extension and directory.
The file begins with the original six words: class, schema, angle, format,
digits and complex mode. A length word precedes the native body:

| Body field | Meaning |
| --- | --- |
| `magic`, `schema`, `bytes` | `AXCA`, schema 1, complete body length |
| `app_id`, `app_version` | Stable AXF identity and package version |
| `state`, `entry_kind` | Enabled flag and GUI entry contract |
| `metadata_bytes` | Size of the following original AXF metadata TLVs |

The body contains only integers and bytes. The original typed reader allocates
it and the original App object owns it. A rejected first record clears the
original reader's provisional alias before releasing the payload.

## Synchronization and user preferences

The AXF journal is authoritative for installation, version, disable/enable and
removal. The Runtime synchronizes after a committed management operation.
Publication writes and reads back the original file before registering a new
object. An unchanged body avoids rewriting only after the file also verifies;
matching cached RAM alone does not establish persistence.

New objects use the package display name, converted to the original 31-unit
UTF-16 name representation. The original Apps **SAVE** action creates a named
copy and keeps the previous App; it is not a rename. Copies retain the same
package ID. Synchronization updates every copy's package metadata and enabled
state, while preserving its own directory name, associated Program, note and
angle/format/digits/complex settings. Each copy owns its own metadata body.
The AXF code and application data remain shared by package ID. Name collisions
with an unrelated App use an ID suffix; existing user or built-in Apps are
never overwritten. A failed copy update does not block the other copies;
synchronization returns the first error and can repair the failed file later.

## Icon, version and Info

Native rows use the original catalog widget and drawing services. The package
mono1 icon is row-major with `ceil(width/8)` bytes per row and the least
significant bit at the left. The row displays up to 16 pixels, with power-of-two
downsampling for larger icons. Missing icons use a small generic mark.
The row shows the current package version, `OFF` for a disabled app, or `NO RT`
when the bootstrap cannot validate an active Runtime. Stock rows retain their
original drawing callback unchanged. The first availability check in each Apps
widget validates the Runtime journal and container. The widget owns a small
integer-state cache, so additional rows and redraws reuse that result. Runtime
management, Runtime publication and Catalog mutations invalidate the active
view; opening a new Apps widget starts with an empty cache. START still performs
full validation and the cache retains no Runtime pointer or callback.

The original Shift+Apps Info view belongs to the **current App**, rather than
the highlighted catalog row. Starting the app establishes that ownership.
On the first confirmed absence of a type 7 `.hpappnote`, synchronization creates
an editable note containing the initial package title, version, ID and
description. Existing files, intentionally empty notes and loaded or unsaved
notes are preserved. Later package updates do not replace user notes; the
current version and state remain visible in the catalog. The normal original
Info loader owns all note buffers, and its leave/save paths persist edits.

## Start, exit and Delete

START follows the original App switch and calls the permanent class proxy.
The proxy first enters the normal Home view, then asks the bootstrap to load
the Runtime. The Runtime validates and loads the independent AXF, invokes its
GUI entry on its private stack, closes scoped resources and restores Home.
Invalid metadata, disabled packages, unavailable Runtime files and failed
activation produce a normal original message widget. Its text is copied into
the widget; it does not borrow stack or Runtime text after the callback.

The narrow original Delete-confirmation callback forwards cancellation and
stock Apps unchanged. A confirmed native Delete removes the selected named
copy and its original note/Program. Other copies keep their data and remain
installed. Deleting the last copy uninstalls the package through the Runtime
journal. An explicit package REMOVE still uninstalls all its copies. The
callback refreshes the original list and never invokes a
second stock deletion on an object that synchronization may already free.
If the Runtime is unavailable, the callback keeps the object and shows an
error; deleting only the `.hpapp` would leave an installed AXF able to recreate
the row later. The normal user-application data namespace remains separate
from installation journals and code banks.

The separate original Clear All confirmation also reaches the registry. With
an active Runtime it removes all registered GUI packages, including packages
whose row is missing, before allowing the original clear/reset operation.
Native function packages remain installed. Cancellation preserves the stock
flow. A failed native removal refreshes the list and reports the error while
preserving original Apps. If the Runtime is unavailable and native rows remain,
Clear All asks the user to restore it; an entirely stock catalog keeps the
original behavior.

## Observing the real execution path

`tools/observe_catalog.py` boots the original system from a supplied candidate
and NAND checkpoint, then accepts ordinary front-panel commands. After the
declared SB JUMP it forbids CPU/register/memory injection. It discovers the
external Runtime from the real bootstrap call, verifies its relocated image,
and then discovers the independent AXF entry from the actual loader call.
Screenshots and guest framebuffer hashes accompany entry/return, stack,
resource and catalog observations. Hot graphics tracing has a documented
sampling budget; drawing continues normally after the host removes those
observation breakpoints.
File observations validate 32-bit lengths and retain at most 4096 bytes per
read/write, with an explicit truncation flag; GraphPad's 752-byte records fit
in full. Scope observations validate the invocation pointer and magic before
reading the current 32-byte structure. Catalog selection is interpreted only
after recognizing the original Apps widget and validating its sort mapping.

For a session that tests upgrades or rollback, pass repeated
`--additional-runtime AXRT BUILD_DIR` pairs. Input and build hashes identify
each expected module independently. The output directory is an observation
artifact and must remain outside the source repository. Passing a source build
or an observer smoke check alone does not establish original-OS acceptance;
use the actual run records and visible Apps START results.
For an independently rebuilt emulator, supply its `--binary-receipt` alongside
`--binary`; the same model-identity validation used by the USB runner applies.

An explicit `app_details: true` command captures native Apps' current settings,
loaded note text and loaded associated-Program source. It never calls the
original lazy loaders: open Info or the original Program editor normally first.
Text captures stop at their declared length or UTF-16 NUL and are bounded at
4096 bytes, with truncation recorded. These snapshots allow update checks to
compare user content without writing original files through the observer.

`tools/audit_graphpad.py` independently relocates the supplied AXF image and
compares it with the recorded loader result, then checks the Apps callback
chain, private stack, returns, resource release, actual file bytes and the
post-boot RSP write prohibition. `--require-save` checks a real SAVE/readback
sequence. `--expected-page-sha256` accepts only a complete, valid page read
before that invocation's first write, with read mode, EOF and close verified;
it cannot mistake a fresh SAVE's readback for a previously stored page.
Screenshots are linked to a separately hash-bound visual review.

`tests/check_alias_sync.py` compiles the actual ARM adapter and exercises it
with Unicorn stubs at the original file/allocation/directory boundaries. It
checks independent SAVE-copy bodies, preserved user content/settings,
disable/enable, partial I/O or allocation failure and repair, selected-copy
deletion and explicit removal of all copies. This bounded logic regression
supplements the original-OS SAVE, update and Delete acceptance; it does not
replace it. Run it with an installed
`arm-none-eabi-gcc` and Python `unicorn`, keeping `--out` under the ignored
`build/` directory or outside this repository.
