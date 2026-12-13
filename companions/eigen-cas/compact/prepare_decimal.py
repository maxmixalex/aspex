# SPDX-License-Identifier: GPL-2.0-or-later
"""Replace lossy floating accumulation only in the generated compact parser."""

from collections.abc import Callable
from pathlib import Path


def transform_decimal(port: Path, change: Callable[[str, str, str], None]) -> None:
    (port / "src/compact_decimal.cpp").write_text(
        (Path(__file__).parent / "decimal.cpp").read_text()
    )
    change(
        "src/defs.h",
        '#include "prototypes.h"',
        '#include "prototypes.h"\ndouble compact_strtod(const char*);',
    )
    change(
        "src/bignum.cpp",
        "push_double(mystrtod((char*)s, NULL));",
        "push_double(compact_strtod(s));",
    )
    # Unary minus is part of the scanner's numeric syntax. The old generic
    # zero fast path discarded the sign of a parsed floating zero.
    change("src/bignum.cpp", "if (iszero(p1)) {", "if (iszero(p1) && !isdouble(p1)) {")
    # The enclosing expression printer emits a minus for values < 0 only.
    # Retain -0's formatter sign here without changing mathematical predicates.
    change(
        "src/bignum.cpp",
        "if (*buf == '+' || *buf == '-')",
        "if ((*buf == '+' || *buf == '-') && p->u.d != 0.0)",
    )
    # Eigen's scanner accepts an exponent only after a decimal point. A %g
    # result such as 1e+20 must therefore be exported as 1.0e+20.
    change(
        "src/bignum.cpp",
        "if (eigen_exporting && !strchr(buf, '.') && !strchr(buf, 'e') && !strchr(buf, 'E'))\n"
        '\t\t\tstrcat(buf, ".0");',
        "if (eigen_exporting && !strchr(buf, '.')) {\n"
        "\t\t\tchar* exponent = strchr(buf, 'e');\n"
        "\t\t\tif (!exponent) exponent = strchr(buf, 'E');\n"
        "\t\t\tif (exponent) {\n"
        "\t\t\t\tmemmove(exponent + 2, exponent, strlen(exponent) + 1);\n"
        "\t\t\t\texponent[0] = '.'; exponent[1] = '0';\n"
        '\t\t\t} else strcat(buf, ".0");\n'
        "\t\t}",
    )
