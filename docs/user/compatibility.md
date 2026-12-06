# Which calculators are supported?

| Device or environment | Status | What you can do now |
| --- | --- | --- |
| Maintained EmuGII, Rev 19148 ARM OS | Native platform development target with original-OS execution and persistence results | Use the exact model/build receipts; Files, complete-App distribution and USB exchange have separate operation-level acceptance |
| Physical HP 39gII, Rev 19148 | Hardware deployment not yet accepted | Back up stock objects and collect device information; do not infer modified-image acceptance from the emulator |
| Physical HP 39gII, Rev 17818, 4 September 2012 | Windows Python source HID backend: identity/directory probing and a 58-object backup verified; native port incomplete | Use the existing Microsoft HID driver, preserve the firmware and respect the documented object-backup scope |
| Other HP 39gII revisions | No verified native address profile | Record the complete revision/date and wait for a matching profile |
| HP's Windows Virtual Calculator | Different x86 implementation | Use its original PC features; it is not an ARM native-application target |
| HP Prime, HP 39gs or other calculator models | Unsupported | Aspex packages are not compatible |

The physical USB results used the owner's existing Python installation.
The separately packaged Windows executable and physical Program restoration
have not yet passed device acceptance.

App transfer and first installation are separate. A complete native `.axapp`
needs a compatible Aspex Bootstrap and Runtime on the receiving calculator.
Files imports it from the exchange volume after confirmation. The checked
Windows Connectivity Kit has **no App-file import entry**; internal `.hpapp`
resources do not establish that feature. Neither App transfer nor copying an
AXF or AXRT installs Bootstrap or makes Rev 17818 compatible with the Rev 19148
address profile.

## USB host acceptance

The exchange volume uses standard USB Mass Storage. Driver availability and
actual acceptance are different. These rows describe the 2.2 development
candidate, not the earlier original-HID object-backup result.

| Host and target | Current evidence | Remaining acceptance |
| --- | --- | --- |
| Linux 6.12.117 through USB/IP to the Rev 19148 model | Files 1.0.1 / Runtime 2.2.4 completed 16 file hashes, Unicode CRUD, real volume-full errors, space recovery, remount, safe eject, original HID return and normal OFF. Automatic callback-time disconnect, confirmed stop and repair of that same dirty checkpoint also passed with all existing file hashes preserved. | Exact versions and historical failures are recorded in the [acceptance record](../acceptance/2.2.5.md); no physical timing or durability claim |
| Windows USB Mass Storage | Standard-driver implementation is the intended path | No completed Windows MSC copy/eject/reconnect result |
| macOS USB Mass Storage | Standard-driver implementation is the intended path | No completed macOS MSC copy/eject/reconnect result |
| Physical HP 39gII, including the known Rev 17818 unit | Original HID probing/object backup only; native deployment remains unaccepted | Physical MSC, installation, flash durability and recovery |

An emulator file browser or host FAT unit test does not replace these host
results. The model executes the original ARM OS and USB task; USB/IP attaches
its controller model to a real host USB stack. That still does not measure the
physical calculator's controller, cache or flash behavior.

## Match Bootstrap, Runtime and applications

| Component or operation | Compatibility requirement |
| --- | --- |
| Current Bootstrap | ABI 1.2, with workspace preservation, complete-App transfer and Runtime-update callbacks |
| Runtime used with Bootstrap ABI 1.2 | At least 2.2.0; earlier banks are refused on load, install and rollback |
| Complete `.axapp` distribution and original native App SEND | Bootstrap ABI 1.2 and Runtime 2.2.0 or later on the compatible target |
| Existing AXF applications | Declared ABI 1.0–1.5 remains compatible; firmware, minimum Core and capability checks still apply |
| Workspace-file applications, including Tally | ABI 1.5, launched from an original App workspace |
| Files, random-access/path services and exchange-volume applications | SDK ABI 1.6 and the capabilities declared by the application |

The current source uses **2.2.5 as a development-candidate version**. It is not
a claim of a completed release or a recommendation to install an unverified
candidate on hardware. Minimum compatible versions above are not a substitute
for the exact package/model hashes in an acceptance receipt.

The earlier 2.1 platform used Bootstrap ABI 1.1 with Runtime 2.1.0; the 2.1.1
distribution retained those native components. That history remains valid for
those builds, but does not provide the new complete-App or Files services.
Upgrading an older emulator environment requires the matching Bootstrap update
and then a compatible Runtime before importing new App packages. Save a stopped
checkpoint and follow the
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

The currently verified manufacturer package is
[`HP_Connectivity_Kit_2013_11_11.exe`](https://ftp.hp.com/pub/calculators/39gII/HP_Connectivity_Kit_2013_11_11.exe).
Its embedded calculator image is Rev 19148. The Windows Virtual Calculator and
the separate updater executable are different files; neither supplies a missing
Rev 17818 calculator image. The [dependency manifest](../../firmware/inputs.lock.json)
lists the exact installer, ARM image and updater checksums used by this project.

## Updates, data and recovery

An official **Format Data Area** operation removes user data. Do not use it as
a Runtime update or as an Aspex uninstall step. The HP updater guide documents
when a completed update is safe to disconnect; it does not establish a tested
exit from initialization before Start on this project's physical calculator.
We therefore do not ask Rev 17818 owners to enter that mode merely to collect a
USB identifier.

The verified 58-object backup covers the objects exported by the original USB
protocol. It is useful for retaining those objects, but it does not contain the
calculator firmware, every saved setting, every native executable or all private
application files. Keep independent copies of applications and their data.

Disabling or removing the Runtime keeps the Bootstrap installed. Fully returning
to the original system additionally requires migration of native App objects and
compiled references to Aspex commands. The project now provides a checked
file-level migration archive and model-update gate. A populated model passed
stock cold boot, ordinary PPL execution and Function plotting after migration;
this has not established a physical uninstall procedure. Separate private files
remain on-device, while replaced native App workspace bodies are preserved in
the external recovery archive. Retain that archive until native restoration is
verified. An unrecognized saved-object layout blocks removal instead of
discarding user content. See the
[migration reference](../development/bootstrap-migration.md) for its exact scope.

The NAND mapper and RTC changes used by the emulator are not automatically
hardware fixes. A physical device still needs its own storage-layout, update,
recovery and persistence results. Its 128 MB physical Flash capacity is not a
promise that 128 MB can be used as a USB disk.

The [hardware readiness document](../hardware/readiness.md) records the image
identities, recovery conditions, NAND mapper distinction and RTC model changes.
The [acceptance record](../acceptance.md) identifies tested model builds.
