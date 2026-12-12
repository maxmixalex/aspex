# Linux USB host for the calculator model

The maintained entry point connects a real Linux kernel's `usb-storage` and
`vfat` drivers to the Rev 19148 calculator model through USB/IP. The calculator
runs its original OS, selects the named workspace in the original Catalog, and
enters that App's USB mode using the ordinary front-panel key. The relay moves
USB control and bulk transfers through the modeled controller and its DMA. It
does not implement SCSI, edit a FAT image, or mount the calculator's NAND on the
host.

This is a source-checkout workflow. Opening the portable Manager panel alone
does not create a host USB disk. Windows, macOS and physical-calculator results
remain separate in the [compatibility table](../user/compatibility.md#usb-host-acceptance).

## Prepare the pinned Linux host

Use a Linux x86-64 environment with the project's Python dependencies,
`dpkg-deb`, and `readelf`. No root privileges, host USB/IP kernel module, or KVM
access are required: the host kernel runs in a small QEMU TCG virtual machine.
The VM has 192 MiB of guest RAM and a 64 MiB TCG translation-cache limit;
the calculator model, host processes and recordings require additional memory.
The download step needs HTTPS access to Debian's package archive. Allow about
600 MiB of free space during preparation and additional space for calculator
NAND copies and test recordings.

From the repository root:

```sh
poetry run python -m emulator.prepare_linux_host --out work/linux-usb-host
```

The output directory must be new. Repeat `--cache /path/to/deb-files` to reuse
downloaded packages; every cached file is still checked for its exact length
and SHA-256. `emulator/linux-host.lock.json` pins the kernel, QEMU, BusyBox,
USB/IP utilities, `eject`, FAT checker and all shared libraries. The builder
extracts those packages into its own sysroot, follows their dependencies,
creates a deterministic initramfs with the required kernel modules, and
rejects host-library fallback. It does not copy unknown libraries from the
computer running the command.

The generated `input-receipt.json` hashes the initramfs and runtime files;
`initramfs.json` records every included module and file. `licenses.json` records
the binary package versions, source-package versions, `Built-Using` records,
download URLs, source URLs and retained copyright notices. The input lock and
builder are the reconstruction recipe. Anyone redistributing these third-party
binaries must also satisfy their respective source and notice requirements.

## Run an ordinary transfer

Use an existing, verified calculator model configuration whose seed contains
the Files App and a compatible Runtime. The firmware, emulator build receipt,
Bootstrap and Runtime build paths must match that configuration. The command
creates a separate writable configuration and NAND session under its new output
directory; it leaves the input seed unchanged.

```sh
poetry run python -m emulator.linux_usb \
  --model /path/to/model.json \
  --host-root work/linux-usb-host \
  --out work/usb-copy-01 \
  --record work/usb-copy-01-recording \
  --workspace 'Aspex Files' \
  --payload apps/resources/sdk.txt \
  --payload /path/to/my-app.axf
```

Payload basenames must be unique. The Linux guest downloads the inputs into
guest RAM, copies them to the exchange volume's `Inbox`, reads their SHA-256
checksums, unmounts and remounts the volume, checks them again, issues the
standard SCSI eject command, and detaches USB/IP. The calculator must restore
its original HID interface and answer an ordinary HID handshake before the
tool performs a normal original-OS save and OFF. A failed run is recorded as a
failure and is not promoted over the input seed.

The service listens locally. USB/IP uses `127.0.0.1:3240`; the guest reaches it
through QEMU's private network. Do not start a second operation against the same
calculator session or attach another GDB client. The command owns the Panel's
single RSP connection throughout the transfer.

The tool prints a local `frame_url`. Its `/frame.png` endpoint provides current
calculator frames using the Panel's existing QMP lock and can be recorded by
`emulator.record`. The optional `--record` starts that recorder in the same
process environment, which also works when separate command sessions have
isolated loopback networking. It records at five frames per second by default;
`--record-fps` changes the sampling rate. It does not provide a synthetic desktop or file-manager
view. `linux/linux-commands.jsonl` records each actual Linux command, timestamp,
return status and output checksum. The run also records the exact host-input
hashes, USB transfers, BPB geometry, file checksums and model wall-clock timings.
The Linux report also records its QEMU process return code before cleanup and
whether cleanup requested termination, so an unexpected host-process exit can
be distinguished from the normal end of a run.

## Acceptance and interruption runs

`--mode acceptance` additionally exercises boundary-sized files, Unicode
directory creation/rename/append/deletion, volume-full errors, space recovery,
remount and readback. It deliberately fills the exchange volume before deleting
its own test file. Use a separate seed copy for this test.

`--mode interrupt` deliberately disconnects the modeled physical USB cable
during an actual bulk OUT write. It then exercises the App's force-stop
confirmations and HID restoration. This is a recovery test and can leave the
exchange filesystem requiring a check; a disconnect test alone does not prove
filesystem repair or physical power-loss tolerance.

`--mode repair` runs the pinned `fsck.fat` on the unmounted USB block device,
then requires a clean read-only check before mounting it. Pass the original
`--payload` files as checksum references: this mode reads the existing `Inbox`
files and does not copy over them. It checks those hashes again after remount,
then safely ejects. Run it against the closed checkpoint from an interruption
test to exercise recovery through the real USB driver. As with a disk repair
tool on a physical computer, the filesystem checker can change damaged metadata.

The reports distinguish emulator results from physical-device evidence. Driver
enumeration, successful copy and a passing unit test each establish different
parts of the workflow; only a completed run records safe eject and restored HID.
