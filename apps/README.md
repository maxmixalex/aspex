# Independent ARM applications

An Aspex application is an ordinary `.axf` executable on the Aspex FAT
volume. The built-in Runtime Shell browses and executes these files directly.
The single **Aspex** entry in the original Apps Catalog opens that Shell;
applications do not each create an original App entry. The Runtime remains
resident while an application runs, disposes its resource scope on return,
and redraws the Shell with its directory and selection retained.

Applications compile independently of the Runtime, Bootstrap and original
firmware. They can implement `axf_app_entry` directly or use standard C
`int main(void)` with the SDK's pinned newlib port. See
[`sdk/README.md`](../sdk/README.md) for the C library and filesystem contract,
and [`runtime/FORMAT.md`](../runtime/FORMAT.md) for executable metadata.

## Build

Install the pinned toolchain and the locked Python dependencies, then run.
In an extracted SDK, use `poetry sync --only main` for application builds;
the complete repository's development checks need `poetry sync`:

```sh
poetry sync
poetry run python toolchain/install.py --download
export PATH="$PWD/toolchain/sysroot/usr/bin:$PATH"
poetry run python apps/build.py --out build/apps --dist dist/apps
```

The normal build produces six independent AXFs, their ELF files and a manifest
with compiler, source, archive and image hashes. It produces no `.axapp`,
`.hpapp` or Program installers. The Shell is built into the Runtime and is
not an additional AXF application.

`apps/build.py` accepts `--toolchain-prefix /path/to/arm-none-eabi-`,
`--newlib-dir /path/containing/libc.a`, and `--newlib-include /path/to/headers`.
A custom manifest's source paths are relative to that manifest. Its report
records `core_link_inputs: []` for every application.

A manifest contains top-level `abi`, `min_core`, and `apps`. Each application
has `artifact`, `source` (or `sources`), `name`, `app_id`, `app_version`,
`capabilities`, `stack_bytes` and `heap_bytes: 0`. Presentation fields include
`display_name`, `description`, `entry_kind: "gui"`, and an optional monochrome
or PNG [icon](../docs/development/icons.md). The Shell reads these fields from
the actual selected file. Set `standard_c: true` for `int main(void)`.

The application ID is the persistent identity. Private names resolve under
`/Data/<eight-digit-hex-ID>/`; moving, renaming or replacing an AXF does not
change this directory. Two copies with the same ID intentionally share data.
Choose a new stable ID for a genuinely separate application.

## Examples

| AXF | ID | Behavior |
|---|---:|---|
| `graphpad-3.0.0.axf` | 5 | Persistent pixel sketch, draw/erase, undo and verified two-bank saves |
| `standard-c-3.0.0.axf` | 6 | Newlib allocation, sorting, random access, private/public run counters and external resource reads |
| `hello-world-3.0.0.axf` | 7 | Small graphical standard C application; F6 or ON returns to Shell |
| `tally-3.0.0.axf` | 8 | Independent private and public counters; F1/F2 add, F5 saves, F6 returns to Shell |
| `system-information-0.1.0.axf` | 1096305731 | API, firmware and separate logical-volume readings; unknown hardware values remain unavailable |
| `bounded-benchmark-0.1.0.axf` | 1096305732 | Eight bounded workloads started explicitly by the user; raw timer units, cancellation and exact work counts |

GraphPad uses the original arrow keys and its six displayed softkeys. Its
private page files remain under `/Data/00000005/` across launches and AXF
moves. The current page is saved only when the user presses SAVE.
On a Runtime offering the original-object service, **1** imports the current
original L1 as a sampled sketch plot. The source list is read-only; a lazy or
unavailable list leaves the page intact. [GraphPad controls](../docs/graphpad.md)
describe scaling, sampling and status messages.

Standard C verifies `w+`, `r+`, `a+`, seeks, append behavior and zero-filled
gaps. Its private files are under `/Data/00000006/`; its public files are
`/Documents/stdio-seek.txt` and `/Documents/stdio-runs.dat`. It deliberately
requests an unavailable allocation, checks that failed realloc preserves the
original object, then continues with ordinary I/O. The C exit status is a
bitmask, zero when every check passes. F1 repeats the tests and F6 or ON
returns through standard C `exit`.

This example draws its unsigned counters directly and writes the fixed result
text only after checking the sorted sum. It does not need a general formatter.
With the pinned ARM toolchain and full newlib, removing its two integer-only
`snprintf` calls reduces the image from 54,560 to 25,616 bytes: the prior calls
pulled in `svfprintf`, `dtoa`, floating-point helpers and their dependencies.
The declared 16,384-byte stack and all allocation, file and resource workloads
are retained. The SDK still provides normal `snprintf`; no reduced C-library
profile or alternative allocator is selected. The example's resulting loader
request is 42,943 bytes including alignment overhead (eleven 4 KiB pages),
before allocations made while it runs. This is a build-size calculation, not a
guarantee of available original-OS memory.

Copy [`resources/sdk.txt`](resources/sdk.txt) unchanged to
`ASPEX:/Resources/sdk.txt`. Its exact content is 35 bytes, including one LF:

