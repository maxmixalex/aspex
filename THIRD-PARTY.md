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

The Linux bundler additionally copies the host notices for collected libgcc,
libstdc++ and zlib libraries, together with the GCC Runtime Library Exception
and GPL text. The `licenses/` directory travels with the executable and its
`_internal/` dependencies. `build.json` identifies dependency versions and the
Poetry lock checksum. It records executable startup, local UI and format-parser
smoke checks separately from native-app or USB execution.

The PC Manager archive contains no EmuGII/QEMU binary, model test framework,
ARM toolchain, HP firmware or NAND state. Those components have separate
acquisition and redistribution requirements.

## HP material

Original HP firmware, updater binaries, resources, integrated firmware images, NAND checkpoints and the Connectivity Kit remain HP material. They are not covered by the Aspex MIT license and are not redistributed in this repository. `firmware/inputs.lock.json` records acquisition references and checksums so a user can supply their own matching inputs.

Small original byte signatures and addresses in compatibility profiles are used to identify and verify the exact integration target. They are not substitutes for an original firmware distribution.

## Architectural references

[Ndless](https://github.com/ndless-nspire/Ndless), [arTIfiCE](https://github.com/YvanTT/arTIfiCE) and [HP-GCC / ARM Toolbox](https://sourceforge.net/projects/hpgcc/) inform the distinction between installation, a native execution environment and the developer SDK. Their Runtime implementations are not copied into Aspex.

The original [HP 39gII User's Guide](https://literature.hpcalc.org/official/hp39gii-ug-en.pdf) documents ordinary Apps Catalog and Program behavior. The Aspex adapters are based on the existing project's verified ARM firmware work; the manual does not itself document the private ARM ABI.
