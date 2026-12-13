> Historical Aspex 2.x format and migration reference. Normal Aspex 3.0 applications are ordinary FAT AXFs launched by the resident Shell. See [native-app-distribution](../../../development/native-app-distribution.md) for the current contract.

# Native App distribution

Aspex retains AXF as the independently built executable format. An original HP
App can now carry that unchanged executable, its metadata and an initial
workspace. The package uses the existing class-15 App body and original App
transfer sections. It does not introduce another executable loader.

This path requires Bootstrap ABI **1.2** and Runtime **2.2 or later**. Upgrading
the Bootstrap temporarily leaves older Runtime banks unavailable; install the
matching AXRT before importing or starting native Apps. Existing AXF ABI
versions remain supported according to the SDK compatibility checks.

## Build a distribution

Build the application with the normal SDK, then run:

```sh
poetry run python catalog/tools/hpapp.py dist/hello/hello-1.0.0.axf \
  --name "Hello World" --output dist/hello/Hello_World.axapp
```

`--note` and `--program` accept UTF-8 text files for the initial original Note
and linked Program. `--workspace previous.f7` retains a saved workspace's name,
numeric settings, private files, Note and Program while embedding the newly
built AXF. Its application ID must match. An explicit `--name` selects a new
workspace name. An explicit name must fit the original 31 UTF-16-unit App limit.
Without an explicit name, the tool projects the AXF display name into that
original representation, replacing reserved characters and truncating only at
complete Unicode characters. The embedded AXF metadata remains unchanged.

The outputs serve different purposes:

| File | Contents | Intended use |
| --- | --- | --- |
| `.axf` | Independent ARM executable and application metadata | SDK output and installation through Aspex file services |
| `.axapp` | Complete original F7 App message: name, typed body, Note and Program | Single complete distribution imported with Files from the exchange volume |
| `.hpapp` | Original typed App body, including the distribution record | Typed-only compatibility import; filename supplies the name and metadata supplies the initial Note |
| `.f7` | The same original F7 message used by `.axapp` | Transport fixtures and older workspace backups |

The normal application build emits both `.axf` and `.axapp` for every GUI
application. `.axapp` introduces a filename extension for the existing wire
message, not another executable or container encoding. `--output file.hpapp`
explicitly selects the typed-only output; `--wire-output file.f7` optionally
saves a second copy of the complete message for transport tests.

A `.hpapp` body has no embedded directory name, Note or linked Program. Those
are separate objects in the original system and separate sections of the App
USB message. Renaming a file is not a substitute for preserving these sections.

The recovered HP Connectivity Kit **2013-11-11** has no App-file import entry.
Its bundled *HP Connectivity Kit* help, pages 3–5, lists only update checks,
language selection and exit in File, and six calculator object categories:
Real, Complex, List, Matrix, Programs and Notes. The captured Windows File
menu and calculator tree match that documentation. The calculator user guide,
pages 153–154, broadly describes PC App transfer, but does not establish an
implemented file-import operation in this Kit build. Aspex therefore does not
route `.hpapp`, `.axapp` or `.f7` installation through CK.

The calculator's **Apps Library** is its original application catalog: it
selects and starts Apps, saves named copies, and offers the original transfer
operations. On Rev 19148, the original typed-file function at `0x165710`
selects the calculator's `A:\data` directory. File type 2 appends `.hpapp`;
types 7 and 8 append `.hpappnote` and `.hpappprgm` for the separate Note and
associated Program. This is the calculator's internal filesystem, not a
Windows folder monitored by Connectivity Kit.

The recovered Kit executable also contains `.hpapp` document-template
resources. Its initialization registers editor templates sharing `CCalcDoc`
and `CChildFrame`, with separate view classes. These resources include Function
(string ID 331), Real (356), Complex (358), List (360), Matrix (362), Note (364)
and Graphics (366), as well as other built-in App views. Each template contains
newline-separated view/document names, a file-filter label, `.hpapp`, and
document registration names. Consequently, finding `.hpapp` in those resources
does not establish a usable App import operation: the same extension also
appears in the ordinary data editors' templates.

