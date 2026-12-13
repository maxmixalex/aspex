/* SPDX-License-Identifier: MIT. Optional application-owned math editor. */
#ifndef AX_MATHEDIT_H
#define AX_MATHEDIT_H
#include "ax_mathui.h"
#include "ax_mathdoc.h"
#ifdef __cplusplus
extern "C" {
#endif
struct axme_allocator {
  void* context;
  void* (*allocate)(void*, size_t);
  void (*release)(void*, void*);
};
enum axme_status { AXME_FALLBACK = 1 };
enum axme_dialect { AXME_EIGENMATH, AXME_NEUTRAL, AXME_SOURCE, AXME_ASPEX_EIGENMATH };
struct axme_editor {
  struct axm_tree tree;
  struct axm_box* boxes;
  uint8_t* workspace;
  struct axme_allocator allocator;
  void *undo, *redo;
  char* source;
  uint32_t* source_spans;
  size_t source_length;
  uint16_t maximum_nodes, selected_node, range_leaf, boundary_node;
  uint8_t range_begin, range_end, history_limit, fallback, boundary_after;
  int32_t scroll_x, scroll_y;
};
/* All allocation belongs to the caller, including undo. No global state,
 * Runtime service or CAS dependency. max_nodes is an explicit application
 * budget, not an implicit truncation. Failure preserves the live expression.
 * Initial history limit is 4; set to 0..32 to change retained undo steps. */
int axme_init(struct axme_editor*, const struct axme_allocator*, uint16_t initial_nodes,
              uint16_t max_nodes);
void axme_destroy(struct axme_editor*);
void axme_history_limit(struct axme_editor*, unsigned steps);
/* Fully parses before replacing the editor. Unsupported/malformed syntax is
 * retained byte-for-byte in balanced editable text rows and returns FALLBACK.
 * Source spans are copied, so the input buffer may be released immediately.
 * flags are AXD_PARSE_*; NATURAL is added automatically. Empty input is valid. */
int axme_load(struct axme_editor*, const char*, size_t length, unsigned flags);
int axme_insert(struct axme_editor*, const char*, size_t length);
int axme_wrap(struct axme_editor*, enum axm_kind);
/* Atomic constants use a separate namespace: i becomes sqrt(-1), e becomes
 * exp(1), so an engine binding of i/e cannot alter their meaning. ans displays
 * as Ans and exports the Eigenmath last value, independently of OS Home Ans. */
int axme_constant(struct axme_editor*, const char* name);
int axme_symbol(struct axme_editor*, const char* name);
/* Insert at the caret (or replace an explicit selection), retaining adjacent
 * text and adding multiplication where two operands meet. One undo action. */
int axme_insert_constant(struct axme_editor*, const char* name);
int axme_insert_symbol(struct axme_editor*, const char* name);
/* Atomically wrap the selection as argument 0 of an ASCII-named function.
 * 1..64 arguments; additional arguments are empty fields, and the cursor
 * enters the first new argument. One undo restores the original selection. */
int axme_function(struct axme_editor*, const char* name, unsigned argument_count);
/* Wrap the complete equation/system in solve(..., unknowns). A scalar equation
 * gets one empty variable field; a system gets an explicit variable vector,
 * one empty field per equation, including a singleton system. Variable names
 * are never guessed. One undo restores the prior expression and selection. */
int axme_solve(struct axme_editor*);
/* One transaction, then place the caret outside the completed power. */
int axme_power(struct axme_editor*, const char* exponent);
/* Matrix/list creation replaces the selected subtree/range. Dimensions are
 * explicit; 1xN and Nx1 retain their shape in NEUTRAL and reject unsupported
 * generic Eigenmath conversion. The explicit ASPEX_EIGENMATH extension retains
 * these dimensions. VECTOR/LIST/SYSTEM take rows=1, columns=cell count. */
int axme_container(struct axme_editor*, enum axm_kind, unsigned rows, unsigned columns);
int axme_select_node(struct axme_editor*, uint16_t node);
int axme_select_range(struct axme_editor*, uint16_t leaf, size_t begin, size_t end);
int axme_backspace(struct axme_editor*);
int axme_delete(struct axme_editor*);
/* RIGHT exits a completed last field to a structure boundary; LEFT reenters.
 * Boundary carets do not create empty mandatory fields or change evaluation.
 * Insertion at a boundary creates a row in the same undo transaction. */
int axme_move(struct axme_editor*, enum axm_direction);
int axme_cursor_position(struct axme_editor*, int32_t* x, int32_t* baseline);
int axme_undo(struct axme_editor*);
int axme_redo(struct axme_editor*);
int axme_layout(struct axme_editor*);
int axme_render(struct axme_editor*, int32_t x, int32_t baseline, const struct axm_painter*);
/* Scroll values are offsets to subtract from document coordinates. Both axes
 * follow the caret/selection. Rendering is still clipped by the application. */
int axme_scroll(struct axme_editor*, int32_t viewport_width, int32_t viewport_height);
/* Exact initial source until an edit, then unambiguous NEUTRAL serialization.
 * Needed includes NUL. A NULL output measures. FULL/UNSUPPORTED never changes
 * output. EIGENMATH unsupported semantics remain available through SOURCE. */
/* Imported source nodes keep exact byte spans. Generated grouping nodes may
 * have no source span. extract uses exact bytes when present, otherwise the
 * neutral form; imported-source navigation skips generated chunks/operators and
 * follows logical parent/child/sibling expressions in the displayed tree. */
int axme_source_span(const struct axme_editor*, uint16_t node, size_t* begin, size_t* end);
int axme_extract(const struct axme_editor*, uint16_t node, char*, size_t capacity);
uint16_t axme_navigate(const struct axme_editor*, uint16_t node, enum axd_move);
int axme_export(const struct axme_editor*, enum axme_dialect, char* output, size_t capacity,
                size_t* needed);
/* Versioned compact logical-tree checkpoint, including empty fields, atomic
 * constants, cursor, selection and structure boundary. AXME2 also imports AXME1. No engine
 * evaluation or placeholder substitution occurs. Import is transactional and bounded by max_nodes.
 * This stores editing structure; original source spelling is separately
 * available through SOURCE before edits. Typical overhead is two bytes/node
 * plus a short header. Export's needed includes NUL; import length excludes it. */
int axme_checkpoint_export(const struct axme_editor*, char*, size_t capacity, size_t* needed);
int axme_checkpoint_import(struct axme_editor*, const char*, size_t length);
#ifdef __cplusplus
}
#endif
#endif
