# Compatibility and acceptance boundaries

**This branch develops Aspex 3.1.** Current source behavior, host tests,
ARM library contracts, original-OS model runs and physical-device acceptance
are separate claims. Exact candidate results belong in the
[current acceptance index](../acceptance.md), which keeps the 3.0 baseline and
audited 3.1 runs separate.

| Target or operation | Current scope |
|---|---|
| Maintained EmuGII, Rev 19148 ARM original OS | Native development target; integration acceptance is tracked per operation and exact build |
| Physical HP 39gII, Rev 19148 | Native Bootstrap installation, persistent storage and recovery are not yet accepted |
| Physical HP 39gII, Rev 17818 | No accepted native 3.1 profile or deployment; historical original-HID read/backup evidence does not establish native support |
| Other original firmware revisions | Require their own validated address/structure profile |
| HP Windows Virtual Calculator | A different x86 implementation, not the native ARM target |
| Other calculator models | Unsupported |

## Component requirements

| Component | Requirement |
|---|---|
| Permanent Bootstrap | ABI 1.3, Runtime floor 3.0.0, immutable recovery payload |
| Resident Runtime | 3.1 development candidate; ABI1.8 service discovery preserves older application prefixes |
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

The Rev 19148 original firmware identity is locked by the build. A USB product
ID, computer-side Connectivity Kit version or an updater filename does not
identify the calculator's supported ARM profile. Preserve the complete original
revision information and follow [deployment](../installation.md).

Historical results remain in [2.x acceptance](../history/2.x/README.md). Their versions,
architecture and host/device scope are not automatically inherited by a new build.

No current application service supplies background threads, CPU frequency control,
RTC date/time, battery measurement or native original-math object access. Optional
service discovery does not make a provider available. Full removal is a separate,
uncompleted workflow; [backup and recovery](backup-recovery.md) describes usable paths.