The English `Application Library` literal in this executable belongs to a
calculator vocabulary table beside START, RECV, SEND, RESET and SAVE; the same
label is present in the original firmware. The recovered help and captured
Windows interface do not establish a PC Apps Library that loads or stores App
files. No Windows App-library directory or executed CK file-import path has
been verified. Static template registration is evidence of editor scaffolding,
not a tested `.hpapp` round trip. The inspected main executable SHA-256 is
`ef83792bbab596fa4e0e7a76a311ab88401d2ac3b9d102b2e06cb928c81da1f9`.

The supported platform path is to copy the complete `.axapp` to the exchange
volume and choose **Confirm Install** in **Files** on the calculator. Files
validates the complete App and commits its executable before reporting success.
Then choose the App in the original Catalog and press **START**. New-name import keeps
the original name, numeric settings, private workspace records, Note and
associated Program source. Typed-only `.hpapp` import uses a generated initial
Note. Both reject names owned by another App and unregistered backing files.
An initial persistence failure removes only the newly created App, so the
original source file can be retried. The ordinary original USB F7/F8 path and
the PC Kit user interface remain distinct capabilities.

The optional Manager can send a complete `.axapp` through the verified model's
original USB receiver without preparing installation Programs:

```sh
poetry run python -m aspex_manager --model private/model.json send-app \
  dist/hello/Hello_World.axapp --out build/send-hello
```

This operation creates a new workspace and requires **START** to install its
code. It refuses existing names; use Files for a same-name package update.
The receipt reports transport separately from execution. `--name` can select
another new workspace name. This model operation is distinct from Manager's
Program backup/restore and is not exposed as a physical-device App sender.

