# Aspex

**Native ARM applications for the HP 39gII, inside its original operating system.**

[![CI](https://github.com/maxmixalex/aspex/actions/workflows/ci.yml/badge.svg)](https://github.com/maxmixalex/aspex/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)
[![Preview 2.1.1](https://img.shields.io/badge/preview-2.1.1-blue.svg)](https://github.com/maxmixalex/aspex/releases)

[简体中文](README.zh-CN.md) · [Quick start](docs/user/quickstart.md) ·
[User manual](docs/user/manual.md) · [Windows](docs/user/windows.md) ·
[SDK](docs/development/hello-world.md) · [Compatibility](docs/user/compatibility.md)

Aspex applications appear in the original **Apps Catalog** beside HP's built-in
apps. Install an independent AXF, select it in Apps, and return to the calculator
when finished. GraphPad provides a native sketch sheet with drawing, erasing,
undo and saved pages. The SDK also supports standard C `main`, allocation and
file I/O through the original system's services.

**Current status:** the native platform runs in the maintained **EmuGII model
with Rev 19148 ARM firmware**. Physical-device Bootstrap installation, recovery
and persistent storage are still being verified. The owner's existing Python
probe/backup backend read the identity, directory and stock objects from a
physical Rev 17818 unit. The newly packaged Windows Manager has not yet passed
physical USB acceptance, and the Rev 17818 native port is still incomplete.
[See the support table](docs/user/compatibility.md)
before using a real calculator.

**Distribution 2.1.1** updates PC packaging and retains the accepted **Runtime
2.1.0**, Bootstrap and applications. See the [maintenance release notes](docs/releases/2.1.1.md).

## See it running

| Original Apps Catalog | GraphPad with a saved drawing |
| --- | --- |
| ![GraphPad and Hello World beside Function and other built-in apps in EmuGII](docs/media/apps-catalog.png) | ![GraphPad drawing interface showing a saved house sketch in EmuGII](docs/media/graphpad.png) |

Captured from EmuGII running the original Rev 19148 operating system.
The tour opens GraphPad from Apps, draws a house, saves it and returns to Home.

![Actual EmuGII recording: open GraphPad, draw, save and exit](docs/media/quick-tour.webp)

[Quick tour](docs/media/quick-tour.mp4) ·
[Install an app](docs/media/installation.mp4) ·
[Save and restart](docs/media/persistence.mp4) ·
[2.1.0 acceptance results](docs/acceptance/2.1.0.md)

## Try it

- **See the original OS in action:** [emulator guide](docs/user/emulator.md) and
  [GraphPad controls](docs/graphpad.md).
- **Use Windows PC Manager:** download the Windows asset from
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
| C SDK | Graphics, keys, timing, memory, files and a newlib-backed standard C entry |
| PC Manager | Package inspection/preparation and original USB object workflows |
| Maintained EmuGII patches | Reproducible model source and original-OS acceptance tools |

Runtime and application updates do not require a separate firmware build for
each app. Disabling or removing Runtime preserves applications and personal
files while the Bootstrap remains installed. Restoring a completely stock
system additionally requires migration of persisted native objects; it is not
an automatic data-preserving uninstall.

The 2.1 preview requires Bootstrap ABI 1.1 as well as Runtime 2.1. Older 2.0.3
environments need the matching Bootstrap update; existing ABI 1.0–1.4 AXF
applications remain compatible.

Original Apps **SAVE** creates named workspaces; **DELETE** and package management
keep the Catalog and installed state consistent. App-level private files and
workspace files have distinct ownership; Tally demonstrates both. `ASPEX(id,a,b)` remains available for
HP PPL programs. [The user manual](docs/user/manual.md) explains these operations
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
`catalog/`, `runtime/`, `services/`, `sdk/`, `apps/` and `aspex_manager/`.
`firmware/`, `emulator/` and `tools/` contain verified profiles, dependency recipes
and reproducible tooling. [Contributing](CONTRIBUTING.md) and the
[developer guides](docs/development/README.md) describe the engineering
contracts. [2.1.0 acceptance](docs/acceptance/2.1.0.md) records the current results;
[earlier acceptance](docs/acceptance.md) retains the established baseline.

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
