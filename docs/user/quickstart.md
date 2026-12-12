# Start with Aspex

These steps start after the matching Aspex environment is installed and the
original system is running. Initial physical-device adaptation is still in
progress; the public archive is not an installer for an arbitrary calculator.
For a supplied Windows test package, start with the
[short read-only guide](windows-readonly.md). Build and review commands in
[deployment](../installation.md) are maintainer reference, not user setup steps.

1. Open the original Apps Catalog and select **Aspex**, or press **ALPHA + APPS**.
   Both open the built-in Shell.
2. On first use, the bundled Runtime is restored automatically if needed.
   At **Create disk size**, **32 MiB (default)** is already selected: press
   **F1 / Enter**, then **F1 / Enter** again on the creation confirmation.
   Wait for preparation to finish. Existing disks skip this step; do not create
   another one. **F6** cancels. Other sizes are selected with Up/Down.
3. Press **MORE** twice, then **DISK → USB TRANSFER**. Copy the supplied
   `Apps`, `Resources` and `Documents` folders to the USB volume, preserving
   their directory layout. Copy only the application package for your firmware revision.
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
