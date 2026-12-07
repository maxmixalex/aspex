# Platform maintenance

This section is for building and validating the environment. Ordinary users
start with the [user guides](../user/README.md); application authors start with
the [SDK](../../sdk/README.md). A normal application update is an AXF copy, and
a Runtime update is an AXRT selected in Shell. Neither is a Bootstrap deployment.
[简体中文](README.zh-CN.md)

## Build and package one source identity

Follow [host setup](../building.md), then use a new output directory:

```sh
poetry sync
poetry run python toolchain/install.py --download
export PATH="$PWD/toolchain/sysroot/usr/bin:$PATH"
poetry run poe check
poetry run python reproduce.py --out build/platform-31
poetry run python tools/bundle_platform.py --build-dir build/platform-31 --out dist/platform-31
```

The default pipeline keeps the permanent Bootstrap, resident Runtime, six
ordinary application AXFs and SDK independently linked. It binds the exact
recovery AXRT embedded into Bootstrap. The public package excludes original
firmware, prepared NAND, full model traces, compiler archives and emulator
binaries. A build directory is not a release; use [publication checks](../development/releasing.md)
with exact versions and evidence when preparing one.

| Check | Purpose |
|---|---|
| `poetry run poe python-check` | Locked Python lint, formatting, typing and host/tool tests |
| `poetry run poe cpp-check` | Existing native C compilation, formatting/static analysis and contracts; the historical task name does not opt in C++ libraries |
| `poetry run python tools/check_cpp_profile.py --out NEW_DIR` | Separate C++ quality, actual ARM contracts and extracted-SDK builds, after `toolchain/install_cpp.py --download` |
| Exact original-OS model run | Real startup, original calls, LCD, normal input/exit, storage and OFF for the built candidate |
| Physical-device acceptance | Separate device deployment, durability and recovery evidence |

Native checks retain before/after source identities; a changed source invalidates
the run. Optional C++ and the separately maintained GPL companion must keep
their own dependency and CI gates. Ordinary C builds must not silently acquire
those dependencies.

## Optional service candidates

The [service contracts](../../sdk/native-services.md) preserve old ABI prefixes.
An explicit development Runtime can enable text, batch graphics and presentation:

```sh
poetry run python integration/build_runtime.py --experimental-services \
  --version 0x00030101 --out build/runtime-services-31 --dist dist/runtime-services-31
```

Choose a new, accurate version for new package bytes; the value above is an
example, not permission to replace a published identity. This command builds an
AXRT only. Preserve its feature flags, headers, source identity and exact SHA
for the model run. Do not claim provider availability from ABI1.8 alone. An
optional display request returning success still needs independent LCD evidence.
No thread, CPU-clock control, wall-clock/battery or original-math object provider
is supplied by these interfaces.

## Model deployment, backup and recovery

[Deployment](../installation.md) gives the complete initial model install,
checkpoint and audit commands. Keep a normally stopped input immutable; each
operation uses a copied NAND. Use the original updater and verify all system
replicas, then validate a new independent startup and ordinary OFF. A checkpoint
restores its original data timestamp, not changes made later.

For saved original files and the logical FAT tree, use the existing
[archive helper and host copy/verify](../../migration/ARCHIVE_USER.md). Keep its
build identity and completion/backup receipts. Archive-v1/v2 decoder availability
does not upgrade raw filename ownership or startup provenance. The
[v2 protocol](../development/original-archive-v2.md) records those limits. The
[separate v2 original-OS run](../acceptance/archive-v2-3.1.md) verifies raw-slot
and original-read observations, external mounted-MSC backup and ordinary OFF
on its exact artifacts; it does not change the default packaged helper.

Complete uninstall is unfinished. The [diagnostic fence](../development/diagnostic-fence.md)
has real separate source/build/image roots and blocks ordinary restoration,
but no linked journal, native backup transport or apply operation. The
[transaction contract](../development/uninstall-transaction-v2.md) and
[working-payload design](../development/finalizer-build-layers.md) keep the
remaining early-memory, no-repair filesystem, backup/ack and pure-stock restore
gates explicit. Do not relabel AXDG or a host journal classification as removal.

## Report and demonstrate only the observed result

The [3.1 media](../media/3.1/README.md) retain selected exact source PNGs, hashes
and a reproducible renderer. They show operation-selected model frames with
fixed holds, not hardware footage or real-time FPS. Match a claimed result to
its exact image, Runtime, application and input state. A later code change needs
its own gate; an interrupted or failed run remains failed.

Technical source references remain in the [developer index](../development/README.md).
[2.x history](../history/2.x/README.md) is separate from current operating steps.
