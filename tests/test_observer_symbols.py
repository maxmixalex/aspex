"""Exercise real ELF local-symbol ownership, including basename collisions."""

from __future__ import annotations

import os
import subprocess
import tempfile
import unittest
from pathlib import Path

from emulator.symbols import local_function


class ObserverSymbols(unittest.TestCase):
    def build(self, directory: Path, same_name: bool) -> Path:
        sources = []
        for name, number in (("first", 11), ("second", 29)):
            source = directory / name / ("same.c" if same_name else name + ".c")
            source.parent.mkdir()
            source.write_text(
                f"static int draw(int x) {{ return x + {number}; }}\n"
                f"int {name}(int x) {{ return draw(x); }}\n"
            )
            sources.append(source)
        main = directory / "main.c"
        main.write_text(
            "int first(int); int second(int);\n"
            "int main(void) { return first(0) + second(0) != 40; }\n"
        )
        output = directory / "symbols"
        subprocess.run(
            [os.environ.get("CC", "cc"), "-O0", *map(str, sources), str(main), "-o", str(output)],
            check=True,
            capture_output=True,
        )
        return output

    def test_same_local_name_has_distinct_source_owned_addresses(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            path = self.build(Path(temporary), False)
            first = local_function(path, "first.c", "draw")
            second = local_function(path, "second.c", "draw")
            self.assertEqual(first[0], second[0])
            self.assertNotEqual(first[1], second[1])
            self.assertGreater(first[2], 0)
            with self.assertRaises(ValueError):
                local_function(path, "absent.c", "draw")

    def test_repeated_source_basename_is_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            path = self.build(Path(temporary), True)
            with self.assertRaises(ValueError):
                local_function(path, "same.c", "draw")
