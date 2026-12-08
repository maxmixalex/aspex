# Hardware readiness

Aspex runs in the original Rev 19148 ARM operating system under the maintained
EmuGII model. A physical HP 39gII has not yet passed installation, recovery and
persistence acceptance. This distinction applies to every download and command
in the project: an emulator build is not a verified hardware installer.

## Supported identities

| Target | What is established | What is still needed |
| --- | --- | --- |
| Rev 19148, 30 October 2013, ARM | The complete original image is pinned; Bootstrap, AXRT, AXF, Catalog and persistent files have model acceptance. | Physical boot/update acceptance, storage layout, cache behavior, durability and recovery. |
| Rev 17818, 4 September 2012, ARM | A physical device reports `Ver 04/Sep/2012 Rev 17818 80MHz`; the captured original USB transport and new Windows read-only HID probe pass. | A verified ARM image, an address profile, native execution and recovery acceptance. |
| 31 January 2012 ARM sample | The existing sample has a distinct pinned identity. | Its numeric revision is unconfirmed; it cannot stand in for Rev 17818. |
| Windows Virtual Calculator | Useful for studying PC software and file formats. | It is x86 software, not a calculator ARM image or hardware compatibility test. |

USB product identity does not identify firmware. Both the original Rev 19148 OS
in the model and the captured physical Rev 17818 device report `03f0:d507` and
`bcdDevice=0001`; the latter is not the firmware revision.
Keep the calculator's displayed date/revision with any device capture. Build
tools must still verify the complete firmware SHA-256 and the selected immutable
regions in [the firmware profile](../../firmware/profiles/rev19148.json).

## First physical observations

An owner-provided capture records a stock Rev 17818 calculator on
Windows with Microsoft's HID driver version `10.0.19041.7844`. Device and
configuration descriptors match the original Rev 19148 model byte for byte.
The trace contains the `fe aa` / `ff` handshake, an F9 list with the type-6
Program `ASPEX5`, and F8 source readback of:

```text
EXPORT ASPEX5()
BEGIN
RETURN 2+3;
END;
```

The returned body is 94 bytes. This verifies a physical transport baseline and
the identity of an ordinary PPL Program. It does not establish AXRT execution,
firmware update acceptance, user-volume recovery or native file durability.
The raw capture and owner screenshots are retained as separate private evidence;
they are not bundled into the source repository. The exact protocol boundary is
recorded in [the USB contract](usb-contract.md).

The owner also ran the Python source version of Aspex's native Windows read-only
probe with an existing Python installation and Microsoft driver. It returned
the same FA identity and listed 58 objects through F9, including `ASPEX5`.
This is a tested host backend for
discovery, identity and ordinary object enumeration. It does not grant firmware
or Runtime installation support. The observed Connectivity Kit File menu offers
update checking, language and exit; no complete backup action has been verified.

A subsequent native Windows backup read all 58 listed objects into an 11,225-byte
AXB archive, including one Program and no custom App workspaces. Its scope is
ordinary exported objects, not firmware, NAND or a complete calculator state.
This backup also used the supplied Python script. These source-backend results
do not establish physical acceptance of the separately packaged Windows
executable or of Program restoration.
The guarded existing-Program experiment verified the `ASPEX5` source before
sending the original F6 UI event. The device acknowledged completion and the
owner reported that the ordinary Program ran. The transport report does not
verify the numeric LCD result, and no photograph was supplied. This establishes
the tested event path without claiming native Aspex execution.

On 8 December 2026 the owner also ran the delivered standalone C# metadata
inspector on Windows 10 19045 x64. It observed ordinary HID `03f0:d507` with
maximum report lengths `64/64/0`, then ROM HID `066f:3770` with `65/49/0` after
the documented battery-free ON/C + USB entry. The tool sent no report or code.
The owner confirmed returning to the original Home screen with existing data
still present after unplugging USB and reinstalling the batteries. The
[structured observation](windows-hid-observations.json) preserves the exact
scope: descriptor enumeration and an owner-observed return, without ROM
download, NAND readback, independent data hashes or physical Aspex execution.

## Rev 17818 or official Rev 19148?

