/* SPDX-License-Identifier: GPL-2.0-or-later */
#ifndef EIGEN_COMPACT_PHASE_H
#define EIGEN_COMPACT_PHASE_H
#include "aspex.h"
#include "ax_mathui.h"
#include "history.h"
#include "workspace.h"
#include <stdint.h>
#define CAS_PHASE_MAGIC 0x31504345u
#define CAS_PHASE_VERSION 0x0001000au
/* Private host result: no leaf entry ran, its image allocation failed, its
 * file closed successfully and no module owner remains. Never use this for
 * a generic resource error or a failure after leaf invocation. */
#define CAS_LEAF_ALLOCATION_FAILED (-100)
/* Input and result reuse share the engine's complete source extent. This
 * application limit is independent of the original Home editor contract. */
#define CAS_EXPRESSION_BYTES 4096u
#define CAS_ANSWER_BYTES 4096u
#define CAS_SESSION_BYTES 4096u
#define CAS_MATH_NODES 256u
#define CAS_MATH_CHECKPOINT_BYTES 8192u
/* No AST, module pointer, surface lease, callback or math-tree node pointer
 * survives a phase. The sole checkpoint pointer borrows supervisor-owned
 * serialized bytes during UI/save only; the engine always receives NULL. */
struct cas_view {
  uint32_t magic, version, bytes, initialized;
  /* Full editing capacity is borrowed during UI; the supervisor may retain
   * only the terminated source between phases. No overlay owns this pointer. */
  char* expression;
  uint32_t expression_capacity;
  char answer[CAS_ANSWER_BYTES], message[64];
  uint32_t cursor, selected, answer_page, replace_end;
  uint32_t function_mode, save_failed, result_text, natural;
  uint32_t matrix_rows, matrix_columns;
  uint16_t result_selection, input_selection;
  struct history command_history;
  /* Versioned logical editor state preserves incomplete fields. Dynamic tree,
   * layout and undo allocations are released before every overlay return. */
  char* math_checkpoint;
  uint32_t math_checkpoint_bytes;
  /* Input flags: ALPHA active=1, locked=2, uppercase=4. */
  uint8_t input_flags;
  /* UI-owned paged history is closed before return. Only availability and a
   * successful engine result waiting to be recorded cross phase boundaries. */
  uint32_t notebook_available, notebook_pending;
  /* Explicit user choice; a charged allocation ceiling, not available RAM. */
  uint32_t heap_budget;
  /* Successful complete result, including a verified notebook recall. */
  uint32_t result_valid;
  /* Display state refers to the complete protected CAS Ans. Recalling a
   * historical result without its variables deliberately clears this link. */
  uint32_t answer_approximate, answer_is_ans, evaluation_mode;
  /* Syntax offsets refer only to the exact source sent to eigen_eval. */
  uint32_t error_active, error_offset;
  /* One pending variable view. Names are bounded slices of the unchanged
   * session; formatted bytes are borrowed from a temporary supervisor owner. */
  uint32_t binding_begin, binding_length, binding_choice, binding_action;
  int32_t binding_status;
};
enum cas_evaluation_mode {
  CAS_EVAL_EXACT,
  CAS_EVAL_APPROXIMATE,
  CAS_DISPLAY_EXACT,
  CAS_DISPLAY_APPROXIMATE,
  CAS_BINDING_SOURCE
};
enum cas_binding_action { CAS_BINDING_NONE, CAS_BINDING_PREVIEW, CAS_BINDING_EDIT };
enum cas_ui_request {
  CAS_UI_EVALUATE = 1,
  CAS_UI_SAVE = 2,
  CAS_UI_SAVE_EXIT = 3,
  CAS_UI_EXIT_UNSAVED = 4,
  CAS_UI_SEND_HOME = 5,
  CAS_UI_DISPLAY = 6,
  CAS_UI_BINDING = 7
};
/* Rebuild all borrowed views on entry. Return a request only after the UI
 * call stack and painter callbacks have returned. Do not restore the stock
 * UI for an intermediate phase; the supervisor owns final restoration. */
typedef int32_t (*cas_ui_fn)(const struct ax_api*, struct cas_view*, char* session,
                             const char* binding_source);
int32_t cas_ui_entry(const struct ax_api*, struct cas_view*);
int32_t cas_ui_entry_session(const struct ax_api*, struct cas_view*, char* session);
int32_t cas_ui_entry_preview(const struct ax_api*, struct cas_view*, char* session,
                             const char* binding_source);

struct cas_eigensym_request;
struct cas_nroots_request;
struct cas_host {
  uint32_t version, bytes;
  void* context;
  int32_t (*math)(void*, uint32_t operation, double a, double b, double* result);
  /* A full bounded rule is copied into the caller's own frame. 1=rule, 0=end,
   * negative=I/O/identity failure. Nested transform calls use separate frames.
   * UINT32_MAX with NULL/0 closes a completed scan before result evaluation
   * or session export; the phase also closes after an interrupted scan. */
  int32_t (*rule)(void*, uint32_t index, char*, uint32_t capacity);
  /* Synchronous owned numeric leaf; all pointers expire on return. */
  int32_t (*eigensym)(void*, struct cas_eigensym_request*);
  int32_t (*nroots)(void*, struct cas_nroots_request*);
};
struct cas_evaluation {
  uint32_t version, bytes;
  struct cas_view* view;
  char* session;
  uint32_t session_capacity, heap_budget, work_limit;
  int32_t status;
  uint32_t exit_requested, live_bytes, peak_bytes, polls;
  /* Only CAS_BINDING_SOURCE accepts this separate borrowed output. It must
   * not alias the view or session and is never retained by the engine. */
  char* binding_output;
  uint32_t binding_capacity;
  /* A successful export larger than the borrowed session returns an exact
   * public-API allocation. The supervisor commits it after engine retirement.
   * Both fields must be zero on entry; failed evaluation leaves them zero. */
  char* session_replacement;
  uint32_t session_replacement_bytes;
};
typedef int32_t (*cas_engine_fn)(const struct ax_api*, const struct cas_host*,
                                 struct cas_evaluation*);
#endif
