# SPDX-License-Identifier: GPL-2.0-or-later
"""Add the synchronous read-only Ans formatter to a generated compact port."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path


def transform_display(port: Path, change: Callable[[str, str, str], None]) -> None:
    here = Path(__file__).parent
    for source, target in (
        ("display.cpp", "compact_display.cpp"),
        ("display.h", "compact_display.h"),
    ):
        (port / "src" / target).write_text((here / source).read_text())
    change(
        "src/defs.h",
        '#include "prototypes.h"',
        '#include "prototypes.h"\n#include "compact_display.h"',
    )
    change(
        "include/eigen_cas.h",
        "int eigen_export_session(char* output, size_t capacity);",
        "int eigen_export_session(char* output, size_t capacity);\n"
        "/* Display the saved result without publishing LAST or reading current user bindings.\n"
        " * approximate is 0 (exact) or 1 (numeric literals and pure elementary functions).\n"
        " * Every failure preserves the full session; output is empty on display failure.\n"
        " * All temporary allocations remain charged to the configured heap budget. */\n"
        "int eigen_display_answer(int approximate, char* output, size_t capacity);\n"
        "/* Terminal phase rendering after an independent serialized session is retained.\n"
        " * Consumes the evaluator state on success or failure. Only statistics and reset\n"
        " * are permitted afterwards; caller must reset before any further evaluation. */\n"
        "int eigen_finish_answer(int approximate, char* output, size_t capacity);\n"
        "/* Print one existing user binding as complete editable source, without evaluation.\n"
        " * name is an exact byte span; no name is created and LAST never changes.\n"
        " * Binary64 uses round-trip precision; strings outside the editor's printable\n"
        " * grammar fail without exposing the private value codec. All failure output is empty. */\n"
        "int eigen_display_variable(const char* name, size_t length, char* output, size_t capacity);",
    )
    change(
        "src/eval.cpp",
        "void\neval_sym(void)\n{",
        "void\neval_sym(void)\n{\n    if (eigen_display_active) { push(p1); return; }",
    )
    change(
        "src/eval.cpp",
        "void\neval_cons(void)\n{",
        "void\neval_cons(void)\n{\n"
        "    if (eigen_display_active && !eigen_display_pure(p1)) { push(p1); return; }",
    )
    for signature in ("set_binding(U *p, U *q)", "set_binding_and_arglist(U *p, U *q, U *r)"):
        change(
            "src/symbol.cpp",
            signature + "\n{",
            signature + "\n{\n"
            '    if (eigen_display_active) stop((char*)"display attempted to modify a binding");',
        )
    # These dimensions bind the snapshot to the actual generated private pools.
    for name, required in (
        ("src/alloc.cpp", "#define M 100"),
        ("src/bignum.cpp", "#define MP_MAX_FREE 32"),
    ):
        if required not in (port / name).read_text():
            raise ValueError("Display pool dimension changed: " + name)
    atom_pools = """
void eigen_display_atoms_suspend(eigen_display_pools* p) {
  memcpy(p->atoms, mem, sizeof(mem));
  p->atom_blocks = mcount; p->free_atoms = free_list; p->free_count = free_count;
  p->collection_count = compact_since_gc;
  memset(mem, 0, sizeof(mem)); mcount = free_count = 0;
  free_list = NULL; compact_since_gc = 0;
}
void eigen_display_atoms_resume(const eigen_display_pools* p) {
  memcpy(mem, p->atoms, sizeof(mem));
  mcount = p->atom_blocks; free_list = p->free_atoms; free_count = p->free_count;
  compact_since_gc = p->collection_count;
}
"""
    integer_pools = """
void eigen_display_integers_suspend(eigen_display_pools* p) {
  memcpy(p->integers, free_stack, sizeof(free_stack));
  p->integer_total = mtotal; p->integer_free = mfreecount;
  memset(free_stack, 0, sizeof(free_stack)); mtotal = mfreecount = 0;
}
void eigen_display_integers_resume(const eigen_display_pools* p) {
  memcpy(free_stack, p->integers, sizeof(free_stack));
  mtotal = p->integer_total; mfreecount = p->integer_free;
}
"""
    text_pool = """
void eigen_display_text_suspend(eigen_display_pools* p) {
  p->text = str; p->text_capacity = len; str = NULL; len = 0;
}
void eigen_display_text_resume(const eigen_display_pools* p) {
  str = p->text; len = p->text_capacity;
}
"""
    for name, source in (
        ("src/alloc.cpp", atom_pools),
        ("src/bignum.cpp", integer_pools),
        ("src/mstr.cpp", text_pool),
        ("port.cpp", (here / "display_port.inc").read_text()),
    ):
        path = port / name
        path.write_text(path.read_text() + "\n" + source)
