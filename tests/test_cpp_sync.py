"""C++ views and the real C++ application against concurrent ID6 ownership."""

from __future__ import annotations

import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


class CppSynchronizationContracts(unittest.TestCase):
    def test_typed_view_rejects_a_different_backing_item_size(self) -> None:
        source = r"""
#include "aspex_sync.hpp"
#include <cassert>
static unsigned calls;
extern "C" ax_status ax_sync_queue_put(ax_sync_queue*, const void*, ax_u32) {
  ++calls;
  return AX_E_BUSY;
}
extern "C" ax_status ax_sync_queue_get(ax_sync_queue*, void*, ax_u32) {
  ++calls;
  return AX_E_BUSY;
}
int main() {
  ax_sync_queue state{};
  state.item_bytes = sizeof(std::uint32_t);
  std::uint64_t wide = UINT64_C(0x1122334455667788);
  aspex::queue<std::uint64_t> wrong(state);
  assert(wrong.put(wide) == AX_E_ARGUMENT);
  assert(wrong.get(wide) == AX_E_ARGUMENT);
  assert(wide == UINT64_C(0x1122334455667788) && calls == 0);
  std::uint32_t value = 42;
  aspex::queue<std::uint32_t> right(state);
  assert(right.put(value) == AX_E_BUSY && right.get(value) == AX_E_BUSY);
  assert(value == 42 && calls == 2);
}
"""
        with tempfile.TemporaryDirectory(prefix="aspex-cpp-sync-type-") as temporary:
            directory = Path(temporary)
            path = directory / "contract.cpp"
            path.write_text(source)
            binary = directory / "contract"
            command = [
                os.environ.get("CXX", "c++"),
                "-std=c++17",
                "-Wall",
                "-Wextra",
                "-Werror",
                "-I" + str(ROOT / "sdk/include"),
                "-I" + str(ROOT / "services/include"),
                str(path),
                "-o",
                str(binary),
            ]
            result = subprocess.run(
                command, capture_output=True, text=True, check=False, timeout=60
            )
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            result = subprocess.run(
                [str(binary)], capture_output=True, text=True, check=False, timeout=10
            )
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            path.write_text(
                '#include "aspex_sync.hpp"\n'
                "struct Item { Item(const Item&); int payload; };\n"
                "int main() { ax_sync_queue raw{}; aspex::queue<Item> view(raw); }\n"
            )
            result = subprocess.run(
                command, capture_output=True, text=True, check=False, timeout=60
            )
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("Queue items must permit byte copying", result.stderr)

    def run_contract(self, sanitizer: str) -> None:
        with tempfile.TemporaryDirectory(prefix="aspex-cpp-sync-") as temporary:
            output = Path(temporary)
            flags = [
                "-Wall",
                "-Wextra",
                "-Werror",
                "-O1",
                "-g",
                "-pthread",
                "-fsanitize=" + sanitizer,
                "-fno-omit-frame-pointer",
                "-I" + str(ROOT / "sdk/include"),
                "-I" + str(ROOT / "services/include"),
            ]
            objects = []
            for name in ("sdk/src/ax_sync.c", "sdk/src/ax_ui.c", "sdk/tests/sync_example_test.c"):
                target = output / (Path(name).stem + ".o")
                command = [
                    os.environ.get("CC", "cc"),
                    "-std=c11",
                    *flags,
                    "-DASPEX_TEST_CPP_SYNC",
                    "-c",
                    str(ROOT / name),
                    "-o",
                    str(target),
                ]
                result = subprocess.run(
                    command, capture_output=True, text=True, check=False, timeout=60
                )
                self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
                objects.append(str(target))
            binary = output / "cpp-sync"
            command = [
                os.environ.get("CXX", "c++"),
                "-std=c++17",
                "-fno-exceptions",
                "-fno-rtti",
                "-fno-threadsafe-statics",
                "-fno-use-cxa-atexit",
                *flags,
                "-no-pie",
                "-DASPEX_CPP_SYNC_NO_ENTRY",
                str(ROOT / "sdk/examples/cpp-sync/main.cpp"),
                *objects,
                "-o",
                str(binary),
            ]
            result = subprocess.run(
                command, capture_output=True, text=True, check=False, timeout=60
            )
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            result = subprocess.run(
                [str(binary)],
                capture_output=True,
                text=True,
                check=False,
                timeout=40,
                env=dict(os.environ, ASAN_OPTIONS="detect_leaks=0", TSAN_OPTIONS="halt_on_error=1"),
            )
            if (
                sanitizer == "thread"
                and "FATAL: ThreadSanitizer: unexpected memory mapping" in result.stderr
            ):
                self.skipTest("Host address-space layout cannot run ThreadSanitizer")
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            self.assertIn("retained join/create", result.stdout)

    def test_cpp_completion_cancel_and_ownership_failures(self) -> None:
        self.run_contract("address,undefined")

    @unittest.skipUnless(sys.platform.startswith("linux"), "Linux ThreadSanitizer adapter")
    def test_cpp_data_races(self) -> None:
        self.run_contract("thread")


if __name__ == "__main__":
    unittest.main()
