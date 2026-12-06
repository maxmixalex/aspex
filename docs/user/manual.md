# Aspex user manual

## What Aspex does

Aspex runs independently built ARM applications inside the HP 39gII's original
operating system. A graphical application has an entry in the original Apps
Catalog. Start it there, use its displayed controls, and exit back to the
calculator. Programs written in HP PPL can also call native functions through
`ASPEX(id,a,b)`.

The current native execution target is Rev 19148 in the maintained EmuGII model.
See [Compatibility](compatibility.md) before using a physical calculator. The
Windows Manager and the developer tools have different purposes: ordinary users
do not need ARM GCC to inspect or transfer a supplied application package.

## The three installed parts

| Part | What it provides | How it changes |
| --- | --- | --- |
| Bootstrap | The original OS hooks, persistent native App class and recovery entry points | Currently installed with a verified modified system image in the emulator |
| Runtime (`.axrt`) | Application loading, package management and system services | Updated through Files; Bootstrap retains the recovery installation path |
| Application (`.axf`) | A program such as GraphPad | Installed or updated independently of Runtime and firmware |

Installing an application does not rebuild firmware. Updating Runtime does not
replace applications or their private files. The Bootstrap remains present when
Runtime is disabled or removed, so the OS can still recognize persisted native
App objects and recovery commands.

Aspex 2.2 requires Bootstrap ABI 1.2 and Runtime 2.2 or later. Older environments
need the matching Bootstrap update as well as the new AXRT. The Bootstrap rejects
older Runtime banks, including rollback candidates, because their Catalog
coordination can discard a received package's pending executable. Existing ABI
1.0–1.5 AXF applications retain their published interfaces.

## Applications

### Install

For a compatible environment, use [Aspex Files](files.md): enter USB mode, copy
one complete `.axapp` or independent `.axf` into Inbox, safely eject, inspect the
package and confirm installation. A complete App package includes its own code;
the receiver does not need that AXF preinstalled. Original SEND also carries code
when needed, with installation deferred to first START. An application ID is its
persistent identity; the same ID identifies an update even if its display name
differs. PC Manager remains an optional inspection and compatibility tool.

#### Optional Manager and recovery carriers

In a configured emulator session, choose **Install selected package**. Manager
transfers bounded ordinary Programs, runs them through the original Program
Catalog, verifies the results and saves the OS state. It then starts the saved
environment so the app can be opened from Apps.

**Prepare installation files** exports those numbered Program sources and a
`.stream.json` manifest without running them. They reuse one Program name, so
each part must run before the next source replaces it. A successful USB
transfer alone does not prove that an installer executed.

