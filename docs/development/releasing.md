# Publishing a release

The [release workflow](../../.github/workflows/release.yml) builds final user
packages from one immutable source commit. It publishes only after every required
job succeeds. Routine CI remains in [ci.yml](../../.github/workflows/ci.yml);
neither workflow downloads proprietary firmware or a prepared NAND state.

## Prepare the version

Finish and commit the maintained source, tests, documentation and selected
demonstrations. Update the project distribution version and the shared Manager
`VERSION` together. Set `[tool.aspex].runtime-version` in `pyproject.toml` to the
native AXRT version actually being shipped. Host-only maintenance releases may
retain an already accepted Runtime and Bootstrap; do not relabel their native
headers or rebuild them just to match a PC package version. The platform builder
and release verifier check the declared Runtime version against the AXRT bytes
and receipt. Add `docs/releases/MAJOR.MINOR.PATCH.md` with actual changes,
upgrade requirements, support boundaries and links to acceptance evidence.
Run the documented clean-checkout checks before choosing the release commit.

`apps/published.json` retains the executable identities from published platform
packages. The platform builder rejects different bytes for an already published
application ID/version, including changes introduced by relinking an unchanged
application against a newer SDK. Raise that application's version instead.
Append later published identities from their verified release assets; keep
existing records unchanged. The original 2.1.1 asset hash and source commit are
recorded with the initial entries.

There are two entry points:

- Push an annotated `vMAJOR.MINOR.PATCH` tag on that commit. This starts the
  workflow automatically and marks the release as a preview.
- Open **Actions → Release packages → Run workflow**, select the intended source
  ref and enter the proposed version tag. The workflow resolves the selected ref
  to the immutable commit recorded by that run. The tag may be new; it is created
  only by the publishing job after all checks pass. If it already exists, it must
  identify that same commit.

The workflow rejects a mismatched project version, missing release notes, a
dirty source checkout or an existing tag pointing elsewhere. Build receipts
retain the exact source revision. Leave **Mark this as a preview release**
selected while hardware support is still incomplete. A manual run rebuilds its
selected commit; it does not promote files from an unrelated CI run.

## What the workflow verifies

All jobs use the same resolved source commit. Poetry 2.5.2 installs dependencies
from the committed lock file; the development and bundle tool versions remain
locked there.

| Job | Required checks and output |
| --- | --- |
| Linux, Python 3.12.16 | Python lint, format, strict typing and unittest; checksum-verified ARM toolchain; one normal independent ARM build; C formatting, Clang, Catalog and Bootstrap gates; platform ZIP and Linux Manager ZIP |
| Linux, Python 3.14 | The complete Python quality and unittest tasks with the same lock file |
| Windows x64, Python 3.12.10 | Windows static typing, Manager protocol and HID ownership tests; Windows Manager ZIP |
| Publish | Exact three-package set, ZIP integrity, source/version/lock identity, required notices, public-content exclusions and combined checksums |

Each Manager bundler starts its actual frozen executable, loads its local HTTP
interface, checks the LCD PPM-to-PNG conversion and preserved pixels, inspects a
synthetic AXF container and closes the server. It repeats
those checks after extracting the distributed ZIP into a separate directory.
The synthetic parser fixture is not an ARM execution test. The platform bundler
checks native build receipts, verifies the exact recovery AXRT embedded in
Bootstrap, excludes test-only applications and binds every normal manifest AXF to
their reproduction records. It includes the standalone application SDK and
separate host Shell and ARM newlib evidence. Normal App/PPL wrappers are rejected. Both the
bundler and final release assembler require the original FatFs notice in
`licenses/LICENSE.FatFs`, alongside the newlib and GCC runtime notices.
Original-OS and physical-device acceptance must still be described separately.

For a native 3.0 release, bind the acceptance record to the exact Bootstrap,
AXRT, AXF and model hashes. Record the single Aspex entry, ALPHA+APPS, direct
file launch, return to the same resident Shell, migration and data preservation,
Runtime update/recovery and cold persistence separately from parser and ARM
boundary tests. The [development record](../acceptance/3.0.0.md) must not be
promoted to accepted solely because the build or an earlier candidate passed.
Record standard-host USB enumeration, FAT mount, actual file transfers, safe
eject, reconnect and return to stock HID separately from controller tests.
USB/IP may carry the real host driver's transactions; host edits to a disk
image do not establish mass-storage acceptance. Keep physical hardware and
each host operating system in their own result rows.

An AXRT used to establish the previous-version test environment is a development
input. A changed final AXRT needs a higher module version, followed by an actual
update through the built-in Shell and a cold boot. Do not bypass the Bootstrap's rejection of
different contents with the same installed version to make a test pass.

The build jobs have read-only repository access. Only the publishing job has
`contents: write`. Actions transfers contain the final ZIPs, expire after one
day and serve only the current release run. They are not the download archive.

## Desktop native dependencies and original notices

Desktop packaging supports the reviewed x86-64 CPython builds pinned in the
workflows: 3.12.16 on Ubuntu 24.04 and 3.12.10 on Windows 2022. These are packaging
profiles; the source project still supports Python 3.12 and later, and normal
Python tests include 3.14. An interpreter assembled with unrecorded static
dependencies is not a supported redistribution input.

