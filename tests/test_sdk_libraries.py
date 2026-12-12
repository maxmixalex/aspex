"""Fail closed on optional library selection before invoking a compiler."""

from __future__ import annotations

import unittest

from sdk.build_libraries import LIBRARIES, requested, source_files


class LibrarySelection(unittest.TestCase):
    def test_unknown_or_duplicate_library_is_not_a_linker_argument(self) -> None:
        for value in (None, "unicode", ["-lunknown"], ["../unicode"], ["unicode", "unicode"], [1]):
            with self.subTest(value=value), self.assertRaises((ValueError, TypeError)):
                requested(value)

    def test_source_closures_include_only_requested_libraries(self) -> None:
        for name, sources in LIBRARIES.items():
            with self.subTest(name=name):
                self.assertEqual(requested([name]), [name])
                closure = source_files([name])
                self.assertTrue(set(sources).issubset(closure))
                self.assertTrue(all(not path.startswith("runtime/") for path in closure))
                for other, other_sources in LIBRARIES.items():
                    if other != name:
                        self.assertTrue(set(other_sources).isdisjoint(closure))


if __name__ == "__main__":
    unittest.main()