Physical native installation currently stops before any Program is sent. The
hardware USB identity does not establish that a matching Bootstrap is present.
The alternative multi-name Program chain remains experimental after a large
Runtime transfer failed in the model. The [Windows guide](windows.md#work-with-a-package)
describes the current PC workflow.

This workflow requires an already compatible Bootstrap and Runtime. It is not a
way to install Aspex on an unsupported stock calculator. The complete verified
emulator procedure is linked from the [emulator guide](emulator.md).

After installation, press **Apps**, find the application's display name and
choose **START**. A native function package intended only for HP PPL need not
create a graphical Catalog entry.

### Update

Save your work, exit the application and install a newer AXF with the same app ID.
The loader checks the complete package before publishing it. The original Apps
entries are reconciled with the new package's version, description and icon.
Existing workspace names and user notes are preserved.

Downgrades and different content with the same installed version are rejected.
If code committed but Catalog coordination failed, Files can retry the exact
same bytes and repair the directory without rewriting committed code or deleting
a workspace. Keep the original error and inspect the final result; a failed
persistence operation is still an error.

### Disable or delete

Disabling an application keeps its package and data but prevents execution.
Re-enabling it restores execution. In Manager's emulator mode, choose the action
under **Manage an installation**, enter the application ID and select
**Run management operation**. Wait for the verified operation and original OS
save to complete. Physical mode offers **Prepare management Program** and
creates local source only.

The original Apps **DELETE** action removes the selected workspace. If other
saved workspaces of that native application remain, they remain usable.
Deleting its final workspace also uninstalls the GUI package. Explicit package
removal removes all of that application's Catalog copies.

Private application files are retained by default. Reinstalling the same app ID
can recover them. Removing a package therefore does not mean erasing every byte
of its personal data. An application's own export/reset function is the best
place to manage its data when it supplies one.

## Workspaces and personal data

Original Apps **SAVE** creates another named workspace for the same installed
package. Each workspace has its own visible name, note, associated Program and
original App settings. Updating the package updates all its workspaces.

Applications choose among three explicit storage scopes:

| Scope | SAVE behavior | DELETE / uninstall behavior |
| --- | --- | --- |
| Shared app-private files | All workspaces of the same app ID see the same files | Retained when a workspace or package is removed |
| Workspace files, available in ABI 1.5 | SAVE copies the current contents; subsequent edits belong to the selected workspace | Removed with that App workspace |
| `exchange:/` resources, available in ABI 1.6 | Shared by explicit path rather than copied by SAVE | Retained until explicitly deleted from the exchange volume |

A separate Catalog row does not change the storage policy of an older app.
GraphPad currently uses shared app-private storage, so its SAVE copies share
saved drawings. See [GraphPad's guide](../graphpad.md). An application must opt
into the workspace API to keep independent data in each original App object.

The supplied **Tally** example demonstrates both scopes. **F1** increases its
shared counter, **F2** increases the current workspace counter, and **F5** saves
them. Exit, use original Apps **SAVE** to make a named copy, and open that copy.
After changing and saving it, the shared counter is visible in both workspaces;
the workspace counter changes only in the copy. **F6** or **ON/C** exits without
automatically saving. The two saves are independent: a failure is reported even
if one succeeded.

Workspace files are stored inside the original App object's serialized body.
With Bootstrap ABI 1.2 and Runtime 2.2, original **SEND** can include the independent
AXF when needed. A complete exported `.axapp` carries code, workspace, name, Note
and linked Program. Runtime itself and shared app-private files are not included.
The destination needs a compatible Aspex platform; physical calculator-to-
calculator acceptance remains separate from model tests. Back up data outside
the App object independently. Developers can read the exact
[workspace storage contract](../development/workspace-storage.md).

## Back up and restore

Use the backup that matches what you want to preserve:

| Backup | Includes | Does not establish |
| --- | --- | --- |
| PC Manager stock-object backup | Exact data returned by the supported original F8 object transfer | Complete native files, all App workspace/global state, firmware or NAND recovery |
| HP Connectivity Kit exports | Objects actually supported by that Kit version, including Programs, notes, lists and matrices | App-file import, a complete physical image or native private-file export |
| Complete `.axapp` export | Original App name, workspace, Note, Program and necessary AXF | Runtime, shared app-private files or all exchange resources |
| Stopped emulator NAND checkpoint | That emulator's complete firmware and user state at one timestamp | A physical calculator backup or a data-preserving uninstall |

Keep the original backup file and its receipt together. Inspect several
representative exports before making changes. An Apps screenshot or a list of
names is an inventory, not a backup of the contents.

Restoring an old emulator checkpoint also restores old user data. Prefer
application-level recovery or Runtime rollback when you want to preserve newer
work. If a physical recovery procedure is needed, stop and use the
[hardware procedure](../hardware/first-device-check.md); there is not yet an
accepted general Aspex firmware recovery flow for real units.

## Runtime updates and recovery

Copy a newer AXRT through USB, safely eject, then confirm it in Files. Bootstrap
validates and commits the update; the current invocation finishes on its loaded
Runtime, and the next invocation uses the new one. The retained previous version
provides a recovery option while Bootstrap remains installed. If Runtime is
missing or cannot launch Files, use Bootstrap's recovery carrier path.

| Operation | Result |
| --- | --- |
| Disable Runtime | Stop native execution while retaining recovery banks, packages and data |
| Roll back Runtime | Validate and republish a retained Runtime that meets the Bootstrap's minimum version |
| Remove Runtime | Disable it and remove owned Runtime payload/staging files; keep applications and personal files |
| Reinstall Runtime | Restore the native execution path through the existing Bootstrap |
| Restore pure stock firmware | Requires a separate migration of native App objects and stored references to extended commands |

Removing Runtime is the supported lightweight removal operation in the model.
It leaves the Bootstrap. The model's complete-stock restoration additionally
verifies and archives native objects, migrates saved command bindings, and uses
the original updater for system-only replacement. Native workspaces become
original Function placeholders: their original serialized bodies survive in the
recovery archive, while shared private files remain on the original data volume.
Retain that archive to restore native workspace data later. This is a separate
[migration procedure](../development/bootstrap-migration.md), not a physical
Rev 17818 deployment or a rollback to an old NAND snapshot.

## When something fails

Keep the original error message, package filename and selected firmware version.
An interrupted transfer does not prove that the new version became active. Save
the session report, inspect the installed state and use the retained active
version while resolving the failure.

If an application reports a save failure, keep the existing saved file and any
working backup. GraphPad writes an alternate bank and verifies it; its previous
valid save remains useful. A displayed **ERROR** must not be treated as **SAVED**.

For a missing Catalog entry, unsupported package or lost emulator changes, use
the focused steps in the [FAQ](faq.md). Do not erase calculator memory or accept
a firmware format prompt as a generic troubleshooting step.

## Programming interfaces

Most users can use Apps Catalog and Files. The optional PC Manager retains
inspection, object backup and diagnostic workflows. HP PPL programmers can keep
using `ASPEX(id,a,b)`. The complete `ASPEXCTL` and `ASPEXRT` command tables are in
the [management reference](../installation.md); the [C SDK](../../sdk/README.md)
describes native application development.
