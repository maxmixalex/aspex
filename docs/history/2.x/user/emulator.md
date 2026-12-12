> Historical 2.x tooling guide. Its complete-App and Program installation steps do not apply to Aspex 3.0. Use the [current quick start](../../../user/quickstart.md) and [3.0 deployment guide](../../../installation.md); physical native support is not established by the old USB/object-backup results.

# Try Aspex in the emulator

The maintained EmuGII model runs the original Rev 19148 ARM operating system.
The Apps Catalog and calculator screen in this guide come from that running OS.
The browser panel sends normal key and mouse input; it is not a separate
implementation of the calculator interface.

Files and complete-App installation need Bootstrap ABI 1.2, Runtime 2.2.0 or
later and a matching current model/build receipt. Older 2.1 evaluation bundles
remain useful for their historical results, but need the documented platform
update before using these services. Follow the [quick start](../../../user/quickstart.md) for
current package selection; a development candidate is not an announced release.

## What the environment needs

An interactive session needs four things:

1. The maintained `qemu-system-arm` executable and any matching host libraries.
2. A local, validated Rev 19148 image containing the compatible Bootstrap.
3. An initialized NAND state, preferably one with Runtime, Files and GraphPad already
   installed for a first tour.
4. The Aspex panel tool and its locked Python dependencies, or a prepared bundle
   that supplies them.

