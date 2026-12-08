/* SPDX-License-Identifier: GPL-2.0-or-later
 * Only this supervisor, serialized session, UI values and the declared 16 KiB
 * application stack remain resident across phase changes. */
#include "supervisor.h"
#include "ax_overlay.h"
#include "math_ops.h"
#include "assets.h"
#include "format.h"
#include "session.h"
#include "aspex_sdk.h"
#include <string.h>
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
  const struct ax_api* api = context;
  if (index >= CAS_RULE_COUNT)
    return 0;
  const struct cas_rule_identity* identity = &cas_rules[index];
  if (capacity < identity->bytes || !api->file_seek)
    return AX_E_RANGE;
  int32_t file = api->paths->open(api->context, CAS_RULE_PATH, AX_PATH_READ);
  if (file < 0)
    return file;
  int32_t status = AX_E_IO;
  if (api->file_size(api->context, file) == CAS_RULE_BYTES &&
      api->file_seek(api->context, file, identity->offset, AX_SEEK_SET) ==
          (int32_t)identity->offset) {
    uint32_t read = 0;
    while (read < identity->bytes) {
      int32_t received = api->file_read(api->context, file, buffer + read, identity->bytes - read);
      if (received <= 0 || (uint32_t)received > identity->bytes - read)
        break;
      read += received;
    }
    if (read == identity->bytes && !buffer[read - 1] &&
        checksum((const unsigned char*)buffer, read) == identity->crc32)
      status = 1;
  }
  if (api->file_close(api->context, file) != AX_OK)
    status = AX_E_IO;
  return status;
}
static int32_t numeric(void* context, uint32_t operation, double a, double b, double* output) {
  const struct ax_api* api = context;
  if (operation >= CAS_MATH_COUNT || !output)
    return AX_E_ARGUMENT;
  struct ax_overlay module = {0};
  const struct cas_asset* asset = &cas_math_assets[operation];
  int32_t result = ax_overlay_load(api, asset->path, &asset->identity, &module);
  if (result == AX_OK)
    result = ((cas_math_fn)module.entry)(a, b, output);
  /* The numeric function has returned and no pointer to its code/data escapes. */
  int32_t released = ax_overlay_unload(api, &module);
  return released == AX_OK ? result : released;
}
int32_t cas_evaluate_phase(const struct ax_api* api, struct cas_evaluation* evaluation) {
  struct ax_overlay module = {0};
  int32_t status = ax_overlay_load(api, cas_engine_asset.path, &cas_engine_asset.identity, &module);
  if (status == AX_OK) {
    const struct cas_host host = {CAS_PHASE_VERSION, sizeof(host), (void*)api, numeric, rule};
    status = ((cas_engine_fn)module.entry)(api, &host, evaluation);
  }
  /* The engine clears callbacks and destroys every AST before this boundary. */
  int32_t released = ax_overlay_unload(api, &module);
  return released == AX_OK ? status : released;
}
#ifndef CAS_CONTRACT
static struct cas_view view;
static char session[CAS_SESSION_BYTES];
static uint32_t generation;
static int save(void) {
  size_t definition_bytes = strlen(session);
  int omitted = history_append(&view.command_history, session, sizeof(session));
  int failed = session_save(session, &generation);
  session[definition_bytes] = 0;
  eigen_snprintf(view.message, sizeof(view.message),
                 failed    ? "Save failed; F6 again exits unsaved"
                 : omitted ? "Session saved; history did not fit"
                           : "Session and history saved");
  view.save_failed = failed != 0;
  return failed;
}
int main(void) {
  const struct ax_api* api = aspex_api();
  if (!api || !api->managed_surface || !api->managed_redraw || !api->key_wait)
    return 1;
  view.magic = CAS_PHASE_MAGIC;
  view.version = CAS_PHASE_VERSION;
  view.bytes = sizeof(view);
  view.initialized = 1;
  strcpy(view.expression, "1/3+1/6");
  view.cursor = 7;
  view.matrix_rows = view.matrix_columns = 2;
  view.result_selection = view.input_selection = view.math_root = view.math_selected = 0xffffu;
  int restored = session_load(session, sizeof(session), &generation);
  if (restored > 0) {
    history_restore(&view.command_history, session);
    /* Strip only our appended history comment lines; engine replay needs the
     * definitions, and repeated Save must not grow duplicate history. */
    char* read = session;
    char* write = session;
    while (*read) {
      char* end = strchr(read, '\n');
      if (!end)
        end = read + strlen(read);
      else
        ++end;
      if (strncmp(read, "#H:", 3)) {
        size_t n = (size_t)(end - read);
        memmove(write, read, n);
        write += n;
      }
      read = end;
    }
    *write = 0;
  }
  eigen_snprintf(view.message, sizeof(view.message),
                 restored > 0   ? "Session restored"
                 : restored < 0 ? "Session read failed"
                                : "ON clears input; F4 opens tools");
  eigen_snprintf(view.answer, sizeof(view.answer), "Try 1/3+1/6, factor(x^4-1), d(x^3,x)");
  int result = 0;
  for (;;) {
    struct ax_overlay module = {0};
    result = ax_overlay_load(api, cas_ui_asset.path, &cas_ui_asset.identity, &module);
    int32_t request = result == AX_OK ? ((cas_ui_fn)module.entry)(api, &view) : result;
    int32_t released = ax_overlay_unload(api, &module);
    if (released != AX_OK || request < 0) {
      result = released != AX_OK ? released : request;
      break;
    }
    if (request == CAS_UI_EVALUATE) {
      struct cas_evaluation evaluation = {CAS_PHASE_VERSION,
                                          sizeof(evaluation),
                                          &view,
                                          session,
                                          sizeof(session),
                                          CAS_ENGINE_HEAP_BUDGET,
                                          1000000u,
                                          0,
                                          0,
                                          0,
                                          0,
                                          0};
      result = cas_evaluate_phase(api, &evaluation);
      if (result != AX_OK)
        eigen_snprintf(view.message, sizeof(view.message), "Compute resource failed (%d)", result);
      if (evaluation.exit_requested && !save())
        break;
    } else if (request == CAS_UI_SAVE)
      save();
    else if (request == CAS_UI_SAVE_EXIT) {
      if (!save())
        break;
    } else if (request == CAS_UI_EXIT_UNSAVED)
      break;
    else {
      result = AX_E_ARGUMENT;
      break;
    }
  }
  if (api->managed_redraw(api->context) != AX_OK)
    return 2;
  return result;
}
#endif
