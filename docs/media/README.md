# Original-OS recordings

These images and clips are captures of the actual Rev 19148 operating system
running in the maintained EmuGII model. They are **not physical-calculator
recordings**. Applications were launched from the original Apps Catalog and
controlled through ordinary front-panel or original USB input events.

## Files USB transfer and automatic disconnect, Runtime 2.2.4

These captures accompany the [complete Linux-driver acceptance](../acceptance/2.2.5.md#files-101-with-runtime-224).
They show the actual calculator LCD; the standard Linux host's commands,
driver output and payload checksums are retained separately.

| File | Actual operation and version |
| --- | --- |
| [files-usb-connected-2.2.4.png](files-usb-connected-2.2.4.png) | Files 1.0.1 reports an actual connected Mass Storage session, with transfer counters and the safe-eject instruction. |
| [usb-transfer-2.2.4.mp4](usb-transfer-2.2.4.mp4) | A continuous 156-second interval from the complete 16-file Linux test, including full-volume pressure, remount, standard eject and return to Files. The largest original sampling gap is 7.805 seconds and remains visible as elapsed time. |
| [files-usb-disconnected-2.2.4.png](files-usb-disconnected-2.2.4.png) | The automatic warning after physical VBUS/PHY disconnection while the original file-write callback was active, before any F6 input. |
| [usb-disconnect-2.2.4.mp4](usb-disconnect-2.2.4.mp4) | Seven continuous seconds showing the automatic warning, one confirmation, the volume-check message and return to Files. The largest source sampling gap is 0.315 seconds. |

All four files retain neighboring provenance records with exact source and
output hashes. Their timing follows the original frame timestamps at 1×
speed. No Windows or macOS file-manager view is implied.

## Files and Runtime 2.2.3

These captures come from the actual Files USB-copy, confirmation and cold-start
chain described in [the 2.2.3 update chain](../acceptance/2.2.5.md#files-usb-copy-runtime-223-update-and-cold-activation). Each selected
file has a neighboring `.provenance.json` recording its source hash, version,
crop and output checksum.

| File | Actual operation and version |
| --- | --- |
| [files-main-2.2.3.png](files-main-2.2.3.png) | Files 1.0.1 after a separate cold process actually loaded Runtime 2.2.3; the displayed 4 MiB exchange volume already contains the copied Inbox payloads. |
| [files-runtime-package.png](files-runtime-package.png) | Files 1.0.1 inspects the actual 83,096-byte Runtime 2.2.3 package copied through a real Linux USB Mass Storage driver. This pre-update screen runs Runtime 2.2.2. |
| [runtime-update-2.2.3.mp4](runtime-update-2.2.3.mp4) | A continuous 42-second selected interval: visible confirmation, actual Bootstrap installation, success, and return to Inbox. The old Runtime executes this update; the separate cold receipt establishes subsequent 2.2.3 execution. |
| [native-first-start-2.2.3.mp4](native-first-start-2.2.3.mp4) | A continuous 53-second selection and first START of a retained complete App. Its application ID was absent from the installed registry; START commits the embedded AXF and displays the preserved private count 17. This is a retry of the original pending package without re-receiving it. |

The update video uses the actual received timestamps of 2-fps source frames,
with no cuts inside the selected interval and no time acceleration. Repeated
output frames preserve those intervals. Host observation pauses are therefore
visible as elapsed time; this is a functional demonstration, not a speed test.
No computer file-manager view or physical-calculator result is implied by an
LCD-only recording. Actual Linux driver commands, checksums and USB transfers
have their own retained acceptance receipts.

## 2.1 baseline captures

All sessions below use Runtime 2.1.0. Application updates occur between sessions;
the earlier tour and final Catalog intentionally show different GraphPad versions.

| File | Actual operation and version |
| --- | --- |
| [apps-catalog.png](apps-catalog.png) | Final original Apps Catalog, with Function, GraphPad 1.0.1 and Hello World 1.0.0 visible together. The existing workspace name remains GraphPad after its update. |
| [graphpad.png](graphpad.png) | GraphPad 1.0.0 after drawing a house with arrow keys and explicitly saving it. |
| [hello-world.png](hello-world.png) | The independent standard C Hello World 1.0.0 application, after removal and installation of the final AXF. |
| [tally-workspace.png](tally-workspace.png) | Tally 1.0.1 displaying separately restored shared and workspace counts. |
| [quick-tour.webp](quick-tour.webp) / [quick-tour.mp4](quick-tour.mp4) | The earlier GraphPad 1.0.0 tour: original Apps Catalog, drawing, SAVE, EXIT and return to the original system, in recorded order. |
| [installation.mp4](installation.mp4) | Actual Manager installation after Hello World's removal: four bounded Program carriers, the final synchronization receipt, original OS save/restart and launch from the original Apps Catalog. |
| [persistence.webp](persistence.webp) / [persistence.mp4](persistence.mp4) | A 75-second LCD recording of GraphPad 1.0.1 SAVE, original OS save, restart into a new model process and restoration of saved data. The separately retained receipts also verify the two Tally workspaces and the deleted copy's continued absence. |

The LCD crop is the model's actual 256 × 128 display, rendered at 2× by EmuGII
and enlarged to 1024 × 512 with nearest-neighbour sampling. The aspect ratio is
2:1. No interface, app state or input result has been drawn onto these captures.
The model's surrounding front panel is omitted from LCD-only images. The
installation video retains the desktop Manager view so package selection,
transfer progress and the original calculator interface can be seen together.

## Capture provenance

The quick tour predates the independent GraphPad and Tally updates. The final
Catalog, Hello World and persistence captures follow those updates and the
Runtime disable/remove/reinstall checks. These are real successive states;
the screens are not assembled into a fictional single session. The final cold
restart uses a different model process and a normally saved NAND checkpoint.

To record a live Manager session:

```sh
poetry run python -m emulator.record \
  --manager http://127.0.0.1:PORT/ --out capture \
  --seconds 75 --fps 5 --encode --lcd
```

Encoding requires FFmpeg. The command retains every source PNG with its SHA-256
and observation time in `recording.json`. Desktop recordings additionally retain
their original continuous browser video. Full frame sequences, complete videos
and raw acceptance traces are held separately; the repository contains selected
presentation files.

See [2.1 acceptance](../acceptance/2.1.0.md) for the tested behavior and hardware
boundaries. The captured HP interface is shown to document interoperability;
Aspex is independent of HP.
