# Windows original-updater read transport

`tools.windows_updater` implements the host read side of the existing original
updater protocol through Windows' storage class driver. It is a development
backend, with an **offline-only command line**. It does not launch the updater,
install a driver, write a system copy, reset the device, or authorize a physical
session. The existing model/GDB host remains a separate transport.

The distinction matters: the original updater has already performed NAND
program/erase operations during startup in a model run before the host sent a
media-write command. See [physical readiness](readiness.md) and the
[original protocol](usb-contract.md#original-updater). A data-in CDB whitelist
constrains this host; it does not prove that updater entry or exit leaves media
unchanged. The physical Rev17818 entry, driver binding, initialization effects,
exit and complete independent NAND backup remain admission requirements.

## Boundaries implemented

- Enumerate storage-class interfaces without opening unrelated disks. Resolve
  the actual PnP parent, requiring `066f:37ff`, release `0001`, and `08/06/50`.
  Require exactly one matching updater, an exact instance hash and the same
  `pci-usb-location-v2` port-hash algorithm as the Windows Reader. PnP properties
  are identity constraints, not a claim of physical descriptor acceptance.
- Open that interface synchronously. Require same-handle USB storage descriptors,
  whole-disk identity, LUN zero, sufficient transfer size and supported alignment.
  Recheck the device tree and same-handle identity before each command. There is
  no arbitrary `PhysicalDriveN` selector or automatic rebind after disconnect.
- Accept only complete `C005`, `C012` and `C013` data-in CDBs. Resolve unique
  system tags `50`, `60`, `70` from the actual table, require 2048-byte sectors,
  and read at most four sectors per command. No `C1`, format, media erase,
  vendor-output, BOT reset or alternate transport fallback exists.
- Keep each buffered SCSI request alive until its synchronous native call
  returns. Validate the response fields, status, sense data and exact transferred
  length. An identity, read, comparison or journal error poisons the session;
  there is no command retry. A failed handle close retains the owner and cannot
  be attempted again through this object.
- Reuse the existing append-only `EventJournal`: persist an issued record before
  each native CDB and a bounded completion record afterward. An interrupted
  issued record remains incomplete. The owner closes the handle before sealing
  the log; a sealed log alone does not confer physical admission.

Windows requires a handle with read/write access for SCSI pass-through even
when the request direction is data-in. This implementation exposes neither
`WriteFile` nor a data-out SCSI operation. It uses the storage **class** interface,
not an adapter-port bypass or a replacement USB driver.

`WindowsReadOnly.verify_replicas(reference_sb)` compares the entire supplied SB
and its final sector's `FF` padding on all three system drives, then repeats the
metadata check. Its result identifies the reference SHA-256 and exact span. It
does not read the rest of each drive, NAND OOB, hidden/data drives, or a delta
plan's longer retained tail. It is not a complete NAND backup. The existing SB
gate checks model reset-key format consistency; that is not physical key or
revision compatibility. The caller must complete physical admission before
constructing this backend for an already-running updater.

## Offline check

From the source tree, supply a saved logical-table response and all three actual
sector-size replies:

```json
{
  "logical_table_hex": "<complete C005 table reply as hex>",
  "sectors": [[80, 2048], [96, 2048], [112, 2048]]
}
```

The numbers above illustrate a recorded model table, not a physical partition
template. Use the numbers from the saved response.

```sh
python -m tools.windows_updater --metadata saved-table.json --reference-sb reference.sb
python -m unittest tests.test_windows_updater
```

The CLI never loads Windows DLLs or opens a device. It checks the SB and table,
prints the exact three read spans, and labels the result `dry_run: true`,
`device_opened: false`, `physical_admission: false` and `full_nand_backup: false`.
The tests exercise real CDB/packet builders, native-buffer checks, strict identity
and failure behavior through a fake native boundary. They do not substitute for
an actual Windows driver or physical-device trial. No original HP binary or
private capture is required or distributed with these tests.

## Native API references

The implementation follows Microsoft's documented synchronous buffered
[SCSI pass-through](https://learn.microsoft.com/en-us/windows-hardware/drivers/ddi/ntddscsi/ni-ntddscsi-ioctl_scsi_pass_through),
[request layout](https://learn.microsoft.com/en-us/windows-hardware/drivers/ddi/ntddscsi/ns-ntddscsi-_scsi_pass_through),
[adapter alignment and transfer limits](https://learn.microsoft.com/en-us/windows-hardware/drivers/ddi/ntddstor/ns-ntddstor-_storage_adapter_descriptor),
[storage device number](https://learn.microsoft.com/en-us/windows-hardware/drivers/ddi/ntddstor/ni-ntddstor-ioctl_storage_get_device_number)
and [SCSI address query](https://learn.microsoft.com/en-us/windows-hardware/drivers/ddi/ntddscsi/ni-ntddscsi-ioctl_scsi_get_address).