Primary documentation is [the bundled HP Connectivity Kit help](https://renkinnabe.secret.jp/wp-content/uploads/2020/12/Connkit_Help_ENU.pdf)
and [HP's calculator user guide, Edition 2](https://hpcc.org/calculators/hp39gii/HP_39gII_User_Guide_EN_NW249-90001_Edition_2.pdf).
The recovered installer SHA-256 is
`e2249d5b517b34ed5d981dd5dbc20e44b34900e377f314aaa720cf9af497c77b`;
its bundled English help PDF SHA-256 is
`9f7454116704347f8db883a5e8be3c65281139c3eed30edf9514131f4744a267`.

## Installation and code ownership

The original receiver still creates and owns the App object. A new-name native
transfer first rejects reserved names and checks the original App, Note and
Program file types. An orphaned file or a storage error prevents replacement;
only a confirmed missing file counts as an available name. It then passes the
Runtime's complete read-only AXF validation: header and metadata, checksum,
every relocation offset and target, and platform/API requirements. This checks
the package without allocating its execution image, BSS or stack. If accepted, the
original receiver registers and persists the workspace with its executable
attached. The first ordinary Apps Catalog **START** performs the installation:

1. Validate the full AXF, its checksum, target firmware, ABI, capabilities,
   relocation table, application ID, version and metadata. The actual code-bank
   transaction also allocates and validates the execution image and its declared
   BSS/stack; an allocation failure leaves the pending source available to retry.
2. Publish the executable through the existing inactive AXF bank and package
   journal. Read back its contents and commit original storage caches.
3. Reconcile other installed workspaces and complete their storage barrier,
   retaining every pending executable-bearing body.
4. Publish the selected workspace's installed metadata and remove its transport
   executable in one verified, synced write. Bind that workspace and run the
   normal AXF lifecycle.

Files uses the same transaction during **Confirm Install**, then returns to its
file list. It does not launch the imported application. A later Catalog START
uses the installed package and binds the selected workspace.

Installed workspaces share one package identity and its journalled code banks.
They retain independent original App names, numeric settings, Notes, linked
Programs and workspace-private files. Application-private shared files remain
in the existing application namespace. Ordinary SAVE and shutdown do not add
another executable to each workspace.

An incoming package never silently downgrades a newer installed version. An
equal-version import must match the installed file byte for byte; an ID/version
collision with different code is rejected. A newer installed image is checked
against its actual bank, journal and supported ABI before an older incoming
copy is deduplicated.

If package validation, publication or Catalog reconciliation fails, the incoming
executable remains attached to its original App for retry or recovery. A retry
recognizes already committed code and repairs the Catalog without reinstalling
the bank. Ordinary START also repairs a resolved workspace after a same-name
code update whose Catalog write failed. A failed deduplication write
keeps the previous in-memory body and attempts to restore its original file.
The code bank journal is authoritative; the original App-file update is a
verified original-filesystem operation, not a claim of independent power-loss
atomicity for every stock object.

## Original App operations

| Operation | Native App behavior |
| --- | --- |
| START | Install a pending executable if needed, then run through the existing GUI lifecycle |
| SAVE | Make an independently named workspace copy; installed copies share the package's code |
| DELETE | Delete the selected workspace; deleting the last copy also uninstalls the package |
| SORT | Use the original Catalog ordering and selection mechanisms |
| Info | Use the original Note; package reconciliation does not overwrite user edits |
| Linked Program | Preserve the original Program and transfer its current source |
| SEND / host F8 export | Reconstruct a complete distribution from the installed bank and the current workspace |
| Same-name, same-ID import | Validate and update shared code, preserving the receiving workspace's user content |
| Same-name, different-ID or stock-App collision | Refuse the transfer before the original receiver can delete the existing object |

To import another workspace's data alongside an existing workspace, choose a
different App name. A same-name package update deliberately preserves local
data instead of replacing it with the sender's initial workspace. Updating
shared code preserves the receiving installation's enabled/disabled policy.
Starting a newly imported OFF workspace can install its package; a fresh
installation uses the package manager's normal enabled default.

SEND allocates one complete original transfer message, appends the verified
installed AXF, and includes the current Note and Program source. The permanent
Bootstrap sends it synchronously and releases its stock-heap allocation after
the Runtime has unloaded. No Runtime pointer remains in an original object.
A missing or incompatible Runtime produces a visible error instead of sending
a workspace that silently omits its executable.

Legacy workspace-only F7 exports remain usable for a new, absent name. They
still depend on an already installed matching package; they cannot replace an
existing workspace through the distribution update path.

## Serialized record

The existing 32-byte `AXCA` header and workspace TLV `0xA501` remain unchanged.
One additional Catalog-only TLV uses tag `0xA502`, zero flags and an unchanged
AXF byte string as its payload. Standard TLV alignment padding is zero.
AXF metadata itself rejects both Catalog-private tags.

The body parser rejects duplicate executable records, malformed extents,
nonzero flags/padding, malformed workspace records and duplicate workspace
file names. Ordinary metadata must exactly match the embedded AXF. Removing a
transport record retains the installed package's metadata, including unknown
optional records, and the receiving workspace's private data. This also keeps
older incoming workspaces consistent when a newer shared package already exists.

No new application-count or package-size policy quota is introduced. The
original signed byte count, App name representation, allocator, available
storage and transient transfer allocations still apply. Preview and F7 validation
copy only the fixed 32-byte body header to aligned stack storage; validated TLVs
borrow the caller's bytes. They do not allocate another complete body for
alignment, and use the shared `axl_validate_source` parser without reserving
execution memory.

Files still reads one complete App container. New-object import writes and
verifies its borrowed body through the original typed-file API before registering
a clean, lazy original object. After durable AXF staging, Files releases its own
transport allocation before SEAL reserves the real image, BSS and stack. The
complete original pending file and exchange source remain available for failure
recovery. Original START retains its original-owned pending body, and F7 retains
the original receiver's borrowed message; neither owner is discarded to reduce
memory use. These simultaneous allocations can still produce a normal resource
error. Available NAND capacity alone does not establish a usable App size.

## Implementation and verification

`catalog/src/distribution.c` reuses the production AXF loader and bank manager.
`stock_catalog.c` owns original App persistence and bounded workspace records.
`shim_transfer.c` and its Thumb veneers wrap only the verified Rev 19148
SEND/receive boundaries. The firmware builder checks each replaced instruction
before applying a hook. The receiver preserves all five original arguments,
including the stack-resident timeout.

The original Apps widget owns a small availability cache. Rendering additional
native rows reuses that view's Runtime state instead of rereading and validating
the whole Runtime per row. Management operations invalidate the view cache;
application startup still performs full validation.

Relevant checks are:

```sh
poetry run python -m unittest tests.test_distribution tests.test_app_transfer
poetry run python catalog/tests/check_alias_sync.py --out build/catalog-checks
poetry run python catalog/tests/check_transfer_hooks.py \
  --build-dir build/reproduced/bootstrap --out build/transfer-hooks.json
```

The host transaction tests and ARM boundary fixtures are regression tests. They
do not replace original-OS import/START/SEND, cold-start persistence, Windows CK
file import or physical-device acceptance. Consult the release acceptance
record for the results of those separate operations.
