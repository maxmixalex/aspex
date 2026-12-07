> Historical 2.x tooling guide. Its complete-App and Program installation steps do not apply to Aspex 3.0. Use the [current quick start](../../../user/quickstart.md) and [3.0 deployment guide](../../../installation.md); physical native support is not established by the old USB/object-backup results.

For the current physical Rev 17818 workflow, use the [read-only USB and object backup guide](../../../user/windows-readonly.md).

# Windows PC Manager

PC Manager is an optional desktop companion for supplied Aspex packages. It inspects
AXF/AXRT files, prepares ordinary installer Programs, communicates with the
original USB interface and backs up transferable stock objects. It does not need
Linux, Make or an ARM compiler for those tasks.

On an already compatible platform, ordinary installation uses
[Aspex Files](../../../user/files.md): copy a complete `.axapp` to the exchange disk, safely
eject, confirm in Files, and START it from Apps. This HID Manager guide is
separate from [Windows MSC acceptance](../../../user/compatibility.md#usb-host-acceptance).
The checked Windows Connectivity Kit has no App-file import menu.

**The Windows Python source tools have passed USB probing and object backup on
a physical Rev 17818 calculator.**
The owner ran the supplied scripts with an existing Python installation. The
native HID implementation read its identity, listed its directory and backed
up 58 original objects using the existing Microsoft driver. The separately
packaged `AspexManager.exe` has not yet been tested against a physical calculator.
Ordinary PPL was also checked separately; it does not establish native application support.
Native Bootstrap installation, firmware recovery and native persistent storage
remain unaccepted on hardware. The [compatibility table](../../../user/compatibility.md)
distinguishes those results.

## Get the right files

The packaged Manager targets **64-bit Windows 10 and Windows 11**. It uses the
Universal C Runtime (UCRT) provided and maintained by Windows; the archive does
not bundle a separate UCRT copy. Microsoft documents this system component in
its [UCRT deployment guidance](https://learn.microsoft.com/en-us/cpp/windows/universal-crt-deployment?view=msvc-170).

Download the Windows Manager asset and checksum file from the chosen
[Aspex release](https://github.com/maxmixalex/aspex/releases), matching its
platform version. The filename pattern is
`aspex-manager-VERSION-windows-x86_64.zip`; use an actually available asset or
your explicitly identified development build. Extract the whole
archive to a writable folder, keep its dependency files and notices together,
and start `AspexManager.exe`. The package includes its Python runtime; no separate
Python or ARM toolchain installation is needed. The source ZIP is for developers.

The matching `aspex-platform-VERSION.zip` supplies applications and Runtime.
In the new complete-App layout, `Aspex-VERSION/apps/` contains AXFs and `.axapp`
messages, and `runtime/aspex-runtime.axrt` is the independent Runtime. A
third-party developer may also supply a package separately. These packages are not firmware images and
are not inputs for HP's Firmware Updater.
The Runtime requires a compatible Bootstrap; a GUI AXF requires that Runtime.

For historical 2.1.1 reproduction, the exact assets were
`aspex-manager-2.1.1-windows-x86_64.zip` and `aspex-platform-2.1.1.zip`. That host
maintenance release retained Runtime 2.1.0 and does not supply the new Files or
complete-App path. The [quick start](../../../user/quickstart.md#what-to-download) identifies
the current development candidate without treating it as an announced release.

The Manager presents its interface in a local browser window. Its page is served
by the PC application; it is not a hosted account or cloud installation service.
Use **Close Manager** when finished to end its USB session and local server.

## Inspect your calculator and back up objects

1. Record the calculator's firmware revision and date. Keep an existing reliable
   photo instead of entering diagnostics again just for this step.
2. Connect the calculator with a data-capable USB cable while it is in the normal
   original OS. Close Connectivity Kit or another program if it is holding the
   same device interface.
3. Use **Read calculator information**. Check the detected device and original object directory.
   A USB identity alone is not firmware-version detection.
4. Choose **Create a new backup** before a later operation changes objects. Keep
   the `.axb` archive and save the displayed summary/checksum on the PC. The
   archive itself contains its object manifest and per-object checksums.

The observed original interface is `VID 03F0 / PID D507` using Microsoft's HID
driver. Keep that driver. The Manager does not require replacing it with WinUSB
or libusb. If no device is found, check Device Manager and retain the error
message; the [read-only collector](../../../../tools/windows/device-info.ps1) can help
record the relevant identifiers without sending USB commands.

A Manager backup preserves the exact data available through its supported F8
object transfer. It is **not** a backup of native private files, every App
workspace and global setting, original firmware, or the NAND medium. Use HP
Connectivity Kit exports for other supported original objects, and retain
application-specific exports where available. See the [backup comparison](../../../user/manual.md#back-up-and-restore).

## Work with a package

Selecting a package shows its validated identity and requirements.
**Prepare installation files** writes numbered sources such as
`AXSETUP.0001.ppl` and an `AXSETUP.stream.json`
manifest. All parts use the same reserved Program name. Each part must be
transferred, run and checked before that Program is replaced by the next part.
Do not batch-upload these files. Preparation is local and changes no calculator
data. The supported emulator workflow performs those steps through the original
USB receiver and Program Catalog.

**Physical native installation currently stops before sending any Program.**
The original USB identity cannot establish the required Bootstrap or firmware
profile. The new complete-App path requires Bootstrap ABI 1.2 and Runtime
2.2.0 or later. The Manager does not update firmware or add Bootstrap. Use
[the emulator installation procedure](emulator.md#install-runtime-or-an-app) for
native installation. The alternative multiple-name Program chain is experimental
after a large Runtime transfer failed in the model; it is not the default.

After a GUI package has been installed successfully, press **Apps** on the
calculator, select its name and choose **START**. PC Manager is not the normal
application launcher.

## Command-line and source use

The following are the Python module equivalents of Manager operations. They are
useful for developers or an explicitly installed Python edition; the packaged
Windows application does not require the ARM development toolchain.

```powershell
python -m aspex_manager
python -m aspex_manager inspect .\graphpad-1.0.0.axf
python -m aspex_manager prepare .\graphpad-1.0.0.axf --out .\prepared --name AXSETUP
python -m aspex_manager probe
python -m aspex_manager backup .\before-aspex.axb
```

Management-source generation is a separate, local operation:

```powershell
python -m aspex_manager manage runtime-disable --out .\disable-runtime --name AXSTOP
python -m aspex_manager manage app-disable --app-id 5 --out .\disable-graphpad --name AXSTOP
```

Without `--model`, `manage` prepares a small management Program and reports `executed: false`.
Run a prepared Program only in a separately verified compatible native
environment. Creating the `.ppl` file alone does not change the calculator. The available
actions are `runtime-status`, `runtime-disable`, `runtime-remove`, `runtime-rollback`,
`app-disable`, `app-enable` and `app-remove`.

The physical GUI labels this action **Prepare management Program**. In a
configured Linux emulator session the button is **Run management operation**:
it executes the selected action and verifies the original OS save. The
[emulator management guide](emulator.md#manage-runtime-and-applications) shows
that mode's UI and CLI commands. The native Windows USB backend does not perform
those native management writes.

## Restore a selected Program

Physical Program restoration has not yet passed acceptance. The following
commands describe the implemented restore operation; successful object backup
does not establish that restoration has been verified on the device.

Program restoration is narrower than backup: the Manager can replay selected
ordinary Program sources and verify their exact readback. It does not blindly
replay opaque App objects or claim to restore the calculator's whole state.
Choose the Program names explicitly and a new safety-backup filename:

```powershell
python -m aspex_manager restore .\before-aspex.axb --program MYPROGRAM --safety-backup .\before-restore.axb
```

This first backs up the currently transferable objects, then replaces the
selected Program sources. Add another `--program NAME` for each additional
Program. Keep both backups. Restore other supported original objects with HP
Connectivity Kit, and native private data through its application's export flow.

Run `python -m aspex_manager --help` for the complete command syntax. Native
installation and management commands have the same compatibility requirements
as the graphical interface. The current read-only physical-device workflow is
not permission to update firmware or create native App objects on Rev 17818.

## Troubleshooting

| Symptom | What to check |
| --- | --- |
| No calculator listed | Cable, power, normal OS mode and the device's existing HID driver |
| Access denied or a request times out | Close another program using the interface, then retain the probe error if the problem remains |
| Package validation fails | Download the matching original asset again and compare its checksum; do not edit header fields |
| Physical native installation is refused | Use the compatible emulator; USB detection alone cannot establish a matching Bootstrap |
| Installer name conflicts with a personal Program | Back up that Program and choose another supported carrier name |
| Firmware updater suggests formatting | Stop that separate operation; it is not a Runtime or AXF update |

For hardware information collection and recovery prerequisites, use
[First physical-device check](../../../hardware/first-device-check.md).
