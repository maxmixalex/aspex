/* SPDX-License-Identifier: GPL-2.0-or-later
 * Cold serialized load/save phase. No callback or owner survives this module. */
#include "persistence.h"
#include "session.h"
#include "draft.h"
#include "runtime.h"
#include "format.h"
#include <string.h>
static int save(struct cas_view* view, char* definitions, struct cas_persistence* state) {
  size_t definition_bytes = strlen(definitions);
  int failed;
  failed = cas_workspace_append(definitions, state->capacity, view->heap_budget);
  int omitted = failed ? 0 : history_append(&view->command_history, definitions, state->capacity);
  if (!failed)
    failed = state->generation == UINT32_MAX ? -1 : cas_draft_stage(view, state->generation + 1u);
  if (!failed)
    failed = session_save(definitions, &state->generation);
  definitions[definition_bytes] = 0;
  eigen_snprintf(view->message, sizeof(view->message),
                 failed                   ? "Save failed; F6 again exits unsaved"
                 : view->notebook_pending ? "Session saved; result history unavailable"
                 : omitted                ? "Session saved; history did not fit"
                                          : "Session and history saved");
  view->save_failed = failed != 0;
  return failed != 0;
}
static void editor_defaults(struct cas_view* view) {
  uint32_t budget = view->heap_budget;
  /* Preserve the restored command history and the supervisor's checkpoint
   * owner, while resetting every editor/result flag, including future tail
   * fields. These are bounded regions of the same complete view object. */
  memset(&view->cursor, 0,
         offsetof(struct cas_view, command_history) - offsetof(struct cas_view, cursor));
  memset(&view->math_checkpoint_bytes, 0,
         sizeof(*view) - offsetof(struct cas_view, math_checkpoint_bytes));
  view->heap_budget = budget;
  strcpy(view->expression, "1/3+1/6");
  strcpy(view->answer, "Try 1/3+1/6, factor(x^4-1), d(x^3,x)");
  view->cursor = 7;
  view->matrix_rows = view->matrix_columns = 2;
  view->result_selection = view->input_selection = 0xffffu;
  view->natural = 1;
  view->math_checkpoint[0] = 0;
  view->error_offset = UINT32_MAX;
}

int32_t cas_persistence_entry(const struct ax_api* api, struct cas_view* view, char* definitions,
                              struct cas_persistence* state) {
  if (!api || !view || !definitions || !state || state->version != CAS_PHASE_VERSION ||
      state->bytes != sizeof(*state) || state->capacity != CAS_SESSION_BYTES ||
      state->operation > CAS_PERSIST_SAVE || view->magic != CAS_PHASE_MAGIC ||
      view->version != CAS_PHASE_VERSION || view->bytes != sizeof(*view) || !view->expression ||
      !view->expression_capacity || view->expression_capacity > CAS_EXPRESSION_BYTES ||
      (state->operation == CAS_PERSIST_LOAD &&
       (view->expression_capacity != CAS_EXPRESSION_BYTES || !view->math_checkpoint)))
    return AX_E_ABI;
  if (cas_runtime_begin(api))
    return AX_E_ABI;
  int result = 0;
  if (state->operation == CAS_PERSIST_SAVE) {
    result = save(view, definitions, state);
  } else {
    editor_defaults(view);
    int restored = session_load(definitions, state->capacity, &state->generation);
    int draft = 0;
    if (restored > 0) {
      view->heap_budget = cas_workspace_restore(definitions);
      history_restore(&view->command_history, definitions);
      /* Strip only our appended history comment lines; engine replay needs the
       * definitions, and repeated Save must not grow duplicate history. */
      char* read = definitions;
      char* write = definitions;
      while (*read) {
        char* end = strchr(read, '\n');
        if (!end)
          end = read + strlen(read);
        else
          ++end;
        if (strncmp(read, "#H:", 3)) {
          size_t n = (size_t)(end - read);
          // Both ranges are within the same terminated definitions buffer; write <= read.
          // NOLINTNEXTLINE(clang-analyzer-security.insecureAPI.DeprecatedOrUnsafeBufferHandling)
          memmove(write, read, n);
          write += n;
        }
        read = end;
      }
      *write = 0;
      draft = cas_draft_load(view, state->generation);
      if (draft < 0)
        editor_defaults(view);
    }
    eigen_snprintf(view->message, sizeof(view->message),
                   draft < 0      ? "Session restored; draft unavailable"
                   : draft > 0    ? "Session and editor restored"
                   : restored > 0 ? "Session restored"
                   : restored < 0 ? "Session read failed"
                                  : "ON clears input; F4 opens tools");
  }
  return cas_runtime_end() ? AX_E_RESOURCE : result;
}
