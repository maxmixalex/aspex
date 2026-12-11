# Aspex native deployment and recovery

The current native profile targets **Rev 19148 in the maintained EmuGII ARM
model**. This procedure describes model deployment, not an accepted physical
calculator installation. [Compatibility](user/compatibility.md) and
[acceptance index](acceptance.md) keep those results separate.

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
