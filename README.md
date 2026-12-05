# Aspex

**A native application platform for the HP 39gII, integrated with the original operating system.**

[简体中文](README.zh-CN.md) · [Build](docs/building.md) · [Install](docs/installation.md) · [SDK](sdk/README.md) · [Compatibility](docs/compatibility.md)

Aspex builds on the existing C03 native-command entry, AXF loader, original-system service adapter and ASPEXGFX work. It separates a small permanent bootstrap from an independently replaceable Runtime module and independently built ARM applications. Graphical applications install into and launch from the calculator's original Apps Catalog.

This is a research-stage platform. The supported development target is **Rev 19148 in the maintained EmuGII model**. Physical-device deployment and Rev 17818 require further verification; the model does not establish silicon boot-ROM acceptance. See the precise results in [acceptance](docs/acceptance.md).

## Architecture

| Component | Responsibility | Build output |
|---|---|---|
| Bootstrap | Original name resolution, stable App class callbacks, Runtime validation and recovery | `addon.bin`, linked for Rev 19148 |
| Runtime | AXF installation, relocation, lifecycle, original OS services and Catalog reconciliation | `aspex-runtime.axrt` |
| Applications | Independent ARM code, metadata, declared ABI and capabilities | `.axf` |
| SDK | Public service ABI, freestanding entry and standard C integration | Headers, linker scripts, examples |
| Host tools | Reproducible builds, ordinary Program packaging, original USB/updater model workflows | Python commands |

Runtime installation and application installation are different operations. The bootstrap remains available when the Runtime is disabled or missing, so saved Programs can still resolve Aspex command names and Runtime recovery remains possible. Applications are loaded from original-system files and are never linked into firmware.

Runtime 2.0.3 commits package transactions and completed application file writes through the original filesystem cache and NAND mapping services. Installation also executes a final storage-sync receipt through the ordinary Program Catalog. The storage contract and version-bound cold-start results are documented in [acceptance](docs/acceptance.md).

## Build

Use Linux x86-64, Python 3.12 or later, a host C compiler, and ARM GCC. For the exact compiler packages used by this project:

```sh
python3 -m venv .venv
. .venv/bin/activate
python -m pip install -r requirements-dev.txt
python toolchain/install.py --download
export PATH="$PWD/toolchain/sysroot/usr/bin:$PATH"
make build
make test
```

[Host prerequisites and fresh-checkout instructions](docs/building.md) explain the compiler's shared-library dependencies. The default build requires no HP firmware. Outputs, logs and checksums are written to `build/reproduced/`.

To construct a local bootstrap integration image, separately obtain the exact supported original firmware and use a new output directory:

```sh
make build OUT=build/with-firmware STOCK=/path/to/firmware.sb
```

HP firmware, integrated images, NAND state and toolchain archives are intentionally absent from this repository. Their acquisition and checksum contracts are in `firmware/inputs.lock.json` and `toolchain/packages.json`.

## Applications

GraphPad is a persistent native sketch sheet with cursor movement, drawing, erasing, undo and two alternating save files. It uses the public graphics, keyboard, file and memory APIs. Its original Apps Catalog launch, drawing, file save, cold reopen and return to the original Home view have been exercised in the supported model.

The examples also cover original numeric-object handoff, managed resource cleanup, application-private storage and standard C `main`, allocation and stdio. See [GraphPad](docs/graphpad.md) and [SDK usage](sdk/README.md).

Original Apps SAVE creates named workspaces for a native GUI package. Package updates preserve each workspace's notes and associated Program while synchronizing its version, icon and state. The version-bound original-OS results, including a cold launch on the rebuilt model, are recorded in [acceptance](docs/acceptance.md).

`ASPEX(id,a,b)` remains available to HP PPL programs as a native-function interface. It is not the intended launcher for graphical applications.

## Source layout

- `bootstrap/`: stable original-system hooks and the AXRT loader.
- `integration/`: Runtime entry, original file/memory adapters and build scripts.
- `catalog/`: original App object, persistence and UI integration.
- `runtime/`: AXF validation, relocation, transactional application management and tests.
- `services/`: versioned ABI and resource scopes.
- `sdk/`, `apps/`: C SDK, examples and packaging.
- `firmware/`, `tools/`: verified image preparation and deployment tools.
- `emulator/`: pinned upstream reconstruction, focused GPL patches and model tooling.

The repository contains maintained source and compact dependency contracts. Raw execution traces, disassembly databases and large reproduction materials are kept outside Git history.

## Development and licensing

[Contributing](CONTRIBUTING.md) describes formatting, validation, ABI changes and the evidence expected for original-OS behavior. CI compiles the platform and exercises host contracts; it does not run proprietary firmware.

Aspex-owned source retains its existing [MIT license](LICENSE). EmuGII/QEMU changes retain upstream GPL terms. Newlib, libgcc and the InstallShield extraction helper have their own notices; see [THIRD-PARTY.md](THIRD-PARTY.md).

The project draws architectural inspiration from [Ndless](https://github.com/ndless-nspire/Ndless), [arTIfiCE](https://github.com/YvanTT/arTIfiCE) and [HP-GCC / ARM Toolbox](https://sourceforge.net/projects/hpgcc/). Emulation is based on [EmuGII](https://github.com/ExistOS-Team/EmuGII) and [QEMU](https://www.qemu.org/). Aspex is an independent project and is not affiliated with HP.
