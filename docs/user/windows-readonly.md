# Windows: read-only checks

Initial physical-device adaptation is still in progress. Use the test package
supplied for your calculator and this step; this is not a general hardware-installation release.
[简体中文](../zh-CN/windows-readonly.md)

## Start

1. Extract the supplied package.
2. Double-click **Start.cmd**.
3. Follow the connection prompt on screen.
4. Wait for **Current loading results selected** in Manager.
5. Choose the requested action: **Read and save system images** for an inspection,
   or **Check and prepare installation** for read-only installation preparation.

The matching launcher selects this run's loading results. You do not need to
install Python, find a results directory, copy a checksum or edit configuration
files. If the expected selection is missing, stop and report that screen instead
of choosing an old result. Keep other calculator USB tools closed.

## When the screen asks for ROM mode

1. Remove all batteries.
2. Hold **ON/C**.
3. Connect USB while holding **ON/C**.

This starts the USB-powered ROM/SRAM loading stage, not the normal calculator
Home screen. These are the
[documented ROM-entry steps](https://github.com/ExistOS-Team/ExistOS-For-HP39GII#安装);
do not follow that project's separate OS-flashing or formatting instructions.

## Finish without installing

If preparation succeeds and Manager offers **Cancel preparation and return**,
choose it to cancel that untouched original-system installation transaction. It
cannot later be used to write an update. This action does not install or remove
Aspex and is unavailable after writing or for removal/restoration preparation.
If no finish action is offered, retain the results and obtain the completion
instructions for that kit; do not substitute an older kit to expose the button.

When Manager confirms that the return operation and USB worker have finished:

1. Disconnect USB.
2. Reinstall the batteries with the calculator off.
3. Press **ON/C** to start the original system.

A completed return request is not a Home-screen check. With no batteries,
USB-only loading and normal battery-powered startup are separate steps. Battery
replacement and startup are described in the
[HP manual, printed page 316](https://hpcc.org/calculators/hp39gii/HP_39gII_User_Guide_EN_NW249-90001_Edition_2.pdf).

If Manager reports an error or an unknown worker state, keep the connection and
Manager open; do not repeat the operation. Keep the automatically saved results.
A read-only check or preparation does not itself authorize installation.

<details>
<summary>Maintainer reference: original-OS HID object backup</summary>

The older source-tool procedure below runs in the normal original OS, not in ROM
or the SRAM updater. Its earlier Rev17818 physical result covered USB probing
and 58 original objects. It is a separate, narrower backup path and does not
establish native installation or complete user-data preservation.

## Run the read-only tools

Use the source checkout and an installed Python 3.12 or newer on Windows. No ARM
toolchain or Manager installation is needed. Keep the calculator in its normal
original OS, connect its data cable, and close Connectivity Kit while this tool
owns the same interface. Keep the existing HID driver.

From the repository directory in PowerShell, choose a new output directory:

```powershell
$out = Join-Path $PWD 'aspex-usb-check-01'
New-Item -ItemType Directory -Path $out -ErrorAction Stop
powershell -NoProfile -File .\tools\windows\device-info.ps1 | Set-Content -Encoding UTF8 "$out\device-info.json"
py -3.12 .\tools\windows\usb_probe.py probe --out "$out\probe.json"
py -3.12 .\tools\windows\usb_probe.py backup --out "$out\backup.json" --backup "$out\objects.axb"
```

Select the installed Python version if it differs. The PowerShell collector reads
local PnP/driver metadata without opening the device. The Python probe uses the
original handshake, identity and object-directory commands; backup additionally
reads those objects. If multiple calculators are found, select the intended
zero-based `--device-index` explicitly. Retain an error result and inspect it
before attempting another run; use new output names.

The backup writer checks every object and publishes a new archive without
overwriting an existing file. Reopen it independently and record its checksum:

```powershell
py -3.12 -c "import sys; from pathlib import Path; from aspex_manager.backup import read_backup; identity, objects = read_backup(Path(sys.argv[1])); print('Verified objects:', len(objects))" "$out\objects.axb"
Get-FileHash -Algorithm SHA256 "$out\objects.axb"
```

Keep the archive, both JSON reports, driver metadata and checksum together on the
PC. `success: true` in the backup report is a completed object read, not a claim
that every category below was captured.

| Data | What this `.axb` covers |
|---|---|
| Objects listed by original F9 and read by F8 | Exact transferred bytes, names, identity and per-object checksums |
| Every App workspace, original settings, history/Ans, arbitrary original files | Not guaranteed by this object directory |
| Aspex FAT files and private data | Separate ordinary file/tree backup required |
| Firmware and raw NAND | Not included |

For a separately admitted Aspex environment, the
[original-file and FAT-tree archive](../../migration/ARCHIVE_USER.md) captures
saved data through the controlled startup helper and USB Mass Storage. Its receipt
does not authorize conversion or removal. Complete uninstall and pure-stock
restoration remain separate maintenance gates; neither this backup nor the
diagnostic fence performs them. The [historical Manager guide](../history/2.x/user/windows.md)
documents older 2.x tooling; its Program transfer and restore operations are
outside this read-only procedure.

</details>