`tools/native_licenses.py` reads the actual PyInstaller collection receipt.
Every collected ELF or PE file, including a dereferenced native-library alias,
must have an identified source, source checksum and original license notices.
The archive records those inputs in `licenses/native-components.json`, including
exact collection paths. Windows SDK redistributables must come from a Redist
location. Ubuntu shared libraries must be owned by the expected installed
package; its exact binary and source package versions, copyright file, referenced
complete license texts and available notices are copied. Python and wheel-native
bytes must match the reviewed profiles in
[`tools/licenses/desktop/manifest.json`](../../tools/licenses/desktop/manifest.json).
The selected original notices accompany that manifest inside the archive.

The Windows package targets Windows 10/11 x64. Its generated spec removes
`api-ms-win-core-*.dll`, `api-ms-win-crt-*.dll` and `ucrtbase.dll` between
Analysis and COLLECT because these are supplied by the operating system.
[Microsoft's deployment guidance](https://learn.microsoft.com/en-us/cpp/windows/universal-crt-deployment)
confirms that Windows 10/11 always uses its system Universal CRT. The build
subprocess searches only its Python installation, virtual environment and Windows
directories, excluding unrelated SDK/JDK entries from the host PATH. The Visual
C++ runtime DLLs remain packaged from their reviewed Python or SDK Redist
source; the original-source and checksum guard is unchanged.

The Manager only needs PPM input and PNG output for the calculator display.
Its freeze excludes unused terminal modules and Pillow's AVIF, WebP, color
management and Tk adapters. The actual frozen image conversion is tested before
and after ZIP extraction. This does not change the SDK's Pillow dependency.

To upgrade a desktop interpreter or a locked native wheel, inspect the actual
retained native inputs on both supported platforms. Obtain original notices from
the exact corresponding source releases, verify source checksums, then update
the reviewed profiles and workflow pins together. Do not substitute a general
Python or wheel license for a dependency's own copyright and terms. Unknown
native inputs or changed reviewed bytes stop packaging. Normal CI builds both
desktop packages and retains only their final ZIP, checksums and verification
receipt for one day, so this gate runs before a release is requested.

The release assembler checks inventory, native files and original-notice hashes
again using only the archive. A downloaded ZIP does not need access to the
builder's filesystem or the recipient's package database. This establishes
recorded input and notice coverage, not byte-for-byte reproducibility across
different host Python builds.

## Public assets

For distribution version `MAJOR.MINOR.PATCH`, the release contains:

- `aspex-platform-MAJOR.MINOR.PATCH.zip`: independent AXRT and four normal AXF
  files, Aspex Bootstrap with immutable recovery Runtime, symbols, standalone
  SDK, external example resource, scoped receipts and required license notices.
- `aspex-manager-MAJOR.MINOR.PATCH-windows-x86_64.zip`: optional Windows desktop application, Python
  runtime, dependencies and notices.
- `aspex-manager-MAJOR.MINOR.PATCH-linux-x86_64.zip`: optional Linux desktop application and its host
  dependencies, suitable for use beside the separately prepared emulator.
- `release.json`: source/tag/version, dependency-lock hash and package identities.
- `SHA256SUMS`: SHA-256 values for the three ZIPs and `release.json`.

The platform receipt and combined release manifest name the Runtime version
separately from the distribution tag. For example, the historical distribution
2.1.1 retained Runtime 2.1.0 (`module_version = 0x00020100`) and Bootstrap ABI 1.1.
Native 3.0 uses Bootstrap ABI 1.3 and application service ABI 1.7. Runtime changes
require their own native build and original-OS acceptance, even when the host
package changes too. Existing release notes retain their historical results.

The public packages contain no HP firmware, integrated firmware image, NAND,
ARM compiler, emulator binary, model source checkout or development cache.
An owner-specific emulator environment and any required GPL source companion
are separate deliverables, with their own inputs and distribution terms.

After downloading all five assets on Linux, verify them with:

```sh
sha256sum --check SHA256SUMS
```

Windows users can compare an individual file with `Get-FileHash -Algorithm SHA256`.
Checksums establish file identity; they do not independently authenticate a
different download source.

## Reproduce package creation locally

From a clean checkout of the chosen tag on Linux, set `ASPEX_TAG` to that
published tag (replace the version placeholder below):

```sh
poetry sync --with bundle
ASPEX_TAG=vMAJOR.MINOR.PATCH
poetry run python tools/release.py check --tag "$ASPEX_TAG"
poetry run poe python-check
poetry run python toolchain/install.py --download
poetry run python tools/project.py cpp-check --out build/release
poetry run python tools/bundle_platform.py --build-dir build/release --out dist/platform
poetry run python tools/bundle_manager.py --out dist/linux-manager
```

Build the Windows Manager on Windows from the same clean tag and lock file,
using the commands in the Windows release job. Keep the executable together
with its dependency directory and notices.

To assemble assets without publishing, put only the three final ZIPs under a
new, ignored directory such as `dist/incoming`, then run:

```sh
poetry run python tools/release.py assemble --tag "$ASPEX_TAG" \
  --incoming dist/incoming --out dist/release
```

The output directory must not already exist. Stale packages, mixed source
commits, dirty build receipts, missing files and unwanted intermediate inputs
stop assembly before publication. The GitHub publishing step uses
[`gh release create`](https://cli.github.com/manual/gh_release_create) with
`--target` set to the resolved source commit, the maintained notes file and an
explicit asset list. Existing-tag runs additionally require `--verify-tag`.
It never replaces
assets of an existing release. If publication fails after creating a draft,
inspect that incomplete draft before rerunning; do not overwrite a published
version with rebuilt files.
