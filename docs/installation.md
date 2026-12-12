# Aspex native deployment and recovery

Rev17818 and Rev19148 have separate native profiles and model evidence.
Initial physical-device adaptation is still in progress; these results do not
make this a general hardware-installation release. [Compatibility](user/compatibility.md)
and the [acceptance index](acceptance.md) distinguish the evidence.

## Using a supplied Windows test package

Extract the matching package and double-click **Start.cmd**. Manager selects the
current loading results; use the action shown on screen. You do not need source
code, review hashes, JSON files or manually chosen transaction directories.
The [short Windows guide](user/windows-readonly.md) gives the ROM-entry and
battery-powered restart steps. After read-only preparation, **Cancel preparation
and return** ends that prepared transaction without installing Aspex.

The build commands and protocol details below are maintainer reference. They
are not additional steps for a user running the supplied package.

The native qualification build selects Bootstrap ABI 1.6, which provides the
permanent Aspex entry, ALPHA+APPS path and immutable recovery Runtime. The native build creates Runtime first and embeds
those exact AXRT bytes in Bootstrap. No PPL carrier is required to provision
normal 3.1 applications or to make the built-in Shell available.
Ordinary sessions retain the ABI 1.3 prefix. Startup archive diagnostics use
ABI 1.4, split Core/Shell uses ABI 1.5, and Home input uses the ABI 1.6 tail.

## Build without proprietary inputs

```sh
poetry sync
poetry run python toolchain/install.py --download
export PATH="$PWD/toolchain/sysroot/usr/bin:$PATH"
poetry run make build PYTHON=python OUT=build/aspex-3.1 REVISION=19148
poetry run python tools/bundle_platform.py --build-dir build/aspex-3.1 --out dist/platform
```

Use a new output directory. `make build` and the release quality gate select
the complete `native-qualification` recipe and the Runtime version from
`pyproject.toml`: split Core/Shell, optional maintenance, and the current system,
thread, object, hardware and Home-input providers. Core allocation is limited
to 15 pages without reducing the original heap reserve. The 3.1 packager rejects
an older default configuration or components from a different firmware revision.
The pipeline builds independent components, runs
host loader/Shell/resource/FAT checks and target ARM newlib contracts, then
records exact hashes. The platform archive excludes test fixtures, HP firmware,
NAND, toolchain archives and emulator binaries. `bootstrap/addon.bin` is an
Aspex-owned component, not a file to send directly to a firmware updater.

## Build a local model image

Obtain the supported original firmware and updater separately under their
original terms. `--stock` must match the selected `--revision` exactly. The maintained
Rev 19148 procedure below requires SHA-256
`1eed3bed373d8721d7ba79aa9d217a18fe40e475dff5395ccf532e0d15b26cc5`.
An initialized, normally stopped model NAND is a separate input; firmware and
updater alone do not constitute an initialized user-data medium.

```sh
poetry run make build PYTHON=python OUT=build/aspex-3.1-model \
  REVISION=19148 STOCK=inputs/firmware.sb
poetry run python tools/model_checkpoint.py snapshot \
  --input inputs/stock-nand.bin.gz --out checkpoints/before-aspex-3.1
poetry run python tools/model_install.py \
  --firmware build/aspex-3.1-model/firmware/aspex-runtime-rev19148.sb \
  --updater inputs/updater.sb \
  --binary build/emulator/qemu-system-arm \
  --binary-receipt build/emulator/build-receipt.json \
  --seed checkpoints/before-aspex-3.1/nand.bin.gz --out runs/aspex-3.1-install
poetry run python tools/audit_model_update.py runs/aspex-3.1-install \
  --out runs/aspex-3.1-install/audit.json
```

The model installer copies its stopped input and uses the original updater.
Retain the original checkpoint and the updater readback/audit receipts. After
ordinary original-OS OFF/save and model closure, make a new checkpoint from the
working NAND for subsequent sessions. Reopening an older checkpoint also
reopens older user data.

## Enter and populate the native environment

Open the single original **Aspex** entry or press **ALPHA + APPS**. A genuine
first launch offers 32 MiB by default, 16 MiB, 64 MiB or a custom whole MiB size;
creation starts only after confirmation and checks actual original free space.
Cancelling leaves file/disk tools available while RUN stays blocked. Existing
volumes skip this choice. A missing volume with any remaining migration or
retirement record requires recovery; CREATE cannot replace it with an empty disk.
Native preparation migrates legacy data through the adapter. If migration fails,
RUN remains blocked and the Shell reports the error while file/disk tools stay
available. Restore a missing volume or inspect space and grow as needed, then use **DISK → RETRY
DATA MIGRATION**. Successful create/grow also retries preparation.

