#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
"""Derive the isolated GPL Eigenmath port from a pinned upstream text snapshot."""

import shutil
from pathlib import Path

from prepare_upstream import verify_existing

ROOT = Path(__file__).resolve().parent
verify_existing()
src = ROOT / "eigenmath-upstream" / "src"
dst = ROOT / "eigenmath-port" / "src"
if dst.exists():
    shutil.rmtree(dst)
dst.mkdir(parents=True, exist_ok=True)
excluded = {
    "main.cpp",
    "draw.cpp",
    "display.cpp",
    "finetiming.cpp",
    "history.cpp",
    "dConsole.cpp",
    "limit.cpp",
}
for p in src.iterdir():
    if (
        p.suffix not in {".cpp", ".h"}
        or p.name in excluded
        or "GUI" in p.name
        or "Provider" in p.name
        or p.name in {"memmgr.h", "setjmp.h", "dConsole.h"}
    ):
        continue
    shutil.copyfile(p, dst / p.name)


def change(name: str, old: str, new: str) -> None:
    p = dst / name
    s = p.read_text()
    assert old in s, (name, old)
    p.write_text(s.replace(old, new))


def append(name: str, text: str) -> None:
    p = dst / name
    p.write_text(p.read_text() + "\n" + text + "\n")


change("defs.h", '#include "setjmp.h"', "#include <setjmp.h>")
change(
    "defs.h",
    "#include <asm.h>",
    '#include <limits.h>\n#include "eigen_port_internal.h"',
)
change("alloc.cpp", 'extern "C" {\n\t#include "memmgr.h"\n}', "")
change("factorpoly.cpp", 'extern "C" {\n#include "dConsole.h"\n}', "")
change("alloc.cpp", "memmgr_alloc(N * sizeof (struct U))", "malloc(N * sizeof (struct U))")
change(
    "alloc.cpp",
    "\tp = alloc();\n\tp->k = TENSOR;",
    '\tif (nelem < 0 || (size_t)nelem > (SIZE_MAX - sizeof(T)) / sizeof(U *))\n\t\tstop("tensor size overflow");\n\tp = alloc();\n\tp->k = TENSOR;',
)
change("init.cpp", "void\ninit(void)", "static int initialized;\nvoid\ninit(void)")
change("init.cpp", "\tstatic int flag;", "")
change("init.cpp", "if (flag)", "if (initialized)")
change("init.cpp", "flag = 1;", "initialized = 1;")
change("init.cpp", '"tty=0"', '"tty=1"')
change(
    "run.cpp",
    '\tif (draw_flag == 2)\n\t\tlongjmp(draw_stop_return, 1);\n\telse {\n\t\tprintstr("Stop: ");\n\t\tprintstr(s);\n\t\tprintstr("\\n");\n\t\tlongjmp(stop_return, 1);\n\t}',
    "\teigen_record_error(s);\n\tlongjmp(stop_return, 1);",
)
change(
    "run.cpp",
    '\tif (esc_flag)\n\t\tstop("esc key");',
    '\teigen_poll();\n\tif (esc_flag)\n\t\tstop("esc key");',
)
change(
    "alloc.cpp",
    "\tU *p;\n\tif (free_count == 0)",
    "\tU *p;\n\teigen_poll();\n\tif (free_count == 0)",
)
change(
    "bignum.cpp",
    "\tunsigned int *p;\n\tif (n < MP_MIN_SIZE)",
    '\tunsigned int *p;\n\teigen_poll();\n\tif (n < 0 || (size_t)n > SIZE_MAX / sizeof(int) - 3)\n\t\tstop("bignum size overflow");\n\tif (n < MP_MIN_SIZE)',
)
change(
    "stack.cpp",
    '\tframe -= n;\n\tif (frame < stack + tos)\n\t\tstop("frame overflow, circular reference?");',
    '\tif (n < 0 || n > frame - (stack + tos))\n\t\tstop("frame overflow, circular reference?");\n\tframe -= n;',
)
change(
    "stack.cpp",
    '\tframe -= 10;\n\tif (frame < stack + tos)\n\t\tstop("frame overflow, circular reference?");',
    '\tif (frame - (stack + tos) < 10)\n\t\tstop("frame overflow, circular reference?");\n\tframe -= 10;',
)
change(
    "zero.cpp",
    "\t\tm *= i;\n\t\tk[n++] = i;",
    '\t\tif (n == MAXDIM || m > INT_MAX / i)\n\t\t\tstop("zero: dimensions too large");\n\t\tm *= i;\n\t\tk[n++] = i;',
)
change(
    "scan.cpp",
    "scan_power(void)\n{\n\tscan_factor();",
    "scan_power(void)\n{\n\teigen_parse_enter();\n\tscan_factor();",
)
change(
    "scan.cpp",
    "\t\tlist(3);\n\t}\n}\n\nvoid\nscan_factor",
    "\t\tlist(3);\n\t}\n\teigen_parse_leave();\n}\n\nvoid\nscan_factor",
)
change(
    "bignum.cpp",
    "p[0] = abs(n);",
    "p[0] = n < 0 ? 0u - (unsigned int)n : (unsigned int)n;",
)
change(
    "bignum.cpp",
    'sprintf(buf, "%.10g", p->u.d);',
    "sprintf(buf, eigen_exporting ? \"%.17g\" : \"%.10g\", p->u.d);\n\t\tif (eigen_exporting && !strchr(buf, '.') && !strchr(buf, 'e') && !strchr(buf, 'E'))\n\t\t\tstrcat(buf, \".0\");",
)
change("print.cpp", '//print_str("\\"");', "if (eigen_exporting) print_char('\"');")
change(
    "mmul.cpp",
    "\tfor (i = 0; i < blen; i++) {\n\t\tmulf",
    "\tfor (i = 0; i < blen; i++) {\n\t\teigen_poll();\n\t\tmulf",
)
change(
    "mmul.cpp",
    "\t\tfor (;;) {\n\n\t\t\t/* estimate",
    "\t\tfor (;;) {\n\t\t\teigen_poll();\n\n\t\t\t/* estimate",
)
change(
    "mmul.cpp",
    "\tfor (i = 0; i < len; i++) {",
    "\tfor (i = 0; i < len; i++) {\n\t\tif ((i & 63) == 0) eigen_poll();",
)
change(
    "mstr.cpp",
    "\tfor (i = MLENGTH(a) - 1; i >= 0; i--) {",
    "\tfor (i = MLENGTH(a) - 1; i >= 0; i--) {\n\t\tif ((i & 63) == 0) eigen_poll();",
)
for name in ["eval.cpp", "adj.cpp", "inv.cpp", "expand.cpp", "tensor.cpp"]:
    change(name, "alloc_tensor(n * n)", "alloc_tensor(eigen_product(n, n))")
