"""Exercise the target C barrier against distinct original-service results."""

from __future__ import annotations

import os
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


class StockStorageTest(unittest.TestCase):
    def test_order_and_original_error_codes(self) -> None:
        with tempfile.TemporaryDirectory(prefix="aspex-storage-test-") as temporary:
            directory = Path(temporary)
            (directory / "stock19148_profile.h").write_text(
                "#include <stdint.h>\n"
                "int32_t test_cache_flush(void);\n"
                "int32_t test_media_flush(void);\n"
                "#define AX19148_STORAGE_CACHE_FLUSH ((uintptr_t)test_cache_flush)\n"
                "#define AX19148_STORAGE_MEDIA_FLUSH ((uintptr_t)test_media_flush)\n"
            )
            (directory / "stock_profile.h").write_text(
                '#include "stock19148_profile.h"\n#define AX_STOCK(role) AX19148_##role\n'
            )
            harness = directory / "check.c"
            harness.write_text(
                """
#include <assert.h>
#include <stdint.h>
#include "stock_storage.h"
static int32_t cache_status, media_status;
static unsigned phase;
int32_t test_cache_flush(void) { assert(phase == 0); phase = 1; return cache_status; }
int32_t test_media_flush(void) { assert(phase == 1); phase = 2; return media_status; }
static void check(int32_t cache, int32_t media, int32_t expected, unsigned steps) {
    cache_status = cache; media_status = media; phase = 0;
    assert(ax_stock_storage_sync() == expected);
    assert(phase == steps);
}
int main(void) {
    check(0, 0, 0, 2);
    check((int32_t)0xF0305008u, 0, (int32_t)0xF0305008u, 1);
    check((int32_t)0xF0305008u, (int32_t)0xF022006Au, (int32_t)0xF0305008u, 1);
    check(0, (int32_t)0xF022006Au, (int32_t)0xF022006Au, 2);
    check(7, 0, 7, 1);
    check(0, 9, 9, 2);
    return 0;
}
"""
            )
            binary = directory / "check"
            subprocess.run(
                [
                    os.getenv("CC", "cc"),
                    "-std=c11",
                    "-Wall",
                    "-Wextra",
                    "-Werror",
                    "-I" + str(directory),
                    "-I" + str(ROOT / "integration"),
                    str(ROOT / "integration/stock_storage.c"),
                    str(harness),
                    "-o",
                    str(binary),
                ],
                check=True,
                capture_output=True,
                text=True,
            )
            subprocess.run([str(binary)], check=True, capture_output=True, text=True)


if __name__ == "__main__":
    unittest.main()
