# Frequently asked questions

## Can I install Aspex on my real HP 39gII today?

The native platform is accepted in the maintained Rev 19148 emulator. Physical
Bootstrap installation, recovery and persistent storage still need acceptance.
Use the [compatibility table](compatibility.md) and the read-only Windows workflow
for your calculator. A successful stock Program transfer is useful evidence, but
does not prove that ARM applications can run on that device.

## Do I need Linux or an ARM compiler to install an app?

The supplied Windows Manager operates on already built AXF/AXRT files and the
original USB interface. It does not need ARM GCC. Linux and the pinned compiler
are part of the current developer and source-built emulator workflow. A native
package still needs a compatible Bootstrap and Runtime on its target.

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

Normal updates require a greater version number. Inspect the active package:
the preceding attempt may have committed it before a later step reported an
error. Use a newer package or an explicit remove/reinstall operation when that
is your intent. Keep the application ID stable to retain its private namespace.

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

Original SEND does not bundle the AXF, Runtime and all private files. The other
target needs a compatible Aspex installation and the matching package. Workspace
file data is part of the serialized App body, but a live transfer between two
calculators has not yet passed acceptance. Do not
send a native App object to an unmodified stock target as an installation method.
Use a documented application export for personal data when one is available.

## I removed Runtime, but native entries are still visible

The permanent Bootstrap remains responsible for stored native App objects. A
disabled or absent Runtime prevents native execution while preserving recovery
and data. Reinstall Runtime to resume. Complete removal of the Bootstrap needs a
separate object migration; it is not the same operation as removing AXRT.

## Why is Runtime 2.1 rejected by my older Aspex environment?

Version 2.1 requires Bootstrap ABI 1.1, as well as the correct Rev 19148 firmware
profile. The old 2.0.3 Bootstrap is insufficient. Conversely, the new Bootstrap
rejects Runtime versions before 2.1, including a retained rollback bank, to
protect workspace data. Check the [component compatibility table](compatibility.md#match-bootstrap-runtime-and-applications)
and update the Bootstrap through the documented emulator procedure.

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

Use a data-capable USB cable, keep the calculator in its normal operating system,
and close other PC applications that may already hold its HID interface. Check
Device Manager for the device described in the [Windows guide](windows.md).
Keep the Microsoft HID driver; the Manager does not require a replacement
WinUSB/libusb driver. Save the probe error and hardware IDs for diagnosis.

## What should I include in a bug report?

Give the Aspex revision/release, firmware revision and date, OS/model version,
package name/version/ID, the exact error and a short reproduction sequence.
Include small redacted receipts where useful. Keep original firmware, NAND state,
personal Programs and large raw traces out of public issues.
