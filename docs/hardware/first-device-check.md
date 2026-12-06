# First physical-device check

This procedure collects the information needed to support a real calculator.
It does not install Aspex. Keep the calculator in its ordinary operating system;
do not enter an updater, format a volume, change its USB driver or erase memory.

## Collect the baseline

1. Record the displayed firmware date and revision. If already known, use that
   record; a repeated reset or diagnostics session is unnecessary.
2. Record the Windows version and Connectivity Kit's version from its About
   dialog. The HP 39gII Kit and HP Prime Kit are different products.
3. Connect the calculator normally. In Device Manager, identify the device that
   appears when this cable is connected. Copy its **Hardware Ids** and record
   driver provider, version and name. Hide the serial suffix if sharing a device
   instance path publicly.
4. Record whether the Kit sees the calculator and displays its Apps and
   Programs. Inspect export or backup options without accepting an update.
5. If an original CD or older installer exists, record its filename, size and
   SHA-256. Preserve that original file unchanged. A copy can be inspected later
   to determine whether it contains Rev 17818 ARM firmware.

For an optional local inventory, run the read-only
[PowerShell collector](../../tools/windows/device-info.ps1). It lists only
matching HP 39gII device nodes by default and does not send USB requests:

```powershell
powershell -NoProfile -File .\tools\windows\device-info.ps1
```

If Windows has a different hardware ID, copy that device's instance path from
Device Manager and pass it explicitly:

```powershell
powershell -NoProfile -File .\tools\windows\device-info.ps1 -InstanceId 'USB\VID_....&PID_....\...'
```

Review the JSON before sharing it. The collector omits serial and full instance
paths from output. It does not include user Programs, file contents or the
computer's name. It has been reviewed as Windows PowerShell 5.1 syntax; execution
on the owner's Windows installation is still part of physical acceptance.

The maintained Python frontend uses the existing Windows HID driver and does
not require an ARM compiler. From a checkout with Python 3.12 or later, close
Connectivity Kit and run:

```powershell
python .\tools\windows\usb_probe.py probe --out hp39gii-probe.json
```

This reads the device identity and original F9 object directory. That path has
passed on the owner's stock Rev 17818 device. The JSON omits the Windows device
instance path, but does contain listed object names; review it before sharing.
Choose a new output filename for each run. The tool never replaces an existing
evidence file.

## Back up user objects

HP's [Quick Start Guide, printed page 50](https://literature.hpcalc.org/official/hp39gii-qsg-en.pdf#page=56)
recommends copying the App Library to a PC through Connectivity Kit. Also export
important Programs, Notes, lists and matrices supported by the installed Kit.
Record names and sizes, retain the files on the PC, and inspect representative
exports before any later test changes calculator state. A Catalog screenshot is
an inventory, not a backup.

Keep object backup and firmware recovery separate. Exported Apps and Programs
do not include the original ARM system image, boot metadata, NAND bad-block
information or every persistent setting. Do not claim a recoverable full-device
backup solely because the Kit shows the Apps.

The same frontend can read the F9-listed objects into a verified local archive:

```powershell
python .\tools\windows\usb_probe.py backup --out hp39gii-backup-report.json --backup hp39gii-objects.zip
```

This requests existing objects through F8, stores their original bytes and
checks the archive's identities and checksums. It does not export all App
workspaces, arbitrary files, system preferences or firmware. Its report records
that limited scope. Keep the archive private: it contains your object data.
Physical restore acceptance is separate from successful backup collection.

## Ordinary Program probe

The first physical capture already verified F8 readback of `ASPEX5` with the
following source. Reuse that evidence when the Program has not changed:

```text
EXPORT ASPEX5()
BEGIN
RETURN 2+3;
END;
```

For a later execution check, inspect the current source and run the existing
Program from the original Program Catalog. The expected result is `5`, followed by a usable Home screen. This
checks ordinary PPL and transfer only; it cannot establish native execution.
Do not overwrite an existing same-name Program with different contents. Creating
a new Program is a later, explicit reversible test, not part of device inventory.

### Explicit remote RUN experiment

Remote F6 has passed an original Rev 19148 model test, including the actual
`ASPEX5 5` display. On the owner's Rev 17818 device, exact source verification
and USB acknowledgement/completion also passed; the owner confirmed an ordinary
successful Program run. No physical display photo was supplied, so the numeric
value is not independently captured. The narrowly scoped device experiment is:

```powershell
python .\tools\windows\usb_probe.py run-existing-arithmetic --out hp39gii-arithmetic.json
```

The tool first requires the exact observed Rev 17818 FA identity, finds the
existing `ASPEX5` entry and verifies its full source against the program above.
It then asks you to open the Program Catalog with **Shift**, **1**, highlight
**ASPEX5**, and type `ASPEX5` on the PC to confirm that selection. It sends one
ordinary USB F6 event; the selected Program determines what F6 means, so check
the selection carefully. No Program is uploaded or changed.

Photograph the calculator's actual result, then press its **OK** key. The expected
display is `ASPEX5 5`. The JSON records USB acknowledgement and completion, while
leaving numeric-result verification false until the display is checked. A timeout
does not trigger a retry: the original event might already have executed. This
experiment tests ordinary PPL input only and does not execute native Aspex code.

## Recovery information to keep at hand

HP's [User's Guide, printed page 311](https://literature.hpcalc.org/official/hp39gii-ug-en.pdf#page=321)
distinguishes a normal reset from erasing memory: ON with F3 resets temporary
state; ON with F1 and F6 erases stored data. Neither is a firmware backup or a
verified route to reinstall Rev 17818. Do not use the erase combination as an
installation troubleshooting shortcut.

If a read-only check times out, stop the PC session, close the tool and return
to the existing working calculator state. Retain the operation and error text.
Do not retry a firmware write, accept a format prompt or change drivers to make
an unverified test proceed. Subsequent device steps should be based on the
observed result and the [hardware readiness requirements](readiness.md).

