# SPDX-License-Identifier: GPL-2.0-or-later
"""Expose only parser-proven positions in the current original input string."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path


def transform_errors(port: Path, change: Callable[[str, str, str], None]) -> None:
    change("include/eigen_cas.h", "#include <stddef.h>", "#include <stddef.h>\n#include <stdint.h>")
    change(
        "include/eigen_cas.h",
        "const char* eigen_error(void);",
        "const char* eigen_error(void);\n"
        "/* Byte offset of the scanner's failing token in this eval input, or UINT32_MAX.\n"
        " * EOF may equal input length. Domain/resource errors have no source position.\n"
        " * Import positions refer to the import string, not a later user expression. */\n"
        "uint32_t eigen_error_offset(void);",
    )
    change(
        "src/defs.h",
        '#include "prototypes.h"',
        '#include "prototypes.h"\nvoid eigen_record_parser_error(const char*);',
    )
    change(
        "port.cpp",
        "static int status;",
        "static int status;\nstatic const char* source_input;\n"
        "static size_t source_length;\nstatic uint32_t source_error = UINT32_MAX;",
    )
    change(
        "port.cpp",
        "  error_text[0] = 0;",
        "  error_text[0] = 0;\n  source_input = NULL; source_length = 0; source_error = UINT32_MAX;",
    )
    change(
        "port.cpp",
        "  run((char*)input);",
        "  source_input = input; source_length = len;\n  run((char*)input);\n"
        "  source_input = NULL; source_length = 0;",
    )
    change(
        "port.cpp",
        "void eigen_configure(size_t budget_bytes, size_t poll_limit) {\n  eigen_reset();",
        "void eigen_configure(size_t budget_bytes, size_t poll_limit) {\n  eigen_reset();\n"
        "  source_input = NULL; source_length = 0; source_error = UINT32_MAX;",
    )
    change(
        "port.cpp",
        "int eigen_display_answer(int approximate, char* output, size_t capacity) {",
        "int eigen_display_answer(int approximate, char* output, size_t capacity) {\n"
        "  source_error = UINT32_MAX;",
    )
    # The old scanner echoed input before reporting syntax errors. With a full
    # input that echo could itself overflow the result buffer and hide the
    # actual parser error. The product reports eigen_error(), so record the
    # exact offending token and preserve the original error message directly.
    scanner = (port / "src/scan.cpp").read_text()
    start = scanner.index("void\nerror(char *errmsg)\n{")
    end = scanner.index("\n}\n", start) + 3
    change(
        "src/scan.cpp",
        scanner[start:end],
        "void\nerror(char *errmsg)\n{\n"
        "    eigen_record_parser_error(token_str);\n    stop(errmsg);\n}\n",
    )
    path = port / "port.cpp"
    path.write_text(
        path.read_text()
        + """
uint32_t eigen_error_offset(void) { return source_error; }
void eigen_record_parser_error(const char* token) {
  /* Integration rules/startup strings are separate objects. Integer bounds
   * checks avoid undefined subtraction/comparison of unrelated C pointers. */
  uintptr_t address = (uintptr_t)token, first = (uintptr_t)source_input;
  if (source_input && address >= first && address - first <= source_length)
    source_error = (uint32_t)(address - first);
}
"""
    )
