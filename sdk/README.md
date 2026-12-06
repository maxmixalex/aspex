# Aspex C SDK

The SDK builds standalone ARM applications against the public API in
`services/include/aspex.h`. A program can either implement `axf_app_entry`
directly or use **standard C `int main(void)` with newlib**. The latter links
newlib and the GCC runtime into the application, not into the Aspex Runtime.
The target is ARM926EJ-S, little-endian ARM EABI5, software floating point.

## Start here

The [Hello World tutorial](../docs/development/hello-world.md) builds a standalone
graphical C application, packages it as AXF, installs it through the original
Program flow and launches it from Apps. A [Simplified Chinese edition](../docs/zh-CN/hello-world.md)
is also available. Continue below for the full service and C-library contract.

ABI 1.5 adds [workspace files](../docs/development/workspace-storage.md) alongside
the existing app-shared named files. The graphical Tally example demonstrates
both scopes and original App SAVE behavior without changing the ABI 1.4 prefix.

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
formats text, writes and reopens a private file, checks its content, then calls
`exit(21)`.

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

See [`apps/README.md`](../apps/README.md) for toolchain setup, metadata and the
sequential carrier installation workflow. The explicit USB stream mode uses
ordinary front-panel Program execution and checks actual management returns;
it keeps only one small carrier resident. F7 invokes the original parser, while
the Program editor's CHECK command remains available to diagnose source errors.
After installation, launch a GUI application from the original Apps Catalog.

## Public services from C

`aspex_api()` returns the invocation's borrowed API table. Use its graphics,
key and time functions directly, or its additional file/memory interfaces when
needed. It becomes invalid when the application returns. There is no background
thread, retained callback or asynchronous application lifetime in this ABI.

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
| `fopen`, `fread`, `fwrite`, `fgets`, `fputs`, `fprintf`, `fflush`, `fclose` | Newlib buffered I/O over private named-file services |
| Read mode `r`/`rb` | Existing private file, sequential reads |
| Write mode `w`/`wb` | Replace/create private file, sequential writes |
| Append, read/write update or exclusive-create modes | Rejected with `ENOTSUP`; the stock adapter verifies only read-existing and create-or-truncate writes. Unsupported flags are rejected before any file is opened |
| `fseek`/`lseek` | Underlying seek reports `ESPIPE`; do not depend on random-access file semantics |
| `snprintf`, `sprintf`, string functions, `qsort`, numeric conversions | Supplied by linked newlib; normal C buffer-size rules apply |
| `exit`, `atexit`, normal main return | C exit processing followed by synchronous return through the SDK entry |
| Standard input | No terminal input descriptor; use the key API |
| `stdout` / `stderr` | Optional application-defined output sink; otherwise writes fail with `ENOSYS` |
| Wall-clock time, processes, links, unlink, path stat | No matching OS service is claimed; adapters report unsupported operations |

`aspex_set_output(callback)` installs an application-owned text sink for stdout
and stderr. It can render text using the graphics API or copy it to another
owned destination. The callback must report the accepted byte count. The SDK
does not silently claim that text appeared on a display when no sink is set.

A filename is a UTF-8 **leaf** inside the application's private namespace.
Paths and traversal are rejected. The names are prefixed with the stable app ID
and converted to the original filesystem's UTF-16 representation. A package
update preserves this namespace; package removal preserves its data. Stock open
errors that do not have a verified public classification are reported as `EIO`,
not guessed to be `ENOENT` or another POSIX condition.

Since Runtime 2.0.3, closing a writable file requests the original storage
barrier after the underlying file close. `fclose` reports a failed close/barrier
as an I/O error; ordinary exit also closes remaining descriptors. `fflush`
drains newlib's stream buffer through the write service, but it does not by
itself close the file or promise a media commit. A read-only close does not
invoke the storage barrier. The public service-table ABI remains 1.4.

C allocation functions include their own alignment metadata. Pair C allocations
with `free`/`realloc`; pair raw API allocations with `mem_free`/`mem_realloc`.
Do not exchange pointers between those allocator families. Every underlying
allocation still belongs to the Runtime's scope and is reclaimed on return.
C library state is initialized for each freshly loaded application image.

## Supported execution model

This is a synchronous C application environment. It does not provide a complete
POSIX host, C++ runtime, threads, signals or C++ exception unwinding. The C linker
script retains init/fini arrays as relocated function pointers and discards
ARM exception-unwind tables. Newlib's ARM `setjmp`/`longjmp` supplies the C exit
return path; it preserves ordinary ARM registers without an exception unwinder.
An accidental EHABI personality call explicitly reports failure.

The ELF packer still rejects Thumb code, unresolved imports, unknown allocated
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

```sh
poetry run python sdk/check.py --out build/sdk-checks
poetry run python runtime/build.py --apps dist/apps --out build/loader-checks
```

The first command checks scoped resource failure paths and the C adapters with
ASan/UBSan on the host. Its tiny host `reent.h` fixture is used only for adapter
contracts; target builds always use actual newlib headers and archives. The
second validates application loading and file transactions with an aborting
ARM-entry stub. Neither command claims original-OS execution.

The separate integration acceptance must import/check the ordinary installer,
install the AXF, launch it through the original Apps UI, observe the native
return and verify the original UI still works. The standard-C example's expected
native result is 21; build success alone is not recorded as that acceptance.
