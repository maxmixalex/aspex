# Quick start

Aspex applications use the calculator's own screen, keyboard and files. GraphPad,
the included drawing application, is a convenient first example.

## Choose your starting point

| You have… | Start with… |
| --- | --- |
| A prepared Rev 19148 Aspex emulator session | [Open the emulator](emulator.md#open-a-prepared-session), then follow the drawing steps below |
| A compatible session with Aspex Files installed | Copy a complete `.axapp` package and confirm it in [Files](files.md) |
| A physical HP 39gII | [Check compatibility](compatibility.md), then use the Windows guide for USB inspection and object backup |
| A built `.axapp`, AXF or AXRT file | Inspect it in Files on a compatible target; optional PC Manager can inspect AXF/AXRT on the computer |
| Source code you want to compile | [Developer setup](../building.md) and the [C SDK](../../sdk/README.md) |

Native installation on a physical calculator has not yet passed acceptance.
In particular, Rev 17818 cannot run the Rev 19148 Bootstrap. Keep the current
firmware while collecting the device information described in the Windows guide.

## Copy a complete App with Files

This route needs Bootstrap ABI **1.2**, Runtime **2.2.0 or later**, and the
**Aspex Files** App. It describes the new 2.2 path; check the
[USB host acceptance table](compatibility.md#usb-host-acceptance) before using it.

1. Open **Apps → Aspex Files → START**. On first use, choose **F4 — CREATE**
   and confirm creation of the exchange volume.
2. Choose **F1 — USB TRANSFER**. When the disk appears on the computer, copy
   the complete `.axapp` file into `Inbox` using the normal file browser.
3. Finish copying, then use the computer's **Eject / Safely Remove** action.
   Wait for Files to finish committing the disk and leave USB mode.
4. Open **F2 — INBOX**, inspect the App name, version and requirements, and
   confirm installation. Copying alone never installs or runs a package.
5. Return to the original **Apps Catalog**, select the installed App and choose
   **START**.

A complete App package contains its independent AXF, initial workspace, original
name, Note and linked Program. Runtime updates use `.axrt` through the same
confirmed Files workflow. The [Files guide](files.md) covers updates and recovery.
PC Manager is optional. The checked Windows Connectivity Kit has no App-file
import entry; `.axapp` and `.hpapp` are not installed through a CK File menu.

If Runtime or Files is absent, first use the [provisioning and recovery
procedure](../installation.md). It retains bounded Program streams for that
case. An App file cannot install the permanent Bootstrap on a stock calculator.

## Draw, save and return to the calculator

In an emulator session with Runtime and GraphPad installed:

1. Press **Apps**, select **GraphPad** and choose **START**.
2. Press **F1 — DRAW**, then use the arrow keys to draw a short line.
3. Press **F1** again to move without drawing. Try **F2 — ERASE** and
   **F3 — UNDO** if needed.
4. Press **F5 — SAVE**. Continue only after the header reports **SAVED**.
5. Press **F6 — EXIT** or **ON/C**. The original Home screen returns.
6. Launch GraphPad again from **Apps**. The saved page should reappear.

GraphPad does not save automatically when you exit. To retain the entire emulator
session, return to Home, use normal **Shift → ON/C** power-off, and keep that
session's latest stopped NAND file. The [emulator guide](emulator.md#keep-your-changes)
explains how to reopen it.

## What to download

Use only the assets and checksums actually attached to the selected
[Aspex release](https://github.com/maxmixalex/aspex/releases). The current source
identifies itself as **development candidate 2.2.5**. `VERSION` below stands for
the selected distribution version; these filenames do not announce new public
downloads.

| File or package | Purpose |
| --- | --- |
| `aspex-platform-VERSION.zip` | Runtime, complete `.axapp` distributions, independent AXFs and the standalone SDK |
| `aspex-manager-VERSION-windows-x86_64.zip` | Optional Windows Manager for package inspection, recovery preparation and original-object backup; no ARM compiler needed |
| `aspex-manager-VERSION-linux-x86_64.zip` | Optional Linux Manager for a configured emulator session, including Ubuntu 24.04 under WSL2 |
| Source archive / Git checkout | SDK, build tools, maintained emulator patches and developer documentation |
| A prepared emulator environment | Model executable plus separately obtained original-system inputs; see the emulator guide |

Extract the platform ZIP to obtain `Aspex-VERSION/runtime/aspex-runtime.axrt`,
applications such as `Aspex-VERSION/apps/graphpad-1.0.0.axapp` and its `.axf`, and
`Aspex-VERSION/SDK/`. These are paths inside the ZIP. Runtime requires an already
compatible Bootstrap; applications require a compatible Runtime. The SDK README provides the developer setup and
online tutorial links.

Distribution, Runtime and individual App versions are separate. Use the package
manifest and the requirements shown by Files, not the desktop ZIP version alone.
Older ABI 1.0–1.5 AXFs remain compatible with the current ABI 1.6 service table;
the new complete-App transport still requires the updated Bootstrap and Runtime.

The GitHub source archive is not a calculator firmware installer. HP firmware,
integrated images and NAND state are not included in public source or release
packages. Do not rename an AXRT or AXF file to `.sb` or send it to HP's firmware
updater.

Next: [Files and package updates](files.md), [application management](manual.md#applications),
or the [optional Windows Manager](windows.md).
