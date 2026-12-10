# Building the Aspex 3.1 development tree

The native build produces a resident Runtime with built-in Shell, a permanent
Bootstrap containing that exact immutable recovery AXRT, and six independent
application AXFs. The current target is the Rev 19148 original-OS ARM model;
building is separate from [integrated acceptance](acceptance/3.0.0.md).

## Host requirements

The pinned compiler packages target Linux x86-64 and require glibc 2.38 or newer. Debian 13 and Ubuntu 24.04 are suitable host bases. Install a host compiler, `dpkg-deb`, Python with virtual environments, and the compiler's shared libraries:

```sh
sudo apt-get update
sudo apt-get install --no-install-recommends \
  build-essential dpkg python3-venv pipx \
  libc6 libgcc-s1 libstdc++6 libgmp10 libisl23 libmpc3 libmpfr6 zlib1g libzstd1
```

`toolchain/packages.json` pins ARM binutils, GCC, newlib headers and the ARM newlib libraries by version, URL, byte count and SHA-256. Installation extracts them into a private sysroot. It does not replace system packages. Decompression uses one thread to avoid an unnecessary memory peak.

```sh
git clone https://github.com/maxmixalex/aspex.git
cd aspex
pipx install poetry==2.5.2
pipx ensurepath
# Open a new terminal if Poetry is not yet on PATH.
poetry env use python3
poetry sync
poetry run python toolchain/install.py --download
poetry run poe check
```

Python must be 3.12 or newer. `pyproject.toml` declares the supported range and
`poetry.lock` fixes the complete dependency graph. `poetry sync` installs the
build helpers, Ruff, mypy, Poe, Clang tools and existing test dependencies in an
isolated environment. Do not install an independently selected formatter or
replace the lock file with a requirements file.

`poe check` runs Python checks, C analysis, native builds and Catalog/Bootstrap
regressions. Its combined C task shares one normal Make build between the
compiler receipts, static analysis and Bootstrap test. The C task runner finds
the private compiler automatically. To produce a
named set of deliverables, use the existing Makefile:

```sh
export PATH="$PWD/toolchain/sysroot/usr/bin:$PATH"
poetry run make build OUT=build/platform
```

The exact package hashes are checked before extraction. A different compatible compiler can be supplied through `PATH` or individual build commands' `--toolchain-prefix`; byte-identical output is only claimed when the compiler inputs also match.

## Build products

`reproduce.py` creates a new output directory and records every command and artifact checksum. Choose a different `OUT` for another complete build. A failed directory is retained for diagnosis.

For the 3.1 native qualification candidate, select its complete build recipe
explicitly and assign a new development module identity:

```sh
poetry run python reproduce.py --profile native-qualification --runtime-version 0x30131 \
  --out build/native-30131 --stock inputs/firmware.sb
```

This recipe builds the mixed ARM/Thumb Core with `-Oz` and portable-unit LTO,
separate Shell and maintenance modules, and the text/graphics, threading,
read-only object, hardware and Home-input service candidates. Bootstrap receives
the matching Home-input adapter and embeds the exact completed Runtime. The
receipt binds the parsed AXRT identity and checks the Core's actual Bootstrap
allocation against 15 pages. Shell and maintenance remain separate optional
allocations; their size is not included in that Core-only limit. A successful
build does not establish original-system or physical-device acceptance. The
default `default-arm` recipe remains a separate build profile and must not be
reported as the 15-page native candidate.

`0x30131` identifies the current development example, not a released version.
Use a new accurate module version when changing installed package bytes. Final
distribution metadata and release evidence must be reconciled before packaging
this development profile for publication.

| Directory under `OUT` | Contents |
|---|---|
| `bootstrap/` | Bootstrap ELF, binary, symbols, hook receipt and embedded recovery AXRT identity |
| `runtime-build/`, `runtime/` | Runtime ELF and independently packaged AXRT |
| `app-build/`, `apps/` | Independent application ELFs, ordinary AXFs and package metadata; reproduction also retains test-only loader fixtures |
| `loader-checks/` | Loader transaction checks; these do not execute ARM applications |
| `sdk-checks/` | Host resource/FAT contracts and target ARM newlib mode/path checks |
| `shell-checks.json` | Resident Shell host-contract receipt with exact source hashes |
| `logs/` | Build and host-test output |
| `firmware/` | Optional local HP-based image, only when `--stock` is supplied |

Runtime is built first, then its exact AXRT bytes are embedded as immutable
Bootstrap recovery data. The orchestration verifies that application objects are
absent from the Runtime link, and Runtime objects are absent from application
links. Resource, Shell and transaction tests use ASan/UBSan on the host; target
newlib executes in a separate ARM fixture. Original-OS execution remains a
separate acceptance workflow. No normal App envelope or PPL installer is built.

Package a completed output with:

```sh
poetry run python tools/bundle_platform.py --build-dir build/platform --out dist/platform
```

