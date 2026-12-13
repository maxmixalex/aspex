# SPDX-License-Identifier: GPL-2.0-or-later
"""Checked, general bignum transformations of the pinned Eigenmath source."""

from __future__ import annotations

import hashlib
from pathlib import Path

POWER = """unsigned int *
mpow(unsigned int *a, unsigned int n)
{
    if (!n)
        return mint(1);
    unsigned int bit = 1;
    while (bit <= n / 2)
        bit <<= 1;
    unsigned int *result = mcopy(a);
    /* Left-to-right binary exponentiation retains one growing power and the
     * original base, rather than two independently growing large integers. */
    for (bit >>= 1; bit; bit >>= 1) {
        unsigned int *next = mmul(result, result);
        mfree(result);
        result = next;
        if (n & bit) {
            next = mmul(result, a);
            mfree(result);
            result = next;
        }
    }
    return result;
}
"""

MULTIPLY = """unsigned int *
mmul(unsigned int *a, unsigned int *b)
{
    if (MZERO(a) || MZERO(b))
        return mint(0);
    if (MLENGTH(a) == 1 && a[0] == 1) {
        unsigned int *x = mcopy(b);
        MSIGN(x) *= MSIGN(a);
        return x;
    }
    if (MLENGTH(b) == 1 && b[0] == 1) {
        unsigned int *x = mcopy(a);
        MSIGN(x) *= MSIGN(b);
        return x;
    }
    int alen = MLENGTH(a), blen = MLENGTH(b);
    if (alen > INT_MAX - blen)
        stop((char *)"bignum size overflow");
    int n = alen + blen;
    unsigned int *x = mnew(n);
    for (int i = 0; i < n; ++i)
        x[i] = 0;
    /* Add each partial product directly. A product, existing limb and carry
     * total at most 2^64-1, so no separate alen+1-limb row is needed. */
    for (int i = 0; i < blen; ++i) {
        eigen_poll();
        unsigned long long carry = 0;
        for (int j = 0; j < alen; ++j) {
            if ((j & 63) == 0) eigen_poll();
            unsigned long long sum = (unsigned long long)a[j] * b[i] + x[i + j] + carry;
            x[i + j] = (unsigned int)sum;
            carry = sum >> 32;
        }
        x[i + alen] = (unsigned int)carry;
    }
    while (n > 1 && !x[n - 1])
        --n;
    MLENGTH(x) = n;
    MSIGN(x) = MSIGN(a) * MSIGN(b);
    return x;
}
"""


def optimize_bigints(port: Path) -> None:
    """Fail closed if a pinned function differs; never rewrite an old build."""

    def replace(name: str, following: str, expected: str, replacement: str | None) -> None:
        path = port / "src" / ("mpow.cpp" if name == "mpow" else "mmul.cpp")
        source = path.read_text()
        start = source.index("unsigned int *\n" + name + "(")
        end = source.index(following, start)
        original = source[start:end]
        if hashlib.sha256(original.encode()).hexdigest() != expected:
            raise ValueError("Pinned bignum function changed: " + name)
        if replacement is None:
            # Remainder division never consumes its separately accumulated
            # quotient. Keep the exact estimates/subtractions and omit only
            # that unused allocation and its dead stores.
            replacement = original
            for old, new in (
                ("unsigned int c, *t, *x, *y;", "unsigned int c, *t, *x;"),
                ("\ty = mnew(n + 1);\n\n", ""),
                ("\t\ty[n - i] = 0;\n\n", ""),
                ("\t\t\t\t\ty[n - i]++;\n", ""),
                ("\t\t\ty[n - i] += c;\n", ""),
                ("\tmfree(y);\n\n", ""),
            ):
                if replacement.count(old) != 1:
                    raise ValueError("Pinned remainder operation changed: " + old)
                replacement = replacement.replace(old, new)
        path.write_text(source[:start] + replacement + source[end:])

    replace(
        "mpow",
        "\n#if SELFTEST",
        "f80f2e523292fa9cdd489f0e41354fa38ffa8666c557e1d74cd3238ace7fd889",
        POWER,
    )
    replace(
        "mmul",
        "\nunsigned int *\nmdiv(",
        "7af32128da4c0fca1b64bd9d27c55bf503e4854f23c27c342288b7c28d277134",
        MULTIPLY,
    )
    replace(
        "mmod",
        "\n// return both quotient",
        "c80482de63401e7919eb4cf5bd31e55a149a97590e92b44aa404af020f1282cd",
        None,
    )
