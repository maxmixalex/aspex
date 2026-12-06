# Quick start

Aspex applications use the calculator's own screen, keyboard and files. GraphPad,
the included drawing application, is a convenient first example.

## Choose your starting point

| You have… | Start with… |
| --- | --- |
| A prepared Rev 19148 Aspex emulator session | [Open the emulator](emulator.md#open-a-prepared-session), then follow the drawing steps below |
| A physical HP 39gII | [Check compatibility](compatibility.md), then use the Windows guide for USB inspection and object backup |
| An AXF application file | Use **Inspect** in PC Manager to check its name, identity, version and requirements |
| Source code you want to compile | [Developer setup](../building.md) and the [C SDK](../../sdk/README.md) |

Native installation on a physical calculator has not yet passed acceptance.
In particular, Rev 17818 cannot run the Rev 19148 Bootstrap. Keep the current
firmware while collecting the device information described in the Windows guide.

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

Use the assets and checksums attached to the selected
[Aspex release](https://github.com/maxmixalex/aspex/releases).

| File or package | Purpose |
| --- | --- |
| `aspex-manager-2.1.1-windows-x86_64.zip` | Windows Manager: inspect and prepare packages, inspect a USB device, and back up transferable stock objects; no ARM compiler is needed |
| `aspex-manager-2.1.1-linux-x86_64.zip` | Linux Manager for a configured emulator session, including Ubuntu 24.04 under WSL2 |
| `aspex-platform-2.1.1.zip` | Runtime, independent AXF applications and the standalone SDK; see the folders below |
| Source archive / Git checkout | SDK, build tools, maintained emulator patches and developer documentation |
| A prepared emulator environment | Model executable plus separately obtained original-system inputs; see the emulator guide |

Extract the platform ZIP to obtain `Aspex-2.1.1/runtime/aspex-runtime.axrt`,
applications such as `Aspex-2.1.1/apps/graphpad-1.0.0.axf`, and
`Aspex-2.1.1/SDK/`. AXRT and AXF files are inside that ZIP, not separate release
downloads. Runtime requires an already compatible Bootstrap; applications
require a compatible Runtime. The SDK README provides the developer setup and
online tutorial links.

The 2.1.1 distribution contains Runtime 2.1.0 and the same accepted native
Bootstrap and applications. This maintenance release updates the PC packages;
an environment already using Runtime 2.1.0 does not need a native update.

The GitHub source archive is not a calculator firmware installer. HP firmware,
integrated images and NAND state are not included in public source or release
packages. Do not rename an AXRT or AXF file to `.sb` or send it to HP's firmware
updater.

Next: [install and manage applications](manual.md#applications) or
[set up PC Manager on Windows](windows.md).