```text
Aspex standard C external resource
```

Its SHA-256 is
`d9df2a7801cba1b153780b322105dbcaef4f9a60a76d059bfe90aaf007acab0b`.
Standard C enumerates `/Resources`, then opens this external file with normal
stdio. Its case-insensitive filename check respects FAT's preserved spelling;
content and length must still match exactly. A missing resource displays an
incomplete resource check without preventing private/public file checks.

The second resource is `ASPEX:/Resources/sdk-large.dat`, an ordinary file of
1,049,089 bytes (1 MiB + 513). The platform package includes it; the standalone
SDK includes its dependency-free generator:

```sh
python apps/generate_resources.py --output build/resources/sdk-large.dat
```

The generator refuses to replace existing files. Copy its output unchanged to
`/Resources/sdk-large.dat`. Byte `i` is
`((i * 37) ^ (i >> 8) ^ (i >> 16) ^ 0xA5) & 0xFF`, and the complete SHA-256 is
`f343f951c6654e63833de5db7e77ac266fa721ed4477f76437f5611c08759050`.
Standard C checks the exact length and every byte with a 512-byte chunk buffer
and a 512-byte stdio buffer. It then uses `SEEK_SET`, `SEEK_CUR` and `SEEK_END`
around offsets 511, 4095, 65535, 1048575 and EOF, including clearing EOF by
seeking. It closes the file on success or failure. `1 MIB RESOURCE PASS` confirms
this check; a missing, altered or unreadable file sets result bit 32. No resource
is embedded into or loaded wholesale with the AXF.

Tally's private counter is `/Data/00000008/tally.dat`. Its public counter is
`/Documents/tally.dat`, visible and manageable from the Shell. These are two
independent files. F5 reports a partial failure rather than claiming an atomic
transaction covering both counters.

## Copy and run

Open Aspex, select **DISK → USB TRANSFER**, and copy the desired AXFs to `Apps`
and both `sdk.txt` and `sdk-large.dat` to `Resources`. Safely eject the volume
before leaving USB mode.
Select an AXF in the Shell and press **RUN** or ENTER. Files in other
directories run the same way. The Runtime validates the selected file before
executing it; copying a file does not execute code.

Replace or rename AXFs using normal file operations. Private data remains
identified by the app ID. Runtime updates are separate `.axrt` files: select
one in the Shell, review it and confirm **UPDATE**. The verified inactive-bank
commit takes effect after exiting and reopening Aspex.

## Development checks

These commands and test fixtures require the complete repository and its
development dependencies. They are not bundled SDK entry points. The AXF
`verify` and `pack` commands below are included in the standalone kit.

```sh
poetry run python sdk/check.py --out build/sdk-checks
poetry run python apps/tests/check_standard_c.py \
  --axf dist/apps/standard-c-3.0.0.axf --out build/standard-c-arm.json
poetry run python -m unittest tests.test_shell -v
poetry run python runtime/tools/axf.py verify dist/apps/graphpad-3.0.0.axf
```

The SDK checks include host ASan/UBSan tests against real FatFs, a streamed
1 MiB external resource, and actual ARM newlib execution for 13 stdio modes
across all supported path spellings. Shell tests cover paging without a
directory-entry cap, file operations, failure cleanup, keyboard editing,
application return, update confirmation and disk ownership transitions.
These checks do not substitute for original-OS emulator and physical-device
execution evidence.

The packaged Standard C ARM check runs two fresh invocations with one F1 repeat
each. It verifies the complete 1 MiB + 513 byte resource, allocation-failure
recovery, exact private/public file contents, persistent counts and drawn PASS
text. `--first-count 4294967292` also reaches the maximum unsigned counter value
without shortening the workload. Its API fixtures report stack bytes written
and heap requests explicitly; they do not emulate the original page pools or
prove a worst-case stack bound. Original-OS scope cleanup remains responsible
for newlib allocations retained after its standard exit path.

The old numeric, graphics and ownership fixtures are marked `test_only` in
the manifest. Build them explicitly when running the legacy loader contracts:

```sh
poetry run python apps/build.py --include-test-fixtures \
  --out build/apps-tests --dist dist/apps-tests
poetry run python runtime/build.py --apps dist/apps-tests --out build/loader-checks
```

These fixtures preserve old ABI regression coverage; they are excluded from
normal application distributions.

## Independent metadata update

`graphpad-update.json` retains app ID 5, changes the presentation to GraphPad
Studio and declares version 3.0.1. Package the independently built ELF:

```sh
poetry run python runtime/tools/axf.py pack \
  build/apps/graphpad-3.0.0.elf dist/apps/graphpad-3.0.1.axf \
  apps/graphpad-update.json
poetry run python runtime/tools/axf.py verify dist/apps/graphpad-3.0.1.axf
```

Copy the new AXF as a normal FAT file. The Shell reads its new metadata, and
the same stable app ID continues using the saved GraphPad page. No Runtime,
Bootstrap or original firmware rebuild is required.
