# Settings and language

From softkey page **1/3**, press F6 twice to reach **3/3**, then **Setup**, or use
**Menu → Settings**. Use Up/Down to select a
row, then **Change**, Right or ENTER to choose its value. **Save** commits all
three choices. **Back** or ON/C cancels the draft. **Revert** rereads saved
settings and discards the current preview. Language and the header appear under
**Appearance**; the default sort order appears under **Files**. Each choice
list opens at its current value.

| Setting | Choices |
|---|---|
| Language | Use system language, English, Simplified Chinese |
| Header | Free space, free space (%), available/total, both volumes, hidden, battery, CPU, clock |
| Default sorting | Name, file type, size from small to large, newest first; directories remain first |

The separate **Sort** file action changes the current session. Set **Sort order**
on this page and save when you want a default for later sessions.

## Language and names

Use system language selects Chinese only when the original language setting is
known to be Chinese; other or unavailable settings use English. An independent
choice applies to the Aspex Shell and to applications using the shared controls
when they next open. The original OS setting is unchanged. Other applications
may provide their own language choice.

Native text uses glyphs already in the original firmware. No extracted font is
included in the package. Language rendering depends on the installed Runtime
providing the original text service. If it is unavailable, Shell uses the English
ASCII interface. A saved Chinese preference is retained and an English
font-unavailable notice is shown; it applies again when a Runtime with that
service is installed.

With the provider available, filenames, application names and UTF-8 text previews
use measured pixel widths and bounded ellipsis. Missing glyphs appear as `?`.
The filename editor preserves existing Unicode text and deletes a complete
Unicode scalar at a time. It currently enters letters, digits and punctuation;
there is no Chinese input method or stock-OS text-entry adapter. Create Chinese
names on the USB host when needed. Combining sequences, bidirectional layout
and complex-script shaping are not supplied by this editor.

## Capacity and unavailable indicators

The default status shows free space inside the Aspex FAT volume. Percent and
available/total describe that same volume. The two bars show separate free
ratios for Aspex and original storage. The original allocator already contains
the Aspex disk file; adding the two ratios or capacities would double-count.

A missing or invalid capacity reading is shown as unavailable or `?`. Battery,
CPU and clock are selectable status modes; missing or invalid telemetry shows
`--`. The current native provider does not establish battery sample validity or
a calendar epoch, so **Battery** and **Clock** remain unavailable. Raw RTC
counters in System Information are diagnostics, not wall-clock time. **CPU**
shows the configured frequency as `cfg …MHz` when available; it is not CPU load. The selected telemetry mode is previewed in
Settings and refreshes at most once per second while the file browser is idle.
For total, used and free values and the meaning of backups/reserve, see
[files and storage](files.md).

## Saved preferences

Only Save writes the preference files, `/System/Settings/shell.a` and `shell.b`.
They belong to the ordinary FAT volume, independently of the executing Runtime.
A normal Runtime update keeps that volume and its settings. The two-slot record
is intended to retain choices across re-entry and cold startup; final model and
physical-device persistence results belong to the exact candidate acceptance
record, not the host tests alone.

On an I/O, full-disk or verification error, the page reports that saving failed.
Reopen Settings to reread the actual stored result before retrying. An unsupported
future record or an ambiguous/conflicting record is preserved. Keep both files
when collecting a backup or diagnosing a settings problem; opening the page does
not reset or migrate them automatically.

[Shell manual](manual.md) · [Files and storage](files.md) · [简体中文](../zh-CN/settings.md)
