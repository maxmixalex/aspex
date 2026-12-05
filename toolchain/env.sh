# Source after running toolchain/install.py. This only affects this shell.
ASPEX_TOOLCHAIN_ROOT="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)/sysroot"
export ASPEX_TOOLCHAIN_ROOT
export PATH="$ASPEX_TOOLCHAIN_ROOT/usr/bin:$PATH"
export PYTHONDONTWRITEBYTECODE=1
