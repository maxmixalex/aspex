# Aspex questions

**Where are my applications?** Open the single **Aspex** entry or press
**ALPHA + APPS**. AXFs appear as ordinary files in the built-in Shell, normally
under `/Apps`. Select one and press RUN. App return restores the same Shell
session; ON exits Shell to the original OS.

**Do I need an installer Program or Aspex Files AXF?** The current Runtime contains
the Shell. Normal applications are direct FAT AXFs. Old App envelopes and Program
carriers are historical migration formats, not current installation steps.

**What survives an AXF rename, move or deletion?** Private data stays in
`/Data/<application ID>/`; public documents and resources keep their paths.
Deleting the executable does not delete these files. Same-ID applications share
private data. Back up the relevant directories as well as the executable.

**Why is RUN blocked after migration fails?** Native preparation preserves old
data and prevents an app from racing an incomplete migration. Disk and file
operations remain available. Check free space, use CREATE/GROW when appropriate,
then DISK → RETRY DATA MIGRATION. Successful create/grow also retries it.

**Why is the volume smaller than the nominal NAND?** A new volume defaults to
32 MiB; legacy volumes can remain 4 MiB. Growth depends on actual original storage
free space, and old geometry may need room for both old and new containers.
Shell reports errors without silently treating nominal capacity as available.

**Can I access files while USB is connected?** USB transfer mode gives the host
exclusive ownership. Safely eject before returning to device file access. Merely
closing a host window is not a successful eject.

**How do I update Runtime?** Select an AXRT, review and confirm UPDATE, then leave
and reopen Aspex. Bootstrap retains its immutable recovery Runtime. An AXF is an
application file and cannot be substituted for AXRT.

**Does this establish physical HP 39gII support?** Current work targets the
maintained Rev 19148 original-OS model. Final integration and host USB results
are recorded separately. Physical Rev 17818/19148 native deployment remains
unaccepted. See [compatibility](compatibility.md) and
[current model media](../media/3.1/README.md).

**Can I completely uninstall Aspex or use threads, CPU clock control or original math objects?**
Those are not supplied as ordinary application/user operations. The archive helper
and diagnostic finalizer do not perform full removal. See [backup and recovery](backup-recovery.md)
and the [SDK service contract](../../sdk/native-services.md) for the actual boundaries.
