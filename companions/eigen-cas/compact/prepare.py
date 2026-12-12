#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
"""Generate the explicit compact profile from the verified Eigenmath port."""

from __future__ import annotations

import ast
import json
import re
import struct
from pathlib import Path

from bigint import optimize_bigints
from prepare_decimal import transform_decimal
from prepare_display import transform_display
from prepare_eigensym import transform_eigensym
from prepare_errors import transform_errors
from prepare_inverse import transform_inverse
from prepare_nroots import transform_nroots
from prepare_ode import transform_ode
from prepare_storage import transform_storage
from prepare_values import transform_values

# Internal build policy, deliberately not a runtime or command-line option.
# Compare changes with the matched ARM phase contracts and original-OS run.
ATOM_COLLECTION_INTERVAL = 64

EXCLUDED: tuple[str, ...] = ()


def transform(root: Path) -> dict[str, object]:
    """root contains freshly generated eigenmath-port/src; never transform twice."""
    port = root / "eigenmath-port"

    def change(name: str, old: str, new: str) -> None:
        p = port / name
        source = p.read_text()
        if old not in source:
            raise ValueError((name, old))
        p.write_text(source.replace(old, new))

    transform_decimal(port, change)
    transform_inverse(port, change)
    transform_ode(port, change)
    transform_eigensym(port, change)
    transform_nroots(port)
    change("src/defs.h", "#define NSYM 500", "#define NSYM 256")
    change("src/defs.h", "#define NSYM 256", "#define NSYM 256\n#define HAS_LIMIT_SOLVER 1")
    change("src/defs.h", "\tROOTS,", "\tROOTS,\n\tCOMPACT_SOLVE,\n\tCOMPACT_NSOLVE,")
    change(
        "src/init.cpp",
        '\tstd_symbol("roots", ROOTS);',
        '\tstd_symbol("roots", ROOTS);\n\tstd_symbol("solve", COMPACT_SOLVE);'
        '\n\tstd_symbol("nsolve", COMPACT_NSOLVE);',
    )
    change(
        "src/eval.cpp",
        "case ROOTS:",
        "case COMPACT_SOLVE: eval_compact_solve(); break;\n\t"
        "case COMPACT_NSOLVE: eval_compact_nsolve(); break;\n\tcase ROOTS:",
    )
    change(
        "src/defs.h",
        '#include "prototypes.h"',
        '#include "prototypes.h"\nvoid eval_compact_solve(void);\nvoid eval_compact_nsolve(void);',
    )
    (port / "src/compact_solver.cpp").write_text((Path(__file__).parent / "solver.cpp").read_text())
    (port / "src/compact_ans.cpp").write_text((Path(__file__).parent / "ans.cpp").read_text())
    (port / "src/compact_limit.cpp").write_text((Path(__file__).parent / "limit.cpp").read_text())
    change(
        "src/defs.h",
        '#include "prototypes.h"',
        '#include "prototypes.h"\nint compact_infinite_add(int);\n'
        "int compact_infinite_multiply(void);\nint compact_infinite_power(void);",
    )
    change(
        "src/add.cpp",
        "void\nadd_terms(int n)\n{",
        "void\nadd_terms(int n)\n{\n\tif (compact_infinite_add(n)) return;",
    )
    change(
        "src/multiply.cpp",
        "void\nmultiply(void)\n{",
        "void\nmultiply(void)\n{\n\tif (compact_infinite_multiply()) return;",
    )
    change(
        "src/power.cpp",
        "void\npower(void)\n{",
        "void\npower(void)\n{\n\tif (compact_infinite_power()) return;",
    )
    (port / "src/gamma.cpp").write_text((Path(__file__).parent / "gamma.cpp").read_text())
    change("src/erf.cpp", "d = 1.0 - erfc(p1->u.d);", "d = erf(p1->u.d);")
    change("src/erf.cpp", "p1 = pop();", "p1 = pop();\n\tif (iszero(p1)) { push(zero); return; }")
    change("src/erfc.cpp", "p1 = pop();", "p1 = pop();\n\tif (iszero(p1)) { push(one); return; }")
    for name in ("erf", "erfc"):
        change(
            "src/" + name + ".cpp",
            "eval_" + name + "(void)\n{",
            "eval_"
            + name
            + '(void)\n{\n\tif (length(p1) != 2) stop((char*)"'
            + name
            + ' expects one argument");',
        )
        change(
            "src/" + name + ".cpp",
            "if (isdouble(p1)) {",
            "if (isdouble(p1)) {\n\t\tif (!isfinite(p1->u.d)) "
            'stop((char*)"' + name + ': numeric argument must be finite");',
        )
    for name, function in (("besselj", "jn"), ("bessely", "yn")):
        change(
            "src/" + name + ".cpp",
            "X = pop();",
            "X = pop();\n\tif (isdouble(X) && !isfinite(X->u.d)) "
            'stop((char*)"Bessel numeric argument must be finite");'
            + (
                "\n\tif (isdouble(X) && X->u.d <= 0) "
                'stop((char*)"bessely requires a positive real argument");'
                if name == "bessely"
                else ""
            ),
        )
        change(
            "src/" + name + ".cpp",
            "eval_" + name + "(void)\n{",
            "eval_"
            + name
            + '(void)\n{\n\tif (length(p1) != 3) stop((char*)"'
            + name
            + ' expects argument and order");',
        )
        change(
            "src/" + name + ".cpp",
            "\tpush(N);\n\tn = pop_integer();",
            "\tif (isdouble(N) && !(N->u.d >= -4096 && N->u.d <= 4096))\n"
            '\t\tstop((char*)"Bessel numeric order exceeds 4096");\n'
            "\tpush(N);\n\tn = pop_integer();\n"
            "\tif (isdouble(X) && isinteger(N) && n == (int)0x80000000)\n"
            '\t\tstop((char*)"Bessel numeric order exceeds 4096");',
        )
        change(
            "src/" + name + ".cpp",
            "d = " + function + "(n, X->u.d);",
            'if (n < -4096 || n > 4096) stop((char*)"Bessel numeric order exceeds 4096");\n\t\t'
            "d = " + function + "(n, X->u.d);\n\t\t"
            'if (!isfinite(d)) stop((char*)"Bessel result is not finite");',
        )
    # Y_-n=(-1)^n Y_n holds for integer order only, not arbitrary negative nu.
    change(
        "src/bessely.cpp", "if (isnegativeterm(N)) {", "if (isinteger(N) && isnegativenumber(N)) {"
    )
    for name in ("BESSELJ", "BESSELY"):
        old = "if (car(p1) == symbol(" + name + ")) {"
        change(
            "src/derivative.cpp",
            old,
            old + "\n\t\tif (find(caddr(p1), p2)) { dfunction(); return; }",
        )
    derivative = (port / "src/derivative.cpp").read_text()
    start = derivative.index("void\ndbessely0(void)")
    end = derivative.index("\n}\n", start) + 3
    old = derivative[start:end]
    if old.count("besselj();") != 1:
        raise ValueError("Pinned Y0 derivative changed")
    change("src/derivative.cpp", old, old.replace("besselj();", "bessely();"))
    change(
        "src/defs.h",
        '#include "prototypes.h"',
        '#include "prototypes.h"\nvoid eigen_last_store(U*);\nvoid eigen_last_restore(void);',
    )
    change("src/run.cpp", "set_binding(symbol(LAST), p2);", "eigen_last_store(p2);")
    change("src/init.cpp", '\t"last=0",\n', "")
    change(
        "src/eval.cpp",
        "void\neval_sym(void)\n{",
        """void
eval_sym(void)
{
    if (p1 == symbol(LAST)) {
        p2 = get_binding(p1);
        if (p2 == p1) stop((char*)"Ans is not available");
        push(p2); // Return the saved value; never reevaluate it in new bindings.
        return;
    }""",
    )
    change(
        "src/eval.cpp",
        "void\neval_setq(void)\n{",
        """void
eval_setq(void)
{
    if (cadr(p1) == symbol(LAST)) {
        eigen_last_restore();
        return;
    }""",
    )
    for signature in ("set_binding(U *p, U *q)", "set_binding_and_arglist(U *p, U *q, U *r)"):
        change(
            "src/symbol.cpp",
            signature + "\n{",
            signature + '\n{\n\tif (p == symbol(LAST)) stop((char*)"last is reserved for Ans");',
        )
        change(
            "src/symbol.cpp",
            signature + "\n{",
            signature + "\n{\n"
            "\tif (p == symbol(INFTY) || p == symbol(MINFTY)) "
            'stop((char*)"infty and minfty are reserved constants");',
        )
        change(
            "src/symbol.cpp",
            signature + "\n{",
            signature + "\n{\n"
            "\tif (p == symbol(PI) || p == symbol(E)) "
            'stop((char*)"pi and exp(1) are reserved constants");',
        )
    change(
        "include/eigen_cas.h",
        "int eigen_export_session(char* output, size_t capacity);",
        "int eigen_export_session(char* output, size_t capacity);\n"
        "/* Compact replay additionally accepts the reserved last=quote(value) record. */\n"
        "int eigen_import_session(const char* input, char* output, size_t capacity);",
    )
    change(
        "include/eigen_cas.h",
        " * Internal constants/control symbols and the last result are not included.",
        " * Compact saves additionally contain the reserved last=quote(value) result record.\n"
        " * Replay compact saves with eigen_import_session, not ordinary eigen_eval.",
    )
    change(
        "port.cpp",
        "for (int i = SYMBOL_A; i < NSYM; ++i) {\n      if (i > SYMBOL_Z && i < USR_SYMBOLS)",
        "for (int i = LAST; i < NSYM; ++i) {\n"
        "      if (i != LAST && (i < SYMBOL_A || (i > SYMBOL_Z && i < USR_SYMBOLS)))",
    )
    # The dedicated graph/vector helper definitions are absent from this profile.
    p = port / "src/init.cpp"
    source = p.read_text()
    for name in ("trange", "xrange", "yrange", "cross", "curl", "div"):
        source, count = re.subn(r'^\s*"' + name + r"[^\n]+\n", "", source, flags=re.MULTILINE)
        if count != 1:
            raise ValueError(("startup definition", name, count))
    p.write_text(source)
    p = port / "src/eval.cpp"
    source = p.read_text()
    for name in EXCLUDED:
        source, count = re.subn(
            r"(case " + name + r":\s*)eval_\w+\(\);",
            r'\1stop("Unavailable in compact CAS");',
            source,
        )
        if count != 1:
            raise ValueError(("dispatch", name, count))
    p.write_text(source)
    p = port / "src/derivative.cpp"
    source = p.read_text()
    for name in ("HERMITE", "ERF", "ERFC", "BESSELJ", "BESSELY"):
        if name not in EXCLUDED:
            continue
        start = source.index("\tif (car(p1) == symbol(" + name + ")) {")
        end = source.index("{", start) + 1
        depth = 1
        while depth:
            if source[end] == "{":
                depth += 1
            if source[end] == "}":
                depth -= 1
            end += 1
        source = source[:start] + source[end:]
    p.write_text(source)
    change("src/bignum.cpp", "#define MP_MAX_FREE 500", "#define MP_MAX_FREE 32")
    optimize_bigints(port)
    # The upstream policy grows even after collection recovers useful slots.
    # Reuse those slots before requesting another 200-atom block. This changes
    # collection frequency, not expression precision, roots or stack limits.
    change("src/alloc.cpp", "if (free_count < N * mcount / 2)", "if (free_count == 0)")
    # Permit an explicit collection while unused atoms already exist. The
    # ordinary upstream caller only collected at free_count==0, when the head
    # was implicitly NULL. Rebuilding requires clearing that old list first.
    change("src/alloc.cpp", "\tfree_count = 0;\n", "\tfree_count = 0;\n\tfree_list = NULL;\n")
    # An atom pool can still contain unused slots while unreachable rationals
    # retain enough separately allocated bignums to exhaust the original heap.
    # Every alloc() is already a GC-safe boundary in the upstream evaluator:
    # its live registers, saved frames and symbols are collector roots. Collect
    # periodically at that same boundary, without changing those roots or the
    # arbitrary-precision representation. The interval bounds scan frequency.
    change("src/alloc.cpp", "int free_count;", "int free_count;\nstatic unsigned compact_since_gc;")
    change(
        "src/alloc.cpp",
        "\teigen_poll();\n\tif (free_count == 0)",
        "\teigen_poll();\n\tif (mcount && ++compact_since_gc >= "
        + str(ATOM_COLLECTION_INTERVAL)
        + ") {\n"
        "\t\tgc();\n\t\tcompact_since_gc = 0;\n\t}\n\tif (free_count == 0)",
    )
    change(
        "src/alloc.cpp",
        "mcount = free_count = 0; free_list = NULL;",
        "mcount = free_count = 0; free_list = NULL; compact_since_gc = 0;",
    )
    change("port.cpp", "static char input_copy[4097];", "")
    change("port.cpp", "sizeof(input_copy)", "4097u")
    change("port.cpp", "  if (output && capacity)\n    output[0] = 0;\n", "")
    change("port.cpp", "while (input[len] && len < 4097u)", "while (len < 4097u && input[len])")
    change(
        "port.cpp",
        "  memcpy(input_copy, input, len + 1);\n  run(input_copy);",
        "  if ((uintptr_t)input < (uintptr_t)output + capacity &&\n"
        "      (uintptr_t)output < (uintptr_t)input + len + 1)\n"
        "    return EIGEN_INVALID;\n  output[0] = 0;\n  run((char*)input);",
    )
    change("src/defs.h", "#include <stdio.h>", '#include <stdio.h>\n#include "format.h"')
    change("port.cpp", '#include "eigen_cas.h"', '#include "eigen_cas.h"\n#include "paged_math.h"')
    change(
        "port.cpp",
        "void eigen_reset(void) {\n",
        "void eigen_reset(void) {\n  (void)cas_paged_cleanup();\n",
    )
    change(
        "port.cpp",
        "void* eigen_malloc(size_t n) {",
        """void eigen_external_oom(void) { status = EIGEN_OOM; }
int eigen_external_try_acquire(size_t n) {
  if (!fail_after || stats.live_bytes > memory_budget || n > memory_budget - stats.live_bytes)
    return 0;
  if (fail_after != SIZE_MAX) --fail_after;
  stats.live_bytes += n;
  if (stats.live_bytes > stats.peak_bytes) stats.peak_bytes = stats.live_bytes;
  ++stats.allocations;
  return 1;
}
int eigen_external_acquire(size_t n) {
  if (eigen_external_try_acquire(n)) return 1;
  status = EIGEN_OOM;
  return 0;
}
void eigen_external_release(size_t n) { stats.live_bytes -= n; }
void* eigen_malloc(size_t n) {""",
    )
    change(
        "src/det.cpp",
        '#include "defs.h"',
        '#include "defs.h"\n#include "paged_math.h"',
    )
    change(
        "src/det.cpp",
        "void\nyydetg(void)\n{\n",
        "void\nyydetg(void)\n{\n\tif (cas_paged_determinant())\n\t\treturn;\n",
    )
    change(
        "src/bignum.cpp",
        'sprintf(buf, "%g", p->u.d);',
        "eigen_format_double(buf, sizeof(buf), p->u.d, 6);",
    )
    change(
        "src/bignum.cpp",
        'sprintf(buf, eigen_exporting ? "%.17g" : "%.10g", p->u.d);',
        "eigen_format_double(buf, sizeof(buf), p->u.d, eigen_exporting ? 17 : 10);",
    )
    change(
        "src/mstr.cpp",
        'sprintf(str + k, "%09d", r);',
        "for (int digit = 8; digit >= 0; --digit) { str[k + digit] = (char)('0' + r % 10); r /= 10; }",
    )
    p = port / "src/primetab.cpp"
    values = list(map(int, re.findall(r"\d+", p.read_text().split("{", 1)[1].split("}", 1)[0])))
    if len(values) != 10000 or values[:3] != [2, 3, 5] or values[-1] != 104729:
        raise ValueError("Pinned prime table changed")
    anchors = values[::64]
    p.write_text(
        '#include "defs.h"\nstatic const unsigned int anchors[157] = {'
        + ",".join(map(str, anchors))
        + "};\n"
        + """int get_prime_number(int i) {
  if ((unsigned)i >= 10000u) stop((char*)"prime index out of range");
  unsigned base = (unsigned)i & ~63u, n = anchors[base / 64u];
  for (unsigned j = base; j < (unsigned)i; ++j) {
    for (;;) {
      n += n == 2u ? 1u : 2u;
      unsigned d;
      for (d = 3; d * d <= n && n % d; d += 2) {}
      if (d * d > n) break;
    }
  }
  return (int)n;
}
"""
    )
    # Preserve every integration rule byte in a separate immutable resource.
    # Each call reads its rule into a local frame, so recursive transforms never
    # overwrite a caller's source or keep a pointer into an unloaded module.
    p = port / "src/itab.cpp"
    table = p.read_text().split("char *itab[] = {", 1)[1].split("};", 1)[0]
    literals = re.findall(r'"(?:[^"\\]|\\.)*"', table)
    rules = [ast.literal_eval(value).encode("ascii") + b"\0" for value in literals]
    if len(rules) != 161 or max(map(len, rules)) > 256:
        raise ValueError(("Unexpected integral table", len(rules), max(map(len, rules))))
    data = b"".join(rules)
    (root / "integral-rules.bin").write_bytes(data)
    index = []
    offset = 0
    import zlib

    for rule in rules:
        index.append({"offset": offset, "bytes": len(rule), "crc32": zlib.crc32(rule)})
        offset += len(rule)
    (root / "integral-rules.json").write_text(json.dumps(index, indent=2) + "\n")
    p.write_text("/* All rules are retained in the versioned integral-rules resource. */\n")
    change("src/integral.cpp", "extern char *itab[];", "")
    change("src/integral.cpp", "transform(itab);", "transform(NULL);")
    change(
        "src/transform.cpp",
        "void\ntransform(char **s)",
        "extern int eigen_read_rule(unsigned, char*, unsigned);\nvoid\ntransform(char **unused)",
    )
    change(
        "src/transform.cpp",
        "\tint h;\n",
        "\tint h;\n\t(void)unused;\n\tunsigned index = 0;\n\tint found = 0;\n\tchar rule[256];\n",
    )
    change(
        "src/transform.cpp",
        "\twhile (*s) {\n\n\t\tscan_meta(*s);",
        "\twhile (eigen_read_rule(index, rule, sizeof(rule))) {\n\n\t\tscan_meta(rule);",
    )
    change(
        "src/transform.cpp",
        "\t\tif (f_equals_a(h))\n\t\t\tbreak;\n\n\t\ts++;",
        "\t\tif (f_equals_a(h)) {\n\t\t\tfound = 1;\n\t\t\tbreak;\n\t\t}\n\n\t\t++index;",
    )
    change("src/transform.cpp", "\tif (*s) {", "\tif (found) {")
    # End this rule scan before applying its result or exporting bindings.
    # The existing out-of-range/end callback takes no destination; it closes
    # the phase-local stream and can fail through the evaluator's usual error
    # path. Nested scans and numeric overlays may already have closed it.
    change(
        "src/transform.cpp",
        "\ttos = h;",
        "\teigen_read_rule(~0u, NULL, 0);\n\ttos = h;",
    )
    # A failed pattern is no longer needed. F and X remain in p3/p4, candidate
    # constants and caller registers remain on the evaluator stack, and all
    # symbol bindings are collector roots. Drop only the finished pattern and
    # its p1/p2 temporaries, then collect before parsing the next resource rule.
    change(
        "src/transform.cpp",
        "\t\t++index;",
        "\t\tp1 = p2 = A = B = C = symbol(NIL);\n\t\tgc();\n\t\t++index;",
    )
    # Some early rules contain an excluded operation in their pattern, such as
    # erf(a*x), before later ordinary exponential-polynomial rules. Evaluating
    # that pattern must not abort a search which has not matched it. Inspect
    # only pattern/condition syntax, without allocation or evaluation; a
    # matched answer still has the ordinary explicit unsupported-operation
    # behavior. All resource bytes and candidate order remain unchanged.
    # Matrix spectral functions are enabled for actual matrix arguments, but
    # scalar integral-pattern probes must not execute them speculatively.
    pattern_excluded = (*EXCLUDED, "DSOLVE", "INVG", "EIGEN", "EIGENVAL", "EIGENVEC")
    unsupported = " ||\n        ".join(
        "car(p) == symbol(" + name + ")" for name in pattern_excluded
    )
    change(
        "src/transform.cpp",
        "#define C p7",
        "#define C p7\n\n"
        "static int compact_pattern_supported(U* p)\n{\n"
        "    if (!iscons(p)) return 1;\n"
        "    if (" + unsupported + ") return 0;\n"
        "    for (; iscons(p); p = cdr(p))\n"
        "        if (!compact_pattern_supported(car(p))) return 0;\n"
        "    return 1;\n}\n",
    )
    change(
        "src/transform.cpp",
        "if (f_equals_a(h))",
        "if (compact_pattern_supported(A) && compact_pattern_supported(C) && f_equals_a(h))",
    )
    (root / "prime-reference.bin").write_bytes(struct.pack("<10000I", *values))
    transform_display(port, change)
    transform_values(port, change)
    transform_errors(port, change)
    transform_storage(port, change)
    return {
        "excluded_operations": list(EXCLUDED),
        "first_order_ode": "exact real linear scalar; nonzero rational derivative coefficient; proved smooth coefficients/primitives and zero residual",
        "eigensym": "owned optional binary64 symmetric leaf; certified residual and orthogonality",
        "symbol_slots": 256,
        "symbol_storage": "ARM bindings occupy existing atom tail padding; argument lists occupy the unused symbol union pointer",
        "symbol_initialization": "complete ordered names with checked 16-bit offsets and 8-bit indices",
        "pointer_sort": "iterative heapsort; no temporary allocation or recursive stack",
        "small_integer_cache_entries": 32,
        "big_integer_power": "left-to-right binary exponentiation",
        "big_integer_multiply": "direct 64-bit carry accumulation",
        "big_integer_remainder": "no unused quotient allocation",
        "prime_indices": len(values),
        "atom_growth": "only after collection recovers no free atoms",
        "atom_collection_interval": ATOM_COLLECTION_INTERVAL,
        "integral_rules": len(rules),
        "integral_resource_bytes": len(data),
        "integral_pattern_capabilities": "skip excluded operations in pattern/condition syntax only",
        "stack_bytes": 16384,
        "polynomial_solve": True,
        "linear_system_solve": "explicit variables; exact real constant coefficients; unique solution",
        "numeric_equation_solve": "explicit variable and finite sign-changing bracket; one real root",
        "orthogonal_polynomials": ["hermite", "laguerre", "legendre"],
        "symbolic_limits": "proved local analytic quotients; rational infinity; exact orders 0..32; explicit undetermined cases",
        "infinity_atoms": "reserved infty/minfty; guarded elementary atomic arithmetic",
        "answer_display": "read-only exact/approximate; isolated temporary pools share the charged quota",
        "typed_values": "ordered heterogeneous lists and rank-preserving tensors; versioned lossless replay",
        "special_functions": ["erf", "erfc", "besselj", "bessely", "Gamma"],
        "numeric_bessel_order_limit": 4096,
        "paged_numeric_determinant": "finite all-DOUBLE matrices with side >= 12; quota-bound RAM first, row-cached transient fallback",
        "numeric_inverse": "finite mixed numeric matrices with a DOUBLE; magnitude pivoting and two-sided representable residual certification",
    }
