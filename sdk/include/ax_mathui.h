/* SPDX-License-Identifier: MIT. No CAS AST or Runtime dependency. */
#ifndef AX_MATHUI_H
#define AX_MATHUI_H
#include <stddef.h>
#include <stdint.h>
#ifdef __cplusplus
extern "C" {
#endif
enum axm_kind {
  AXM_TEXT,
  AXM_ROW,
  AXM_FRACTION,
  AXM_POWER,
  AXM_ROOT,
  AXM_MATRIX2,
  AXM_INTEGRAL,
  AXM_SUM,
  AXM_GROUP,
  AXM_ABS,
  AXM_SUBSCRIPT,
  AXM_NTH_ROOT,
  AXM_DERIVATIVE,
  AXM_PRODUCT,
  AXM_LIMIT,
  AXM_VECTOR,
  AXM_LIST,
  AXM_MATRIX,
  AXM_SYSTEM,
  AXM_COMMA,
  AXM_STACK,
  AXM_EQUATION,
  AXM_COMPLEX,
  AXM_FUNCTION,
  AXM_CONSTANT,
  AXM_INDEFINITE_INTEGRAL,
  AXM_MATRIX_ROW,
  AXM_CELLS,
  AXM_SYMBOL
};
enum axm_status {
  AXM_OK = 0,
  AXM_INVALID = -1,
  AXM_FULL = -2,
  AXM_RANGE = -3,
  AXM_UNSUPPORTED = -4
};
#define AXM_NONE UINT16_MAX
struct axm_node {
  enum axm_kind kind;
  uint16_t child[4];
  char text[32];
};
struct axm_box {
  int32_t width, ascent, descent, x[4], y[4];
};
struct axm_tree {
  struct axm_node* nodes;
  uint16_t capacity, used, root, selected;
  uint8_t cursor;
};
/* Node/text storage belongs to caller, no allocations. Up to65534 nodes,
 * depth64. A text leaf has31 bytes; compose long input with ROW nodes. */
int axm_init(struct axm_tree* tree, struct axm_node* nodes, uint16_t capacity);
int axm_insert(struct axm_tree* tree, char ascii);
int axm_backspace(struct axm_tree* tree);
int axm_select(struct axm_tree* tree, uint16_t leaf, size_t cursor);
enum axm_direction { AXM_LEFT, AXM_RIGHT, AXM_UP, AXM_DOWN };
/* Use boxes from a successful unchanged layout. Left/right cross leaf edges;
 * up/down choose the nearest field in that direction and clamp the cursor.
 * No movement at an outer edge is successful and leaves selection unchanged. */
int axm_move(struct axm_tree* tree, const struct axm_box*, enum axm_direction);
/* Wrap the selected leaf. Existing text becomes child0; other leaves are empty.
 * Selects child1 when present. INTEGRAL/SUM slots:body,lower,upper,variable.
 * MATRIX2 slots are row-major; ROW/POWER/FRACTION use2 children, ROOT uses1. */
int axm_wrap(struct axm_tree* tree, enum axm_kind kind);
typedef int (*axm_measure_text)(void*, const char*, size_t, struct axm_box*);
struct axm_painter {
  void* context;
  void (*text)(void*, int32_t, int32_t, const char*, size_t);
  void (*line)(void*, int32_t, int32_t, int32_t, int32_t);
};
/* Text callback receives a baseline. NULL measure means6x7 ASCII cells.
 * Caller provides used boxes and used workspace bytes; detects cycles, bad
 * indices, oversized geometry, and excessive depth before rendering. */
int axm_layout(const struct axm_tree*, struct axm_box*, size_t box_count, uint8_t* workspace,
               size_t workspace_bytes, axm_measure_text, void*);
int axm_render(const struct axm_tree*, const struct axm_box*, int32_t x, int32_t baseline,
               const struct axm_painter*);
/* Natural typography uses the same model/box/painter ABI, with 3x5 script
 * glyphs drawn by line callbacks and a four-pixel script cell. Script size has
 * a legible floor; nested scripts retain structural offsets. All rules and
 * large symbols follow their measured children. Match these two entry points. */
int axm_layout_natural(const struct axm_tree*, struct axm_box*, size_t count, uint8_t* workspace,
                       size_t bytes);
int axm_render_natural(const struct axm_tree*, const struct axm_box*, int32_t x, int32_t baseline,
                       const struct axm_painter*);
/* Bounded Eigenmath text: sqrt, power, quotient,2x2 tuple, definite
 * defint(body,var,lo,hi),sum(var,lo,hi,body). Empty leaves are invalid. */
int axm_serialize(const struct axm_tree*, char* output, size_t capacity);
/* Child counts are public for applications traversing a validated tree.
 * New slots: derivative(body,var,order); limit(body,var,target,direction);
 * nth-root(body,index); complex(real,imag); indefinite-integral(body,var).
 * VECTOR/LIST/MATRIX/SYSTEM own one child. COMMA joins cells; STACK joins
 * rows/equations. FUNCTION uses text as an ASCII function identifier.
 * CONSTANT text is one of pi,e,i,infinity,ans. The original eight kinds retain
 * their values and binary layout. */
unsigned axm_child_count(enum axm_kind);
/* ROW concatenates raw text fragments; juxtaposed structured operands require
 * multiplication. This shared predicate keeps rendering and export consistent. */
int axm_row_product(const struct axm_tree*, uint16_t row);
/* Original 5x7 mathematical glyphs. Symbols retain ASCII semantic names and
 * occupy one six-pixel cell, independently of their identifier byte length. */
int axm_symbol_bitmap(const char* name, uint8_t rows[7]);
enum axm_dialect { AXM_EIGENMATH, AXM_NEUTRAL, AXM_ASPEX_EIGENMATH };
/* NEUTRAL uses explicit list/vector/matrix/system/eq/limit calls. EIGENMATH
 * rejects semantic constructs the engine cannot express (equation values,
 * lists, singleton tensor axes), instead of reinterpreting
 * them as assignments/scalars. ASPEX_EIGENMATH explicitly targets the optional
 * compact engine's list/vector/matrix constructors, retaining singleton axes.
 * Bare equations/systems still require an explicit solve function and unknowns.
 * No engine code or capability is linked by selecting a dialect.
 * Empty fields are rejected. Output is cleared
 * on failure; a NULL output measures the required bytes INCLUDING NUL. */
int axm_serialize_ex(const struct axm_tree*, enum axm_dialect, char* output, size_t capacity,
                     size_t* needed);
int axm_position(const struct axm_tree*, const struct axm_box*, uint16_t, int32_t* x,
                 int32_t* baseline);

#ifdef __cplusplus
}
#endif
#endif
