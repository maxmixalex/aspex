# Aspex C and optional C++ SDK

[简体中文](README.zh-CN.md) · [C++17](cpp-profile.md) ·
[Native services](native-services.md) · [Explicit paged storage](paged-memory.md)

The SDK builds standalone ARM applications against the public API in
`services/include/aspex.h`. A program can either implement `axf_app_entry`
directly or use **standard C `int main(void)` with newlib**. Standard C applications
link the required newlib and GCC runtime routines into their own executable.
The target is ARM926EJ-S, little-endian ARM EABI5, software floating point.

## Start here

Use the standalone `aspex-sdk-<version>.zip`, the platform package's `SDK/` directory,
or the repository. From the extracted SDK root, install the locked Python inputs
and pinned ARM GCC/newlib, then build the ordinary C examples:

```sh
poetry sync --only main
poetry run python toolchain/install.py --download
export PATH="$PWD/toolchain/sysroot/usr/bin:$PATH"
poetry run python apps/build.py --out build/my-apps --dist dist/my-apps
poetry run python runtime/tools/axf.py verify dist/my-apps/hello-world-3.0.0.axf
```

This needs Python 3.12+, Poetry 2.x and the supported Linux x86-64 host with
glibc 2.38+. To reuse an installed toolchain, pass
`--toolchain-prefix /path/to/arm-none-eabi-`; C++ additionally accepts a verified
`--cpp-dir /path/to/cpp-sysroot`. Neither requires copying the dependencies into
each SDK extraction. Ordinary C builds do not require the optional C++ inputs.

| Application task | Guide |
|---|---|
| Write C with `main` or the direct ABI | The example and C-library contract below |
| Add containers and RAII | [Optional synchronous C++17](cpp-profile.md) |
| Discover text, batch graphics and display requests | [Versioned native services](native-services.md) |
| Convert Unicode or draw images, math and LCD controls | [Application-side static libraries](optional-libraries.md) |
| Edit natural mathematics, preserve unfinished drafts and reuse exact source | [Natural mathematics](natural-math.md), [independent example](examples/natural-math/README.md) |
| Process larger data with a bounded cache | [Explicit paged storage](paged-memory.md), [Memory Benchmark](examples/memory-benchmark/README.md) |
| Explicitly load and retire executable phases | [Synchronous overlays](overlays.md) |
| Plan a large application's data cache, code phases and peak memory | [Bounded large applications](large-applications.md), with extraction-safe checks and examples |
| Read current original variables and lists | [Copied original objects](../docs/development/original-objects.md), [probe source](examples/original-objects/main.c) |
| Experiment with exit-only text exchange to an empty original Home input | [Optional paired-build contract](../docs/development/original-home-input.md), [independent example](examples/home-input/README.md) |
| Experiment with owned computation tasks | [Original task lifecycle](../docs/development/original-threads.md), [probe source](examples/threads/main.c) |
| Coordinate computation workers with queues, signals and periodic events | [Optional synchronization](synchronization.md), [background tasks example](examples/sync-progress/README.md) |
| Use typed C++ views with original computation workers | [C++ background tasks](examples/cpp-sync/README.md), with explicit join and retained ownership |
| Run C numeric jobs with isolated errno and bounded task arenas | [Explicit newlib worker profile](newlib-workers.md), [complete example](examples/c-workers/README.md) |
| Observe configured clocks and raw counters | [Read-only hardware contract](../services/HARDWARE.md), [hardware example](examples/hardware/README.md) |
| Interpret timing and drawing measurements | [Benchmark counter and ARM instruction evidence](../docs/development/performance-evidence-3.1.md) |

The [Hello World tutorial](../docs/development/hello-world.md) builds a standalone
graphical C application, produces an independent AXF, copies it into the Aspex
FAT volume and runs it from the resident Shell. A [Simplified Chinese edition](../docs/zh-CN/hello-world.md)
is also available. Continue below for the full service and C-library contract.

The [optional application libraries](optional-libraries.md) provide bounded
Unicode conversion, software images and mathematical layout without increasing
Runtime residency. Their [standalone example](examples/optional-libraries/README.md)
is built from its own manifest and remains compatible with ABI 1.7.

The [optional native-service development contract](native-services.md) documents
append-only ABI 1.8 discovery, original text and managed batch graphics. Providers
remain experimental and are disabled in the default Runtime build.
Exact original-OS observations are linked below; they do not enable providers
in another build. Older application prefixes are preserved.

