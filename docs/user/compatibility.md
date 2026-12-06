# Which calculators are supported?

| Device or environment | Status | What you can do now |
| --- | --- | --- |
| Maintained EmuGII, Rev 19148 ARM OS | Native platform development target | Install Runtime and AXF apps, launch through Apps, save and reopen data using the accepted model workflow |
| Physical HP 39gII, Rev 19148 | Hardware deployment not yet accepted | Back up stock objects and collect device information; do not infer modified-image acceptance from the emulator |
| Physical HP 39gII, Rev 17818, 4 September 2012 | Windows Python source HID backend: identity/directory probing and a 58-object backup verified; native port incomplete | Use the existing Microsoft HID driver, preserve the firmware and respect the documented object-backup scope |
| Other HP 39gII revisions | No verified native address profile | Record the complete revision/date and wait for a matching profile |
| HP's Windows Virtual Calculator | Different x86 implementation | Use its original PC features; it is not an ARM native-application target |
| HP Prime, HP 39gs or other calculator models | Unsupported | Aspex packages are not compatible |

The physical USB results used the owner's existing Python installation.
The separately packaged Windows executable and physical Program restoration
have not yet passed device acceptance.

## Match Bootstrap, Runtime and applications

| Component | Aspex 2.1 requirement |
| --- | --- |
| Bootstrap | ABI 1.1, with workspace-preservation capability |
| Runtime | Version 2.1.0 or later; older banks are refused on load, install and rollback |
| Existing AXF applications | ABI 1.0–1.4 remains compatible |
| Workspace-file applications, including Tally | ABI 1.5, launched from an original App workspace |

The current 2.1.1 PC distribution ships the accepted Runtime 2.1.0. Its host
packaging correction does not change this table or require a native update.

Upgrading a 2.0.3 emulator environment requires the matching Bootstrap update
before the new Runtime can run. Save a stopped checkpoint and follow the
[Bootstrap installation reference](../installation.md). This prerequisite is
separate from the firmware revision check; both environments use Rev 19148.

## Find your firmware revision

The diagnostic screen displays a revision and date on its top row. With the
calculator on, hold **ON** and press **F4** to view that screen. Record the whole
line, such as `04/Sep/2012 Rev 17818`, and leave the diagnostics without choosing
an update, erase or format operation. The combination is documented in the
[HP Support discussion containing first-hand 39gII observations](https://h30434.www3.hp.com/t5/Tablets-and-Mobile-Devices-Archive-Read-Only/HP-39gII-first-impressions/m-p/5071791/highlight/true).

If you already have a reliable photo or record of that line, use it. A USB
product ID, the version of the Connectivity Kit on the PC, or the date of an
installer file does not identify the calculator's ARM firmware.

## Why Rev 17818 is not accepted by the Rev 19148 installer

Aspex calls original system services and checks their exact layouts. The Rev
19148 profile cannot be moved to another revision by changing the displayed
number. A reliable Rev 17818 ARM image and a separately validated profile are
still needed. The research team also needs a tested way to preserve and recover
the current physical unit before a system write.

HP's later Connectivity Kit contains Rev 19148, but an official firmware update
and a verified Aspex installation are different procedures. Updating a Rev
17818 calculator is not presently a required step for this preview.

The [hardware readiness document](../hardware/readiness.md) records the image
identities, recovery conditions, NAND mapper distinction and RTC model changes.
The [acceptance record](../acceptance.md) identifies tested model builds.