change("misc.cpp", "alloc_tensor(i * j)", "alloc_tensor(eigen_product(i, j))")
change("inner.cpp", "alloc_tensor(ak * bk)", "alloc_tensor(eigen_product(ak, bk))")
change(
    "tensor.cpp",
    "alloc_tensor(nelem * p2->u.tensor->nelem)",
    "alloc_tensor(eigen_product(nelem, p2->u.tensor->nelem))",
)
for name in ["tensor.cpp", "outer.cpp"]:
    change(
        name,
        "nelem = p1->u.tensor->nelem * p2->u.tensor->nelem;",
        "nelem = eigen_product(p1->u.tensor->nelem, p2->u.tensor->nelem);",
    )
append("init.cpp", "void eigen_reset_init(void) { initialized = 0; }")
append(
    "scan.cpp",
    "void eigen_reset_scan(void) { token_buf = input_str = scan_str = token_str = NULL; token = newline_flag = meta_mode = 0; }",
)
append("mstr.cpp", "void eigen_reset_mstr(void) { str = NULL; len = 0; }")
append(
    "alloc.cpp",
    "void eigen_reset_alloc(void) { memset(mem, 0, sizeof(mem)); mcount = free_count = 0; free_list = NULL; }",
)
append(
    "bignum.cpp",
    "void eigen_reset_bignum(void) { memset(free_stack, 0, sizeof(free_stack)); mtotal = mfreecount = 0; }",
)

shutil.copyfile(ROOT / "eigenmath-upstream" / "LICENSE", ROOT / "eigenmath-port" / "LICENSE")
print("Prepared", len(list(dst.glob("*.cpp"))), "core C++ translation units")
