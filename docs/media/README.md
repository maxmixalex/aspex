# Original-OS recordings

These images and clips are captures of the actual Rev 19148 operating system
running in the maintained EmuGII model. They are **not physical-calculator
recordings**. Applications were launched from the original Apps Catalog and
controlled through ordinary front-panel or original USB input events.

- `apps-catalog.png`: original Apps Catalog with independently installed apps.
- `graphpad.png`: GraphPad after drawing a house with the arrow keys and saving it.
- `quick-tour.webp` / `quick-tour.mp4`: Apps, GraphPad drawing, Save, Exit and
  return to the original system, in their recorded order.

The LCD crop is the model's actual 256 × 128 display, rendered at 2× by EmuGII
and enlarged to 1024 × 512 with nearest-neighbour sampling. The aspect ratio is
2:1. No interface, app state or input result has been drawn onto these captures.
The model's surrounding front panel is omitted from LCD-only images.

`python -m emulator.record --manager http://127.0.0.1:PORT/ --out capture \
  --seconds 65 --fps 5 --encode --lcd` records the live Manager display. Encoding
requires FFmpeg. The command retains every source PNG with its SHA-256 and
observation time in `recording.json`; full frame sequences and raw acceptance
traces belong outside the source repository.

See [2.1 acceptance](../acceptance/2.1.0.md) for the tested behavior and hardware
boundaries. The captured HP interface is shown to document interoperability;
Aspex is independent of HP.
