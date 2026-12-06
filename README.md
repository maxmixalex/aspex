# Aspex 3.0

**A resident ARM application environment inside the original HP 39gII operating system.**

[简体中文](README.zh-CN.md) · [Quick start](docs/user/quickstart.md) ·
[Shell manual](docs/user/manual.md) · [Architecture](docs/architecture.md) ·
[C SDK](docs/development/hello-world.md) · [Compatibility](docs/user/compatibility.md)

Aspex has one entry in the original Apps Catalog. That entry, or **ALPHA + APPS**,
opens a file Shell built into the Runtime. Select an ordinary `.axf` file and
press **RUN**. The application executes native ARM code, then returns to the
same Shell directory and selection. The Runtime stays resident for the session.

Applications, resources and documents are ordinary files on the Aspex FAT
volume. Copy them through USB Mass Storage and manage them from the Shell.
Application-private data lives under a stable app ID, so renaming or moving
an AXF does not lose its data. The SDK supports normal C `main`, newlib,
allocation, graphics, keyboard input and random-access files.

**3.0.0 is a development candidate.** The implementation and its host/ARM
contract checks are distinct from completed original-OS acceptance. The
[3.0 acceptance record](docs/acceptance/3.0.0.md) tracks the exact model builds
and unfinished tests. Physical deployment, native Rev 17818 support and
Windows/macOS MSC acceptance are not established by this candidate.

## Components

| Component | Role |
|---|---|
| Permanent Bootstrap, ABI 1.4 | Original-OS entry and hotkey hooks, Runtime selection, immutable recovery Runtime and staged startup diagnostics |
| Independent AXRT Runtime 3.0 | Resident Shell, AXF validation/loading, application resource scopes, FAT and USB services |
| Ordinary AXF applications | Independently linked ARM code with display metadata and declared API requirements |
| FAT volume | `/Apps`, `/Data`, `/Resources`, `/Documents`, `/System/Updates` |
| C SDK, ABI 1.7 | Newlib-backed standard C, graphics, keys, private/public files and directory operations |
| Model and host tools | Reproducible builds, read-only inspection, checkpoints and operation-level acceptance |

The normal distribution contains GraphPad, Hello World, Tally and Standard C.
The Shell is part of Runtime. There is no separate Files AXF, per-application
original App envelope or Program installer in the normal 3.0 distribution.

## Use the Shell

In an environment with the matching Bootstrap installed:

1. Open **Aspex** from Apps, or press **ALPHA + APPS**.
2. Open **DISK → USB TRANSFER**, copy AXFs to `/Apps` and resources to `/Resources`,
   then safely eject the computer's USB volume.
3. Select an AXF and press **RUN** or ENTER. The application's normal exit
   returns to the resident Shell.

The Shell provides selection/multiselect, paging, a directory picker, copy,
move, rename, delete, mkdir, sort, file details and text preview. **SHIFT** or
**MORE** cycles its three softkey pages. The default volume is 32 MiB; the DISK
menu exposes capacity, original-filesystem free space and explicit growth.
Existing data is retained when a larger volume is requested.

Runtime updates remain separate `.axrt` files. Select one in the Shell and
confirm **UPDATE**; a verified inactive bank is committed, and the new Runtime
activates after leaving and reopening Aspex. Initial Bootstrap deployment is a
revision-specific system operation described in [deployment](docs/installation.md).
Ordinary Runtime sessions retain compatibility with the Bootstrap ABI 1.3 prefix;
staged startup diagnostics require the bundled ABI 1.4.

## Build and develop

Use Python 3.12+, Poetry 2.x and the pinned Linux ARM GCC/newlib toolchain.
A source build without `--stock` does not require HP firmware:

```sh
poetry sync
poetry run python toolchain/install.py --download
export PATH="$PWD/toolchain/sysroot/usr/bin:$PATH"
poetry run python reproduce.py --out build/aspex-3.0
poetry run python tools/bundle_platform.py --build-dir build/aspex-3.0 --out dist/platform
```

The pipeline builds Runtime first, embeds those exact AXRT bytes as Bootstrap
recovery data, builds independent AXFs, and runs loader, Shell, ownership,
FatFs and ARM newlib contracts. The normal package excludes legacy test fixtures,
firmware, NAND state, toolchain archives and emulator binaries. Its embedded
SDK builds the four examples independently; public archives include checksums
and license notices.

[Build details](docs/building.md) · [Write an application](docs/development/hello-world.md) ·
[File API](docs/development/file-services.md) · [Application examples](apps/README.md)

## Historical evidence and licenses

The [2.x acceptance records](docs/acceptance.md) and [earlier captures](docs/media/README.md)
remain evidence for their exact recorded builds. They show the former Catalog,
Files and complete-App architecture, and are not screenshots or acceptance
claims for 3.0. Current model, USB-host and hardware results remain separate in
the [compatibility table](docs/user/compatibility.md).

Aspex-owned source is [MIT licensed](LICENSE). EmuGII/QEMU changes retain their
upstream GPL terms; newlib, libgcc and other dependencies retain their notices
in [THIRD-PARTY.md](THIRD-PARTY.md). Public packages contain no HP firmware.
Aspex is independent of HP.