The allowlist includes Bootstrap, Runtime, six normal AXFs, the standalone SDK,
licenses and scoped receipts. It excludes test-only AXFs, proprietary firmware,
NAND, emulator binaries and compiler packages. Verification binds the actual
embedded recovery bytes to the Runtime and checks artifact and source hashes.

`make test-catalog` compiles the production Catalog adapter as ARM code and runs
bounded copy/update/delete and I/O-failure checks with Unicorn and stubbed stock
service boundaries. It checks adapter logic and ownership; it is not original-OS
execution. CI runs this check separately from the host tests and platform build.

Individual entry points:

```sh
poetry run python integration/build_runtime.py --out build/runtime --dist dist/runtime
poetry run python bootstrap/build.py --out build/bootstrap \
  --recovery-runtime dist/runtime/aspex-runtime.axrt
poetry run python apps/build.py --out build/apps --dist dist/apps
poetry run python apps/build.py --include-test-fixtures \
  --out build/test-apps --dist dist/test-apps
poetry run python runtime/build.py --out build/loader --apps dist/test-apps
poetry run python tools/axrt.py inspect dist/runtime/aspex-runtime.axrt
```

## Original firmware inputs

Obtain the HP 39gII Connectivity Kit separately. The maintained extraction contract is for the November 2013 Kit, build 19157. The preferred input is HP's [original Connectivity Kit installer](https://ftp.hp.com/pub/calculators/39gII/HP_Connectivity_Kit_2013_11_11.exe). `firmware/inputs.lock.json` records its URL, exact length and SHA-256, the decoded MSI and extracted firmware identities, and the historical ZIP mirror. The official installer was downloaded and the complete static extraction chain verified; the ZIP mirror currently returns HTTP 403 and is not required. A source URL or recorded checksum is not a redistribution grant or an authenticity signature.

A previously installed Kit contains `firmware.sb` and `updater.sb`. Alternatively, acquire the installer above, install 7-Zip, and extract it statically:

```sh
poetry run python tools/extract_hp_kit.py /path/to/HP_Connectivity_Kit_2013_11_11.exe \
  --sevenzip /path/to/7zz --out build/hp-inputs
poetry run make build OUT=build/with-firmware STOCK=build/hp-inputs/firmware.sb
```

The extraction helper never executes HP's installer or its custom actions. The builder rejects an input whose full SHA-256 differs from the supported Rev 19148 image; a filename or displayed revision is insufficient.

Running the original OS in the model additionally requires an initialized
original-system NAND input. The separate acceptance bundle includes the retained
stock model checkpoint identified in `firmware/inputs.lock.json`; it is not in
Git and is not required to compile or run host tests. The public model installer
does not reconstruct blank data volumes from SB files alone. See the explicit
input boundary in [Deployment](installation.md#build-a-local-model-image).

## EmuGII

Do not copy a complete emulator tree into this repository. `emulator/sources.lock.json` pins the EmuGII and QEMU commits, upstream overlay, upstream patches, Aspex patches and 54 relevant final source hashes.

```sh
poetry run python emulator/prepare.py --out build/emulator-source
poetry run python emulator/rebuild.py --source build/emulator-source/qemu \
  --build-dir build/emulator --jobs 4
```

The host additionally needs Git, `patch`, Ninja, Meson and the QEMU prerequisites for GLib, pixman and device trees. QEMU's pinned Meson wrap files specify optional fallback subprojects. For an offline build, `prepare.py` accepts local upstream Git object repositories, but archives the pinned commit rather than copying a working tree.

Use `--verify-only` with `rebuild.py` to verify a prepared source tree. A successful build emits `build-receipt.json`, which binds the binary to the source lock and configure flags. This local receipt is provenance, not a signature or proof of dynamic model correctness.

## Formatting and CI

```sh
poetry run poe format
poetry run poe cpp-format
poetry run poe check
```

Ruff checks and formats Python; mypy checks it in strict mode. Clang checks the
real ARM freestanding compilation parameters without replacing GCC. The
[code quality guide](development/code-quality.md) describes every Poe task,
the generated compilation database and the analysis boundaries. The Makefile's
`format`, `check-format`, `test` and `test-catalog` targets remain available
inside `poetry run`.

The GitHub workflow uses read-only repository permissions. Its Python 3.12 and
3.14 matrix runs lint, formatting, strict typing and unittest with the lock file.
A separate Linux job runs C formatting, the independent ARM build, Clang analysis
and Catalog/Bootstrap regressions without proprietary firmware. A Windows x64
job builds and smoke-tests the PC Manager without an ARM toolchain. It retains
only the final Windows ZIP and checksum for one day. The separate
[release workflow](development/releasing.md) builds a tagged or manually selected source commit,
checks Linux/Windows Manager and platform packages, then publishes the final
ZIPs with combined checksums. Repository write access is confined to that
workflow's publishing job.
