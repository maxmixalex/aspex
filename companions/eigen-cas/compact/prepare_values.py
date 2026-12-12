# SPDX-License-Identifier: GPL-2.0-or-later
"""Add ordered list values and explicit tensor shapes to a generated compact port.

Run once after transform_display, with the same strict change callback as the
other compact transforms. This module does not alter the host ABI or phase POD.
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path


def transform_values(port: Path, change: Callable[[str, str, str], None]) -> None:
    here = Path(__file__).parent
    for name in ("values.h", "values.cpp", "values_codec.cpp"):
        (port / "src" / ("compact_" + name)).write_text((here / name).read_text())
    keywords = (
        ("list", "LIST"),
        ("vector", "VECTOR"),
        ("matrix", "MATRIX"),
        ("tensor", "TENSOR"),
        ("length", "LENGTH"),
        ("item", "ITEM"),
        ("append", "APPEND"),
        ("concat", "CONCAT"),
        ("#list", "LIST_VALUE"),
        ("axvalue", "VALUE_LITERAL"),
    )
    change(
        "src/defs.h",
        "\tNIL,\t// nil goes here, after standard functions",
        "".join("\tCOMPACT_" + name + ",\n" for _, name in keywords)
        + "\n\tNIL,\t// nil goes here, after standard functions",
    )
    change(
        "src/defs.h",
        '#include "prototypes.h"',
        '#include "prototypes.h"\n#include "compact_values.h"',
    )
    change(
        "src/init.cpp",
        '\tstd_symbol("nil", NIL);',
        "".join('\tstd_symbol("' + text + '", COMPACT_' + name + ");\n" for text, name in keywords)
        + '\tstd_symbol("nil", NIL);',
    )
    change(
        "src/eval.cpp",
        "\tcase ABS:\t\teval_abs();",
        "".join(
            "\tcase COMPACT_" + name + ": eval_compact_" + text + "(); break;\n"
            for text, name in keywords[:8]
        )
        + "\tcase COMPACT_LIST_VALUE: push(p1); if (eigen_display_active) compact_float_list(); break;\n"
        + "\tcase COMPACT_VALUE_LITERAL: push(p1); compact_value_restore(); break;\n"
        + "\tcase ABS:\t\teval_abs();",
    )
    change(
        "src/compact_display.cpp",
        "  case ABS:",
        "  case COMPACT_LIST_VALUE:\n  case ABS:",
    )
    change(
        "src/float.cpp",
        "\teval();\n\tyyfloat();\n\teval(); // normalize",
        "\teval();\n\tif (compact_is_list(stack[tos - 1])) { compact_float_list(); return; }\n"
        "\tyyfloat();\n\teval(); // normalize",
    )
    change(
        "src/compact_solver.cpp",
        "  int variables = solver_bindings(caddr(p1));",
        "  compact_value_solver_arguments();\n  int variables = solver_bindings(caddr(p1));",
    )
    change(
        "src/compact_solver.cpp",
        "  if (variables == 1)\n    push(p5->u.tensor->elem[variables]);",
        "  if (variables == 1 && !istensor(caddr(p1)))\n    push(p5->u.tensor->elem[variables]);",
    )
    for signature in ("set_binding(U *p, U *q)", "set_binding_and_arglist(U *p, U *q, U *r)"):
        change(
            "src/symbol.cpp",
            signature + "\n{",
            signature
            + '\n{\n    if (compact_value_keyword(p)) stop((char*)"container name is reserved");',
        )
    change(
        "src/index.cpp",
        "\tp1 = s[0];",
        "\tp1 = s[0];\n\tif (compact_is_list(p1)) { compact_list_index(n); restore(); return; }",
    )
    change(
        "src/index.cpp",
        "\tLVALUE = s[1];",
        "\tLVALUE = s[1];\n\tif (compact_is_list(LVALUE)) { compact_list_set(n); restore(); return; }\n"
        "\tcompact_value_tensor_cell(RVALUE);",
    )
    change(
        "src/tensor.cpp",
        "\t\tpush(a[i]);\n\t\teval();\n\t\tb[i] = pop();",
        "\t\tpush(a[i]);\n\t\teval();\n\t\tb[i] = pop();\n\t\tcompact_value_tensor_cell(b[i]);",
    )
    for filename, opening, condition in (
        (
            "add.cpp",
            "void\nadd_terms(int n)\n{",
            "for (int i = tos - n; i < tos; ++i) if (compact_is_list(stack[i]))",
        ),
        (
            "multiply.cpp",
            "void\nmultiply(void)\n{",
            "if (compact_is_list(stack[tos - 1]) || compact_is_list(stack[tos - 2]))",
        ),
        (
            "power.cpp",
            "void\npower(void)\n{",
            "if (compact_is_list(stack[tos - 1]) || compact_is_list(stack[tos - 2]))",
        ),
    ):
        change(
            "src/" + filename,
            opening,
            opening
            + "\n    "
            + condition
            + '\n        stop((char*)"list arithmetic requires item selection");',
        )
    change(
        "src/print.cpp",
        "void\nprint_factor(U *p)\n{",
        "void\nprint_factor(U *p)\n{\n"
        "    if (compact_is_list(p)) { compact_print_list(p); return; }",
    )
    change(
        "src/print.cpp",
        "void\nprint_tensor(U *p)\n{",
        "void\nprint_tensor(U *p)\n{\n    if (compact_print_tensor(p)) return;",
    )
    change(
        "src/compact_ans.cpp",
        "static int importing;",
        "static int importing;\nint eigen_session_importing(void) { return importing; }",
    )
    change(
        "src/compact_ans.cpp",
        "  eigen_last_store(cadr(caddr(p1)));",
        "  push(cadr(caddr(p1)));\n  compact_value_restore();\n  eigen_last_store(pop());",
    )
    change(
        "src/eval.cpp",
        "eval_quote(void)\n{\n\tpush(cadr(p1));",
        "eval_quote(void)\n{\n\tpush(cadr(p1));\n"
        "    if (eigen_session_importing()) compact_value_restore();",
    )
    change(
        "port.cpp",
        "static int replayable(U* p, unsigned depth) {",
        "static int replayable(U* p, unsigned depth) {\n"
        "  if (p && compact_value_encoded(p, depth)) return compact_value_replayable(p, depth);",
    )
    change(
        "port.cpp",
        "      print(binding[i]);",
        "      if (!function && compact_value_encoded(binding[i], 0)) compact_value_print(binding[i]);\n"
        "      else print(binding[i]);",
    )
