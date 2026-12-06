# Your first native graphical application

This tutorial builds an independent C application, packages it as AXF, installs
it in the original operating system and launches it from Apps. It uses the same
SDK and builder as GraphPad. The complete maintained example is
[`apps/src/hello.c`](../../apps/src/hello.c).

The execution target is the supported Rev 19148 emulator. A physical calculator
still needs the separate hardware acceptance described in the
[user compatibility guide](../user/compatibility.md).

## 1. Prepare the developer environment

Follow [Building](../building.md), including the Linux host prerequisites,
Poetry 2.x and the pinned ARM GCC/newlib extraction. From the repository root:

```sh
poetry sync
poetry run python toolchain/install.py --download
export PATH="$PWD/toolchain/sysroot/usr/bin:$PATH"
mkdir -p build/hello-project
```

If you downloaded `aspex-platform-2.2.5.zip`, extract the whole package and work
from `Aspex-2.2.5/SDK/` instead. Use `poetry sync --only main` in place of
`poetry sync`; the remaining build commands in steps 1–4 are the same. This
focused SDK contains the application builder, headers and examples. It does
not contain the Manager, emulator tools or the full repository's test suite.
Its README links to this online tutorial; no local `docs/` directory is required.

The application does not link Bootstrap, Runtime or HP firmware. Its build only
needs the SDK, compiler and application source. Installing it later requires an
already prepared, compatible Aspex target.

## 2. Write the program

Save the following as `build/hello-project/main.c`. Alternatively, copy the
maintained example with `cp apps/src/hello.c build/hello-project/main.c`.

```c
#include "aspex_sdk.h"
#include "aspex_text.h"

/* This application is linked independently of Bootstrap and Runtime. */
int main(void) {
  const struct ax_api* api = aspex_api();
  void* surface = api->managed_surface(api->context);
  if (!surface)
    return 1;

  for (ax_i32 y = 0; y < 127; ++y)
    api->line(surface, 0, y, 255, y, 0);
  api->line(surface, 26, 34, 229, 34, 7);
  api->line(surface, 26, 88, 229, 88, 7);
  api->line(surface, 26, 34, 26, 88, 7);
  api->line(surface, 229, 34, 229, 88, 7);
  aspex_draw_text(api, surface, 95, 49, "HELLO WORLD", 7);
  aspex_draw_text(api, surface, 74, 66, "NATIVE C ON HP 39GII", 7);
  aspex_draw_text(api, surface, 80, 108, "F6 OR ON TO EXIT", 7);

  for (;;) {
    ax_u32 key = api->key_wait(100);
    if (key == AX_KEY_F6 || key == AX_KEY_ON_C)
      break;
  }
  return api->managed_redraw(api->context) == AX_OK ? 0 : 2;
}
```

`aspex_api()` borrows the service table for this invocation. `managed_surface`
borrows the original graphics surface; do not free it or keep it after `main`
returns. Drawing uses the public pixel/line services. `aspex_text.h` supplies a
small A–Z/0–9 bitmap font, including blank spacing for unsupported characters.
It does not imply a Unicode font or a system text console.

The key wait has a finite timeout. Internal events and timeouts are ignored;
F6 or ON/C exits. `managed_redraw` restores the original UI, so it belongs at the
end of this example rather than after every line of drawing. The SDK performs C
exit processing and the Runtime releases invocation-owned resources. Result 0
means normal exit; 1 means no surface; 2 means UI restoration failed.

## 3. Describe the package

Save this as `build/hello-project/manifest.json`:

```json
{
  "abi": 65540,
  "min_core": 65540,
  "apps": [
    {
      "artifact": "my-hello-1.0.0",
      "source": "main.c",
      "name": "MY_HELLO",
      "display_name": "My Hello",
      "description": "My first native graphical application.",
      "app_id": 1001,
      "app_version": 65536,
      "capabilities": 7970,
      "stack_bytes": 16384,
      "heap_bytes": 0,
      "entry_kind": "gui",
      "standard_c": true
    }
  ]
}
```

The source path is relative to the manifest. A different directory outside the
repository works too; the application does not need to be added to the platform
manifest or linked into firmware.

| Field | Why it matters |
| --- | --- |
| `app_id: 1001` | Stable identity for package updates and private files; choose your own unused ID for a distributed app |
| `app_version: 65536` | `0x00010000`, representing this example's first version; updates must increase it |
| `abi` / `min_core: 65540` | ABI 1.4; the example uses that compatible prefix on later 1.5 and 1.6 tables too |
| `entry_kind: "gui"` | Creates an original Apps entry; no PPL arguments are required |
| `standard_c: true` | Links the SDK's `main` adapter and actual newlib archive |
| `capabilities: 7970` | Standard C memory/files/realloc plus keys, direct graphics and managed graphics |
| `stack_bytes: 16384` | The example's stack allocation; tune it for your actual code and library use |
| `heap_bytes: 0` | No embedded workspace arena; dynamic allocation uses the original OS heap |

The existing bundled Hello World has ID 7. This tutorial deliberately uses a
separate ID and artifact name so your experiment does not overwrite that sample.
A display name is presentation metadata, not a unique identity. Add an optional
monochrome icon using [PNG conversion](icons.md) or the existing `data_hex`
metadata schema in [AXF format](../../runtime/FORMAT.md).

## 4. Compile and validate the independent AXF

```sh
poetry run python apps/build.py \
  --manifest build/hello-project/manifest.json \
  --out build/hello-objects --dist dist/hello
poetry run python runtime/tools/axf.py verify dist/hello/my-hello-1.0.0.axf
```

The products include `dist/hello/my-hello-1.0.0.axf`, a complete
`dist/hello/my-hello-1.0.0.axapp`, its ELF in
`build/hello-objects/`, and `build-report.json` with compiler, source, library and
package hashes. Check that the metadata contains your ID/name, GUI entry and
ABI, and that the build report contains `core_link_inputs: []`.