Public Aspex source and release packages do not contain HP firmware or a NAND
image. The original `firmware.sb` and `updater.sb` also do not by themselves
replace an initialized NAND state. If you received a prepared private evaluation
environment, use its manifest and matching inputs. Otherwise follow
[Building](../../../building.md#original-firmware-inputs) and the
[Bootstrap installation reference](../../../installation.md#1-build-and-install-the-bootstrap).
Do not substitute an unrelated NAND dump or change a checksum to skip validation.

Use Ubuntu 24.04 x86-64 for the prepared Linux environment, including Ubuntu
24.04 under WSL2. The supplied model requires glibc 2.38 or newer and the system
libraries listed in the evaluation bundle's README. The native Windows Manager
handles original USB devices; run the emulator edition inside the supported
Linux environment.

## Open a prepared session

If you received the owner-specific evaluation bundle, extract the complete
`Aspex-Demo` folder and run this from that folder:

```sh
sh Start-Aspex.sh
```

The launcher uses the included Manager and `demo/session.json`. It needs no
separate Python installation or ARM compiler. Keep all accompanying files and
license notices together. This private environment contains separately supplied
HP inputs; it is not a public GitHub download.

For a separately configured environment, start the Linux Manager with your
actual configuration file:

```sh
./AspexManager --model /path/to/session.json
```

The source equivalent is
`poetry run python -m aspex_manager --model /path/to/session.json`.

In the browser window, choose **Start emulator** and wait for the original
calculator screen. Click **Apps**, select **GraphPad** and choose **START**.
The [quick start](../../../user/quickstart.md#draw-save-and-return-to-the-calculator) walks
through drawing, saving and exiting. If an application is absent, install its
package through Files, or use the fallback package panel below if Files is not
available. Opening the screen alone does not install it.

### Advanced: start the panel directly

From an Aspex checkout with `poetry sync` completed, use paths to your actual
model and separately held inputs. The example paths below are local names you
choose; they are not files included in the repository:

```sh
poetry run python emulator/ui.py \
  --binary /path/to/qemu-system-arm \
  --candidate /path/to/aspex-runtime-rev19148.sb \
  --seed /path/to/stopped-aspex-nand.bin.gz \
  --out runs/first-tour --port 8765
```

Add `--library-path /path/to/matching/libraries` if the model binary needs its
paired libraries. Choose a new `--out` directory. The tool copies the seed before
starting, so the supplied checkpoint remains unchanged.

Open the local URL printed in the terminal. Use the front-panel buttons or
supported keyboard shortcuts. Press **Apps**, select **GraphPad**, and choose
**START**. The [quick start](../../../user/quickstart.md#draw-save-and-return-to-the-calculator)
takes you through drawing, saving and exiting.

If GraphPad is absent, your seed may contain only the Bootstrap. Install Runtime
and the app using the next section; opening the panel does not install them.

## Install Runtime or an app

With Files and the model's USB/IP host connection configured, use the normal
[Files workflow](../../../user/files.md): copy a complete `.axapp` or AXRT into `Inbox`, safely
eject, inspect and confirm on the calculator. A complete App carries its
independent AXF, workspace, Note and linked Program. It launches from the
original Apps Catalog. Host USB acceptance remains
[separate for each operating system](../../../user/compatibility.md#usb-host-acceptance).
The front-panel web page alone does not provide a mounted USB disk.

### Optional Manager and recovery flow

If Files or Runtime is unavailable, use the retained Program workflow. In
Manager, choose the desired AXF or AXRT file. Its name, version and
requirements appear before installation. Select **Install selected package**
and wait for the operation to finish. The Manager runs the original USB and
Program Catalog flow, keeping one bounded Program carrier at a time. Keep the
operation's returned status; a saved file alone does not prove success.

After a successful installation, choose **Start emulator** if the environment
is stopped, then open **Apps** on the calculator. Launch a GUI application there.
Choose a newer compatible package with the same app ID to update it. An AXF
update does not rebuild the Runtime or firmware. Save any open document before
starting an installation.

The CLI also accepts an explicit, unused output directory for the transferred
Program sources and receipt:

```sh
poetry run python -m aspex_manager --model /path/to/session.json \
  install dist/apps/hello-world-1.0.1.axf --out build/operations/hello-install
```

An AXRT must match the Runtime and build receipt named by the model
configuration. To use a different Runtime build, supply its matching
configuration and receipt; an arbitrary AXRT file cannot replace that identity
check. Independent AXF installation uses the existing accepted Runtime.

### Advanced: run the Program-stream importer

The verified model path transfers ordinary Program sources over the original
USB receiver, reads them back, runs them through the original Program Catalog,
checks the native management returns and performs the final storage sync.
It keeps one bounded carrier resident at a time for both small and large packages.

A full platform build creates
`installers/imports-graphpad.stream.json`, combining Runtime and GraphPad. The
complete invocation, including the matching Bootstrap/Runtime receipts and
firmware checks, is in
[Install Runtime and GraphPad](../../../installation.md#2-install-runtime-and-graphpad-through-ordinary-programs).
Use that command with a stopped seed and a new output directory.
The reference then installs Files using its separate generated stream, so later
normal installations can use the exchange volume.

For an additional independent application, prepare a stream from its AXF:

```sh
poetry run python apps/tools/make_installer.py /path/to/my-app.axf \
  --stream --name AXCHUNK --out prepared/my-app
```

Use the resulting `.stream.json` as the importer's `--imports` and retain
`--execute-stream`. The Runtime and Bootstrap do not need rebuilding for that
app. Do not transfer all same-name parts without executing them in order.

On success, the importer's report records a completed stream and final sync.
A NAND checkpoint may also be saved after a failed run for diagnosis; its
existence alone does not establish a successful installation. Open the latest
successful state and launch the GUI application from **Apps**.

## Manage Runtime and applications

Save the current document first. Under **Manage an installation**, select the
operation and, for an application action, its numeric app ID. Choose
**Run management operation** and wait for completion. Manager transfers the
bounded control Program, runs it through the original system, verifies its
native result and OS save, then starts the saved environment.

For example, Hello World uses app ID 7. These commands disable and re-enable it
in the configured model, retaining separate receipts:

```sh
poetry run python -m aspex_manager --model /path/to/session.json \
  manage app-disable --app-id 7 --out build/operations/hello-disable
poetry run python -m aspex_manager --model /path/to/session.json \
  manage app-enable --app-id 7 --out build/operations/hello-enable
```

The `--out` directory must be new. A successful result records `executed: true`
and `original_os_save_verified: true`. Available operations also include
`runtime-status`, `runtime-disable`, `runtime-remove`, `runtime-rollback` and
`app-remove`. Their data and recovery effects are described in the
[user manual](../../../user/manual.md#runtime-updates-and-recovery).

Physical mode uses **Prepare management Program** to create local source only.
Do not interpret that preparation result as an executed operation.

## Keep your changes

GraphPad's **SAVE** stores its page. Normal original-OS **Shift → ON/C** power-off
stores the surrounding calculator state. They serve different purposes.

In Manager, save in the application, exit to Home, then choose **Power off**.
Wait for a successful operation before using **Close Manager**. The original
OS save sequence runs before the emulator stops; the configuration then points
to the retained session state. **Save OS state and restart** performs that save
and starts a new emulator process from the retained state. This flow has been
checked with GraphPad's saved drawing and independent Tally workspaces.

Keep the complete environment folder, including `demo/session.json` and the
session directories it references. The portable bundle keeps relative paths
after saving, so move the complete folder rather than just its configuration.
Copy it for backup only while the emulator is stopped.

### Advanced: retain a direct panel session

When using `emulator/ui.py` directly:

1. Save in the application and exit to Home.
2. Use normal **Shift → ON/C** OFF and allow the OS operation to complete.
3. Press **Ctrl+C** in the panel terminal to stop it, keeping the
   entire session directory.
4. For the next session, select that stopped session's `nand-working.bin` as
   `--seed`, and choose another new output directory.

For example:

```sh
poetry run python emulator/ui.py \
  --binary /path/to/qemu-system-arm \
  --candidate /path/to/aspex-runtime-rev19148.sb \
  --seed runs/first-tour/nand-working.bin \
  --out runs/second-tour --port 8765
```

Reusing the original seed starts from its older timestamp. It does not merge
changes from the preceding session. Do not copy or checkpoint a NAND file while
the model is still writing it.

To make a compressed, verified checkpoint of a stopped session:

```sh
poetry run python tools/model_checkpoint.py snapshot \
  --input runs/second-tour/nand-working.bin \
  --out checkpoints/my-drawing --label "GraphPad saved page"
poetry run python tools/model_checkpoint.py verify checkpoints/my-drawing
```

A cold-start persistence test opens a new process from this retained state and
checks the app and saved drawing again. That is different from merely closing
and reopening GraphPad within one running process.

## Read demonstrations correctly

Repository screenshots and recordings are labeled as emulator output. They show
actual original-OS operations. Hardware acceptance is reported separately in
the [compatibility guide](../../../user/compatibility.md), including the unresolved physical
update, recovery and storage conditions.
