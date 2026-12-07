# Aspex

**A resident ARM application environment inside the original HP 39gII operating system.**

[简体中文](README.zh-CN.md) · [Quick start](docs/user/quickstart.md) ·
[Shell manual](docs/user/manual.md) · [Settings and language](docs/user/settings.md) ·
[Files and storage](docs/user/files.md)

![Aspex Shell and three applications in the original OS model](docs/media/3.1/overview.png)

Actual Rev19148 **original-OS model** LCD states; not physical-device photographs.
[Source frames and validation scope](docs/media/3.1/README.md).

Open **Aspex** from the original Apps Catalog, or press **ALPHA + APPS**. Its
built-in file Shell launches ordinary `.axf` applications. When an application
finishes, you return to the same directory and selection. The Runtime stays
resident for the session; ON/C in the main Shell returns to the original OS.

Copy applications, resources and documents through USB Mass Storage. The Shell
provides file icons, multiselect, copy/move, rename, delete, folders, sorting,
details and text preview. Applications keep private data under a stable ID,
so renaming or moving an AXF keeps its data.

**This branch contains 3.1 development work.** Settings and English/Simplified
Chinese resources are implemented. Original-font text and batch graphics remain
optional development providers, disabled in the default Runtime build while
original-OS acceptance is in progress. A default build uses the English ASCII
fallback. Consult the [acceptance records](docs/acceptance.md) and
[compatibility guide](docs/user/compatibility.md) for exact tested builds;
source, host tests and ARM contracts do not establish physical-device acceptance.

## Start using Aspex

In an environment with the matching Bootstrap already installed:

1. Open **Aspex**. On genuine first use, choose a volume size and confirm creation.
   The default is **32 MiB**; 16 MiB, 64 MiB and custom whole-MiB sizes are available.
2. Press **More** twice, then **Disk → USB transfer**. Copy AXFs to `/Apps`,
   shared assets to `/Resources` and documents to `/Documents`, then safely eject.
3. Select an AXF and press **Run** or ENTER. Return from the application to Shell.
4. Use **More → More → Setup**, or **Menu → Settings**, for language, capacity
   display and default sorting. **Save** commits the choices; **Back** cancels.

The status bar can show available space, free percentage, available/total, two
separate volume bars, or stay hidden. Disk information has separate Aspex and
original-storage pages showing total, used and free space. The Aspex container
is already included in original storage use; the totals must not be added.
[Storage details](docs/user/files.md) explain growth, old containers and backups.

An `.axrt` file updates Runtime: select it, confirm **Update**, then exit and
reopen Aspex. The ordinary file volume and saved settings remain separate from
Runtime banks. Initial Bootstrap setup is a system operation; use the
[deployment guide](docs/installation.md) for the supported revision and checks.

## Recorded operation states

![Shell, three applications and return to original Home](docs/media/3.1/shell-tour.gif)

Selected actual model frames in operation order, held for 2.5 seconds each.
This is not real-time video or measured frame rate. [MP4](docs/media/3.1/shell-tour.mp4)
· [Evidence and reproduction](docs/media/3.1/README.md).

[Actual diagnostic, explicit-paging and Standard C states](docs/media/3.1-diagnostics/README.md)
are recorded in separate audited runs, with their own artifact identities.
See also [English/Chinese Settings, Unicode and capacity](docs/media/3.1-settings/README.md),
[SDK math editing and graphics](docs/media/3.1-sdk/README.md), and
[original-data archive copying](docs/media/3.1-archive/README.md).
The [104-launch / 52-workload run](docs/acceptance/long-sequence-3.1.md) has its
own time-bound LCD and allocation audit; later Runtime candidates remain separate.
The [C++17 example on Runtime 0x30106](docs/acceptance/cpp-30106.md) also completed
two cold-process launches with [actual LCD captures](docs/media/3.1-cpp/README.md).
Its nine-page loading footprint is distinct from the still-failing larger pressure case.

## Guides for each task

| Task | Guide |
|---|---|
| Use the calculator | [Quick start](docs/user/quickstart.md), [manual](docs/user/manual.md), [settings](docs/user/settings.md) |
| Manage files and space | [Files and storage](docs/user/files.md), [backup and recovery](docs/user/backup-recovery.md) |
| Inspect the environment | [System Information and bounded benchmarks](docs/user/diagnostics.md) |
| Read and back up an original calculator on Windows | [Read-only USB workflow](docs/user/windows-readonly.md), including Rev 17818 boundaries |
| Write an application | [C/C++ SDK](sdk/README.md), [native services](sdk/native-services.md), [explicit paged storage](sdk/paged-memory.md) |
| Build or maintain the environment | [Maintenance workflow](docs/maintenance/README.md), [architecture](docs/architecture.md), [technical references](docs/development/README.md) |
| Review validation | [Acceptance records](docs/acceptance.md), [compatibility](docs/user/compatibility.md) |

Ordinary applications are independent ARM files. The normal distribution uses
one Aspex entry and its built-in Shell. Detailed SDK/ABI and maintenance
contracts live in the developer guides.

## Historical releases and licenses

[2.x records](docs/history/2.x/README.md), [older captures](docs/history/2.x/media/README.md), the
[Windows Manager](docs/history/2.x/user/windows.md) and the [old emulator bundle](docs/history/2.x/user/emulator.md)
describe their recorded versions. Their Catalog/Files/complete-App workflow and
media do not demonstrate the current Shell or validate a new candidate.

Aspex-owned source is [MIT licensed](LICENSE). EmuGII/QEMU changes retain their
upstream GPL terms; newlib, libgcc and other dependencies retain their notices
in [THIRD-PARTY.md](THIRD-PARTY.md). Public packages contain no HP firmware.
Aspex is independent of HP.
