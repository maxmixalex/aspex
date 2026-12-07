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
  AXM_SUM
};
enum axm_status { AXM_OK = 0, AXM_INVALID = -1, AXM_FULL = -2, AXM_RANGE = -3 };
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
/* Node/text storage belongs to caller, no allocations. Up to1024 nodes,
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
/* Bounded conventional CAS text: sqrt, power, quotient,2x2 tuple, definite
 * integral(body,var,lo,hi),sum(body,var,lo,hi). Empty leaves are invalid. */
int axm_serialize(const struct axm_tree*, char* output, size_t capacity);
#ifdef __cplusplus
}
#endif
#endif
