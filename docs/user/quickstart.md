# Start with Aspex

Install the matching bundled Bootstrap ABI 1.4 on the supported original
Rev 19148 ARM environment. Ordinary sessions also support its ABI 1.3 prefix;
startup archive diagnostics require 1.4. The public archive is not a flashable firmware
image. Check [compatibility](compatibility.md) and [deployment](../installation.md)
for initial setup and the current acceptance boundary.

1. Open the original Apps Catalog and select **Aspex**, or press **ALPHA + APPS**.
   Both open the built-in Shell.
2. On genuine first use, choose and confirm a volume size: 32 MiB by default,
   16 MiB, 64 MiB or custom whole MiB. Wait for preparation/migration to finish.
   Cancelling or a migration error keeps originals and blocks RUN; use DISK to
   inspect space, create/grow the volume or retry migration.
3. Press **MORE** twice, then **DISK → USB TRANSFER**. Copy the supplied application
   AXFs into `Apps` and both `sdk.txt` and `sdk-large.dat` into `Resources` on the mounted disk.
4. Safely eject the USB volume on the computer. Wait for the Shell to regain
   ownership before accessing the files on the calculator.
5. Select an AXF in `/Apps` and press **RUN** or ENTER. F6 or ON in the supplied
   examples returns to the same Shell session.
6. Press ON/C in the main Shell, or use **Menu → Exit**, to return to the original OS.

For language, capacity display and default sorting, open **More → More → Setup**.
Changes take effect as a preview; **Save** stores them and **Back** cancels.
For [backup and recovery](backup-recovery.md) or [diagnostic applications](diagnostics.md),
use their task guides. The [settings guide](settings.md) explains native-font availability and Unicode input.

Applications are ordinary files. Moving or renaming an AXF retains private data
under its stable app ID in `/Data`. Copy shared resources and documents into
`/Resources` and `/Documents`; there is no per-app original App installation.

For Runtime updates, place an `.axrt` in `/System/Updates`, select it, confirm UPDATE,
then exit and reopen Aspex. This updates the external Runtime, not Bootstrap.
See the [Shell manual](manual.md) for controls and [files](files.md) for capacity,
copy/move and recovery behavior.
