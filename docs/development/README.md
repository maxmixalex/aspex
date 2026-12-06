# Developer documentation

Start with [Hello World](hello-world.md), then the [C SDK](../../sdk/README.md).
Aspex 3.0 builds independent ARM AXFs for a resident Shell on the original OS.

| Topic | Guide |
|---|---|
| Independent components and resource ownership | [Architecture](../architecture.md) |
| Toolchains and reproducible products | [Building](../building.md) |
| Model deployment and recovery boundary | [Deployment](../installation.md) |
| Direct AXF distribution | [Application distribution](native-app-distribution.md) |
| API 1.7, FAT paths and standard C | [File services](file-services.md) |
| Stable-ID application data | [Private data](workspace-storage.md) |
| PNG metadata icons | [Icon conversion](icons.md) |
| Formatting, typing and C analysis | [Code quality](code-quality.md) |
| Packaging and publication | [Releasing](releasing.md) |
| Final integrated validation scope | [3.0 acceptance](../acceptance/3.0.0.md) |

The older [App transfer](app-workspace-transfer.md),
[2.x distributions](native-app-distribution-2.x.md),
[workspace serialization](workspace-storage-2.x.md),
[Program commands](management-commands.md) and
[Bootstrap migration](bootstrap-migration.md) are historical or migration
references. They do not describe normal 3.0 application installation.
[Original allocation boundaries](original-memory-adapter.md) and
[Linux USB model testing](linux-usb-host.md) retain their narrower technical scope.

Host contracts, ARM library fixtures, original-OS model runs and physical-device
observations are separate evidence. See [compatibility](../user/compatibility.md)
and [hardware readiness](../hardware/readiness.md) before making deployment claims.
