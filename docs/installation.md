# Installation and application management

These commands target **Rev 19148 in the maintained EmuGII model**. They do not
open a physical calculator. The supported image checks, measured updater
behavior and outstanding hardware conditions are listed in
[Compatibility](compatibility.md) and [Acceptance](acceptance.md).

Aspex installation has two stages. Install the matching permanent Bootstrap,
then install the external Runtime and applications as files. The complete App
path requires Bootstrap ABI 1.2 and Runtime 2.2.0 or later. Existing ABI 1.0–1.5
AXFs remain compatible according to their declared requirements; the current
SDK's ABI 1.6 adds file and exchange services. See the
[component table](user/compatibility.md#match-bootstrap-runtime-and-applications)
for the distinction between compatibility minimums and the development candidate.
Preserve the most recent stopped NAND when starting the next model session; an
old checkpoint also contains old user data.

## Normal installation through Files

On a compatible environment that already has Bootstrap, Runtime and **Aspex
Files**, use Files for ordinary application and Runtime updates:

1. Open **Apps → Aspex Files → START**. On first use, choose **F4 — CREATE** and
   confirm creation of the 4 MiB exchange volume in the original filesystem.
2. Enter **F1 — USB TRANSFER** and copy a complete `.axapp` to the disk's `Inbox`.
3. Safely eject the disk on the computer and wait for Files to finish USB mode.
4. Choose **F2 — INBOX**, inspect the package and confirm installation.
5. Return to the original Apps Catalog and START the installed application.

An `.axapp` contains an independent AXF together with its original App name,
workspace, Note and linked Program. Files also accepts AXF packages and AXRT
Runtime updates. Copying a file alone neither installs nor executes it. PC
Manager is optional; the checked Windows Connectivity Kit has no App-file import
menu. See [Files](user/files.md) and the separately recorded
[USB host acceptance](user/compatibility.md#usb-host-acceptance). Standard MSC
protocol support does not establish acceptance on every computer or device.

The following source-built model procedure provisions Bootstrap, Runtime and
Files when this normal path is not yet available. Its bounded Program streams
also remain a recovery route when Runtime or Files cannot run.

## 1. Build and install the bootstrap

Follow [Building](building.md) to obtain the compiler, model and separately
acquired original `firmware.sb` and `updater.sb`. Run the following commands from
the repository root. The original-system NAND must have completed the normal
language selection and first-run setup, followed by **Shift → ON/C** to save and
turn off.

`inputs/stock-nand.bin.gz` is an explicit proprietary reproduction input,
separate from the two SB files. The retained acceptance bundle supplies this
initialized model state; its compressed and raw identities are recorded in
[`firmware/inputs.lock.json`](../firmware/inputs.lock.json). It is a model
checkpoint, not a physical-device dump. The repository's system installer
preserves an existing medium and does not generate or format blank NAND.
Supplying only the two SB files is therefore insufficient for a new blank-media
model session. A different valid initialized state can be supplied, but its
identity and original first-run completion must be recorded independently.

```sh
poetry run make build OUT=build/platform STOCK=inputs/firmware.sb
poetry run python tools/model_checkpoint.py snapshot \
  --input inputs/stock-nand.bin.gz --out checkpoints/before-aspex
poetry run python tools/model_install.py \
  --firmware build/platform/firmware/aspex-runtime-rev19148.sb \
  --updater inputs/updater.sb \
  --binary build/emulator/qemu-system-arm \
  --binary-receipt build/emulator/build-receipt.json \
  --seed checkpoints/before-aspex/nand.bin.gz --out runs/bootstrap
poetry run python tools/audit_model_update.py runs/bootstrap --out runs/bootstrap/audit.json
poetry run python tools/model_checkpoint.py snapshot \
  --input runs/bootstrap/nand-working.bin --out checkpoints/bootstrap
```

Use a new output directory for each command that creates a session or build.
The `--binary-receipt` argument is needed for a model built from the pinned
source recipe; the exactly retained tested binary is also recognized by its
hash. Add `--library-path /path/to/matching/libraries` when the model requires
an explicitly paired dynamic loader and libraries.

The installer runs the original ARM updater, checks all three complete system
copies and leaves the user data drive alone. It does not silently format an
uninitialized medium. A compatible system-sector delta is also available;
[the deployment reference](../firmware/README.md#differential-system-deployment)
describes its full-base preflight and readback requirements. A delta changes the
bootstrap, whereas an AXRT installation changes only the external Runtime.

## 2. Install Runtime and GraphPad through ordinary Programs

The full build produces the independent Runtime, applications and a combined
Runtime/GraphPad stream manifest. This is the provisioning and recovery path.
Each part is a small ordinary HP Program. The host repeatedly
replaces one reserved carrier name, verifies the original USB receiver's source
readback, selects that Program in the original Program Catalog and presses
**RUN**. It verifies the actual native command returns before advancing.

```sh
poetry run python emulator/usb_import.py \
  --seed checkpoints/bootstrap/nand.bin.gz \
  --firmware build/platform/firmware/aspex-runtime-rev19148.sb \
  --build-dir build/platform/bootstrap \
  --runtime build/platform/runtime/aspex-runtime.axrt \
  --runtime-build build/platform/runtime-build \
  --binary build/emulator/qemu-system-arm \
  --binary-receipt build/emulator/build-receipt.json \
  --imports build/platform/installers/imports-graphpad.stream.json \
  --execute-stream --out runs/graphpad-install
```

Then install Files from its own generated manifest, continuing from that saved
state. The combined GraphPad manifest does not include Files:

```sh
poetry run python emulator/usb_import.py \
  --seed runs/graphpad-install/nand-checkpoint.bin.gz \
  --firmware build/platform/firmware/aspex-runtime-rev19148.sb \
  --build-dir build/platform/bootstrap \
  --runtime build/platform/runtime/aspex-runtime.axrt \
  --runtime-build build/platform/runtime-build \
  --binary build/emulator/qemu-system-arm \
  --binary-receipt build/emulator/build-receipt.json \
  --imports build/platform/installers/aspex-files-1.0.2.stream.json \
  --execute-stream --out runs/files-install
```

`AXCHUNK` is the default disposable Program name. Do not use the name of a user
Program: the original transfer replaces that Program's source. The final carrier
is replaced with a small completion receipt that calls `ASPEXRT(7,0,0)`. The
runner executes this receipt through the original Program Catalog and requires
a successful storage-sync result. The carrier may subsequently be deleted
through the original Program Catalog. This workflow requires the current
Bootstrap with explicit storage synchronization, the current firmware image's
mapper reserved-region repair, and a Runtime satisfying that Bootstrap's version
floor: 2.2.0 for ABI 1.2. The stream runner checks the
firmware profile before creating a working NAND or starting the model, and
rejects an older integration image without this repair. Updating only AXRT does
not update the permanent bootstrap or original-system instruction.

The default 2,048 package bytes per carrier bounds temporary interpreter memory.
It is not an application-size limit. The manifest binds every source and the
complete AXRT/AXF checksum, and only the final part publishes a package. Do not
upload all same-name parts without executing them in order. Omitting
`--execute-stream` performs a source transfer only. Keeping a chain of every
parsed installer Program resident can exhaust the original interpreter's memory;
use the single-carrier stream for both small and large packages.

The runner verifies the actual selected Program name and source, checks native
returns, waits for the original RUN/evaluation frames to return, and returns to
Home before requesting normal OFF. A read-only, fingerprint-checked Rev 19148
observer records the original full-state save, cache and drive flush returns,
and the completion boundary before power reset. A fixed delay or an idle CPU
address is insufficient. `--save-timeout` bounds host waiting; it does not
change the device's save operation or assert power-loss safety.

The explicit sync is necessary because the original data-drive flush returns
success without flushing NAND mapping state. Bootstrap and Runtime therefore
commit completed package writes through both the filesystem/cache and the
original NSSM/mapper path; the final receipt also covers the later Program
source transfer. A successful original OFF alone does not establish that
boundary. The observer retains the actual storage helper calls and returns
separately from its fingerprint-checked OFF-save trace.

Use the current source-built model and its matching `--binary-receipt` for
persistence acceptance. Its RTC PERSISTENT1 implementation preserves all 32
documented GENERAL bits, including the original mapper's clean-state flag.
The retained earlier model remains useful for reproducing historical runs;
those receipts are not evidence for the corrected RTC behavior. See
[model maintenance](../emulator/README.md) and
[compatibility](compatibility.md#storage-layout-and-rtc-state).

Inspect `run.json`: a checkpoint is also retained after failure for diagnosis,
so its existence alone does not mean installation succeeded. A successful
receipt has no `error`, has `stream.completed: true` and
`stream.receipt_sync_completed: true`, lists the committed package hashes, and
has `original_save_assessment.completed` and `successful`
set to true. `original_save` retains the actual returns and pending frames.
The source-only import path uses the same save observation. Cold-start package
and data recovery are checked separately; even a completed original save is
not a substitute for that check.

## 3. Launch from the original Apps Catalog

```sh
poetry run python emulator/ui.py \
  --binary build/emulator/qemu-system-arm \
  --candidate build/platform/firmware/aspex-runtime-rev19148.sb \
  --seed runs/files-install/nand-checkpoint.bin.gz \
  --out runs/graphpad-use --port 8765
```

Open the local URL printed by the viewer. Press **Apps**, select **GraphPad**
beside the original applications and choose **START**. Use the arrow keys to
move, **F1** to draw, **F2** to erase, **F3** to undo/redo, **F4** to clear,
**F5** to save and **F6** or **ON/C** to exit. Exit returns to the original
Home view. Saving the sketch is explicit; exit does not silently save it.

Return to Home and use normal **Shift → ON/C** OFF before stopping the session. Continue from
that session's `nand-working.bin` to retain its changes. The web viewer is only
the model's front panel; the original OS owns the Apps Catalog and invokes the
native class callback. No Aspex Manager or manually typed `ASPEX()` call is
required to start a graphical app.

## Install and update another application

Use the normal Files workflow above with a complete `.axapp` or independent AXF.
An update keeps the application's unique `app_id` and increases `app_version`
when its executable content changes. Files can finish Catalog coordination by
retrying an exactly identical file after a commit; it rejects changed content
at the installed version and downgrades. A same-name update preserves the
receiving workspace and personal fields. A new App name can create a separate
workspace. See [App distribution](development/native-app-distribution.md).

For source development, build an independent AXF using [the SDK](../sdk/README.md)
and produce a complete App with the
[App packaging tool](development/native-app-distribution.md). If Files is not
available, generate the retained fallback stream from the AXF:

```sh
poetry run python apps/tools/make_installer.py dist/apps/my-app.axf \
  --stream --name AXCHUNK --out dist/installers
```

Run `emulator/usb_import.py` as above with the new manifest and the **latest**
stopped NAND. Supply the AXRT and exact build receipt for the Runtime currently
installed. The bootstrap firmware and Runtime need not be rebuilt for an app.
The loader validates required ABI, capabilities, firmware profile, metadata,
container integrity and relocations before publication or execution.

A GUI package creates or updates its original App object automatically. The
package version, icon and description are stored with its metadata. Updates
preserve the original user-visible name, notes, associated Program and App
settings. The original **Info** view displays the generated description when
no user note exists; later updates preserve the user's note. Native function
packages remain available to PPL through `ASPEX(id,a,b)` without adding an
unusable graphical row.

Original Apps **SAVE** creates another named App workspace for the same package.
Each copy keeps its own name, note, associated Program and numeric settings;
package updates and enable/disable operations synchronize every copy. The existing
named-file API shares files by the stable package ID. ABI 1.5 additionally
provides workspace files inside each original App body; SAVE copies their
current contents and subsequent edits remain independent. See the
[workspace storage contract](development/workspace-storage.md).

The complete original **SEND** path includes that workspace, its Note and
linked Program, and the verified independent AXF. It does not include Runtime
or shared application-private files. The receiver needs the compatible platform;
code received through original SEND is installed on first START. Physical
calculator-to-calculator SEND remains a separate acceptance item.

Original Apps **Delete** removes the selected workspace. Other SAVE copies
remain usable; deleting the final copy also uninstalls the native package.
Original **Clear All** follows the original confirmation flow, removes GUI
packages through the Runtime and then performs the original App operation.
If Runtime is unavailable while native entries remain, the native management
proxy reports that condition instead of deleting only the visible projection.
Application-private files survive package removal so the same application ID
can recover its data after reinstallation.

PPL management remains available for scripts and development:

| Command | Result |
|---|---|
| `ASPEXCTL(4,id)` | Inspect an installed package |
| `ASPEXCTL(6,id)` | Disable execution and persist the Catalog state |
| `ASPEXCTL(7,id)` | Enable the package again |
| `ASPEXCTL(3,id)` | Uninstall the package and all of its Catalog copies |

## Update, remove or recover Runtime

On a running compatible platform, inspect and confirm an AXRT update in Files.
For a source-built update, build the Runtime version configured in the project
metadata. Confirm it is newer than the active version before installing:

```sh
poetry run python integration/build_runtime.py \
  --out build/runtime-update --dist dist/runtime-update
```

If Runtime is absent or Files cannot run, generate the recovery stream:

```sh
poetry run python apps/tools/make_installer.py dist/runtime-update/aspex-runtime.axrt \
  --stream --name AXCHUNK --out dist/runtime-installers
```

Use the same bounded USB/Program workflow with the latest state and a compatible
Bootstrap ABI 1.2. This Bootstrap refuses Runtime versions before 2.2.0 in staging,
active selection, fallback and rollback, so old code cannot discard workspace
metadata. For later compatible updates, the Bootstrap remains unchanged.
For mixed manifests observed across an update, `--additional-runtime AXRT
BUILD_DIR` supplies another exact known module identity. A successful SEAL
publishes the new bank only after validation and readback. Normal same-version
or older-version updates are rejected; an explicit rollback changes the
published version baseline.

These commands belong to the permanent bootstrap and work while Runtime is
absent or disabled:

| Command | Action |
|---|---|
| `ASPEXRT(0,0,0)` | Query the active Runtime version |
| `ASPEXRT(0,1,0)` | Query absent/active/disabled/invalid state |
| `ASPEXRT(4,0,0)` | Disable Runtime, retaining recovery banks |
| `ASPEXRT(5,0,0)` | Validate and republish a retained Runtime meeting the Bootstrap version floor |
| `ASPEXRT(6,0,0)` | Disable execution and remove the owned Runtime payload/stage |
| `ASPEXRT(7,0,0)` | Commit closed-file cache and NAND mapping changes; return zero on success |

Runtime removal preserves installed AXF packages, private application data and
ordinary user objects. Reinstalling Runtime restores their execution path.
The permanent compatibility shim remains so persisted command and App types
still have valid original-system entry points. Removing that shim and returning
to an unmodified stock system requires the separate
[object-migration procedure](development/bootstrap-migration.md). It converts
native Apps to stock Function placeholders and verifies an external archive of
the exact original native bodies, including their workspace-file contents,
before applying changes. Shared private files remain on the data volume; the
replaced native workspace body is recoverable from the archive, not from the
Function placeholder. Keep the archive until native restoration is verified.
Flashing an old NAND image also restores its older user data.

If a transfer stops, retain its report and do not assume a final publication.
Restart a complete package stream from BEGIN using the latest stopped state.
The previously published Runtime or application remains the protected version
until a new SEAL commits. For an app update that reports an error after commit,
inspect its persisted package state before retrying with the same version.
The transaction contracts are in [AXF format](../runtime/FORMAT.md) and
[Bootstrap](../bootstrap/README.md).