The 3.1 development API appends service discovery at ABI 1.8, preserving the
ABI 1.7 storage-capacity and file-metadata prefixes. Standard C applications
use ordinary FAT files for private data and shared resources. Tally demonstrates
private data under a stable application ID and a public Documents file. [PNG icons](../docs/development/icons.md)
are converted by the package builder into the existing monochrome metadata.

Validate the API prefix for the ABI declared by the application: use
`AX_API_V1_4_BYTES` (112), `AX_API_V1_5_BYTES` (116), or `AX_API_V1_6_BYTES` (132),
together with the corresponding version, capability and function-pointer
checks. Rebuilding an ABI 1.4 or 1.5 application with newer headers must not
change that check to the latest `sizeof(struct ax_api)`: doing so would raise
its actual Runtime requirement while leaving the manifest's minimum unchanged.
Optional later services need a separate prefix and capability check before
reading their appended fields.

The opt-in [synchronous C++17 profile](cpp-profile.md) adds application-local
containers, RAII and allocation without adding a resident C++ runtime. It has
explicit terminal-allocation, exception, RTTI and threading boundaries.

## Standard main

A minimal application is:

```c
#include <stdio.h>
#include "aspex_sdk.h"

int main(void)
{
    FILE *file = fopen("note.txt", "w");
    if (!file) return 1;
    if (fputs("Saved by an independent native application.\n", file) == EOF) {
        fclose(file);
        return 2;
    }
    return fclose(file) ? 3 : 0;
}
```

