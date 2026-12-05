# Local model front panel

`ui.py` displays EmuGII's actual HP 39gII front panel in a local webpage. LCD
frames come from QMP `screendump`; mouse and keyboard input goes through normal
QMP input events. This is a model viewer, not a replacement App launcher.

```sh
python emulator/ui.py \
  --binary /path/to/qemu-system-arm \
  --candidate build/firmware/aspex-runtime-rev19148.sb \
  --seed /path/to/stopped-nand.bin.gz \
  --out runs/interactive --port 8765
```

Use `--library-path` when the binary needs its own compatible dynamic loader
and shared libraries. The seed may be raw or gzip-compressed NAND. The launcher
creates a working copy and records the actual binary, firmware and input-state
hashes; it does not install firmware implicitly. The output directory must be
new. The web server binds to loopback; use `--port 0` to choose a free port.

After the launcher reports `ready: true`, open its printed local URL. Click
the calculator's buttons, direction pad and F1–F6 keys. The computer keyboard
also supports digits, arithmetic, parentheses, comma, arrows, Enter, Escape,
Backspace, Delete, Home and function keys. The Home command box types supported
characters through ordinary key events; it does not write calculator memory.

For graphical Aspex applications, use **Apps**, select the installed application
and choose **START**. Native-function examples can still be called through
`ASPEX(id,a,b)` from Home. An input queue completing is not evidence that the
original interpreter accepted or executed the entered text; inspect the LCD.

If host load causes dropped keys, increase `--hold-ms` and `--release-ms`.
These are host input-pacing choices, not a change to the public timer unit.
The launcher uses `-accel tcg,tb-size=64` to bound the host translation cache.
It does not change the calculator's RAM layout.

## Save and stop

Use the normal **Shift → ON/C** OFF sequence before stopping a session that
created Programs or changed settings. The viewer's save-and-off control sends
those same keys. Wait for the original system to save and turn off, then stop
the model. QMP quit alone does not substitute for the original save path.

Closing the webpage does not stop the model. Use its stop control or interrupt
the launcher terminal. The launcher manages only its own child process. The
session's `nand-working.bin` can seed the next session in a new output directory;
it preserves data written to storage, not unsaved CPU or RAM state.

`session.json` records boot, input, exit and input-seed integrity. `boot.png`
contains the initial display. Serial and stderr logs help diagnose boot issues.
After the declared functional ROM boot, the viewer seals guest-memory/register
writes; interaction is limited to front-panel events and display reads.

`smoke_ui.py` exercises the local HTTP/input path for an initialized test seed.
Its screen captures and process-status checks are UI diagnostics. The Catalog
observer and [acceptance record](../docs/acceptance.md) establish native ARM
execution separately.
