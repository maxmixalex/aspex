# ARM toolchain

`packages.json` pins the compiler, binutils, newlib headers and ARM newlib libraries by exact Debian package version, byte count and SHA-256. The compiler is GCC 14.2.1 for `arm-none-eabi`; applications target ARM926EJ-S, little-endian ARM EABI5 with software floating point.

The packages run on Linux x86-64 with glibc 2.38 or newer. See [host prerequisites](../docs/building.md). A successful `gcc --version` alone does not prove that `cc1` and the linker can load their shared libraries; the complete build exercises all of them.

```sh
python toolchain/install.py --download
export PATH="$PWD/toolchain/sysroot/usr/bin:$PATH"
python reproduce.py --out build/reproduced
```

For an offline installation, place the four unchanged `.deb` files in `toolchain/packages/`, then omit `--download`. `--packages` and `--destination` accept alternative directories. Extraction verifies the input hashes and uses one decompression thread. It preserves package copyright and license files.

`toolchain/env.sh` is an optional Bash convenience script. Build tools also accept an explicit compiler prefix. Do not commit the package archives, extracted sysroot or receipt generated inside it.

The optional standard C SDK uses the ARM libraries in `usr/lib/arm-none-eabi/newlib`; those are provided by `libnewlib-arm-none-eabi`, not by the header-only package. Newlib's licenses and the GCC Runtime Library Exception are retained under `sdk/licenses/`.
