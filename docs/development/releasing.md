# Publishing a release

The [release workflow](../../.github/workflows/release.yml) builds final user
packages from one immutable source commit. It publishes only after every required
job succeeds. Routine CI remains in [ci.yml](../../.github/workflows/ci.yml);
neither workflow downloads proprietary firmware or a prepared NAND state.

## Prepare the version

Finish and commit the maintained source, tests, documentation and selected
demonstrations. Update the project version, Runtime module version and Manager
version together. Add `docs/releases/MAJOR.MINOR.PATCH.md` with actual changes,
upgrade requirements, support boundaries and links to acceptance evidence.
Run the documented clean-checkout checks before choosing the release commit.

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
| Linux, Python 3.12 | Python lint, format, strict typing and unittest; checksum-verified ARM toolchain; one normal independent ARM build; C formatting, Clang, Catalog and Bootstrap gates; platform ZIP and Linux Manager ZIP |
| Linux, Python 3.14 | The complete Python quality and unittest tasks with the same lock file |
| Windows x64, Python 3.12 | Windows static typing, Manager protocol and HID ownership tests; Windows Manager ZIP |
| Publish | Exact three-package set, ZIP integrity, source/version/lock identity, required notices, public-content exclusions and combined checksums |

Each Manager bundler starts its actual frozen executable, loads its local HTTP
interface, inspects a synthetic AXF container and closes the server. It repeats
those checks after extracting the distributed ZIP into a separate directory.
The synthetic parser fixture is not an ARM execution test. The platform bundler
checks native build receipts and includes the standalone application SDK.
Original-OS and physical-device acceptance must still be described separately.

The build jobs have read-only repository access. Only the publishing job has
`contents: write`. Actions transfers contain the final ZIPs, expire after one
day and serve only the current release run. They are not the download archive.

## Public assets

For version 2.1.0, the release contains:

- `aspex-platform-2.1.0.zip`: independent AXRT and AXF files, Aspex Bootstrap
  objects, symbols, SDK, source receipts and required license notices.
- `aspex-manager-2.1.0-windows-x86_64.zip`: Windows desktop application, Python
  runtime, dependencies and notices.
- `aspex-manager-2.1.0-linux-x86_64.zip`: Linux desktop application and its host
  dependencies, suitable for use beside the separately prepared emulator.
- `release.json`: source/tag/version, dependency-lock hash and package identities.
- `SHA256SUMS`: SHA-256 values for the three ZIPs and `release.json`.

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

From a clean checkout of the chosen tag on Linux:

```sh
poetry sync --with bundle
poetry run python tools/release.py check --tag v2.1.0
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
poetry run python tools/release.py assemble --tag v2.1.0 \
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
