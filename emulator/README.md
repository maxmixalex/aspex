# Maintained EmuGII model

Aspex uses a pinned EmuGII/QEMU source reconstruction with a focused patch series. This directory contains source-maintenance tools and model interaction tools. It contains no HP firmware, NAND image, complete upstream checkout or emulator binary.

## Reconstruct and build

```sh
python emulator/prepare.py --out build/emulator-source
python emulator/rebuild.py --source build/emulator-source/qemu \
  --build-dir build/emulator --jobs 4
```

`prepare.py` fetches the pinned EmuGII and QEMU commits, applies the upstream build patches, copies the upstream model overlay, then applies the 18 Aspex patches in lock-file order. It verifies 54 final source-file hashes. It never uses a mutable upstream working tree as a source authority.

Patch 17 follows the STMP3770 v1.04 PERSISTENT1 register contract: all 32 GENERAL bits are writable. It preserves the existing RTC reset defaults, analog copy and serialization behavior. The [focused RTC checks](rtc-model/README.md) reuse the pinned upstream device harness and include the high bit used by the original NAND mapper. This model correction does not itself establish application persistence.

Patch 18 implements the controller's legal EP0 SETUP behavior: a new SETUP clears both endpoint-zero stalls and does not consume an old pending data descriptor. This lets a standard host continue after an unsupported control request without a guest workaround. It does not synthesize USB mass-storage commands or FAT data.

The [build guide](../docs/building.md) lists dependencies and offline object-cache options. The patches retain the upstream GPL licenses. A redistributed binary needs the corresponding source and notices.

## Model identity

`tools/model_identity.py` accepts the exact retained physical-input model ELF hash, or an explicit successful rebuild receipt bound to `sources.lock.json`. A receipt does not claim that a new build has passed dynamic acceptance. Use the physical-input model for main-OS USB tests; the older historical model lacks that contract.

## Running original-system acceptance

- `tools/model_install.py`: original updater writes and full readback of all three system copies.
- `tools/model_deploy.py`: verified differential deployment when all base copies match.
- `emulator/usb_import.py`: ordinary original main-OS HID Program import and source readback.
- `catalog/tools/observe_catalog.py`: normal input plus read-only observation of bootstrap, relocated Runtime and independent application execution.
- `emulator/ui.py`: interactive local model viewer and front-panel controls.
- `emulator/linux_usb.py`: actual Linux USB/IP, usb-storage and vfat transfers through the existing controller; see the [pinned host preparation and execution instructions](../docs/development/linux-usb-host.md).
- `tools/model_smoke.py`: ordinary front-panel replay for original-system UI regression checks, without Runtime instrumentation.
- `emulator/usb-model/test_physical_inputs.py`: peripheral input contracts; it does not execute the original firmware.

Use `-accel tcg,tb-size=64` for model sessions to bound translation-cache memory. Do not run several large source extractions/builds alongside stateful acceptance sessions in a constrained host environment. A host OOM kill is not a guest crash, and neither is a successful peripheral test evidence of native application integration.

The panel and updater check host space before creating a working NAND. Their
`host-budget.json` includes one raw working medium, a worst-case compressed
checkpoint, 128 MiB of observation output and a further 128 MiB reserve. This
is an admission check, not a reservation against other processes. Long custom
suites must call `tools.run_resources.admit_run` with their larger evidence
and external-backup budgets before starting; budget separate filesystems
separately. The RSP transports recheck the reserve every 4,096 records and
stop with a host-space error before it is exhausted. Such a run is incomplete.
Session and updater reports use flushed atomic replacement, so a failed write
keeps the preceding complete report instead of truncating it. Private suite
observers should use the same `atomic_json` helper for progress reports and
retain their existing streamed, bounded raw journals.

The functional ROM loader, physical USB inputs, host USB transactions and front-panel events are declared in each run's receipt. After boot, acceptance observers reject guest CPU/register/code writes. The model does not prove physical silicon ROM/OTP acceptance, NAND bad-block behavior or power-loss tolerance on a real calculator.
