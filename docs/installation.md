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
battery-powered restart steps. If Manager offers **Cancel preparation and return**,
it can end that untouched original-system installation preparation without
installing Aspex. Other preparation and removal stages do not offer this action;
follow the completion instructions supplied for that stage.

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

```

These commands only build the image and retain a stopped checkpoint; they do not
install it. Do not use the legacy `model_install.py` write recipe for a new
installation: its C123 writes do not erase previously programmed NAND. A current
model run needs the reviewed NAND-programming model and the full-capacity sequence
for each replica: check peers, erase, read the whole blank copy, program it in
order, then read back the target and peers before advancing. Retain the exact
model, plan and closed-run evidence described in the [acceptance index](acceptance.md).
A model result grants no physical write permission. After normal original-OS
OFF/save and model closure, retain the next checkpoint; reopening an older one
also reopens older user data.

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

An `.axrt` file is a Runtime update. Use a package for the calculator's firmware
revision with a Runtime version newer than the installed one. Normal UPDATE
rejects the same version and downgrades; renaming a package does not change its
version. Review it in the Shell and explicitly confirm UPDATE; validation, inactive-bank writes, readback and journal publication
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

The complete-replica Windows path is a pre-release candidate and still requires
final physical-device acceptance. The older sector-difference write path is
disabled. Do not use an old installation or resume package to bypass that stop.

Use the supplied package for this calculator and this operation:

1. Keep the retained original backup and the complete preparation output.
   Preparation must save each system copy's full capacity, including bytes after
   the firmware image. A read-only result does not authorize writing.
2. Open the separately reviewed installation or continuation package with
   **Start.cmd**. It selects the exact transaction, loading results and independent
   write permission. No path, checksum or permission-file editing is required.
   A continuation package does not run the Loader again.
3. Start the supplied operation once. Manager checks the other system copies,
   erases only the selected copy, writes its complete selected contents and reads
   them back in full before advancing to the next copy. The normal transaction
   processes all three copies automatically; no manual action between copies is
   required.
4. Keep USB connected and Manager open until it reports the outcome and worker
   closure. Completion does not by itself establish a normal original-system
   restart. Follow the supplied completion instructions; do not disconnect,
   restart or send a return request on your own.

The first installation's complete original system copies remain recovery inputs.
Keep them alongside the original NAND backup, transaction and all attempt logs,
including after later updates. An update's immediate preimages are additional
records; they must not replace the first installation's originals.

The original backup remains independently checked. For a user-confirmed existing
Rev17818 dump, its directory contains exactly `provenance.json`, `Rev17818.bin`,
`original.sb` and `restore-proof.json`. Manager reads the complete local BIN and
checks the original SB and restoration evidence. Missing acquisition logs or
independent two-pass evidence are recorded as missing, never invented. A pending
restoration proof cannot authorize deployment. Model-normalized NAND is not a
substitute for the retained physical backup.

A current-connection package validates the supplied Loader receipt and log and
binds the unique current updater. The package and original backup are not
permanently tied to one PC socket, but the connection must remain unchanged during
an operation. Historical acquisition identities stay unchanged. Do not run the
Loader again in an active session or substitute another session's results.
These host records do not prove a hardware-generated session identity.

A read-only preparation kit may offer **Cancel preparation and return** while
its transaction is untouched. That cancels the prepared operation and prevents
later writing from it. It is not available after a system write has begun. After
a successful return and confirmed worker exit, follow the
[short Windows guide](user/windows-readonly.md) for USB disconnection and
battery-powered startup. An unknown return or worker state requires stopping,
not another return request.

### If a system operation fails

Keep USB connected, Manager open, the complete original transaction, every
attempt log and all saved system copies. Do not delete a pending record, replace
an image, press Install/Resume again or rerun the Loader.

Recovery requires a new, independently reviewed attempt for the observed state.
It checks the protected copies in full before touching the selected copy, then
starts that copy from a fresh erase and writes from the beginning. It does not
continue a partially programmed copy at the old sector cursor. The original
transaction and first-installation originals remain unchanged. A failed or
uncertain attempt cannot be retried by reopening the same package.

If worker exit is unconfirmed, Manager retains its owners and observes the
original worker. **Check worker exit now** only checks that process; it does not
repeat a device command. Keep the connection and application open until an
explicit result is available. Closing the browser tab does not close Manager
or establish that its USB worker has stopped.

For maintainers, the new configuration is `aspex.windows.system-replicas-config.v2`
and the whole transaction has its own
`aspex.windows.system-replicas-transaction-admission.v2` permission. The supplied
launcher binds the complete job and every required source and backup identity.
The old V1 `updater-prepare` / `updater-deploy` / `updater-recover` command sequence
is not a physical write or recovery recipe. Do not translate an old journal by
renaming files, changing its schema or reusing its write permission. This guide
does not authorize a device operation; use the exact reviewed candidate package.

### Reviewed finalizer proof and cleanup continuation

The Windows Manager's **Continue removal over USB** panel accepts an independently reviewed physical read kit and the complete external backup bound into its exact finalizer image. A private test kit launcher may supply the kit, its independent review digest and backup selection when starting Manager; the user can then use the panel without entering implementation hashes or running scripts. The current model-only finalizer images are rejected before USB opens. Selecting a read kit does not start its finalizer or authorize installing it.

Use **Check selected kit and backup**, then **Collect USB proof** only when the separately admitted finalizer is already running. Manager verifies the actual SB integrity and embedded admission, exact revision/profile/source and backup identities, and the live finalizer's INFO and transaction identity. A current-connection read kit discovers exactly one trusted finalizer HID endpoint and retains that handle for the operation; legacy fixed kits still enforce their endpoint pin. Do not run the Loader while the finalizer is resident. It reads INFO, terminal report and control proof twice, publishes and independently reopens each payload through the retained NTFS store, then sends STOP. A complete receipt is written only after the native USB handle has closed and its worker has exited successfully. STOP does not itself establish physical detachment or safe ejection.

The saved proof directory is filled automatically. **Verify saved USB proof** reopens its complete wire transcript and all three payloads, and **Prepare cleanup continuation** packs the unchanged first-stage admission with the exact exported control proof. After restarting Manager, reopen the same independently reviewed kit and enter the saved proof directory. A terminal proof cannot create another continuation. Keep the backup, immutable image, proof and continuation together; continuation installation and exact factory-image restoration use their separately reviewed updater transactions. Manager does not infer write permission from a proof receipt.

For maintainers assembling the private pre-release kit, the independently hashed permit has schema `aspex.windows.finalizer-read-permit.v1`, operation `collect-terminal-proof`, `predeployment_authorized: true`, `model_only: false`, and `firmware_writes_permitted: false`. It names a direct child `image_directory`, a direct `image_name` and `revision`. An explicitly reviewed `connection_binding: "current-loader-connection"` kit omits `endpoint` and session-specific connection bindings. A legacy/default `fixed` kit retains the Windows `endpoint` object (`path`, `instance_sha256`, `port_sha256`). Neither form rewrites historical proof origins. Its `bindings` contain `candidate_sha256`, `candidate_receipt_sha256`, `admission_sha256`, `backup_receipt_sha256`, `physical_profile_sha256`, and `transport_source_sha256` from the maintained updater source-identity function. The image receipt must be the separately qualified `aspex.finalizer.native-image.v1` with `model_only: false`; changing metadata cannot substitute for the exact embedded admission check or independent kit review. Predeployment authorization is distinct from physical acceptance, which can only follow actual device execution. No per-device digest or private firmware is bundled into the public Manager.

### Stock restoration in Manager

After both cleanup stages, retain the terminal USB proof and the complete,
independently verified user-data archive. Successful cleanup proof does not
itself authorize replacing the system firmware.

Use the separately reviewed restoration package. It verifies the terminal image,
its admission, the saved USB proof, the user archive and the first installation's
original system copies. Restoration uses each copy's full original capacity,
including its original tail; writing only the original SB prefix or assuming the
remaining bytes are all FF is insufficient.

The restoration transaction applies the same full-copy checks, erase, complete
write and complete readback as installation. Keep the original-system backup
and user archive as distinct retained inputs throughout. The archive remains
protected against replacement while it is in use.

If restoration fails or worker exit is unknown, follow **If a system operation
fails** above. Do not use the old **Write or resume stock restoration** or
`updater-recover` path to continue a partial V1 write. A new reviewed recovery
attempt must preserve the first-installation originals and all previous logs.
Full system readback is not a normal-boot or safe-disconnection observation.
Final physical installation, removal and stock-restoration acceptance remain
pending.
