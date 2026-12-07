# Windows: inspect and back up original USB objects

This is the current read-only procedure for an original HP 39gII, including the
previously observed Rev 17818 device. It uses the existing Microsoft HID driver
and the maintained Python source tools. It sends no Program upload, native
application, Runtime installation or firmware write. Rev 17818 has no accepted
Aspex 3.1 native profile; this procedure ends with a verified backup on the PC.
[简体中文](../zh-CN/windows-readonly.md)

The earlier physical Rev 17818 result covered USB probing and 58 original objects
with these source tools. It did not validate native deployment or the packaged
Manager executable. Each new run must retain its own result and object count.
A USB identity is not firmware-version detection: record the calculator's actual
version screen or an existing reliable photo separately.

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

For a compatible Rev 19148 Aspex environment, the separate
[original-file and FAT-tree archive](../../migration/ARCHIVE_USER.md) captures
saved data through the controlled startup helper and USB Mass Storage. Its receipt
does not authorize conversion or removal. Complete uninstall and pure-stock
restoration remain separate maintenance gates; neither this backup nor the
diagnostic fence performs them. The [historical Manager guide](../history/2.x/user/windows.md)
documents older 2.x tooling; its Program transfer and restore operations are
outside this read-only procedure.