The packer validates ELF32 ARM EABI5, ARM926-compatible attributes, the entry
point, internal relocations and exact package sizes. A successful build is not
yet evidence that the app runs in the original OS.

## 5. Transfer one complete App

With Bootstrap ABI 1.2 and Runtime 2.2 already installed, open **Aspex Files**
from Apps, enter USB mode and copy `dist/hello/my-hello-1.0.0.axapp` into `Inbox`.
Safely eject the disk, inspect the package in Files and confirm installation.
The receiver does not need the AXF preinstalled. Continue directly to step 7
and choose **My Hello** in the original Apps Catalog. See the
[Files guide](../user/files.md) for controls and actual host acceptance.

Original SEND can carry the same complete object, with installation at first
START. The checked Connectivity Kit has no App-file import menu. To customize
the initial workspace, Note or linked Program, use
[the App packaging tool](native-app-distribution.md). An independent AXF can
also be copied and installed directly through Files.

### Optional compatibility installer

For an extracted SDK, download the separate Linux Manager package and open a
prepared emulator session using its standalone executable:

```sh
/path/to/AspexManager/AspexManager --model /path/to/session.json
```

Choose `dist/hello/my-hello-1.0.0.axf`, inspect its metadata, and select
**Install selected package**. Manager runs each bounded Program transfer,
verifies the original OS save and starts the saved calculator environment.
Continue to step 7 in that same panel. The application starts from the original
Apps Catalog; Manager handles installation. See the
[emulator guide](../user/emulator.md#open-a-prepared-session) for the required
session configuration.

The following source commands require the full repository checkout, which
includes `aspex_manager`. They prepare an installer without transferring it:

```sh
poetry run python -m aspex_manager inspect dist/hello/my-hello-1.0.0.axf
poetry run python -m aspex_manager prepare dist/hello/my-hello-1.0.0.axf \
  --out prepared/hello --name AXSETUP
```

This produces `prepared/hello/AXSETUP.stream.json` and numbered sources sharing
the `AXSETUP` export name. Run each part before replacing it with the next one;
do not batch-upload them. Preparation neither transfers nor executes them.
Physical native installation remains unavailable; the
[Windows guide](../user/windows.md) distinguishes probing and object backups
from native deployment.

For the explicit, observed emulator workflow, the existing sequential carrier
format is also available:

```sh
poetry run python apps/tools/make_installer.py dist/hello/my-hello-1.0.0.axf \
  --stream --name AXCHUNK --out prepared/hello-stream
```

This produces `prepared/hello-stream/my-hello-1.0.0.stream.json`. It describes
bounded same-name carriers, their checksums and the expected management results.
Do not upload all same-name sources before running them in sequence.

## 6. Advanced: install through the source observer

Skip this step if Files or Manager already installed the app. This alternative requires
the full repository checkout. First complete the
[model setup and Runtime installation](../installation.md).
The example below uses that guide's `build/platform/` and `build/emulator/`
outputs and a stopped state whose Bootstrap and Runtime match those receipts.
Replace `checkpoints/current/nand.bin.gz` with your latest compatible stopped
state; it is not a repository file.

```sh
poetry run python emulator/usb_import.py \
  --seed checkpoints/current/nand.bin.gz \
  --firmware build/platform/firmware/aspex-runtime-rev19148.sb \
  --build-dir build/platform/bootstrap \
  --runtime build/platform/runtime/aspex-runtime.axrt \
  --runtime-build build/platform/runtime-build \
  --binary build/emulator/qemu-system-arm \
  --binary-receipt build/emulator/build-receipt.json \
  --imports prepared/hello-stream/my-hello-1.0.0.stream.json \
  --execute-stream --usb-ui --out runs/hello-install
```

The runner transfers through the original USB receiver, verifies source, uses
the original Program Catalog and observes actual returns. Its report must show
completed installation and final storage sync without an error. A failed run
may still retain a diagnostic NAND checkpoint.

## 7. Launch, exit and check persistence

For a Manager installation, use the calculator panel already running in that
window. For the advanced observer workflow, open its saved state with the
following command after the importer has exited:

```sh
poetry run python emulator/ui.py \
  --binary build/emulator/qemu-system-arm \
  --candidate build/platform/firmware/aspex-runtime-rev19148.sb \
  --seed runs/hello-install/nand-checkpoint.bin.gz \
  --out runs/hello-use --port 8765
```

Open the printed local URL. Press **Apps**, select **My Hello**, and choose
**START**. Expect the framed HELLO WORLD screen. Press **F6** or **ON/C** and
confirm the original Home interface is usable. A successful run needs all of
those observations, not just an AXF checksum or a host test result.

In Manager, use **Power off** and then **Start emulator** to verify a new
process resumes the saved environment. For a direct panel, use normal
**Shift → ON/C** power-off before stopping the model, then reopen
`runs/hello-use/nand-working.bin` in a new session. Confirm the Apps entry
still launches. The Hello example does not write personal files; GraphPad and
the standard-C example cover that separate persistence contract.

## 8. Make a real update

Change the text, keep `app_id: 1001`, increase `app_version` to `65537`, and
change `artifact` to `my-hello-1.0.1`. Rebuild into a new output directory and
install the new AXF through the same flow. There is no new firmware build for
that application update. Installing the same version again is deliberately
rejected; do not edit a package checksum to bypass versioning.

For files, memory ownership, supported stdio modes and application lifetime,
continue with the [full C SDK reference](../../sdk/README.md). For validation,
use [the unified quality tasks](code-quality.md). Retain the relevant newlib
and libgcc notices when distributing a linked standard-C application.
