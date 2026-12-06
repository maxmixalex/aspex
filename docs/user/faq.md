# Frequently asked questions

## Can I install Aspex on my real HP 39gII today?

The documented native application, persistence and stock-migration results use
the maintained Rev 19148 emulator running the original ARM operating system.
Physical Bootstrap installation, recovery and persistent storage still need
acceptance. The physical Rev 17818 device has an original USB/Program baseline,
not an accepted native port. Check the [compatibility table](compatibility.md)
before choosing a workflow. A successful stock Program transfer does not prove
that ARM applications can run on that device.

## Do I need Linux or an ARM compiler to install an app?

No. On a compatible target with Aspex Files installed, copy a complete `.axapp`
into the exchange disk's `Inbox`, safely eject it, then inspect and confirm the
package in Files. Launch the installed application from the original Apps
Catalog. See [Files](files.md) and the separate
[host acceptance results](compatibility.md#usb-host-acceptance).

PC Manager is optional: it can inspect built AXF/AXRT files and prepare or run
the original Program transfer workflow. Linux and the pinned ARM compiler belong
to the developer and source-built emulator workflow. First installation of
Bootstrap, Runtime and Files is a separate provisioning step.

## Can Windows Connectivity Kit import an App file?

The checked Windows Connectivity Kit has no App-file import menu. Its internal
`.hpapp` resources do not establish a supported import action. Use Files on a
compatible target, or the documented original App SEND path. Original Program
transfer remains available for provisioning and recovery; copying a package file
does not install Bootstrap.

## Why does USB transfer not show a disk on my computer?

Start **F1 — USB TRANSFER** in Files. Ordinary original-system USB operation is
the HID object-transfer interface, not the exchange disk. Files must first have
a created exchange volume and a compatible Runtime. Keep host-specific results
separate: [Linux, Windows, macOS and physical devices](compatibility.md#usb-host-acceptance)
do not share a single acceptance result. If a transfer fails, retain its error
and state; do not reformat the volume to hide the failure.

## The PC says the Program was transferred. Why is the app missing?

Transfer and installation are separate steps. Run the installer carrier through
the original Program Catalog and inspect its result. On a supported target,
successful GUI installation creates the Apps entry automatically. Check that
Runtime is active and that the package uses a GUI entry. A PPL-only native
function package does not need a GUI row.

The original USB acknowledgement and exact source readback can both succeed
even when the original parser rejected a Program. Use **EDIT → CHECK** to inspect
a source problem. Do not interpret source verification as native execution.

## An update says the version is already installed

Changed application code requires a greater version number. Inspect the active
package: the preceding attempt may have committed it before Catalog coordination
reported an error. In Files, retrying the **exact same file** can finish that
coordination without deleting workspaces. Changed content at the same version
and downgrades are refused. Keep the application ID stable to retain its private
namespace; do not remove personal data to work around a version error.

## GraphPad forgot my drawing

Press **SAVE** and wait for **SAVED** before exiting. Reopen GraphPad in the same
session first. If that works but the drawing disappears after restarting the
emulator, check which NAND file you reopened: an older seed restores an older
page. Keep the latest stopped `nand-working.bin` and perform normal original-OS
power-off before stopping the model. See [keeping emulator changes](emulator.md#keep-your-changes).

## Apps SAVE created a copy, but both copies show the same native data

SAVE copies the original App workspace. Existing native named-file services are
scoped by app ID, so application data can be shared between those copies. The
application's documented storage policy decides whether workspace data is
shared or independent. ABI 1.5 also provides workspace files: SAVE copies those
contents and later edits remain independent. Tally demonstrates both scopes;
GraphPad continues to share its app-private drawing files.

## Can I SEND a native App to another calculator?

The complete native App SEND path includes the independent AXF, current original
workspace, Note and linked Program. The receiving target needs compatible
Bootstrap ABI 1.2 and Runtime 2.2.0 or later; original receipt installs embedded
code at first START. Runtime itself and shared application-private files are not
part of that App message. Export those files separately when they contain data
you want to move. A transfer between two physical calculators has not yet passed
acceptance. See [App distribution](../development/native-app-distribution.md).

## I removed Runtime, but native entries are still visible

The permanent Bootstrap remains responsible for stored native App objects. A
disabled or absent Runtime prevents native execution while preserving recovery
and data. Reinstall Runtime to resume. Complete removal of Bootstrap requires
the separate [stock migration](../development/bootstrap-migration.md): its stock
Function placeholders retain ordinary App fields, while each original native
body, including native workspace-file contents, is retained in the verified
external recovery archive. Shared application-private files remain on the data
volume. Keep that archive until native restoration is verified.

## Which Bootstrap and Runtime versions do complete Apps need?

The complete App path requires Bootstrap ABI 1.2 and Runtime 2.2.0 or later,
with the correct firmware profile. This Bootstrap rejects older Runtime banks
at installation, selection and rollback. An existing 2.1 environment therefore
needs a matching Bootstrap update before using the new path. The earlier 2.1
platform used Bootstrap ABI 1.1 and Runtime 2.1.0.

These Runtime requirements do not force every existing app to use a new ABI.
ABI 1.0–1.5 AXFs remain compatible according to their declared core, capability
and firmware requirements; ABI 1.6 adds the file and exchange services. The
[component table](compatibility.md#match-bootstrap-runtime-and-applications)
distinguishes minimum compatibility from the exact candidate being tested.

## The emulator reports that its output directory already exists

Each session copies its input into a new directory. Choose another `--out`,
and use the latest stopped NAND as `--seed`. Do not delete the old session until
you have retained the state and receipts you need.

## The emulator binary or firmware is rejected

Use the exact paired model, source-bound build receipt and firmware profile from
the documented setup. Do not edit a checksum to make the check pass. A filename
or matching revision label is insufficient. The [building guide](../building.md)
explains acquisition and verification.

## Windows does not find the calculator

For optional Manager's original HID workflow, use a data-capable USB cable, keep
the calculator in its normal operating system, and close other PC applications
that may already hold its HID interface. Check
Device Manager for the device described in the [Windows guide](windows.md).
Keep the Microsoft HID driver; the Manager does not require a replacement
WinUSB/libusb driver. Save the probe error and hardware IDs for diagnosis.

## What should I include in a bug report?

Give the Aspex revision/release, firmware revision and date, OS/model version,
package name/version/ID, the exact error and a short reproduction sequence.
Include small redacted receipts where useful. Keep original firmware, NAND state,
personal Programs and large raw traces out of public issues.
