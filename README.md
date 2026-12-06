# Aspex

**Native ARM applications for the HP 39gII, inside its original operating system.**

[![CI](https://github.com/maxmixalex/aspex/actions/workflows/ci.yml/badge.svg)](https://github.com/maxmixalex/aspex/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)
[![Development 2.2](https://img.shields.io/badge/development-2.2-blue.svg)](https://github.com/maxmixalex/aspex/releases)

[简体中文](README.zh-CN.md) · [Quick start](docs/user/quickstart.md) ·
[User manual](docs/user/manual.md) · [Files](docs/user/files.md) ·
[SDK](docs/development/hello-world.md) · [Compatibility](docs/user/compatibility.md)

Aspex applications appear in the original **Apps Catalog** beside HP's built-in
apps. In a compatible environment, copy a complete `.axapp` package to the
exchange volume, confirm installation in **Aspex Files**, then select it in
Apps. The package includes the independent AXF executable and the original App
workspace, Note and linked Program. GraphPad provides a native sketch sheet with
drawing, erasing, undo and saved pages. The SDK also supports standard C `main`, allocation and
file I/O through the original system's services.

**Current development candidate: 2.2.5.** The source adds Files, complete original
App distribution and SDK ABI 1.6. This identifies the current source build; it
does not announce a completed public release. Use the artifacts and checksums
actually attached to a selected [release](https://github.com/maxmixalex/aspex/releases).
The 2.2.5 Runtime update and a separate cold launch passed with Files 1.0.1;
the current Files 1.0.2 and Standard C 1.1.1 still require final original-OS
acceptance. The earlier long-run native memory failure remains unresolved.
See the [current acceptance record](docs/acceptance/2.2.5.md).

The native platform runs in the maintained **EmuGII model with Rev 19148 ARM
firmware**. The displayed Catalog and applications execute in that original OS.
USB mass-storage acceptance is tracked separately for Linux, Windows and macOS.
Physical-device Bootstrap installation, recovery and persistent storage are
still being verified. The owner's existing Python
probe/backup backend read the identity, directory and stock objects from a
physical Rev 17818 unit. The newly packaged Windows Manager has not yet passed
physical USB acceptance, and the Rev 17818 native port is still incomplete.
[See the support table](docs/user/compatibility.md)
before using a real calculator.

## See it running

| Aspex Files in the original OS | Standard USB Mass Storage session |
| --- | --- |
| ![Aspex Files showing the exchange volume and Inbox controls in the Rev 19148 model](docs/media/files-main-2.2.3.png) | ![Aspex Files connected to the standard Linux USB storage driver](docs/media/files-usb-connected-2.2.4.png) |

These actual captures use Files 1.0.1 on Runtime 2.2.3 and 2.2.4 respectively.
The Linux driver completed real USB copies, filesystem operations, full-volume
errors, remount verification, safe eject and original HID return. Automatic
disconnection and repair of the same interrupted volume also passed. The
[acceptance record](docs/acceptance/2.2.5.md) identifies each exact build and
keeps physical-device and Windows/macOS results separate.

[Complete App first START](docs/media/native-first-start-2.2.3.mp4) ·
[Files Runtime update](docs/media/runtime-update-2.2.3.mp4) ·
[Linux USB transfer](docs/media/usb-transfer-2.2.4.mp4) ·
[Automatic disconnect](docs/media/usb-disconnect-2.2.4.mp4) ·
[Recording provenance](docs/media/README.md)

### Earlier Catalog and GraphPad baseline

| Original Apps Catalog | GraphPad with a saved drawing |
| --- | --- |
| ![GraphPad and Hello World beside Function and other built-in apps in EmuGII](docs/media/apps-catalog.png) | ![GraphPad drawing interface showing a saved house sketch in EmuGII](docs/media/graphpad.png) |

Captured for the [2.1.1 baseline](docs/releases/2.1.1.md), with Runtime 2.1.0,
from EmuGII running the original Rev 19148 operating system.
The tour opens GraphPad from Apps, draws a house, saves it and returns to Home.

![Actual EmuGII recording: open GraphPad, draw, save and exit](docs/media/quick-tour.webp)

[Quick tour](docs/media/quick-tour.mp4) ·
[Install an app](docs/media/installation.mp4) ·
[Save and restart](docs/media/persistence.mp4) ·
[2.1.0 acceptance results](docs/acceptance/2.1.0.md)

## Try it

- **See the original OS in action:** [emulator guide](docs/user/emulator.md) and
  [GraphPad controls](docs/graphpad.md).
- **Install or update in a compatible environment:** use [Aspex Files](docs/user/files.md)
  to copy a complete App package, safely eject the exchange disk, and confirm on
  the calculator. Check the [host acceptance table](docs/user/compatibility.md#usb-host-acceptance).
- **Use optional Windows PC Manager:** download an available Windows asset from
  [Releases](https://github.com/maxmixalex/aspex/releases), then follow the
  [Windows guide](docs/user/windows.md). It includes Python and needs no ARM
  compiler. Package inspection, USB object backup and installation preparation
  are separate from physical native-deployment acceptance.
- **Write an app:** follow the complete [Hello World tutorial](docs/development/hello-world.md),
  from a standalone C source to an AXF and its original Apps entry.

Public downloads contain Aspex-owned components and permitted dependencies.
HP firmware, integrated firmware images and NAND state must be obtained
separately; they are not part of the source or public release packages.

## What is included

| Component | Purpose |
| --- | --- |
| Bootstrap | Stable original-system hooks, native App objects and Runtime recovery |
| Independent AXRT Runtime | Package validation, loading, lifecycle, services and Catalog management |
| Independent AXF applications | GUI metadata, ARM code, capabilities and application-owned resources |
| Complete original App packages (`.axapp`) | AXF plus initial workspace, original name, Note and linked Program |
| Aspex Files | Exchange-volume browser, Inbox, package inspection and confirmed installation |
| C SDK, ABI 1.6 | Graphics, keys, memory, random-access files, paths and a newlib-backed standard C entry |
| Optional PC Manager | Package inspection, original USB object workflows and recovery Program preparation |
| Maintained EmuGII patches | Reproducible model source and original-OS acceptance tools |

Runtime and application updates do not require a separate firmware build for
each app. Disabling or removing Runtime preserves applications and personal
files while the Bootstrap remains installed. Restoring a completely stock
system additionally requires [migration of persisted native objects](docs/development/bootstrap-migration.md).
The verified model migration retains separate private files on-device and archives
the original native workspace bodies externally before replacing them with stock
Function placeholders. Keep that archive until native restoration is verified.

The new complete-App path requires **Bootstrap ABI 1.2 and Runtime 2.2.0 or
later**. The current SDK is ABI **1.6**; existing ABI 1.0–1.5 AXF applications
remain compatible under their declared requirements. These minimum versions
are distinct from the exact candidate build accepted in a run receipt. Older
environments need the matching Bootstrap update before using the new Runtime.

The checked Windows Connectivity Kit has no App-file import entry. Use Files
or the original App transfer path on a compatible target; do not look for a CK
menu for `.axapp` or `.hpapp`. Bounded, same-name Program streams remain available
for first provisioning and recovery when Files cannot run.

Original Apps **SAVE** creates named workspaces; **DELETE** and package management
keep the Catalog and installed state consistent. App-level private files and
workspace files have distinct ownership; Tally demonstrates both. `ASPEX(id,a,b)`
remains available for HP PPL programs. [The user manual](docs/user/manual.md) explains these operations
and the limits of object backups and SEND.

## Develop

Use Python 3.12 or later, Poetry 2.x and the pinned ARM GCC/newlib toolchain on a
supported Linux host. The default build needs no HP firmware.

```sh
git clone https://github.com/maxmixalex/aspex.git
cd aspex
poetry sync
poetry run python toolchain/install.py --download
poetry run poe check
```

[Fresh-checkout setup](docs/building.md) lists system prerequisites. The unified
check runs Ruff, formatting, strict mypy, unittest, Clang analysis, independent
ARM builds, host resource/transaction checks and Catalog regressions. The
Makefile remains the underlying build entry point.

The repository keeps maintained source in `bootstrap/`, `integration/`,
`catalog/`, `runtime/`, `services/`, `storage/`, `migration/`, `sdk/`, `apps/` and `aspex_manager/`.
`firmware/`, `emulator/` and `tools/` contain verified profiles, dependency recipes
and reproducible tooling. [Contributing](CONTRIBUTING.md) and the
[developer guides](docs/development/README.md) describe the engineering
contracts. [Acceptance](docs/acceptance.md) and the
[compatibility table](docs/user/compatibility.md) separate operation, model and
hardware results; [2.1.0 acceptance](docs/acceptance/2.1.0.md) retains its exact
historical scope.

## License and acknowledgements

Aspex-owned source retains its [MIT license](LICENSE). EmuGII/QEMU modifications
retain their upstream GPL terms; newlib, libgcc and the InstallShield extraction
helper have their own notices. See [THIRD-PARTY.md](THIRD-PARTY.md).

The project draws architectural inspiration from
[Ndless](https://github.com/ndless-nspire/Ndless),
[arTIfiCE](https://github.com/YvanTT/arTIfiCE) and
[HP-GCC / ARM Toolbox](https://sourceforge.net/projects/hpgcc/).
Emulation is based on [EmuGII](https://github.com/ExistOS-Team/EmuGII) and
[QEMU](https://www.qemu.org/). Aspex is an independent project, unaffiliated with HP.
