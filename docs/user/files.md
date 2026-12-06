# Aspex Files and USB transfer

Open **Aspex Files** from the original **Apps Catalog**. Files manages the exchange
volume and installs packages; ordinary applications still launch directly from
Apps. A compatible Bootstrap and Runtime must already be installed. Check the
[compatibility table](compatibility.md) for actual host and device acceptance.

## Controls

| Screen | Control | Action |
| --- | --- | --- |
| Main | F1 / F2 / F3 | USB transfer / Inbox / file browser |
| Main | F4 | Confirm creation of a 4 MiB exchange volume |
| Browser | Up / Down | Select an entry, including across pages |
| Browser | F1 / Right | Open a directory, package or file |
| Browser | Left | Parent directory |
| Browser | F3 | Confirm deletion of a file or empty directory |
| Package | F1 / F2 | Confirm installation / show requirements |
| Preview | Left / Right | Previous / next page |
| Most screens | F6 / ON/C | Return; from the main screen, exit to the original OS |

File operations retain actual UTF-8 names. The small display font does not render
every Unicode character. Preview displays printable ASCII and uses a dot for
other bytes; it does not edit or convert the file.

## Copy and install

1. On first use, select **F4 — CREATE** and confirm. Files allocates 4 MiB from
   the original filesystem and creates `Inbox` and `Resources`. It refuses to
   replace an existing volume and does not format or expose the physical NAND.
2. Select **F1 — USB TRANSFER** and connect the cable. Open the FAT disk in the
   computer's normal file browser when it appears.
3. Copy packages into `Inbox` and ordinary resources into `Resources` or another
   directory. Wait for copying to finish.
4. Use the computer's **Eject / Safely Remove** action. Wait for the calculator
   to finish committing the disk and return from USB mode.
5. Open **F2 — INBOX**, inspect the name, version and requirements, and confirm
   installation. Launch the installed application from Apps.

This path uses the operating system's standard Mass Storage driver. It does not
require PC Manager or a third-party USB driver. Linux, Windows and macOS results
are recorded separately; protocol support does not replace testing each host.
In the emulator, USB/IP connects the emulated controller to a real kernel driver.
Copying a file never installs or executes it automatically. Calculator-side
exchange file operations are blocked while the computer owns the disk.

## File types and updates

| File | Meaning |
| --- | --- |
| `.axapp` | Complete original App message: name, initial workspace, Note, linked Program and independent AXF. Files imports and installs it after confirmation. |
| `.axf` | Independent executable and metadata; installation coordinates Apps Catalog. |
| `.axrt` | Runtime update validated and committed by Bootstrap; the next invocation uses the new Runtime. |
| `.hpapp` | Typed App body only; the filename supplies the name, without the full message's Note or Program. |
| Other files | Ordinary resources that applications read through explicit exchange paths. |

Same-ID workspaces share installed code. Updates preserve receiving workspaces,
settings, names, Notes and linked Programs. Unrelated name or identity conflicts,
and changed content at the same installed version are refused. A direct AXF
cannot downgrade the installed code. An older complete App workspace can reuse
the verified newer shared executable; its incoming code never replaces that
newer version. If code committed but Catalog coordination failed, retry the exact same file; there
is no need to delete a workspace or increase its version. Deleting a successfully
installed package from Inbox does not uninstall its application.

Large original App containers require more contiguous memory than a direct AXF.
Allocation failure preserves the source for retry. The main screen's free-space
figure belongs to the exchange volume; 128 MiB physical flash is not user capacity.
The current creation screen offers 4 MiB; the SDK supports other valid sizes.

### Capacity of the default volume

The Linux driver measured the following geometry for the default, newly created
exchange disk. FatFs chooses FAT12 at this size; the original calculator's FAT16
data volume remains the separate filesystem holding the container.

| Quantity | Bytes or geometry |
| --- | --- |
| Disk visible over USB | 4,194,304 bytes: 8,192 sectors of 512 bytes |
| Allocation unit | 2,048 bytes: four sectors per cluster |
| FAT data area | 4,169,728 bytes: 2,036 clusters |
| Free after creating `Inbox` and `Resources` | 4,165,632 bytes: 2,034 clusters |
| Additional private container header | 4,096 bytes, outside the USB disk |

Each file also uses whole clusters, and directory growth consumes space. The
backing file occupies the disk bytes plus its header in the original filesystem,
which has its own allocation overhead. Creating it requires that much original
free space. These numbers do not establish the maximum safe exchange size or the
physical calculator's remaining capacity. Transfer timings in the model include
USB/IP, emulation and storage commits and are not physical-device benchmarks.

The separately measured original Rev 19148 model has a 103.25 MiB logical data
drive containing a 96.9375 MiB FAT16 partition. Its file-data cluster pool is
101,498,880 bytes (96.796875 MiB), in 16 KiB clusters. These are total logical
capacities, not current free space or physical-device measurements. With that
cluster size, the 4 MiB exchange container plus its 4,096-byte header requires
257 original clusters, or 4,210,688 bytes of allocation. System regions,
translation-layer reserves and NAND spare bytes are not USB file capacity.
The [acceptance record](../acceptance/2.2.5.md#capacity-and-timing) distinguishes
this backing filesystem from the exchange disk and records the measurement scope.

## Recovery and original transfer

Unexpected disconnection marks the exchange volume for recovery and disables
calculator-side writes. Re-enter USB mode, copy out important files, check or
repair FAT with the computer's normal tools, then safely eject. The Runtime does
not silently reformat the volume. Stopping without ejecting asks for confirmation
and follows the same recovery rule.

If Files cannot inspect FAT free space, it shows **FREE SPACE NOT AVAILABLE**.
A valid exchange container can still enter USB mode for host-side repair.

Files is itself an AXF. If Catalog shows **NO RT**, restore a compatible AXRT
through the permanent Bootstrap's recovery path before using Files. Bootstrap
upgrades and complete removal remain separate system operations.

Original calculator **SEND** transfers App objects; received embedded code is
installed at first START. The checked Windows Connectivity Kit has no App-file
import menu. An internal `.hpapp` resource or successful calculator USB receive
does not establish such a menu. Use the exchange volume or original SEND; the
optional Manager also supports explicit App-object transfer and diagnostics.

[简体中文](../zh-CN/files.md) · [User manual](manual.md) ·
[SDK file contract](../development/file-services.md) ·
[App distribution](../development/native-app-distribution.md)
