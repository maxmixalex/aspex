"""Keep symbol capacity while removing redundant ARM symbol storage and code."""

from __future__ import annotations

import re
from collections.abc import Callable
from pathlib import Path


def transform_storage(port: Path, change: Callable[[str, str, str], None]) -> None:
    arm = "defined(__arm__) && __SIZEOF_POINTER__ == 4"
    change(
        "src/defs.h",
        "\tunsigned char k, tag;\n} U;",
        "\tunsigned char k, tag;\n#if " + arm + "\n"
        "    struct U* symbol_binding; /* Existing tail padding in ARM U. */\n"
        "#endif\n} U;\n#if " + arm + "\n"
        'static_assert(sizeof(U) == 16, "ARM atom extent changed");\n'
        'static_assert(__builtin_offsetof(U, symbol_binding) == 12, "Symbol tail offset changed");\n'
        "#endif",
    )
    change(
        "src/defs.h",
        "extern U *binding[];\nextern U *arglist[];",
        "#if " + arm + "\n#define eigen_binding(i) (symtab[(i)].symbol_binding)\n"
        "#else\nextern U* binding[];\n#define eigen_binding(i) (binding[(i)])\n#endif\n"
        "/* SYM uses only the first pointer of this union for its print name. */\n"
        "#define eigen_arglist(i) (symtab[(i)].u.cons.cdr)",
    )
    change(
        "src/data.cpp",
        "U symtab[NSYM], *binding[NSYM], *arglist[NSYM];",
        "U symtab[NSYM];\n#if !(" + arm + ")\nU* binding[NSYM];\n#endif",
    )
    change(
        "port.cpp",
        "  memset(binding, 0, NSYM * sizeof(U*));\n  memset(arglist, 0, NSYM * sizeof(U*));",
        "#if !(" + arm + ")\n  memset(binding, 0, NSYM * sizeof(U*));\n#endif",
    )
    for path in [port / "port.cpp", *sorted((port / "src").glob("*.cpp"))]:
        if path.name == "data.cpp":
            continue
        source = path.read_text()
        for name in ("binding", "arglist"):
            source = re.sub(r"\b" + name + r"\[([^\]\n]+)\]", r"eigen_" + name + r"(\1)", source)
        path.write_text(source)

    path = port / "src/init.cpp"
    source = path.read_text()
    matches = list(re.finditer(r'^\s*std_symbol\("([^"\\]+)", ([A-Z_]+)\);', source, re.MULTILINE))
    if len(matches) < 150 or "#define HAS_LIMIT_SOLVER 1" not in (port / "src/defs.h").read_text():
        raise ValueError("Pinned complete standard symbol initialization changed")
    offset = 0
    offsets = []
    for match in matches:
        offsets.append(offset)
        offset += len(match[1].encode("ascii")) + 1
    if offset > 65535:
        raise ValueError("Standard symbol names exceed the checked offset table")
    table = (
        "\nstatic const char compact_symbol_names[] =\n"
        + "\n".join('    "' + m[1] + '\\0"' for m in matches)
        + ";\nstatic const unsigned short compact_symbol_offsets[] = {"
        + ",".join(map(str, offsets))
        + "};\nstatic const unsigned char compact_symbol_indices[] = {"
        + ",".join(m[2] for m in matches)
        + "};\n"
    )
    loop = (
        "\n    for (unsigned n = 0; n < sizeof(compact_symbol_indices); ++n)\n"
        "        std_symbol((char*)compact_symbol_names + compact_symbol_offsets[n],\n"
        "                   compact_symbol_indices[n]);"
    )
    for index, match in reversed(list(enumerate(matches))):
        source = source[: match.start()] + (loop if index == 0 else "") + source[match.end() :]
    source = source.replace('#include "defs.h"', '#include "defs.h"\n' + table, 1)
    path.write_text(source)

    replacements = 0
    pattern = r"qsort\(([^;\n]+), n, sizeof \(U \*\), ([a-z_]+)\);"
    for path in sorted((port / "src").glob("*.cpp")):
        source, count = re.subn(pattern, r"eigen_sort(\1, n, \2);", path.read_text())
        replacements += count
        path.write_text(source)
    if replacements != 4:
        raise ValueError("Pinned pointer-only sorting call sites changed")
    change(
        "src/defs.h",
        '#include "prototypes.h"',
        '#include "prototypes.h"\nvoid eigen_sort(U**, unsigned, int (*)(const void*, const void*));',
    )
    (port / "src/compact_sort.cpp").write_text((Path(__file__).parent / "sort.cpp").read_text())
