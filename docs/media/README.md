# Original-OS recordings

These images and clips are captures of the actual Rev 19148 operating system
running in the maintained EmuGII model. They are **not physical-calculator
recordings**. Applications were launched from the original Apps Catalog and
controlled through ordinary front-panel or original USB input events.

## Selected captures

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
