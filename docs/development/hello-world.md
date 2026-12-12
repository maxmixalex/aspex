# Your first native Aspex application

Build an independent ARM executable, copy its AXF into the Aspex FAT volume and
run it from the resident Shell. Bootstrap, Runtime and HP firmware are not linked
into the application. The complete maintained example is
[`apps/src/hello.c`](../../apps/src/hello.c).

The current execution profile targets the maintained Rev 19148 ARM model.
[Compatibility](../user/compatibility.md) distinguishes build tests, original-OS
model acceptance and physical deployment.

## Prepare a project

Follow the [SDK quickstart](../../sdk/README.md#start-here) for the
locked Linux toolchain and host requirements. In a checkout, use `poetry sync`;
in an extracted `Aspex-<version>/SDK/` kit, use `poetry sync --only main`. The
focused kit includes this tutorial, every source and Python import needed by
the application builder. Full platform builds and repository tests use the
separate [Building](../building.md) guide.

```sh
poetry run python toolchain/install.py --download
export PATH="$PWD/toolchain/sysroot/usr/bin:$PATH"
mkdir -p build/hello-project
cp apps/src/hello.c build/hello-project/main.c
```

The copied source implements `int main(void)`. `aspex_api()` borrows this
invocation's service table. `managed_surface` borrows the calculator display;
never free it or retain it after return. Drawing uses public graphics services
and the SDK's small bitmap text font. F6 or ON returns from `main`; the SDK
performs C exit processing and the Runtime releases child-owned resources before
repainting the same Shell directory and selection.

`managed_redraw` is an end-of-application request to restore the managed UI.
It is not a screen-flush call to insert after every draw operation. Native code
shares the original address space; ordinary C memory and stack rules still apply.
The 3.1 development example optionally calls `aspex_display_present()` after
composing its frame. Older Runtimes return unavailable and retain their original
periodic refresh; the application does not substitute UI restoration. See the
[display contract](../../sdk/native-services.md#display-request-versus-ui-restoration).

## Describe the AXF

Save this as `build/hello-project/manifest.json`:

```json
{
  "abi": 65543,
  "min_core": 65543,
  "apps": [{
    "artifact": "my-hello-1.0.0",
    "source": "main.c",
    "name": "MY_HELLO",
    "display_name": "My Hello",
    "description": "My first independent ARM application.",
    "app_id": 1001,
    "app_version": 65536,
    "capabilities": 7970,
    "stack_bytes": 16384,
    "heap_bytes": 0,
    "entry_kind": "gui",
    "standard_c": true
  }]
}
```

Source paths are relative to the manifest, including manifests outside the
checkout. `65543` declares this example's API/core 1.7 minimum; optional 1.8
services are queried separately. `app_id` is the stable identity for private
files; use your own unused ID. `app_version` is the AXF's independent version,
not the Runtime version. Published bytes must not change under the same ID and
version. `entry_kind: "gui"` selects the graphical entry contract; it does not
create another stock Apps Catalog item. `standard_c: true` links the SDK adapter,
actual newlib and required GCC routines into this AXF.

The example's capability mask requests scoped memory/files/realloc plus keys,
direct graphics and managed graphics. Its 16 KiB stack is an example allocation,
not a platform-wide limit. Optional icons use the [PNG converter](icons.md).

## Build and run

```sh
poetry run python apps/build.py --manifest build/hello-project/manifest.json   --out build/hello-objects --dist dist/hello
poetry run python runtime/tools/axf.py verify dist/hello/my-hello-1.0.0.axf
```

Keep the AXF, build report and relevant library notices. The report records
compiler, source, linked-library and package hashes and `core_link_inputs: []`.
There is no `.axapp`, `.hpapp` or Program installer output.

On a compatible Aspex target, open **Aspex** or press **ALPHA + APPS**, select
**DISK → USB TRANSFER**, copy the AXF to `/Apps`, then safely eject the disk.
Select the file in Shell and press **RUN**. The file can also run from another
FAT directory. Moving or renaming it does not change its application ID or
private data directory. Exiting returns to Shell; exiting Shell returns to the
original OS.

## Add persistent files

`fopen("note.txt", "w")` writes the private leaf
`/Data/000003E9/note.txt` for app ID 1001. A shared document can use
`fopen("ASPEX:/Documents/note.txt", "w")`; a resource can be read from
`ASPEX:/Resources/`. Check open, read/write and close errors. Do not assume an
external resource exists just because the AXF was copied successfully.

See [file services](file-services.md), [AXF distribution](native-app-distribution.md)
and the [SDK contract](../../sdk/README.md). Build and host tests do not establish
original-OS execution, cold-boot persistence or physical-device support.
