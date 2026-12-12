# Runtime-library notices

Aspex's standard-C target links the newlib and GCC runtime archives selected by
the cross compiler. The libraries are downloaded/extracted by the toolchain
installer; their source or archive contents are not copied into the Aspex repo.
The application build report records the SHA-256 of both linked archives.

- `newlib.txt` is the complete copyright/license notice from the pinned Debian
  `libnewlib-arm-none-eabi` 4.5.0.20241231-1 package. It includes the notices and
  acknowledgements required by the different newlib source contributions.
- `gcc-runtime-exception.txt` is GCC's unmodified `COPYING.RUNTIME`, version 3.1,
  fetched from the GCC 14.2.0 release tree. `GPL-3.txt` contains the GPLv3 text.
  The exception describes the terms for combining eligible compiled independent
  modules with covered GCC runtime code. These files are not an exception for
  unrelated third-party libraries.
- `gcc-debian-packaging.txt` covers the Debian package integration only. It is
  deliberately kept separate from the runtime library's license.

Applications distributing linked newlib/GCC runtime code should retain these
notices with their distribution, alongside the application's own license.
The Aspex SDK source is governed by the repository's license.

Primary references:

- [GCC COPYING.RUNTIME](https://gcc.gnu.org/git/?p=gcc.git;a=blob_plain;f=COPYING.RUNTIME;hb=releases/gcc-14.2.0)
- [GCC runtime exception text](https://gcc.gnu.org/onlinedocs/libstdc++/manual/license.html)
- [Pinned package manifest](https://github.com/maxmixalex/aspex/blob/main/toolchain/packages.json)

The optional C++ profile additionally selects pinned `libstdc++_nano.a` and
`libsupc++_nano.a`. Their GNU runtime terms use the included GPLv3 and GCC Runtime
Library Exception texts. The selected upstream headers retain their individual
notices in the separately installed dependency tree.
`libstdcxx-debian-packaging.txt` covers only that Debian package integration;
it does not replace the library or header licenses. Exact package versions and
archive hashes are in `toolchain/cpp-packages.json`.
