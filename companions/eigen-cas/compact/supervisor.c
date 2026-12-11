/* SPDX-License-Identifier: GPL-2.0-or-later
 * Only this supervisor, serialized session, UI values and the declared 16 KiB
 * application stack remain resident across phase changes. */
#include "supervisor.h"
#include "ax_overlay.h"
#include "math_ops.h"
#include "eigensym_api.h"
#include "nroots_api.h"
#include "assets.h"
#include "format.h"
#include "home.h"
#include "runtime.h"
#include "session.h"
#include "draft.h"
#include "checkpoint.h"
#include "aspex_sdk.h"
#include <string.h>
struct phase_io {
  const struct ax_api* api;
  int32_t rules;
  uint32_t position;
  uint32_t terminal;
};
static int32_t close_rules(struct phase_io* io) {
  if (io->rules < 0)
    return AX_OK;
  int32_t file = io->rules;
  io->rules = -1;
  /* The scoped read-only close consumes its stream even when it reports an
   * error. Never retry a released token or retain it across phase return. */
  return io->api->file_close(io->api->context, file);
}
static uint32_t checksum(const unsigned char* data, uint32_t bytes) {
  uint32_t value = ~0u;
  for (uint32_t i = 0; i < bytes; ++i) {
    value ^= data[i];
    for (unsigned bit = 0; bit < 8; ++bit)
      value = (value >> 1) ^ (0xedb88320u & (0u - (value & 1u)));
  }
  return ~value;
}
static int32_t rule(void* context, uint32_t index, char* buffer, uint32_t capacity) {
  struct phase_io* io = context;
  if (io->terminal)
    return AX_E_RESOURCE;
  const struct ax_api* api = io->api;
  if (index >= CAS_RULE_COUNT)
    return close_rules(io);
  const struct cas_rule_identity* identity = &cas_rules[index];
  if (!buffer || capacity < identity->bytes || !api->file_seek)
    return AX_E_RANGE;
  if (io->rules < 0) {
    io->rules = api->paths->open(api->context, CAS_RULE_PATH, AX_PATH_READ);
    io->position = 0;
    if (io->rules < 0)
      return io->rules;
    if (api->file_size(api->context, io->rules) != CAS_RULE_BYTES) {
      close_rules(io);
      return AX_E_IO;
    }
  }
  int32_t status = AX_E_IO;
  if (io->position == identity->offset ||
      api->file_seek(api->context, io->rules, identity->offset, AX_SEEK_SET) ==
          (int32_t)identity->offset) {
    io->position = identity->offset;
    uint32_t read = 0;
    while (read < identity->bytes) {
      int32_t received =
          api->file_read(api->context, io->rules, buffer + read, identity->bytes - read);
      if (received <= 0 || (uint32_t)received > identity->bytes - read)
        break;
      read += received;
      io->position += received;
    }
    if (read && read == identity->bytes && !buffer[read - 1] &&
        checksum((const unsigned char*)buffer, read) == identity->crc32)
      status = 1;
  }
  if (status != 1)
    close_rules(io);
  return status;
}
static int32_t load_leaf(struct phase_io* io, const struct cas_asset* asset,
                         struct ax_overlay* module) {
  if (io->terminal)
    return AX_E_RESOURCE;
  /* No file stream or original file buffer is held while publishing another
   * executable module. The next rule reopens and seeks to its checked offset. */
  int32_t closed = close_rules(io);
  if (closed != AX_OK)
    return closed;
  int32_t result = ax_overlay_load(io->api, asset->path, &asset->identity, module);
  /* A load may fail while its cleanup allocation remains Core-owned. The
   * entry has already been disabled; do not retry a failed release or permit
   * another phase. Core finish_scope is the sole remaining cleanup owner. */
  if (result != AX_OK && module->allocation) {
    io->terminal = 1;
    return AX_E_RESOURCE;
  }
  return result;
}
static int32_t unload_leaf(struct phase_io* io, struct ax_overlay* module, int32_t result) {
  /* The numeric function has returned and no pointer to its code/data escapes. */
  int32_t released = ax_overlay_unload(io->api, module);
  if (released != AX_OK || module->allocation) {
    io->terminal = 1;
    return AX_E_RESOURCE;
  }
  return result;
}
static int32_t numeric(void* context, uint32_t operation, double a, double b, double* output) {
  struct phase_io* io = context;
  if (operation >= CAS_MATH_COUNT || !output)
    return AX_E_ARGUMENT;
  struct ax_overlay module = {0};
  int32_t result = load_leaf(io, &cas_math_assets[operation], &module);
  if (result != AX_OK)
    return result;
  // The pinned synchronous leaf has no escaping code/data pointer.
  // NOLINTNEXTLINE(performance-no-int-to-ptr)
  result = ((cas_math_fn)module.entry)(a, b, output);
  return unload_leaf(io, &module, result);
}
static int32_t eigensym(void* context, struct cas_eigensym_request* request) {
  struct phase_io* io = context;
  if (!request || request->version != CAS_EIGENSYM_VERSION || request->bytes != sizeof(*request))
    return AX_E_ARGUMENT;
  struct ax_overlay module = {0};
  int32_t result = load_leaf(io, &cas_eigensym_asset, &module);
  if (result != AX_OK)
    return result;
  // The leaf returns every error normally, including cooperative cancellation.
  // NOLINTNEXTLINE(performance-no-int-to-ptr)
  result = ((cas_eigensym_fn)module.entry)(request);
  return unload_leaf(io, &module, result);
}
static int32_t nroots(void* context, struct cas_nroots_request* request) {
  struct phase_io* io = context;
  if (!request || request->version != CAS_NROOTS_VERSION || request->bytes != sizeof(*request))
    return AX_E_ARGUMENT;
  struct ax_overlay module = {0};
  int32_t result = load_leaf(io, &cas_nroots_asset, &module);
  if (result != AX_OK)
    return result;
  // The leaf returns every error normally, including cooperative cancellation.
  // NOLINTNEXTLINE(performance-no-int-to-ptr)
  result = ((cas_nroots_fn)module.entry)(request);
  return unload_leaf(io, &module, result);
}
int32_t cas_evaluate_phase(const struct ax_api* api, struct cas_evaluation* evaluation) {
  struct ax_overlay module = {0};
  struct phase_io io = {api, -1, 0, 0};
  int32_t status = load_leaf(&io, &cas_engine_asset, &module);
  int loaded = status == AX_OK;
  if (status == AX_OK) {
    const struct cas_host host = {CAS_PHASE_VERSION, sizeof(host), &io, numeric, rule,
                                  eigensym,          nroots};
    // AXRT loader checked the pinned image and published this owned entry.
    // NOLINTNEXTLINE(performance-no-int-to-ptr)
    status = ((cas_engine_fn)module.entry)(api, &host, evaluation);
  }
  /* A cancelled or failed evaluator may unwind over transform's normal
   * close marker. Its bindings were not exported; consume that remaining
   * read-only handle before unloading the engine. */
  int32_t closed = close_rules(&io);
  if (closed != AX_OK)
    status = closed;
  /* The engine clears callbacks and destroys every AST before this boundary.
   * AX_E_RESOURCE can leave Core-owned RAM/transient tokens, with no engine
   * callback registered. The application must then exit directly to Core's
   * finish_scope; it may not load another UI or engine phase. */
  if (loaded)
    status = unload_leaf(&io, &module, status);
  return io.terminal ? AX_E_RESOURCE : status;
}
#ifndef CAS_CONTRACT
static struct cas_view view;
static uint32_t generation;
static struct cas_checkpoint checkpoint, expression, definitions;
static int32_t resize_text(const struct ax_api* api, int editing) {
  ax_u32 used = expression.data ? (ax_u32)strlen(expression.data) : 0;
  int32_t status =
      cas_checkpoint_resize(api, &expression, used, editing ? CAS_EXPRESSION_BYTES : used + 1u);
  view.expression = expression.data;
  view.expression_capacity = expression.capacity;
  if (status != AX_OK)
    return status;
  used = definitions.data ? (ax_u32)strlen(definitions.data) : 0;
  status = cas_checkpoint_resize(api, &definitions, used, editing ? CAS_SESSION_BYTES : used + 1u);
  return status;
}
static int save(const struct ax_api* api) {
  size_t definition_bytes = strlen(definitions.data);
  int failed =
      cas_checkpoint_resize(api, &definitions, (ax_u32)definition_bytes, CAS_SESSION_BYTES);
  /* A failed release is terminal; the caller must return to Core cleanup. */
  if (failed) {
    view.save_failed = 1;
    return failed;
  }
  failed = cas_workspace_append(definitions.data, definitions.capacity, view.heap_budget);
  int omitted =
      failed ? 0 : history_append(&view.command_history, definitions.data, definitions.capacity);
  if (!failed)
    failed = generation == UINT32_MAX ? -1 : cas_draft_stage(&view, generation + 1u);
  if (!failed)
    failed = session_save(definitions.data, &generation);
  definitions.data[definition_bytes] = 0;
  eigen_snprintf(view.message, sizeof(view.message),
                 failed                  ? "Save failed; F6 again exits unsaved"
                 : view.notebook_pending ? "Session saved; result history unavailable"
                 : omitted               ? "Session saved; history did not fit"
                                         : "Session and history saved");
  view.save_failed = failed != 0;
  return failed != 0;
}
static void editor_defaults(void) {
  uint32_t budget = view.heap_budget;
  /* Preserve the restored command history and the supervisor's checkpoint
   * owner, while resetting every editor/result flag, including future tail
   * fields. These are bounded regions of the same complete view object. */
  memset(&view.cursor, 0,
         offsetof(struct cas_view, command_history) - offsetof(struct cas_view, cursor));
  memset(&view.math_checkpoint_bytes, 0,
         sizeof(view) - offsetof(struct cas_view, math_checkpoint_bytes));
  view.heap_budget = budget;
  strcpy(view.expression, "1/3+1/6");
  strcpy(view.answer, "Try 1/3+1/6, factor(x^4-1), d(x^3,x)");
  view.cursor = 7;
  view.matrix_rows = view.matrix_columns = 2;
  view.result_selection = view.input_selection = 0xffffu;
  view.natural = 1;
  view.math_checkpoint[0] = 0;
  view.error_offset = UINT32_MAX;
}

