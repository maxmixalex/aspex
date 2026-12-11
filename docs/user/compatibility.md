# Compatibility and acceptance boundaries

**This branch develops Aspex 3.1.** Current source behavior, host tests,
ARM library contracts, original-OS model runs and physical-device acceptance
are separate claims. Exact candidate results belong in the
[current acceptance index](../acceptance.md), which keeps the 3.0 baseline and
audited 3.1 runs separate.

| Target or operation | Current scope |
|---|---|
| Maintained EmuGII, Rev 19148 ARM original OS | Native development target; integration acceptance is tracked per operation and exact build |
| Maintained EmuGII, Rev 17818 ARM original OS | Historical `0x30135` ordinary update, Hello/Files, original Home/HID and normal OFF completed; original-updater C031 return has a separate exact-media model check |
| Physical HP 39gII, Rev 19148 | Native Bootstrap installation, persistent storage and recovery are not yet accepted |
| Physical HP 39gII, Rev 17818 | Original ARM image recovered and validated; Windows SRAM INFO/STOP and retained backup are available. Physical original-updater read/return, native installation and recovery still require acceptance |
| Other original firmware revisions | Require their own validated address/structure profile |
| HP Windows Virtual Calculator | A different x86 implementation, not the native ARM target |
| Other calculator models | Unsupported |

The `0x30135` ordinary-use and `0x30136` archive records apply to those exact
historical candidates. They do not certify the current `0x30137` combination.
The original-updater model check also includes a separate cold boot of its
closed NAND and an independent comparison preserving 139 original files; it
does not establish a physical restart or authorize installation. See
[current hardware readiness](../hardware/readiness.md#current-rev-17818-acquisition-and-model-status).

## Component requirements

| Component | Requirement |
|---|---|
| Permanent Bootstrap | Legacy monolithic Runtime needs ABI1.3; startup archive needs ABI1.4; split Core/Shell needs ABI1.5; optional Home input needs ABI1.6. Runtime floor stays 3.0.0; recovery is immutable |
| Resident Runtime | 3.1.55 (`0x00030137`) integration candidate; ABI1.8 service discovery preserves older application prefixes |
| Six default application AXFs | Declared application ABI/core 1.7 |
| Older AXFs | Earlier API prefixes remain; actual entry kind, capabilities, firmware and service semantics must still be checked |
| Paths | `ASPEX:/`, `aspex:/` and absolute FAT paths; old `exchange:` and `workspace:` compatibility aliases |

The current normal architecture has one original Aspex entry. `.axapp`, `.hpapp`,
per-app stock workspaces and PPL carriers are historical distribution mechanisms,
not prerequisites for running current AXFs. Updating Runtime does not install Bootstrap
or create a missing native profile for another firmware revision.

## USB hosts

| Host and target | Evidence boundary |
|---|---|
| Linux host + maintained Rev 19148 model | Historical 2.x MSC operations have exact receipts; each candidate must retain its own transfer/eject/reconnect receipts |
| Windows + model or device | Standard MSC is the intended interface; complete native MSC host acceptance is pending |
| macOS + model or device | Standard MSC is the intended interface; complete native MSC host acceptance is pending |
| Physical calculator USB controller/flash | Requires physical transfer, durability and recovery testing; a model run is insufficient |

Host FatFs tests verify file semantics. USB/IP/model runs execute the original
ARM OS with a modeled controller and a real host USB stack. Neither measures
physical controller timing or proves power-loss safety on the calculator.

The selected Rev 19148 or Rev 17818 original firmware identity is locked by the
build. A USB product ID, computer-side Connectivity Kit version or an updater filename does not
identify the calculator's supported ARM profile. Preserve the complete original
revision information and follow [deployment](../installation.md).

Historical results remain in [2.x acceptance](../history/2.x/README.md). Their versions,
architecture and host/device scope are not automatically inherited by a new build.

The complete default profile includes providers for foreground-owned computation
tasks, read-only hardware observations and copied original values/lazy-list
streams. They retain their own thread, ownership and profile restrictions; see
the [service contract](../../sdk/native-services.md). Provider discovery does not
guarantee availability. CPU frequency control, verified battery measurement and
calendar date/time remain unavailable. Complete removal and exact stock-image
restoration have passed matched Rev19148 model runs; physical transport and
device admission remain separate. [Backup and recovery](backup-recovery.md)
describes the usable user paths and remaining boundary.
