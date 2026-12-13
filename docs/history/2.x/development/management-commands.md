# Managed original Program execution

The model backend can execute one generated Runtime or application management
command through the original Program transport and Catalog. This is the shared
engine for desktop management actions; it does not require an interactive
compiler toolchain on the installation PC.

`aspex_manager.control.prepare_control()` returns the exact exported Program,
operation, application ID and result policy. The backend uploads that source
with original F7, reads it back with F8, selects the verified source in the
original Program Catalog, and sends the original USB key event for RUN. The
source contains one `RETURN` of an allowed management command.

| Action | Original Program call | Successful result |
| --- | --- | --- |
| `runtime-status` | `ASPEXRT(0,0,0)` | Active Runtime version, or zero |
| `runtime-disable` | `ASPEXRT(4,0,0)` | Zero |
| `runtime-rollback` | `ASPEXRT(5,0,0)` | Selected previous Runtime version |
| `runtime-remove` | `ASPEXRT(6,0,0)` | Zero |
| `sync` | `ASPEXRT(7,0,0)` | Zero |
| `app-remove` | `ASPEXCTL(3,id)` | Application ID |
| `app-status` | `ASPEXCTL(4,id)` | Active application version |
| `app-disable` | `ASPEXCTL(6,id)` | Application ID |
| `app-enable` | `ASPEXCTL(7,id)` | Application ID |

Disabled or missing applications can return a native error from `app-status`.
That error remains an error; the observer does not substitute a zero version.
Runtime disabling retains its banks, while Runtime removal uses the existing
Bootstrap purge operation. Neither operation removes the permanent Bootstrap
or migrates native App workspaces into stock-only objects.

## Model command line

With the documented model inputs and matching build receipts:

```sh
poetry run python emulator/usb_import.py \
  --out build/manage-hello \
  --seed private/nand-checkpoint.bin.gz \
  --firmware private/aspex-runtime-rev19148.sb \
  --binary private/emugii/bin/qemu-system-arm \
  --binary-receipt private/emugii/build-receipt.json \
  --build-dir build/reproduced/bootstrap \
  --runtime build/reproduced/runtime/aspex-runtime.axrt \
  --runtime-build build/reproduced/runtime-build \
  --name AXSETUP --execute-control app-disable --app-id 7
```

Application control requires the exact installed Runtime and its build receipt.
Runtime control runs through the Bootstrap and does not require a loaded AXRT.
All these operations use original USB navigation automatically. They preserve
the existing explicit execution boundary: unrelated supplied Program source
cannot be combined with `--execute-control`.

## Acceptance and persistence

`run.json` records `control`, the actual `control_result`, the original Program
returns, and `native_control_executed`. The observer checks the real Bootstrap
or Runtime management operation and its arguments, the native status, the
original integer result, and preserved ARM registers. Version queries and
rollback may return a version not known in advance; the original integer must
still equal the observed native result. A successful result dialog alone is
insufficient.

After the Program returns, the backend acknowledges the dialog and requests
normal original OFF. Success requires the existing original save profile and
successful flush returns. A separate cold run is needed to establish durable
Catalog and application state. Physical Runtime management remains unavailable
until the device's Bootstrap deployment and recovery conditions are verified.

The Rev 19148 Runtime 2.1.0 model has completed the `app-disable` and `app-enable`
flows for Hello World, application ID 7, in successive cold processes. Each run
used F7/F8 source verification and original USB Catalog navigation, observed the
requested native operation and its successful return, matched the original
integer result of 7, and completed normal OFF with successful save assessment.
This verifies the management path; application launch after the final cold boot
is a separate user-interface check.