Use **DISK → USB TRANSFER** to copy ordinary AXFs into `/Apps` and external
resources into `/Resources`. Safely eject before returning to Shell file access.
The normal application distribution includes `Resources/sdk.txt` and
`Resources/sdk-large.dat` for Standard C; copy both ordinary files unchanged.
An application can run directly from any accessible directory and returns to
the same resident Shell.

## Runtime and Bootstrap recovery

An `.axrt` file is a Runtime update. Review it in the Shell and explicitly
confirm UPDATE; validation, inactive-bank writes, readback and journal publication
complete before it is selected. Leave and reopen Aspex to activate the new
version. Bootstrap's immutable recovery Runtime is independent of public FAT
files and mutable Runtime banks.

Bootstrap changes remain revision-specific system deployments. Do not infer
native support from a matching USB identity or from successful original-object
backup. Physical Rev 17818 and Rev 19148 native deployment remain unaccepted
until their separate preservation, installation and recovery requirements pass.

The read-only old-format tools and historical Program workflows remain useful
for analysis and migration. They are not the normal 3.1 launch/update route.

Before replacing or rearming an existing maintenance/archive helper, complete
[Save maintenance history before replacing a helper](user/backup-recovery.md#save-maintenance-history-before-replacing-a-helper).
This is an explicit pre-update step, not an automatic consequence of an AXRT
update or archive export. A first deployment with no old helper does not create
empty ownership history.

The reviewed history launcher uses the existing inspection-kit arguments plus
`--maintenance-history`:

```text
AspexManager --inspection-kit REVIEWED_HISTORY_KIT --inspection-kit-sha256 REVIEWED_SHA --inspection-backup ORIGINAL_BACKUP --maintenance-history
```

Use the supplied kit and its independent digest. The kit must explicitly permit
pre-update history capture for the selected calculator; an ordinary inspection
permit does not gain data-volume access by adding this option. The interface is
**Save maintenance history before update** / **Save maintenance history**.
Retain the completed `maintenance-history.json`, output/trace folders and
Loader results before confirming a new helper's startup archive prompt.

A reviewed data-backup/removal launcher supplies the matching history through
`--data-backup-history FILE --data-backup-history-sha256 SHA`, together with the
data-backup kit and complete cleanup argument group. The direct
`original-data-backup` command uses
`--maintenance-history-file FILE --maintenance-history-sha256 SHA` with its
complete cleanup argument group. Both forms require the independent data-backup
permit to authorize and bind that exact history. These options do not search
for older artifacts or create a new permission; ordinary users should use the
supplied launcher.

## Reviewed Windows updater transaction

For the first independently authorized inspection of an already-running original
updater, open the reviewed private launcher and choose **Read and save system
images**. The launcher supplies its inspection permit, independent digest and
retained original backup; no path or hash entry is needed. Manager verifies the
complete retained raw NAND and exact original SB before device reads. With a
current-connection kit, it validates this connection's completed Loader results
and discovers the unique original updater on that connection. The ROM Reader
identity is not substituted for the updater identity.

The inspection saves the actual endpoint, storage identity bytes, logical table,
and all three actual SB files with their complete sector readbacks. Each image
has its own SB integrity and firmware-profile result. Different copies remain
saved for independent review and grant no write permission. A transfer or device
identity error stops the operation without retry. Preserve the automatically
named output and trace directories shown by Manager; do not start another NAND
acquisition to compensate for an inspection failure. Keep Manager open while it
waits for any delayed USB worker exit.

The Manager commands below are the physical updater entry points. They require an independently reviewed configuration and admission file for the calculator, firmware profile, backup, target bytes and current transaction connection. They do not enter updater mode, erase NAND, or accept arbitrary SCSI commands. A factory return uses the separately bound fixed-Loader path described below. Physical installation remains gated until the device profile, restoration proof and actual Windows transport have been accepted.

Use the retained original backup. For a user-confirmed existing Rev17818 dump, the backup directory contains exactly `provenance.json`, `Rev17818.bin`, `original.sb` and `restore-proof.json`. The original BIN is checked in full against its independent SHA-256. This provenance records that an acquisition log and independent two-pass evidence are unavailable; it never invents them. The original SB must pass the complete firmware integrity/profile checks. A pending restoration proof cannot authorize deployment. Normalized NAND made for a model is not physical restoration material.

Open the supplied reviewed launcher and use **Reviewed Windows updater** with its selected configuration, authorization and original backup. Ordinary users do not enter review hashes, choose a port identifier or edit permits. Leave the transaction and trace fields empty; **Read system copies and prepare update** creates fresh directories and retains their exact identity. Preparation does not write system images.

When preparation finishes, Manager fills in the transaction identity and clears the read admission. To stop before writing, choose **Cancel preparation and return**. Cancellation is available only for an untouched prepared transaction; its saved cancellation marker prevents later deployment from that job. Wait for the completed-return and worker-exit status, then follow the restart steps in the short Windows guide. A failed or uncertain return must not be repeated.

Installation remains a separate action requiring the supplied write authorization for that exact job. Choose **Write or resume reviewed system update** only when that action has been separately provided. A fresh trace is created for each attempt. Manager saves `result.json` in the trace directory. After restarting Manager, use **Reopen saved transaction** with that file to recover the selected paths and identity. Reopening a result does not grant write permission; the write admission and every journal/backup check still run.

Use **Prepare a new transaction** to clear the previous transaction selection while retaining its saved files. The following command-line equivalents are for maintainers using the supplied reviewed values:

```text
AspexManager updater-prepare --config deployment.json --admission inspect-admission.json --admission-sha256 REVIEWED_SHA --backup ORIGINAL_BACKUP --journal NEW_TRANSACTION_DIR --trace NEW_TRACE_DIR
AspexManager updater-deploy --config deployment.json --admission job-admission.json --admission-sha256 REVIEWED_SHA --backup ORIGINAL_BACKUP --journal RETAINED_TRANSACTION_DIR --trace ANOTHER_NEW_TRACE_DIR --job-sha256 EXACT_PREPARED_JOB_SHA
AspexManager updater-recover --config deployment.json --admission job-admission.json --admission-sha256 REVIEWED_SHA --backup ORIGINAL_BACKUP --journal RETAINED_TRANSACTION_DIR --trace NEW_RECOVERY_TRACE_DIR --job-sha256 EXACT_PREPARED_JOB_SHA --loader-results CURRENT_COMPLETED_LOADER_DIRECTORY
```

With the matching updated test package, **Start.cmd** passes this run's completed
Loader results to Manager. Wait for **Current loading results selected**; no
directory selection or checksum entry is required. If that status is missing,
stop and report it rather than substituting an older result.
Current-connection kits bind the actual connection after validating both files; they do not permanently bind the package
or original backup to one PC socket. A later connection may use another socket.
Keep the connection unchanged during the operation. Historical acquisition port
and device-instance records remain unchanged, and the complete local raw backup
is still checked; changing sockets does not require another raw NAND acquisition.
Legacy fixed-port kits retain their original restriction and cannot be converted
by editing the permit.

The CLI uses `--loader-results ACTUAL_COMPLETED_LOADER_DIRECTORY` on
`updater-prepare`, `updater-deploy` or `updater-recover`; it is required for
recovery. Do not reuse an older connection's results or run the Loader again
within an active operation. Loader results are checked host evidence, not a
hardware-generated session nonce; the firmware, backup and media-state checks
remain required.

Preparation only reads and saves the transaction. For a kit that explicitly
permits factory return, deployment sends at most one original return request
(C031), after all three complete system-copy readbacks,
synchronization and ownership checks. It first saves a durable return marker;
once that marker exists, reopening the same job or resending return is refused. An accepted request alone is not proof of Home. When Manager confirms both
successful return and worker exit, a USB-only setup with no batteries is ended
by disconnecting USB, reinstalling the batteries while the calculator is off,
and pressing ON/C. Do not wait for a battery-powered Home screen while the
batteries are absent. If return or worker state is unknown, preserve the
connection, Manager and logs; do not repeat the request or start another operation.

Preparation reads the three logical system copies and retains their exact preimages. It does not acquire another full NAND dump. Entering the original updater requires its own reviewed procedure; preparation reads the system images without writing them; an enabled factory return is separately bound to the completed Loader results. Deployment requires a separate admission bound to the prepared job. It writes only derived system extents, secondary copies before the primary, with durable pending records and complete readback. The system sector size is 2048 bytes. Restoration evidence must cover the maximum modified span in all three exact logical drives, with the original SB followed by verified FF padding.

After an interruption, preserve the complete original job, journal, traces and
backups. Wait for confirmed worker exit before reconnecting. On a new connection,
run the matching **Start.cmd** once and wait for **Current loading results selected**,
then reopen the saved transaction and choose **Recover on this connection** with the
supplied authorization for that job. Ordinary Write/resume does not carry a partial
job across connections. Recovery first checks the complete current system state
against the retained journal, including any pending extent, then continues the
same frozen plan with full readback. It does not replace the old job or invent
new progress. Never delete a pending record, substitute an image or edit a
permit. If a return marker already exists, follow the one-time return boundary
above; recovery cannot resend return.

If writer exit is unconfirmed, stop further operations and keep the calculator connected and the Manager process running. Manager retains the backup and transaction handles and refuses another operation. Manager keeps the original operation thread alive and observes the child automatically; **Check worker exit now** requests an immediate observation. These checks never repeat a device command or cancellation. Only an observed process exit releases the backup and transaction handles and enables resume or quit. Elapsed time is not exit evidence. Preserve the logs and wait for the explicit exit-and-release status. Closing the browser tab does not stop Manager or its worker. A completed transfer receipt does not itself prove a successful stock-system restart.

### Reviewed finalizer proof and cleanup continuation

The Windows Manager's **Continue removal over USB** panel accepts an independently reviewed physical read kit and the complete external backup bound into its exact finalizer image. A private test kit launcher may supply the kit, its independent review digest and backup selection when starting Manager; the user can then use the panel without entering implementation hashes or running scripts. The current model-only finalizer images are rejected before USB opens. Selecting a read kit does not start its finalizer or authorize installing it.

Use **Check selected kit and backup**, then **Collect USB proof** only when the separately admitted finalizer is already running. Manager verifies the actual SB integrity and embedded admission, exact revision/profile/source and backup identities, and the live finalizer's INFO and transaction identity. A current-connection read kit discovers exactly one trusted finalizer HID endpoint and retains that handle for the operation; legacy fixed kits still enforce their endpoint pin. Do not run the Loader while the finalizer is resident. It reads INFO, terminal report and control proof twice, publishes and independently reopens each payload through the retained NTFS store, then sends STOP. A complete receipt is written only after the native USB handle has closed and its worker has exited successfully. STOP does not itself establish physical detachment or safe ejection.

The saved proof directory is filled automatically. **Verify saved USB proof** reopens its complete wire transcript and all three payloads, and **Prepare cleanup continuation** packs the unchanged first-stage admission with the exact exported control proof. After restarting Manager, reopen the same independently reviewed kit and enter the saved proof directory. A terminal proof cannot create another continuation. Keep the backup, immutable image, proof and continuation together; continuation installation and exact factory-image restoration use their separately reviewed updater transactions. Manager does not infer write permission from a proof receipt.

For maintainers assembling the private pre-release kit, the independently hashed permit has schema `aspex.windows.finalizer-read-permit.v1`, operation `collect-terminal-proof`, `predeployment_authorized: true`, `model_only: false`, and `firmware_writes_permitted: false`. It names a direct child `image_directory`, a direct `image_name` and `revision`. An explicitly reviewed `connection_binding: "current-loader-connection"` kit omits `endpoint` and session-specific connection bindings. A legacy/default `fixed` kit retains the Windows `endpoint` object (`path`, `instance_sha256`, `port_sha256`). Neither form rewrites historical proof origins. Its `bindings` contain `candidate_sha256`, `candidate_receipt_sha256`, `admission_sha256`, `backup_receipt_sha256`, `physical_profile_sha256`, and `transport_source_sha256` from the maintained updater source-identity function. The image receipt must be the separately qualified `aspex.finalizer.native-image.v1` with `model_only: false`; changing metadata cannot substitute for the exact embedded admission check or independent kit review. Predeployment authorization is distinct from physical acceptance, which can only follow actual device execution. No per-device digest or private firmware is bundled into the public Manager.

### Stock restoration in Manager

After both cleanup stages, use **Verify saved USB proof** with the terminal read kit and the complete user archive. In **Reviewed Windows updater → Restore original factory firmware**, select the restoration configuration, its independently reviewed read admission, and the retained original-system backup. The read kit may name a direct-child `restoration_config` to prefill the configuration selection; it grants no write permission.

Choose **Prepare stock restoration**. Manager independently reopens the terminal image and admission, both USB proof reads, and the complete user archive. It checks that the target is byte-for-byte the retained original SB and that the configured historical image extent equals the independently verified original-backup recovery proof. The immutable journal includes that complete historical span, including the erased tail beyond the original image.

After preparation, select the separate `restore-stock` admission bound to that exact job and choose **Write or resume stock restoration**. The original-system backup and complete user archive remain distinct inputs. Before USB opens, Manager flushes and independently verifies the user archive, opens every root manifest and indexed `fat`/`native` payload with retained no-write-sharing handles, then replays read-only archive validation under those handles. Every updater command rechecks both backup owners. An unconfirmed child exit retains the archive, original backup, journal and trace on the same operation thread.

If factory restoration was interrupted and the connection changed, retain those same inputs, select the new completed Loader results and use **Recover factory restoration on this connection**. It applies the same explicit recovery and full-state checks described above. This is a Manager action; there is no separate `restoration-recover` CLI.

The saved transaction result also retains the reviewed read-kit, archive and USB-proof selections. **Reopen saved transaction** restores these selections after restarting Manager, while all identity, proof and admission checks run again before resume. Successful system-copy readback does not establish that the original OS restarted or the calculator was safely ejected; keep the backups and journal through the independently observed stock restart.
