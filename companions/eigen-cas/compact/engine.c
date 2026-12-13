/* SPDX-License-Identifier: GPL-2.0-or-later */
#include "phase.h"
#include "runtime.h"
#include "eigen_cas.h"
#include "format.h"
#include "paged_math.h"
#include <stdlib.h>
#include <string.h>
_Static_assert(CAS_SESSION_BYTES == CAS_ANSWER_BYTES, "export reuses the complete answer extent");
extern void cas_set_host(const struct cas_host*);
struct interruption {
  const struct ax_api* api;
  struct cas_evaluation* evaluation;
};
static int overlaps(const void* left, size_t left_bytes, const void* right, size_t right_bytes) {
  uintptr_t a = (uintptr_t)left, b = (uintptr_t)right;
  return a >= b ? a - b < right_bytes : b - a < left_bytes;
}
static int interrupt(void* opaque) {
  struct interruption* state = opaque;
  if (!state->api->key_wait)
    return 0;
  ax_u32 key = state->api->key_wait(0);
  if (key == AX_KEY_F6)
    state->evaluation->exit_requested = 1;
  return key == AX_KEY_ON_C || state->evaluation->exit_requested;
}
int32_t cas_engine_entry(const struct ax_api* api, const struct cas_host* host,
                         struct cas_evaluation* request) {
  if (!host || host->version != CAS_PHASE_VERSION || host->bytes != sizeof(*host) || !host->math ||
      !host->rule || !host->eigensym || !host->nroots || !request ||
      request->version != CAS_PHASE_VERSION || request->bytes != sizeof(*request) ||
      !request->view || !request->session || !request->session_capacity ||
      request->session_capacity > CAS_SESSION_BYTES || request->session_replacement ||
      request->session_replacement_bytes || request->view->magic != CAS_PHASE_MAGIC ||
      request->view->version != CAS_PHASE_VERSION ||
      request->view->bytes != sizeof(*request->view) || !request->view->expression ||
      !request->view->expression_capacity ||
      request->view->expression_capacity > CAS_EXPRESSION_BYTES ||
      !memchr(request->view->expression, 0, request->view->expression_capacity) ||
      !memchr(request->session, 0, request->session_capacity) ||
      !memchr(request->view->answer, 0, sizeof(request->view->answer)) ||
      request->view->evaluation_mode > CAS_BINDING_SOURCE || request->view->math_checkpoint)
    return AX_E_ABI;
  int binding_only = request->view->evaluation_mode == CAS_BINDING_SOURCE;
  if (binding_only &&
      (!request->binding_output || request->binding_capacity != CAS_ANSWER_BYTES ||
       overlaps(request->binding_output, request->binding_capacity, request->view,
                sizeof(*request->view)) ||
       overlaps(request->binding_output, request->binding_capacity, request->view->expression,
                request->view->expression_capacity) ||
       overlaps(request->binding_output, request->binding_capacity, request->session,
                request->session_capacity) ||
       overlaps(request->binding_output, request->binding_capacity, request, sizeof(*request)) ||
       request->view->binding_action < CAS_BINDING_PREVIEW ||
       request->view->binding_action > CAS_BINDING_EDIT ||
       request->view->binding_begin > strlen(request->session) || !request->view->binding_length ||
       request->view->binding_length > strlen(request->session) - request->view->binding_begin))
    return AX_E_ABI;
  if (cas_runtime_begin_engine(api) != AX_OK)
    return AX_E_ABI;
  if (cas_paged_begin(api) != AX_OK) {
    /* begin cannot have an arena before allocation; a retained pager owner
     * must not borrow another host, reset quota, evaluate or retry cleanup. */
    (void)cas_runtime_end();
    return AX_E_RESOURCE;
  }
  cas_set_host(host);
  eigen_configure(request->heap_budget, request->work_limit);
  request->exit_requested = request->live_bytes = request->peak_bytes = request->polls = 0;
  struct interruption state = {api, request};
  eigen_set_interrupt(interrupt, &state);
  struct cas_view* view = request->view;
  int display_only = view->evaluation_mode >= CAS_DISPLAY_EXACT;
  char* output = binding_only ? request->binding_output : view->answer;
  if (binding_only)
    output[0] = 0;
  int approximate = view->evaluation_mode & 1u;
  int status = EIGEN_OK;
  uint32_t input_error_offset = UINT32_MAX;
  char* previous = NULL;
  size_t previous_bytes = strlen(view->answer) + 1u;
  if (display_only && !binding_only) {
    previous = malloc(previous_bytes);
    if (!previous)
      status = EIGEN_OOM;
    else
      /* The saved terminated answer length bounds this copy and its exact-size allocation. */
      // NOLINTNEXTLINE(clang-analyzer-security.insecureAPI.DeprecatedOrUnsafeBufferHandling)
      memcpy(previous, view->answer, previous_bytes);
  }
  if (status == EIGEN_OK && request->session[0])
    status = eigen_import_session(request->session, output, CAS_ANSWER_BYTES);
  struct eigen_stats statistics = eigen_statistics();
  request->peak_bytes = statistics.peak_bytes;
  request->polls += statistics.poll_count;
  if (status == EIGEN_OK) {
    status = binding_only   ? eigen_display_variable(request->session + view->binding_begin,
                                                     view->binding_length, output, CAS_ANSWER_BYTES)
             : display_only ? eigen_finish_answer(approximate, output, CAS_ANSWER_BYTES)
                            : eigen_eval(view->expression, output, CAS_ANSWER_BYTES);
    if (!display_only && status != EIGEN_OK)
      input_error_offset = eigen_error_offset();
    statistics = eigen_statistics();
    if (statistics.peak_bytes > request->peak_bytes)
      request->peak_bytes = statistics.peak_bytes;
    request->polls += statistics.poll_count;
  }
  /* Display reads the already imported complete Ans. It never evaluates the
   * input, exports bindings, or publishes a replacement LAST. */
  if (binding_only) {
    view->binding_status = status;
    if (status != EIGEN_OK) {
      output[0] = 0;
      eigen_snprintf(view->message, sizeof(view->message), "Value preview unavailable; value kept");
    }
  } else if (display_only) {
    if (status == EIGEN_OK) {
      view->answer_approximate = (uint32_t)approximate;
      eigen_snprintf(view->message, sizeof(view->message), "OK");
    } else {
      if (previous)
        /* The saved terminated answer length bounds this copy and its exact-size allocation. */
        // NOLINTNEXTLINE(clang-analyzer-security.insecureAPI.DeprecatedOrUnsafeBufferHandling)
        memcpy(view->answer, previous, previous_bytes);
      eigen_snprintf(view->message, sizeof(view->message), "Display unavailable; result kept");
    }
    free(previous);
  } else {
    view->error_active = 0;
    view->error_offset = input_error_offset;
    view->answer_is_ans = 0;
    view->answer_approximate = 0;
    /* Commit only after complete exact session export. A decimal rendering
     * cannot replace Ans, and a failed decimal rendering retains this exact
     * result without undoing a successful calculation. */
    if (status == EIGEN_OK) {
      size_t answer_bytes = strlen(view->answer) + 1;
      char* answer_copy = malloc(answer_bytes);
      if (!answer_copy)
        status = EIGEN_OOM;
      else {
        /* The saved terminated answer length bounds this copy and its exact-size allocation. */
        // NOLINTNEXTLINE(clang-analyzer-security.insecureAPI.DeprecatedOrUnsafeBufferHandling)
        memcpy(answer_copy, view->answer, answer_bytes);
        status = eigen_export_session(view->answer, sizeof(view->answer));
        if (status == EIGEN_OK) {
          size_t bytes = strlen(view->answer) + 1u;
          char* target = request->session;
          if (bytes > request->session_capacity) {
            target = api->mem_alloc && api->mem_free ? api->mem_alloc(api->context, bytes) : NULL;
            if (!target)
              status = EIGEN_OOM;
            else {
              request->session_replacement = target;
              request->session_replacement_bytes = (uint32_t)bytes;
            }
          }
          if (status == EIGEN_OK)
            /* Export and the selected owner both bound this complete terminated copy. */
            // NOLINTNEXTLINE(clang-analyzer-security.insecureAPI.DeprecatedOrUnsafeBufferHandling)
            memcpy(target, view->answer, bytes);
        }
        /* The saved terminated answer length bounds this copy and its exact-size allocation. */
        // NOLINTNEXTLINE(clang-analyzer-security.insecureAPI.DeprecatedOrUnsafeBufferHandling)
        memcpy(view->answer, answer_copy, answer_bytes);
        if (status == EIGEN_OK) {
          view->answer_is_ans = 1;
          eigen_snprintf(view->message, sizeof(view->message), "OK");
          if (approximate) {
            if (eigen_finish_answer(1, view->answer, sizeof(view->answer)) == EIGEN_OK)
              view->answer_approximate = 1;
            else {
              /* The saved terminated answer length bounds this copy and its exact-size allocation.
               */
              // NOLINTNEXTLINE(clang-analyzer-security.insecureAPI.DeprecatedOrUnsafeBufferHandling)
              memcpy(view->answer, answer_copy, answer_bytes);
              eigen_snprintf(view->message, sizeof(view->message),
                             "Decimal unavailable; exact shown");
            }
          }
        }
        free(answer_copy);
      }
    }
    if (status != EIGEN_OK) {
      view->error_active = 1;
      eigen_snprintf(view->answer, sizeof(view->answer), "%s",
                     eigen_error()[0]      ? eigen_error()
                     : status == EIGEN_OOM ? "memory exhausted"
                                           : "session export failed");
      if (input_error_offset != UINT32_MAX)
        eigen_snprintf(view->message, sizeof(view->message), "Check character %u",
                       input_error_offset + 1u);
      else
        eigen_snprintf(view->message, sizeof(view->message), "Previous variables kept");
    }
  }
  statistics = eigen_statistics();
  if (statistics.peak_bytes > request->peak_bytes)
    request->peak_bytes = statistics.peak_bytes;
  request->polls += statistics.poll_count;
  if (!binding_only) {
    view->answer_page = 0;
    view->result_selection = UINT16_MAX;
    view->replace_end = 0;
    view->result_text = 0;
  }
  eigen_set_interrupt(NULL, NULL);
  eigen_reset();
  request->live_bytes = eigen_statistics().live_bytes;
  cas_set_host(NULL);
  unsigned retained = cas_runtime_end();
  request->status = status;
  return request->live_bytes || retained || cas_paged_statistics()->retained ? AX_E_RESOURCE
                                                                             : AX_OK;
}
