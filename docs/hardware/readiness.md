# Hardware readiness

Aspex has executed under the original Rev 19148 and Rev 17818 ARM operating
systems in the maintained EmuGII model, with acceptance tied to each exact
candidate and operation. A physical HP 39gII has not yet passed installation,
recovery and persistence acceptance. This distinction applies to every download and command
in the project: an emulator build is not a verified hardware installer.

## Supported identities

| Target | What is established | What is still needed |
| --- | --- | --- |
| Rev 19148, 30 October 2013, ARM | The complete original image is pinned; Bootstrap, AXRT, AXF, Catalog and persistent files have model acceptance. | Physical boot/update acceptance, storage layout, cache behavior, durability and recovery. |
| Rev 17818, 4 September 2012, ARM | Physical Windows SRAM INFO/STOP, retained original NAND, original-updater entry and complete reads of the healthy system replicas. Runtime 3.1.58 has current original-OS model first-use evidence, including CAS, ordinary USB and normal SAVE/OFF. | Completion of the physical system-copy recovery, candidate boot, installation/update/uninstall and independent data-retention acceptance. Complete current model removal and the combined release candidate also remain open. |
| 31 January 2012 ARM sample | The existing sample has a distinct pinned identity. | Its numeric revision is unconfirmed; it cannot stand in for Rev 17818. |
| Windows Virtual Calculator | Useful for studying PC software and file formats. | It is x86 software, not a calculator ARM image or hardware compatibility test. |

USB product identity does not identify firmware. Both the original Rev 19148 OS
in the model and the captured physical Rev 17818 device report `03f0:d507` and
`bcdDevice=0001`; the latter is not the firmware revision.
Keep the calculator's displayed date/revision with any device capture. Build
tools must still verify the complete firmware SHA-256 and the selected immutable
regions in the matching [Rev19148](../../firmware/profiles/rev19148.json) or
[Rev17818 firmware profile](../../firmware/profiles/rev17818.json).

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

## Current Rev 17818 acquisition and model status

The owner's retained `Aspex-Rev17818-DeviceBackup-20261211.zip` supplies the
original ARM image. Its raw pages use four groups of 512 data bytes followed by
9 ECC bytes, then 19 auxiliary bytes and 9 ECC bytes. They must not be decoded
as a contiguous 2048-byte main area followed by 64 spare bytes. Correct decoding
recovers the second system copy without guessing or repairing data bits. Its SB
SHA-256 is `a4173914004ca01b8104bda81a83042d4a3e4f8b036bc9384e23e040763bd934`;
the complete SB gate and [Rev17818 profile](../../firmware/profiles/rev17818.json)
accept it. Original firmware and NAND remain private inputs.

The physical INFO capture identifies NAND `adf1001dadf1001d` and chip ID
`0x37b00002`. Its OTP shadow bank was closed: returned zero values do not reveal
the device's OTP policy. The original raw acquisition log is unavailable, so
the existing backup is not described as independently matched two-pass
acquisition. The Manager preserves that provenance explicitly instead of
requiring another full dump merely to fill a record.

The corrected model's original boot-information search covers 256 pages; the
earlier 128-page model identity was incompatible with this image. An unchanged
original-updater control reproduces the observed file-system sector history
maintenance: outside the three system-image ranges, the closed candidate and
control media match, including spare data. This closes that particular model
NAND difference; it does not establish physical updater entry or exit behavior.

The revision-specific model has now gone beyond build and ARM module contracts.
The ordinary `0x30135` Runtime candidate completed an ordinary update, Hello and
Files use, return to the original Home screen, original HID communication and
the original SAVE/OFF path. Its Core remains within 15 pages, with separate
Shell and maintenance modules. These results and the separate `0x30136` archive
work belong to their recorded binaries. Later focused Core137 CAS runs are
recorded separately in the [CAS evidence](../development/cas-product-evidence.md).

The current Runtime is 3.1.58 (`0x3013a`). Its maintained NAND program model
completed full-capacity system-copy erase, write and independent readback. The
same Runtime then created the default 32 MiB volume, received CAS through
ordinary USB, returned 2 for LOG(100), saved/reopened its session and completed
normal original SAVE/OFF. The [actual LCDs and identities](../media/cas-native-model/first-use-runtime140/README.md)
bind that scope to its binaries. This run used SB RAM bootstrap; it does not
establish physical ROM cold boot, a new worst-case memory margin, or complete
uninstall.

The Windows inspection package now has a fixed original SRAM loader and a
supervised backend for the updater's own `066f:37ff` interface. Its exact
device/port and retained-backup checks precede system-image reads. The accepted
ROM Reader `066f:3770` identity cannot substitute for that updater identity.
Physical updater entry and complete logical reads of the healthy `0x50` and
`0x60` replicas have since been observed. Return after the current write-error
recovery has no accepted completion. Passing Windows process and file-ownership
tests cannot substitute for that result.

## Current physical recovery boundary

A retained physical run exposed an unsafe assumption in the former system-copy
writer: programming the first range of replica `0x70` without erasing its full
capacity led to a C013/ECC read error. That attempt remains a failure, and the
old write entry is disabled. Subsequent complete reads preserved the healthy
`0x50` and `0x60` originals, each 7,471,104 bytes. A separately bound packet
for restoring the complete original `0x70` replica has been delivered; its
physical completion and subsequent return have not been verified.