Add a manifest row with `standard_c: true` and `entry_kind: "gui"`. The SDK
supplies `axf_app_entry`, initializes newlib's C init arrays, calls main, executes
normal C exit processing, flushes streams and closes any remaining descriptors
before returning to Aspex. The complete example is
[`apps/src/standard_c.c`](../apps/src/standard_c.c). It sorts an allocated array,
formats text and checks private text I/O. Version 3.0.0 also exercises update,
append, random access and zero-filled gaps in private and public FAT files, keeps
separate run counters, and verifies allocation-failure recovery. Its display
reports each result; **F1** repeats the checks and **F6** exits through C `exit`.
For its external-resource row, copy [`apps/resources/sdk.txt`](../apps/resources/sdk.txt)
unchanged to `ASPEX:/Resources/` through USB. The example discovers and reads that file
through public directory and stdio APIs. Generate the larger shared resource with
`python apps/generate_resources.py --output build/resources/sdk-large.dat` and
copy it to `/Resources/sdk-large.dat`. It is 1 MiB + 513 bytes, verified one
512-byte chunk at a time before seeking across storage and EOF boundaries.
The example uses bounded stdio buffering and closes both resources before
returning. The platform package already includes both ordinary resource files.
See the
[example instructions](../apps/README.md#examples) for exact contents and results.

The newlib adapter accepts binary stdio modes such as `rb` and `w+b` in private
and public FAT files. It removes newlib's `O_BINARY` flag before
validating and mapping the remaining open flags; unsupported flags still fail.
Standard C 3.0.0 accepts FAT-preserved ASCII case variants of `sdk.txt` while
checking the resource's exact contents and length.

Example manifest:

```json
{
  "abi": 65540,
  "min_core": 65540,
  "apps": [{
    "artifact": "my-note-1.0.0",
    "source": "main.c",
    "name": "MY_NOTE",
    "display_name": "My Note",
    "description": "A private text note example.",
    "app_id": 1001,
    "app_version": 65536,
    "capabilities": 6912,
    "stack_bytes": 16384,
    "heap_bytes": 0,
    "entry_kind": "gui",
    "standard_c": true
  }]
}
```

Choose an unused stable application ID for a new app. `6912` requests scoped
memory, files, named files and realloc. Add graphics/time/key capability bits
when those APIs are used. The stack size is the application's requirement; it
must be chosen for the program's call depth and library functions. It is not a
Runtime-imposed maximum. Source paths are relative to this manifest.

```sh
poetry run python apps/build.py --manifest /path/to/my-app/manifest.json \
  --out build/my-app --dist dist/my-app
```

See [`apps/README.md`](../apps/README.md) for toolchain setup and metadata.
Copy the resulting `.axf` to `ASPEX:/Apps/` through USB, safely eject the volume,
open the single original **Aspex** entry, select the file and press **RUN**.
The Runtime loads that file directly and returns to the same Shell directory
and selection after `main` exits. Moving or renaming the AXF does not move its
private data: the stable application ID selects its data directory.

## Public services from C

`aspex_api()` returns the invocation's borrowed API table. Use its graphics,
key and time functions directly, or its additional file/memory interfaces when
needed. It becomes invalid when the application returns. The C library and UI
remain foreground operations. The separately enabled original-task service
allows computation workers only inside this invocation; callbacks and code
owners remain live until their tasks have joined. Its restricted worker table
does not provide a thread-local C library or callbacks after invocation cleanup.

Apps written directly against the ABI should negotiate capabilities and use
`api->firmware_revision` when they depend only on the public contract:

```c
ax_status status = api->negotiate(1, 4, api->firmware_revision,
    AX_CAP_MEMORY | AX_CAP_NAMED_FILES);
```

The Runtime itself verifies its firmware binding. This example does not make
an unported stock-service implementation compatible with another revision.

## C library and filesystem contract

The SDK uses the toolchain's **actual newlib libc archive** for string/memory
functions, parsing, sorting, formatting and stdio. It supplies allocation and
system-call adapters through the versioned API. It does not use semihosting or
host operating-system file descriptors.

| Interface | Behavior |
|---|---|
| `malloc`, `calloc`, `realloc`, `free` | Original OS heap through invocation-scoped API ownership; allocation failure sets `ENOMEM` |
| `aligned_alloc`, `memalign`, `posix_memalign` | Checked alignment/size, owned raw allocation with internal alignment metadata; no static arena |
| `fopen`, `fread`, `fwrite`, `fgets`, `fputs`, `fprintf`, `fflush`, `fclose` | Newlib buffered I/O over the explicitly selected file namespace |
| Read mode `r`/`rb` | Open an existing file |
| Write mode `w`/`wb` | Replace or create a file |
| `r+`, `w+`, `a`, `a+` and binary equivalents | Available with ABI 1.6 and `AX_CAP_FILE_SEEK`; older Runtimes reject unsupported modes before opening a file |
| Exclusive creation | Supported for `ASPEX:/` and absolute FAT paths; private-file opens reject `O_EXCL` with `ENOTSUP` |
| `fseek`, `ftell`, `lseek`, `fstat` | Actual position and size with ABI 1.6; legacy sequential services report `ESPIPE` for seek |
| `mkdir`, `rename`, `remove` / `unlink`, `stat` | Absolute FAT paths; a rename to a private leaf is rejected |
| `aspex_opendir`, `aspex_readdir`, `aspex_closedir` | Invocation-owned iteration over FAT directories |
| `snprintf`, `sprintf`, string functions, `qsort`, numeric conversions | Supplied by linked newlib; normal C buffer-size rules apply |
| `exit`, `atexit`, normal main return | C exit processing followed by synchronous return through the SDK entry |
| Standard input | No terminal input descriptor; use the key API |
| `stdout` / `stderr` | Optional application-defined output sink; otherwise writes fail with `ENOSYS` |
| Wall-clock POSIX time, processes and hard links | No matching OS service is claimed; adapters report unsupported operations |

`aspex_set_output(callback)` installs an application-owned text sink for stdout
and stderr. It can render text using the graphics API or copy it to another
owned destination. The callback must report the accepted byte count. The SDK
does not silently claim that text appeared on a display when no sink is set.

An unprefixed filename is a UTF-8 **leaf** in `/Data/<application-id>/`, where
the ID is eight uppercase hexadecimal digits. For app ID 8, `tally.dat` resolves
to `/Data/00000008/tally.dat`. Updates, AXF moves and AXF renames retain this path.
Directory separators and traversal are rejected in private leaves.

`ASPEX:/Documents/note.txt`, `aspex:/Documents/note.txt` and
`/Documents/note.txt` name the same shared FAT file. These paths support normal
stdio, stat, directory iteration, exclusive creation, rename and deletion.
`workspace:name` remains a compatibility alias for private application data;
`exchange:/path` remains a compatibility alias for an absolute FAT path.
Neither introduces an additional storage volume. See the
[file service contract](../docs/development/file-services.md) for ownership and
host/device access rules. Unclassified storage failures report `EIO`.

Since Runtime 2.0.3, closing a writable file requests the original storage
barrier after the underlying file close. `fclose` reports a failed close/barrier
as an I/O error; ordinary exit also closes remaining descriptors. `fflush`
drains newlib's stream buffer through the write service, but it does not by
itself close the file or promise a media commit. A read-only close does not
invoke the storage barrier. ABI 1.6 appends services to the published prefixes;
it does not change the layout or meaning of the ABI 1.4 fields.

C allocation functions include their own alignment metadata. Pair C allocations
with `free`/`realloc`; pair raw API allocations with `mem_free`/`mem_realloc`.
Do not exchange pointers between those allocator families. Every underlying
allocation still belongs to the Runtime's scope and is reclaimed on return.
C library state is initialized for each freshly loaded application image.

## Supported execution model

This is a synchronous C application environment. It does not provide a complete
POSIX host, threads, signals or C++ exception unwinding. The separately opted-in
[C++17 profile](cpp-profile.md) uses this same terminal C adapter with its explicit
limitations. The C linker
script retains init/fini arrays as relocated function pointers and discards
ARM exception-unwind tables. Newlib's ARM `setjmp`/`longjmp` supplies the C exit
return path; it preserves ordinary ARM registers without an exception unwinder.
An accidental EHABI personality call explicitly reports failure.

The default application packer rejects Thumb code, unresolved imports, unknown allocated
sections and unsupported relocation kinds. C library use does not bypass that
validation. The linker explicitly selects absolute `R_ARM_TARGET1`; the packer
also verifies each such value equals its resolved internal symbol. A library
requiring another ABI must be adapted or rebuilt, not accepted by weakening the
package checks.

There are no fixed 16-allocation, four-file or 64 KiB application quotas. Actual
heap space includes resource tracker nodes, C alignment metadata, stdio buffers,
Runtime/application images and the original OS's own allocations. Allocation and
I/O errors must be handled. Private-stack guards and return checks detect some
calling-convention errors; native code still shares the original address space.

## Toolchain inputs and licenses

`toolchain/packages.json` pins GCC, binutils, newlib headers and the target
`libnewlib-arm-none-eabi` library package. `toolchain/install.py` verifies the
package hashes before extraction and bounds dpkg's decompression to one thread.
The build can also use another compatible installed toolchain through its
explicit command-line options; matching output hashes are a separate check.

The application build report records the actual libc/libgcc archive hashes and
the archive members selected by the link. The ELF map contains the detailed
section contribution. [`licenses/README.md`](licenses/README.md) identifies the
complete newlib notices, GPLv3 and GCC Runtime Library Exception supplied with
this SDK. Retain the relevant notices with distributed linked applications.

## Checks and execution evidence

The following complete adapter/loader checks require the **full repository**
and development dependencies (`poetry sync`). They are not commands supplied by
the focused standalone SDK. Its bundled optional-example ARM checker also needs
the development dependencies, including Unicorn; its build alone needs only the
main Python dependencies and toolchain.

```sh
poetry run python sdk/check.py --out build/sdk-checks
poetry run python runtime/build.py --apps dist/apps --out build/loader-checks
```

The first command checks scoped resource failure paths and the C adapters with
ASan/UBSan on the host, then executes the pinned ARM newlib stdio contracts in
an ARM fixture. Its tiny host `reent.h` fixture is used only for host adapter
contracts; target builds always use actual newlib headers and archives. The
second validates application loading and file transactions with an aborting
ARM-entry stub and requires application test fixtures from
`apps/build.py --include-test-fixtures`. Neither command claims original-OS
execution.

Separate integration acceptance must copy an ordinary AXF through USB, enter
the built-in Shell through the original Aspex entry, run the file, observe the
native return and confirm the same Shell directory and selection. Standard C
3.0.0 returns zero when all displayed checks pass. The suite also verifies
private/public persistence across cold boots and application file renames;
build success alone does not establish those results.

Exact original-OS model records are available for the
[SDK math/Unicode/batch-graphics example](../docs/media/3.1-sdk/README.md),
[explicit paging workloads](../docs/media/3.1-diagnostics/README.md#memory-benchmark),
[paging cleanup after cold start](../docs/acceptance/paged-memory-cold-3.1.md),
[128 KiB CSV analysis with code overlays and corrected natural UI](../docs/development/sdk-original-model-3.1.md), and
[9-page C++ sample on Runtime 0x30106](../docs/acceptance/cpp-30106.md).
These records identify the binaries and limits; they do not establish physical
hardware acceptance, repair the separate 17-page pressure failure, or execute the
larger CAS companion. The SDK math library only lays out/edits text. Optional
development providers separately expose owned computation tasks and copied
original-object reads; they do not inherit the historical text/graphics
acceptance. Optional hardware observations expose raw RTC counters without a
calendar epoch; battery measurement and clock-control providers remain unavailable.
Match acceptance to the recorded Runtime and application binaries before deployment.
