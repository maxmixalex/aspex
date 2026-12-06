# Developer documentation

Start with the [Hello World tutorial](hello-world.md) to build an independent
graphical C application. The [SDK reference](../../sdk/README.md) describes the
public entry point and services; [building](../building.md) covers a clean
checkout and the locked host/ARM toolchains.

| Topic | Guide |
| --- | --- |
| Platform components and ownership | [Architecture](../architecture.md) |
| App-private and selected-workspace files | [Workspace storage and ABI 1.5](workspace-storage.md) |
| Original App serialization, copying and USB transfer | [App workspace transfer](app-workspace-transfer.md) |
| Complete independent App packages and receiver-owned updates | [Native App distribution](native-app-distribution.md) |
| Random access, standard C files, exchange paths and installation | [File services and ABI 1.6](file-services.md) |
| Real Linux USB Mass Storage testing through the model | [Linux USB host](linux-usb-host.md) |
| Developer PNG icons and monochrome metadata | [Icon conversion](icons.md) |
| Allocation failures without original-system unwinding | [Original memory adapter](original-memory-adapter.md) |
| Native object archival and pure-stock restoration | [Bootstrap migration](bootstrap-migration.md) |
| Runtime and application management through original Programs | [Management commands](management-commands.md) |
| Lint, typing, C analysis and test tasks | [Code quality](code-quality.md) |
| Final package creation and publication | [Releasing](releasing.md) |
| Experimental multiple-name Program chains and their limit | [Program chains](program-chains.md) |

The [user guides](../user/README.md) cover ordinary use. Firmware research and
physical-device limitations belong in [hardware readiness](../hardware/readiness.md)
and the [firmware compatibility analysis](../compatibility.md). A host contract
test, original-OS emulator run and physical-device observation are different
forms of evidence; keep those boundaries explicit when changing an interface.
