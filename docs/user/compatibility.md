# Compatibility and acceptance boundaries

**Aspex 3.0.0 is a development candidate.** Current source behavior, host tests,
ARM library contracts, original-OS model runs and physical-device acceptance
are separate claims. Exact candidate results belong in the
[3.0 acceptance record](../acceptance/3.0.0.md).

| Target or operation | Current scope |
|---|---|
| Maintained EmuGII, Rev 19148 ARM original OS | Native development target; 3.0 integration acceptance is tracked per operation and exact build |
| Physical HP 39gII, Rev 19148 | Native Bootstrap installation, persistent storage and recovery are not yet accepted |
| Physical HP 39gII, Rev 17818 | No accepted native 3.0 profile or deployment; historical original-HID read/backup evidence does not establish native support |
| Other original firmware revisions | Require their own validated address/structure profile |
| HP Windows Virtual Calculator | A different x86 implementation, not the native ARM target |
| Other calculator models | Unsupported |

## Component requirements

| Component | Requirement |
|---|---|
| Permanent Bootstrap | ABI 1.3, Runtime floor 3.0.0, immutable recovery payload |
| Resident Runtime | 3.0.0 candidate with built-in Shell and direct FAT loader |
| Four current example AXFs | Declared application ABI/core 1.7 |
| Older AXFs | Earlier API prefixes remain; actual entry kind, capabilities, firmware and service semantics must still be checked |
| Paths | `ASPEX:/`, `aspex:/` and absolute FAT paths; old `exchange:` and `workspace:` compatibility aliases |

The current normal architecture has one original Aspex entry. `.axapp`, `.hpapp`,
per-app stock workspaces and PPL carriers are historical distribution mechanisms,
not prerequisites for running 3.0 AXFs. Updating Runtime does not install Bootstrap
or create a missing native profile for another firmware revision.

## USB hosts

| Host and target | Evidence boundary |
|---|---|
| Linux host + maintained Rev 19148 model | Historical 2.x MSC operations have exact receipts; 3.0 must retain its own transfer/eject/reconnect receipts |
| Windows + model or device | Standard MSC is the intended interface; completed 3.0 host acceptance is pending |
| macOS + model or device | Standard MSC is the intended interface; completed 3.0 host acceptance is pending |
| Physical calculator USB controller/flash | Requires physical transfer, durability and recovery testing; a model run is insufficient |

Host FatFs tests verify file semantics. USB/IP/model runs execute the original
ARM OS with a modeled controller and a real host USB stack. Neither measures
physical controller timing or proves power-loss safety on the calculator.

The Rev 19148 original firmware identity is locked by the build. A USB product
ID, computer-side Connectivity Kit version or an updater filename does not
identify the calculator's supported ARM profile. Preserve the complete original
revision information and follow [deployment](../installation.md).

Historical results remain in [2.x acceptance](../acceptance.md). Their versions,
architecture and host/device scope are not automatically inherited by 3.0.