The replacement transaction requires complete retained originals, an exact
capacity/table/identity binding, full-capacity erase and write, and independent
readback before completion. Returning to the original system is a separate
operation with its own reviewed permission. A failed or unknown result cannot
silently retry, restart the loader, or be reported as a successful return.
These production and model checks do not turn the pending physical recovery
into installation approval. Private device paths, backups and permits are not
included in the public repository.

中文：原写入器未先擦除完整系统副本，实体机 `0x70` 副本随后出现 C013/ECC 读取错误；
该次操作保留失败状态，旧写入入口已停用。健康的 `0x50`、`0x60` 完整原件已保留，
专用 `0x70` 恢复包已交付，但尚未收到恢复完成及返回原厂系统的有效结果。
当前模型首次使用通过，不代表实体机安装、更新、卸载与数据保持已经通过。

## Earlier firmware acquisition leads

The maintained [dependency manifest](../../firmware/inputs.lock.json) identifies
HP's November 2013 Connectivity Kit and its Rev 19148 ARM image. The original
manufacturer download is
[HP_Connectivity_Kit_2013_11_11.exe](https://ftp.hp.com/pub/calculators/39gII/HP_Connectivity_Kit_2013_11_11.exe).
Extraction and inspection on the PC do not require updating a calculator.

Before the retained device dump was decoded, the historical September 2012
package was only an acquisition lead. An archived distributor page identified
Kit 2012.9.4 build 18543 and Rev 17818, but neither its old download URL nor the
unread product CD supplied the verified image used here. The retained device
backup has since closed that input gap. Another Kit copy would be an independent
source, not a prerequisite for continuing this adaptation. A filename date or
an x86 executable's version still cannot identify an ARM firmware image.

A further static acquisition on 6 December 2026 downloaded
[`hp39gii_updater_files.zip`](https://my.qzxx.com/2022/hp39gii_updater_files.zip)
from a separately maintained archive. Its archive SHA-256 is
`d14957f1a48087b20d761df59d8a6e98bec2208af88c06db9aa901506cb4c2d2`.
The extracted `firmware.sb` is byte-identical to the pinned Rev 19148 input
(`1eed3bed373d8721d7ba79aa9d217a18fe40e475dff5395ccf532e0d15b26cc5`);
the companion updater is also identical. No executable was run, and this
archive supplies no Rev 17818 ARM image. Keeping the observed checksum avoids
mistaking another download location for a newly recovered older revision.

HP calculator developer Tim Wessman's
[28 November 2013 explanation](https://www.omnimaga.org/hp-calculator-programming-and-support/new-hp-39gii-connectivity-kit-%28nov-2013%29)
explains that the 39gII firmware was bundled inside Connectivity Kit, rather
than offered as a separate firmware download. An original older Kit or installed
copy can still provide an independent source, but a historical package filename
does not identify its firmware. Kit build numbers and calculator revisions must
be recorded separately. There is no need to replace the owner's Rev17818
firmware with Rev19148 to continue the revision-specific native adaptation.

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
documents a normal-OS reset with ON+F3; that must not be presented as an updater
exit. The fixed C031 path below supplies separate model evidence for the original
updater's exit mechanism; physical return still requires observation on the unit.

Offline inspection of the pinned 176,992-byte `updater.sb` confirms that its
LOAD/FILL commands target SRAM below `0x4498c`. The stream calls initialization
at `0x168`, then loads the main updater and jumps to `0x2134`. This supports
running the original updater from RAM. It does not prove that the executed
initialization, media discovery or exit code leaves NAND unchanged. The model's
successful C005/C012/C013 logical-drive reads establish the read protocol;
they do not establish that the entire physical entry/read/exit procedure is
read-only. Model/GDB tests and the native Windows inspection backend remain
separate evidence paths.

The Rev17818 C031 model run observed the exact zero-length IN command, a complete
successful status reply, original flush/shutdown returns and the reset request.
The model did not itself complete a ROM reboot after that request. A separate
cold process booted the same closed NAND to original Home and completed normal
OFF. An independent comparison of that exact successor retained the original
directory records, live chains, names and all 139 file contents.
This closes the tested model entry/exit and user-file preservation scope; it is
not physical reboot, whole-filesystem health or installation acceptance.

The reviewed Windows procedure loads only the fixed original updater, reads
the three logical system images with C005/C012/C013, and then sends one C031
request. The Manager reports command acceptance separately from the user's
observation of original Home. It does not authorize C1 firmware writes, retry an
uncertain return, or replace the retained raw backup with logical system images.
Use the exact independently reviewed package; see the
[inspection steps](../maintenance/README.md#preselected-windows-maintenance-entry).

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
observed identities of this calculator. The physical recovery-driver binding
and updater-interface transition still need their own observations; an
ordinary-OS HID result cannot authorize a driver installation. The reviewed
inspection package uses the fixed loader, actual updater identity and exact
port binding rather than selecting one of those legacy drivers from its INF.
Logical-system reads remain separate from a full NAND backup, which also
contains user data and raw-media metadata.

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
part of the test plan. See [the existing compatibility analysis](../compatibility.md#what-the-chip-documentation-establishes).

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

