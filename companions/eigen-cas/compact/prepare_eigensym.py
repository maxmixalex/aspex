# SPDX-License-Identifier: GPL-2.0-or-later
"""Bind the owned numerical leaf without longjmp across an overlay call."""

from collections.abc import Callable
from pathlib import Path


def transform_eigensym(port: Path, change: Callable[[str, str, str], None]) -> None:
    (port / "src/eigen.cpp").write_text(
        (Path(__file__).parent / "eigensym_adapter.cpp").read_text()
    )
    change("port.cpp", "void eigen_poll(void) {", "int eigen_poll_status(void) {")
    change("port.cpp", '    stop((char*)"work limit reached");', "    return EIGEN_LIMIT;")
    change("port.cpp", '    stop((char*)"cancelled");', "    return EIGEN_CANCELLED;")
    change(
        "port.cpp",
        "}\nvoid* eigen_malloc(size_t n) {",
        "  return EIGEN_OK;\n}\n"
        "void eigen_poll(void) {\n"
        "  int result = eigen_poll_status();\n"
        "  if (result != EIGEN_OK)\n"
        '    stop((char*)(result == EIGEN_LIMIT ? "work limit reached" : "cancelled"));\n'
        "}\nvoid* eigen_malloc(size_t n) {",
    )