The maintained [dependency manifest](../../firmware/inputs.lock.json) identifies
HP's November 2013 Connectivity Kit and its Rev 19148 ARM image. The original
manufacturer download is
[HP_Connectivity_Kit_2013_11_11.exe](https://ftp.hp.com/pub/calculators/39gII/HP_Connectivity_Kit_2013_11_11.exe).
Extraction and inspection on the PC do not require updating a calculator.

The historical September 2012 package remains an acquisition lead, not an
available dependency. An archived distributor page identified Kit 2012.9.4
build 18543 and Rev 17818; its old download URL has not yielded a verified ARM
image. The owner's original product CD could not be inspected because no optical
drive was available; it supplies no verified firmware input at present. An
existing local Connectivity Kit installation or an archived
installer may contain the missing image. Inspect copies, record their
provenance and hashes, and verify the ARM revision
before adding a profile. A date in a filename, an x86 executable's version and
another 2012 ARM sample are insufficient.

A further static acquisition on 6 December 2026 downloaded
[`hp39gii_updater_files.zip`](https://my.qzxx.com/2022/hp39gii_updater_files.zip)
from a separately maintained archive. Its archive SHA-256 is
`d14957f1a48087b20d761df59d8a6e98bec2208af88c06db9aa901506cb4c2d2`.
The extracted `firmware.sb` is byte-identical to the pinned Rev 19148 input
(`1eed3bed373d8721d7ba79aa9d217a18fe40e475dff5395ccf532e0d15b26cc5`);
the companion updater is also identical. No executable was run, and this
archive supplies no Rev 17818 ARM image. Keeping the observed checksum avoids
mistaking another download location for a newly recovered older revision.

The latest acquisition pass still has no complete ARM image that can be
identified as Rev 17818 and assigned a verified checksum. HP calculator
developer Tim Wessman's
[28 November 2013 explanation](https://www.omnimaga.org/hp-calculator-programming-and-support/new-hp-39gii-connectivity-kit-%28nov-2013%29)
confirms that the 39gII firmware was bundled inside Connectivity Kit, rather
than offered as a separate firmware download. That makes an original older Kit
or installed copy a useful source, but does not identify the firmware in an
unexamined installer. Historical Kit build numbers and the calculator revision
must be recorded separately.

Updating the only Rev 17818 unit would remove a useful compatibility reference.
It also lacks a verified route back to its current image. The practical next
step is [read-only collection and object backup](first-device-check.md), while
Rev 19148 remains the integration target. Direct Rev 17818 support and an
official update are both possible future paths; neither currently establishes
a data-preserving physical Aspex installation.

## Update and recovery boundaries

The original updater implements a logical-drive protocol. Existing model tests
enumerate drives, update only the three system-tagged drives and read back the
written bytes. They do not format or replace the data drive. The
[USB contract](usb-contract.md) describes exactly which parts are known.

The pinned official Kit includes *The HP Graphing Calculator Updater
Application*, dated 1 August 2012. Its `updater_help_enu.pdf` is 416,846 bytes,
SHA-256 `bb8093f08cbfa864f50edd9b50b4f6b0c9be58e7eb3a2642a48a56448b2d27a0`.
It was recovered by static extraction from the manufacturer download above;
neither the installer nor updater was executed. Pages 1–3 document this entry:
with calculator USB disconnected, launch Firmware Updater, turn the calculator
off, hold ON while reconnecting USB, then release ON when initialization begins.
After the Ready state, Start begins erasing, writing and verifying software.
Successful completion closes the updater; only then does the guide state that
disconnection is safe. The same procedure appears in the original
[Connectivity Kit help, pages 16–18](https://renkinnabe.secret.jp/wp-content/uploads/2020/12/Connkit_Help_ENU.pdf).

The guide does not define a pre-Start exit procedure or promise that initialization
leaves NAND untouched. Its separate formatting option is not a guarantee that
an ordinary update preserves every object across firmware revisions. The
[User Guide, page 315](https://hpcc.org/calculators/hp39gii/HP_39gII_User_Guide_EN_NW249-90001_Edition_2.pdf)
documents a normal-OS reset with ON+F3; that must not be presented as a verified
updater exit. Until entry and exit have been checked, updater enumeration remains
a research proposal rather than an accepted read-only user procedure.

Offline inspection of the pinned 176,992-byte `updater.sb` confirms that its
LOAD/FILL commands target SRAM below `0x4498c`. The stream calls initialization
at `0x168`, then loads the main updater and jumps to `0x2134`. This supports
running the original updater from RAM. It does not prove that the executed
initialization, media discovery or exit code leaves NAND unchanged. The model's
successful C005/C012/C013 logical-drive reads establish the read protocol;
they do not establish that the entire physical entry/read/exit procedure is
read-only. The current host tools use a model/GDB transport, not a physical
acquisition backend.

An isolated Rev 19148 model run also demonstrates why that distinction matters:
before its host completed the three-copy base preflight or sent any C1 media
write command, the original updater had already issued NAND program/erase
operations. The captured GPMI counters reached 66 programs and 4 erases during
read-only host requests. This establishes an initialization/media-maintenance
side effect for that model seed; it does not establish the affected logical
data or the behavior of physical Rev 17818. A RAM-loaded updater and read-only
host commands therefore cannot be advertised as a guarantee of zero media
writes.

The official Windows updater also contains HID and Player Recovery transport
paths and embedded legacy 32-bit/64-bit recovery drivers. Their INF files list
`066f:3410`, `066f:3500` and `066f:3600`; these are package support entries, not
observed identities of this calculator. Neither the physical recovery driver
binding nor the transition to the updater's MSC interface has been measured.
An ordinary-OS HID result therefore does not justify a driver installation or
an updater-mode request. Before offering system-copy acquisition, verify the
startup/exit media effects and exact exit mechanism, then bind a separate
physical reader to the observed interface with only C005/C012/C013 media
operations. Preserve logical-system reads separately from any claim of a full
NAND backup, which also needs the appropriate data and raw-media metadata.

HP calculator developer Tim Wessman's
[12 March 2013 support reply](https://h30434.www3.hp.com/t5/Tablets-and-Mobile-Devices-Archive-Read-Only/HP-39gII-first-impressions/m-p/5071796/highlight/true)
described the contemporary Windows update workflow as **format and update**.
That is historical evidence for the stock workflow, not evidence that a physical
system-only update preserves user data. A current installer must not silently
substitute that operation for a Runtime update.

The SigmaTel STMP3770 datasheet documents encrypted SB loading, OTP-dependent
policy and recovery. The project's SB gate verifies dictionary authentication,
SHA-1, command checksums and LOAD CRCs under the model's all-zero reset-key
configuration. Actual calculator OTP contents and modified-image acceptance
remain unmeasured. No fuse changes or bypass of a physical boot restriction are
part of the test plan. See [the existing compatibility analysis](../compatibility.md#boot-container-and-rom-policy).

Before the first system write, device evidence must establish:

1. A readable backup of the current system and user objects, with a tested
   recovery path for that same unit and firmware revision.
2. The actual updater and recovery USB identities, original updater acceptance,
   logical-drive table, sector sizes and repeatable system-drive readback.
3. Whether entering or leaving the updater changes media without an explicit
   host write. A read-only CDB does not by itself prove the whole procedure is
   read-only.
4. Whether the candidate SB boots through the physical policy, and whether the
   original user volume survives a system-only update.

Full NAND restoration remains disaster recovery at the backup's timestamp. It
does not implement data-preserving Runtime uninstall. Disabling or removing
AXRT keeps the Bootstrap needed to deserialize native App objects. Removing the
Bootstrap additionally requires migrating native Catalog objects and stored
expressions or Programs that refer to extended commands. Pure stock restoration
must wait for that migration and its validation.

The maintained [migration implementation](../development/bootstrap-migration.md)
now classifies original typed files, replaces native App dispatch dependencies
with stock placeholders, unbinds extended command descriptors, and archives every
original file with exact names and hashes. The model-only update gate checks a
complete before/after inventory and the exact stopped medium. Neither its format
tests nor a receipt constructed from host files establishes physical removal.
The separately observed 6 December 2026 model experiment passed pristine-stock
cold boot, byte-exact App/Note USB re-export, normal stock save and a second cold
boot retaining history and workspace selection. Its extended 152-file fixture
also preserved and ran an existing ordinary Program and plotted a stock
Function expression. The fixture's exact
scope is recorded in the migration document. A later independent branch from
the populated 2.2.3 state, including the exchange container, also passed two
pure-stock cold boots, ordinary PPL and Function plotting. Its final updater
readback retained all 193 prepared files: 191 byte-identical and two with
fully parsed original-OS serialization changes. Four new empty Program
companions were preserved as observed; their creation cause is not established.
The exchange container and separate private resources remained byte-identical.
This remains model evidence;
it does not provide a complete backup or recovery path for the Rev 17818 unit.

## Storage and RTC: what belongs to the model?

| Observation or change | Evidence | Physical conclusion |
| --- | --- | --- |
| EmuGII restricted `RTC PERSISTENT1` to four writable bits. The maintained model permits all 32 `GENERAL` bits. | STMP3770 v1.04, section 19.8.8, Table 850; focused register tests. | A model register correction. No calculator firmware RTC patch is implied. |
| Original mapper uses `PERSISTENT1` bit 16 as a clean-state flag. | Original ARM control flow and model execution. | Physical retention and reset behavior still require measurement. |
| Empty mapper scan selected system-region padding in the initialized model layout. A two-byte firmware patch selects the previously computed data/hidden reserve. | Guarded instruction fingerprints, original mapper return paths and model cold-boot persistence. | Established for that original code/model layout; not yet a demonstrated hardware defect. |
| A fresh emulator process restores NAND with default RTC state. | Model lifecycle. | This is map reconstruction testing, not a physical warm restart with retained RTC state. |

The image currently includes the guarded mapper repair. An AXRT update cannot
install or remove it. Do not extend that patch to Rev 17818 by offset or assume
that a real NAND has the model's region order. Details and manufacturer source
links remain in [storage compatibility](../compatibility.md#storage-layout-and-rtc-state).

