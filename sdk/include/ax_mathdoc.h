/* SPDX-License-Identifier: MIT. Neutral bounded math syntax; no engine AST. */
#ifndef AX_MATHDOC_H
#define AX_MATHDOC_H
#include <stddef.h>
#include <stdint.h>
#ifdef __cplusplus
extern "C" {
#endif
#define AXD_NONE UINT16_MAX
#define AXD_MAX_SOURCE 4095u
#define AXD_MAX_NODES 192u
#define AXD_MAX_DEPTH 24u
#define AXD_LIMIT_DEPTH 64u
#define AXD_MAX_EXTENT 4096
#define AXD_MAX_MATRIX 6u
#define AXD_LIMIT_SOURCE 65534u
#define AXD_LIMIT_NODES 65534u
#define AXD_LIMIT_MATRIX 64u
enum axd_status {
  AXD_OK,
  AXD_INVALID,
  AXD_SYNTAX,
  AXD_FULL,
  AXD_DEPTH,
  AXD_RANGE,
  AXD_UNSUPPORTED
};
enum axd_kind {
  AXD_TEXT,
  AXD_INFIX,
  AXD_PREFIX,
  AXD_POSTFIX,
  AXD_GROUP,
  AXD_FRACTION,
  AXD_POWER,
  AXD_SUBSCRIPT,
  AXD_ROOT,
  AXD_CALL,
  AXD_INTEGRAL,
  AXD_SUM,
  AXD_MATRIX,
  AXD_MATRIX_ROW,
  AXD_ABS,
  AXD_DERIVATIVE,
  AXD_PRODUCT,
  AXD_LIMIT,
  AXD_EQUATION,
  AXD_VECTOR,
  AXD_LIST,
  AXD_SYSTEM
};
struct axd_node {
  uint16_t kind, parent, first, next, begin, end, count, rows, columns, token;
};
struct axd_box {
  int32_t width, ascent, descent, x, y;
};
struct axd_document {
  const char* source;
  struct axd_node* nodes;
  uint16_t length, capacity, used, root;
};
/* No allocation. Source remains immutable and alive with the document.
 * Explicit multiplication only. Operators use algebraic/Eigenmath precedence:
 * unary sign applies to a term, powers associate right, products/division left.
 * Parentheses are retained; x^(-2) is accepted, x^-2 is deliberately rejected.
 * A vector has 2..6 cells; matrices have 2..6 rows and 2..6 columns. Singleton
 * tensor axes, strings, non-ASCII tokens and higher-rank tensors are rejected.
 * Any failure invalidates the document; a partial parse is never successful. */
int axd_parse(struct axd_document*, const char*, size_t length, struct axd_node*, size_t capacity);
enum axd_parse_flags {
  AXD_PARSE_SPACED_PRODUCTS = 1u,
  /* Opt-in neutral document dialect: equations and explicit list/vector/
   * matrix/system calls and printable quoted string items; storage may grow
   * to LIMIT_SOURCE/LIMIT_NODES. Strings are retained as text, never evaluated.
   * No implicit multiplication is inferred by this flag. */
  AXD_PARSE_NATURAL = 4u,
  /* Eigenmath sum/product take (index,lower,upper,body); the neutral
   * document dialect takes (body,index,lower,upper). This explicit flag
   * normalizes argument children without changing their source spans. */
  AXD_PARSE_EIGENMATH = 8u
};
/* Optional Eigenmath-style output dialect: a space between factors means
 * multiplication, and only an immediately adjacent '(' starts a function
 * call. Thus "x (y+1)" is a product and "x(y+1)" remains a call. Source spans
 * remain exact. Zero flags preserves axd_parse's existing grammar. */
int axd_parse_ex(struct axd_document*, const char*, size_t length, struct axd_node*,
                 size_t capacity, unsigned flags);
int axd_validate(const struct axd_document*, uint8_t* workspace, size_t bytes);
int axd_layout(const struct axd_document*, struct axd_box*, size_t count, uint8_t* workspace,
               size_t bytes);
struct axd_painter {
  void* context;
  void (*text)(void*, int32_t x, int32_t baseline, const char*, size_t);
  void (*line)(void*, int32_t x, int32_t y, int32_t x2, int32_t y2);
};
/* Layout must have succeeded for this unchanged document. Callback clipping
 * belongs to the caller. Font metrics are fixed 6x7 cells; no shaping occurs. */
int axd_render(const struct axd_document*, const struct axd_box*, int32_t x, int32_t baseline,
               const struct axd_painter*);
/* Exact original source span, never a display reconstruction. Returns FULL
 * without touching output when its terminating zero cannot fit. */
/* The extended renderer uses caller scratch instead of a fixed stack buffer. */
int axd_render_ex(const struct axd_document*, const struct axd_box*, int32_t x, int32_t baseline,
                  const struct axd_painter*, uint8_t* workspace, size_t workspace_bytes);
int axd_extract(const struct axd_document*, uint16_t node, char*, size_t capacity);
enum axd_move { AXD_PARENT, AXD_FIRST_CHILD, AXD_PREVIOUS, AXD_NEXT };
uint16_t axd_navigate(const struct axd_document*, uint16_t node, enum axd_move);
int axd_position(const struct axd_document*, const struct axd_box*, uint16_t node, int32_t* x,
                 int32_t* baseline);
#ifdef __cplusplus
}
#endif
#endif