int main(void) {
  const struct ax_api* api = aspex_api();
  if (!api || !api->managed_surface || !api->managed_redraw || !api->key_wait)
    return 1;
  int result = resize_text(api, 1);
  int need_redraw = 0;
  struct cas_checkpoint binding = {0};
  if (result != AX_OK)
    goto cleanup;
  result = cas_checkpoint_resize(api, &checkpoint, 0, CAS_MATH_CHECKPOINT_BYTES);
  if (result != AX_OK)
    goto cleanup;
  view.math_checkpoint = checkpoint.data;
  view.magic = CAS_PHASE_MAGIC;
  view.version = CAS_PHASE_VERSION;
  view.bytes = sizeof(view);
  view.initialized = 1;
  view.heap_budget = CAS_ENGINE_HEAP_BUDGET;
  editor_defaults();
  int restored = session_load(definitions.data, definitions.capacity, &generation);
  int draft = 0;
  if (restored > 0) {
    view.heap_budget = cas_workspace_restore(definitions.data);
    history_restore(&view.command_history, definitions.data);
    /* Strip only our appended history comment lines; engine replay needs the
     * definitions, and repeated Save must not grow duplicate history. */
    char* read = definitions.data;
    char* write = definitions.data;
    while (*read) {
      char* end = strchr(read, '\n');
      if (!end)
        end = read + strlen(read);
      else
        ++end;
      if (strncmp(read, "#H:", 3)) {
        size_t n = (size_t)(end - read);
        // Both ranges are within the same terminated definitions.data buffer; write <= read.
        // NOLINTNEXTLINE(clang-analyzer-security.insecureAPI.DeprecatedOrUnsafeBufferHandling)
        memmove(write, read, n);
        write += n;
      }
      read = end;
    }
    *write = 0;
    draft = cas_draft_load(&view, generation);
    if (draft < 0)
      editor_defaults();
  }
  eigen_snprintf(view.message, sizeof(view.message),
                 draft < 0      ? "Session restored; draft unavailable"
                 : draft > 0    ? "Session and editor restored"
                 : restored > 0 ? "Session restored"
                 : restored < 0 ? "Session read failed"
                                : "ON clears input; F4 opens tools");
  for (;;) {
    result = resize_text(api, 1);
    if (result != AX_OK)
      break;
    result = cas_checkpoint_resize(api, &checkpoint, view.math_checkpoint_bytes,
                                   CAS_MATH_CHECKPOINT_BYTES);
    view.math_checkpoint = checkpoint.data;
    if (result != AX_OK)
      break;
    struct ax_overlay module = {0};
    need_redraw = 1;
    result = ax_overlay_load(api, cas_ui_asset.path, &cas_ui_asset.identity, &module);
    // AXRT loader checked the pinned image and published this owned entry.
    int32_t request =
        // NOLINTNEXTLINE(performance-no-int-to-ptr)
        result == AX_OK ? ((cas_ui_fn)module.entry)(api, &view, definitions.data, binding.data)
                        : result;
    if (view.math_checkpoint != checkpoint.data)
      request = AX_E_ABI;
    int32_t released = ax_overlay_unload(api, &module);
    if (released != AX_OK || request < 0) {
      result = released != AX_OK ? released : request;
      break;
    }
    if (request != CAS_UI_BINDING && cas_checkpoint_destroy(api, &binding) != AX_OK) {
      result = AX_E_RESOURCE;
      break;
    }
    if (request == CAS_UI_EVALUATE || request == CAS_UI_DISPLAY || request == CAS_UI_BINDING) {
      result =
          cas_checkpoint_resize(api, &checkpoint, view.math_checkpoint_bytes,
                                view.math_checkpoint_bytes ? view.math_checkpoint_bytes + 1u : 0);
      view.math_checkpoint = checkpoint.data;
      if (result != AX_OK)
        break;
      result = resize_text(api, 0);
      if (result != AX_OK)
        break;
      if (request == CAS_UI_BINDING && !binding.data) {
        if (api->mem_alloc && api->mem_free)
          binding.data = api->mem_alloc(api->context, CAS_ANSWER_BYTES);
        if (binding.data)
          binding.capacity = CAS_ANSWER_BYTES;
        if (!binding.data) {
          view.binding_status = AX_E_RESOURCE;
          eigen_snprintf(view.message, sizeof(view.message),
                         "Value preview unavailable; value kept");
          continue;
        }
      }
      if (request == CAS_UI_EVALUATE)
        view.notebook_pending = 0;
      struct cas_evaluation evaluation = {CAS_PHASE_VERSION,
                                          sizeof(evaluation),
                                          &view,
                                          definitions.data,
                                          definitions.capacity,
                                          view.heap_budget,
                                          1000000u,
                                          0,
                                          0,
                                          0,
                                          0,
                                          0,
                                          request == CAS_UI_BINDING ? binding.data : NULL,
                                          request == CAS_UI_BINDING ? CAS_ANSWER_BYTES : 0,
                                          NULL,
                                          0};
      /* No engine operation can read, mutate or retain the editor checkpoint. */
      view.math_checkpoint = NULL;
      result = cas_evaluate_phase(api, &evaluation);
      view.math_checkpoint = checkpoint.data;
      if (evaluation.session_replacement) {
        struct cas_checkpoint replacement = {evaluation.session_replacement,
                                             evaluation.session_replacement_bytes};
        if (result == AX_OK && cas_checkpoint_destroy(api, &definitions) == AX_OK) {
          definitions = replacement;
        } else {
          (void)cas_checkpoint_destroy(api, &replacement);
          result = AX_E_RESOURCE;
        }
      }
      if (request == CAS_UI_EVALUATE)
        view.result_valid = result == AX_OK && evaluation.status == 0;
      if (result != AX_OK)
        break;
      if (request == CAS_UI_EVALUATE && evaluation.status == 0)
        view.notebook_pending = 1;
      if (evaluation.exit_requested) {
        if (cas_checkpoint_destroy(api, &binding) != AX_OK) {
          result = AX_E_RESOURCE;
          break;
        }
        int saved = save(api);
        if (saved <= 0) {
          result = saved;
          break;
        }
      }
    } else if (request == CAS_UI_SEND_HOME) {
      size_t length = view.result_valid ? cas_home_length(view.answer) : 0;
      if (!(api->capabilities & AX_CAP_HOME_INPUT) || !length) {
        eigen_snprintf(view.message, sizeof(view.message), "Result cannot be sent to Home");
      } else {
        int saved = save(api);
        if (saved < 0) {
          result = saved;
          break;
        }
        if (!saved) {
          view.answer[length] = 0;
          cas_runtime_result_home(view.answer);
          break;
        }
      }
    } else if (request == CAS_UI_SAVE || request == CAS_UI_SAVE_EXIT) {
      int saved = save(api);
      if (saved < 0 || (!saved && request == CAS_UI_SAVE_EXIT)) {
        result = saved;
        break;
      }
    } else if (request == CAS_UI_EXIT_UNSAVED)
      break;
    else {
      result = AX_E_ARGUMENT;
      break;
    }
  }
cleanup:
  if (cas_checkpoint_destroy(api, &binding) != AX_OK)
    result = AX_E_RESOURCE;
  view.math_checkpoint = NULL;
  if (cas_checkpoint_destroy(api, &checkpoint) != AX_OK)
    result = AX_E_RESOURCE;
  view.expression = NULL;
  view.expression_capacity = 0;
  if (cas_checkpoint_destroy(api, &expression) != AX_OK)
    result = AX_E_RESOURCE;
  if (cas_checkpoint_destroy(api, &definitions) != AX_OK)
    result = AX_E_RESOURCE;
  if (need_redraw && api->managed_redraw(api->context) != AX_OK)
    return 2;
  return result;
}
#endif
