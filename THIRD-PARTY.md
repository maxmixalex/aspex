# Third-party software and licensing

The existing root MIT license covers Aspex-owned Runtime, bootstrap, SDK adapter, tools, examples and documentation. It does not replace any third-party license or copyright notice.

## Source and build dependencies

| Component | Use | Source and license handling |
|---|---|---|
| EmuGII | HP 39gII/STMP3770 machine model | [Upstream](https://github.com/ExistOS-Team/EmuGII), pinned in `emulator/sources.lock.json`; GNU GPL version 2 or later |
| QEMU | ARM emulation and device framework | [Upstream](https://www.qemu.org/), pinned in the same lock; upstream file notices and GPL terms apply |
| Aspex emulator patches | Corrections to the above model | `emulator/patches/`; distributed under the applicable upstream GPL terms, not the root MIT license |
| ARM GCC/binutils | Compilation and linking | Pinned unmodified Debian packages in `toolchain/packages.json`; package copyright files are preserved during extraction |
| newlib | Standard C library linked by the optional C SDK | Pinned ARM library/header packages; original notices in `sdk/licenses/` |
| libgcc | Compiler support routines linked by the optional C SDK | GNU GPLv3 with the GCC Runtime Library Exception; texts in `sdk/licenses/` |
| libstdc++ / libsupc++ nano | Optional synchronous C++17 application runtime | Pinned in `toolchain/cpp-packages.json`; GNU GPLv3 with the GCC Runtime Library Exception. Runtime license texts and the Debian packaging notice are in `sdk/licenses/`; installed upstream headers retain their individual notices. |
| FatFs | FAT exchange filesystem linked into Runtime | [ChaN's FatFs](https://elm-chan.org/fsw/ff/), exact R0.16 patch2 files pinned in `storage/fatfs.lock.json`; permissive copyright and license notice in `storage/LICENSE.FatFs`, also included in binary platform packages |
| ISx format/decoder adaptation | Static extraction of the separately acquired HP installer | [lifenjoiner/ISx](https://github.com/lifenjoiner/ISx), MIT; preserved copyright and license in `tools/licenses/ISx-MIT.txt` |
| 7-Zip | External MSI/CAB extraction | Acquired separately; its distribution's licenses apply |
| Python and development packages | Build, image observation and formatting | Dependencies and complete versions are recorded in `pyproject.toml` and `poetry.lock`; each distribution retains its own license |

The emulator patch workflow reconstructs full corresponding source from public pinned repositories. `emulator/licenses/QEMU-COPYING` and `QEMU-LICENSE` retain the existing notices. If distributing an emulator binary, also satisfy its GPL source-distribution requirements; the Aspex source repository alone is not the full QEMU corresponding-source archive.

## PC Manager distributions

The optional `bundle` dependency group pins PyInstaller. Its original
`COPYING.txt`, including the bootloader exception and runtime-hook terms, is
included in each Manager package. The package also retains the Python license,
the installed notices for Pillow (including its bundled image libraries),
cryptography, cffi, pycparser and pyelftools, and the ISx notice for the included
extraction helper. These materials retain their own licenses; the root MIT
license does not replace them.

The reviewed native inputs and exact original notice sources are maintained in
[`tools/licenses/desktop/manifest.json`](tools/licenses/desktop/manifest.json).
They include CPython's incorporated-code notices, the Windows Python dependency
notices, cryptography's resolved Rust crate notices and Rust standard-library
notices, its embedded OpenSSL release, and the distinct libffi sources used by
the Linux and Windows cffi wheels. The original Pillow wheel license accompanies
the retained image libraries. Selected supplementary texts preserve the exact
terms of the reviewed versions. Unused terminal, AVIF, WebP, color-management and
Tk adapters are excluded from the Manager freeze.

On Ubuntu, each collected host library must belong to an approved installed
package. The bundler records its exact binary and source package versions and
copies the package copyright, referenced complete license texts and available
notices. This covers the actual collected libgcc, libstdc++, zlib, bzip2,
OpenSSL, libffi and liblzma inputs, rather than assuming that Python's license
covers them. The GCC Runtime Library Exception and GPL text also accompany the
compiler runtime libraries. Windows CRT files must be traceable to the reviewed
Python distribution or a redistributable SDK location, with the corresponding
Microsoft conditions.

The `licenses/` directory travels with the executable and its `_internal/`
dependencies. `licenses/native-components.json` binds every collected ELF/PE
file to its actual source path, checksums and original notices. Missing coverage
or changed reviewed inputs stop packaging and release assembly. `build.json`
identifies the source commit, dependency versions, Poetry lock checksum and
license-inventory checksum. Executable startup, local UI, actual PPM/PNG image
conversion and format-parser smoke checks remain separate from native-app or
USB execution.

The PC Manager archive contains no EmuGII/QEMU binary, model test framework,
ARM toolchain, HP firmware or NAND state. Those components have separate
acquisition and redistribution requirements.

## HP material

Original HP firmware, updater binaries, resources, integrated firmware images, NAND checkpoints and the Connectivity Kit remain HP material. They are not covered by the Aspex MIT license and are not redistributed in this repository. `firmware/inputs.lock.json` records acquisition references and checksums so a user can supply their own matching inputs.

Small original byte signatures and addresses in compatibility profiles are used to identify and verify the exact integration target. They are not substitutes for an original firmware distribution.

## Architectural references

[Ndless](https://github.com/ndless-nspire/Ndless), [arTIfiCE](https://github.com/YvanTT/arTIfiCE) and [HP-GCC / ARM Toolbox](https://sourceforge.net/projects/hpgcc/) inform the distinction between installation, a native execution environment and the developer SDK. Their Runtime implementations are not copied into Aspex.

The original [HP 39gII User's Guide](https://literature.hpcalc.org/official/hp39gii-ug-en.pdf) documents ordinary Apps Catalog and Program behavior. The Aspex adapters are based on the existing project's verified ARM firmware work; the manual does not itself document the private ARM ABI.
