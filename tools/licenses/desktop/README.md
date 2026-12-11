# Desktop dependency notices

These are original upstream notices for the exact native dependencies used by
the supported desktop builds. `manifest.json` records source URLs, archive and
file checksums, component versions, and selected license alternatives.

The build copies the applicable notice groups into the desktop distribution.
`tools/native_licenses.py` matches the actual collected native inputs against
these profiles and records their original paths and hashes. The archive check
then verifies the complete native inventory and its packaged notices.

## Profiles

- Linux: CPython 3.12.16, Pillow 13.0.0, cryptography 50.0.0, and CFFI 2.1.1.
- Windows: CPython 3.12.10 and the same three wheel versions. The Python DLLs
  and extensions match the official Python embeddable distribution. Microsoft
  redistributables have separate version, checksum, and source requirements.
- Linux system libraries are identified from the build host's exact package
  ownership and accompanied by their original package copyright documents and
  every complete license text those documents reference. The UUID wrapper links
  to `libuuid.so.1`, owned by `libuuid1` from util-linux; its original BSD terms,
  author attribution and complete package notices are retained. On Windows the
  CPython `_uuid.pyd` wrapper calls the operating system's `rpcrt4.dll`, which is
  not redistributed. Both `_uuid` inputs are matched to the exact official
  interpreter distributions, alongside their complete CPython notices.

The wheel profiles cover Pillow's retained core extension and linked libraries,
cryptography's Rust extension, and CFFI's extension. Each native member was
checked against its official wheel and its wheel `RECORD` entry.

## Original texts

Notice files retain their original bytes. The manifest identifies the few
license comments extracted verbatim from upstream source files. Shared files
are referenced by more than one component when their original contents match.

The full Pillow wheel license and each package's own distribution notices are
also copied by the packager. The Pillow files here provide version-specific
source references for the retained JPEG and XZ libraries.

Cryptography's group includes the exact Rust standard-library notices and all
32 crates resolved by its source lockfile, including build dependencies. The
manifest distinguishes crates identified in native binary strings from the
complete source dependency list. Apache-2.0 is selected where offered; the LLVM
exception and Unicode terms are retained. Original optional MIT texts remain
for attribution. `self_cell` uses its Apache-2.0 alternative.

## Updating dependencies

Review a new native input against its official distribution and source version
before changing its profile. Record the archive checksum, member checksum,
component sources, and original notices, then run the normal desktop build and
archive validation on both supported platforms. Changed or unknown native
inputs fail the build until their profile is reviewed.
