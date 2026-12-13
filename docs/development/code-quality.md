# Code quality and ARM analysis

Use Python 3.12 or later and Poetry 2.x. Install the locked dependencies with
`poetry sync`; install the pinned ARM GCC/newlib packages using the instructions
in [Building](../building.md). Clang is a development dependency installed by
Poetry. It does not replace ARM GCC in the product build.

```sh
poetry run poe check
```

This runs the Python lint, format, strict type and unittest checks, followed by
C formatting, static analysis, the independent ARM builds, host C contracts and
the current Aspex entry/hotkey hooks and Bootstrap Runtime-gate regressions.
Python tests still use `unittest`.

## Individual tasks

| Task | Purpose |
| --- | --- |
| `lint-check` | Ruff lint, including imports and modern Python rules |
| `format-check` / `format` | Check / apply Ruff formatting |
| `type-check` | Strict mypy over maintained Python sources |
| `python-test` | Existing host and emulator-protocol unittest suites |
| `cpp-format-check` / `cpp-format` | Check / apply the repository Clang style |
| `cpp-tidy` | Analyze C sources using recorded ARM and host compilation commands |
| `cpp-test` | Independent ARM build, host C contracts, Catalog and Bootstrap regressions |
| `static-check` | Python lint, formatting and type checks |
| `python-check` / `cpp-check` | Complete Python / C checks |
| `build` | Independent Runtime, Bootstrap with embedded recovery, and ordinary AXFs |
| `check` | Complete Python and C checks |

Run a task with `poetry run poe <task>`. The Makefile remains the lower-level
build entry point. `cpp-check` shares a single normal Make build between Clang
analysis and the Bootstrap regression instead of rebuilding each component for
each gate. To choose a reproducible output location explicitly:

```sh
poetry run python tools/project.py build --out build/my-build
poetry run python tools/project.py cpp-tidy --out build/my-analysis
```

These directories must not already exist. Without `--out`, each invocation
selects a new directory below `build/quality/`; repeated checks do not overwrite
previous results or depend on an existing build. Generated files stay outside
Git.

## Python contracts and locked dependencies

Poetry 2.x is the only dependency-management entry point. Commit changes to
`pyproject.toml` and `poetry.lock` together. Python has a minimum version of
3.12 and no project-imposed upper bound. Ruff, mypy, Poe and both Clang tools
are development dependencies, so a clean `poetry sync` installs the same tool
versions used by CI. The optional `bundle` group (`poetry sync --with bundle`) supplies the pinned
PyInstaller used for user-facing PC packages. Its Python `<3.16` dependency
marker follows PyInstaller's published requirement; it does not cap Aspex's
Python support range. The dedicated RTC qtest retains its existing pytest and
pytest-asyncio dependencies; the ordinary Python suite remains `unittest`.

Use absolute imports from the repository root. Standalone command entry points
add that root to `sys.path` where necessary, so the same implementation works
when invoked as a script or imported by another tool. Do not add a private
research directory to an import path.

External JSON starts as `object`. `tools/json_data.py` checks object, list and
primitive field types before consumers use them. Known AXF, AXRT, firmware,
USB and observer records use `TypedDict`; transport and file boundaries use
small `Protocol` interfaces that also support test doubles. A type assertion at
a validated third-party boundary must express the specific contract, not turn a
module into `Any`.

Strict checking covers maintained source and tests. Generated output, external
toolchains and third-party emulator patches are excluded. Do not add blanket
`ignore_errors`, `noqa` or `type: ignore` annotations for unfinished migration.

## Compile database

`cpp-tidy` first invokes `make build`. It reads the successful compiler command
receipts emitted by the existing Bootstrap, Runtime, application, loader and
SDK builders. Integration, Shell, native migration and storage fault-injection
harnesses share their exact command construction with their test drivers. There
is no second set of production C compiler flags to keep in sync.

The generated `<output>/clang/compile_commands.json` preserves the original
CPU, ARM/Thumb mode, soft-float ABI, freestanding setting, definitions and
include paths. ARM commands additionally specify `--target=arm-none-eabi` and
the installed newlib and GCC ARM EHABI headers. In particular, `__arm__` stays
defined and the public ABI's 32-bit pointer and structure-layout assertions run.
Host harnesses retain their host ABI and test-specific symbol substitutions.
Every current production/test C source must appear in the database; adding an
unbuilt source fails the coverage check instead of silently skipping it. The
explicit `HISTORICAL_C_SOURCES` list retains the retired Files AXF and original App
distribution adapters for historical analysis. These stay
formatted but are not 3.0 product inputs. The old Catalog adapter has a separate
legacy regression. Current Bootstrap checks use `check_environment_hooks.py`;
the historical SEND/RECEIVE hook fixture is not run against the 3.0 Bootstrap.
The active preparation/removal helper remains covered using its own shared ARM
compile-command builder in both modes.
The read-only hardware reader's decoder also participates in formatting and
analysis, with its shared host compile command. `cpp-test`/`cpp-check` runs its
malformed/forbidden-request contract; this does not start a reader model or
establish physical readout readiness.

The adapter removes output and linker-only arguments and GCC's
`-mthumb-interwork` code-generation switch, which Clang does not accept. It
keeps `-mthumb` or `-marm` and the ARM926 target. Clang is used for analysis only;
actual compilation, assembly, linking and ABI relocation checks still use the
pinned ARM GCC toolchain.

To inspect one source with the same configuration after a build:

```sh
poetry run clang-tidy -p build/my-analysis/clang sdk/src/newlib_port.c
```

Headers are analyzed through their real translation units. Original firmware,
toolchain headers and third-party emulator sources are dependencies, not
maintained Aspex formatting targets.

## Diagnostic policy

The repository enables the requested analyzer, bug-prone, performance and
portability checks and treats warnings as errors. Do not remove ARM defines,
replace firmware calls with host stubs, disable whole checker families or add
unexplained suppressions to make the analysis pass.

A few operations are explicit platform boundaries:

- Catalog and graphics adapters read identity-checked Rev 19148 slots and ROM
  fingerprints at fixed addresses. Their narrow
  `clang-analyzer-core.FixedAddressDereference` annotations identify those
  exact reads; surrounding ownership and bounds analysis remains enabled.
- The versioned Bootstrap dispatch channel represents both stock object
  pointers and integer statuses with `uintptr_t`. The command return conversion
  and newlib's required `_sbrk` failure sentinel retain narrow
  `performance-no-int-to-ptr` annotations. Ordinary allocation alignment uses
  offsets from the original pointer instead of rebuilding pointers from integers.
- newlib and the host test libc do not expose optional C11 Annex K functions.
  Reviewed, bounded `memcpy`, `memmove`, `memset`, `snprintf` and diagnostic
  `fprintf` calls carry only the specific Annex K recommendation annotation.
  Comments identify their actual bounds or fixed format. Bounds, overflow,
  uninitialized-value and lifetime checks remain active at these calls.

Treat a new diagnostic as a possible defect first. Keep an exception next to
the smallest operation requiring it and explain the platform contract there.

## What these checks establish

The native build checks binary layouts, unresolved symbols, supported ARM
relocations and independent application packaging. Host contracts run with
AddressSanitizer and UndefinedBehaviorSanitizer and exercise transaction
failures, ownership, descriptor cleanup and allocation alignment. Catalog
regressions execute the ARM adapter with controlled original-service boundaries.

These checks complement the original-OS emulator acceptance run. They do not
execute an AXF application inside the original OS or establish physical-device
compatibility by themselves. See [Compatibility](../compatibility.md) for the
current hardware status and required deployment conditions.
