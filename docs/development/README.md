# Application and platform references

Application authors start with [Hello World](hello-world.md) and the
[C/C++ SDK](../../sdk/README.md) ([中文](../../sdk/README.zh-CN.md)). Platform
maintainers use the separate [build, deployment and recovery workflow](../maintenance/README.md)
([中文](../maintenance/README.zh-CN.md)). Ordinary use belongs in the
[user guide](../user/README.md), not the technical records below.

| Topic | Guide |
|---|---|
| ABI1.8 discovery, original fonts, batch graphics and display | [Native service contract](../../sdk/native-services.md) |
| Optional C++17 and bounded explicit memory | [C++ profile](../../sdk/cpp-profile.md), [paged storage](../../sdk/paged-memory.md) |
| Independent components and resource ownership | [Architecture](../architecture.md) |
| Toolchains and reproducible products | [Building](../building.md) |
| Model deployment and recovery boundary | [Deployment](../installation.md) |
| Direct AXF distribution | [Application distribution](native-app-distribution.md) |
| API 1.7, FAT paths and standard C | [File services](file-services.md) |
| Stable-ID application data | [Private data](workspace-storage.md) |
| PNG metadata icons | [Icon conversion](icons.md) |
| Formatting, typing and C analysis | [Code quality](code-quality.md) |
| Packaging and publication | [Releasing](releasing.md) |
| Original-OS evidence | [3.0 baseline](../acceptance/3.0.0.md), [audited 3.1 media](../media/3.1/README.md) |

The older [App transfer](../history/2.x/development/app-workspace-transfer.md),
[2.x distributions](../history/2.x/development/native-app-distribution-2.x.md),
[workspace serialization](../history/2.x/development/workspace-storage-2.x.md),
[Program commands](../history/2.x/development/management-commands.md) and
[Bootstrap migration](bootstrap-migration.md) are historical or migration
references. They do not describe normal 3.0 application installation.
[Original allocation boundaries](original-memory-adapter.md) and
[Linux USB model testing](linux-usb-host.md) retain their narrower technical scope.

Host contracts, ARM library fixtures, original-OS model runs and physical-device
observations are separate evidence. See [compatibility](../user/compatibility.md)
and [hardware readiness](../hardware/readiness.md) before making deployment claims.
