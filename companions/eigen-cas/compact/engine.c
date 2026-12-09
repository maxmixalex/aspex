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
      !host->rule || !request || request->version != CAS_PHASE_VERSION ||
      request->bytes != sizeof(*request) || !request->view || !request->session ||
      request->session_capacity != CAS_SESSION_BYTES || request->view->magic != CAS_PHASE_MAGIC ||
      request->view->version != CAS_PHASE_VERSION ||
      request->view->bytes != sizeof(*request->view) ||
      !memchr(request->view->expression, 0, sizeof(request->view->expression)) ||
      !memchr(request->session, 0, request->session_capacity))
    return AX_E_ABI;
  if (cas_runtime_begin(api) != AX_OK)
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
  int status = EIGEN_OK;
  if (request->session[0])
    status = eigen_import_session(request->session, view->answer, sizeof(view->answer));
  struct eigen_stats statistics = eigen_statistics();
  request->peak_bytes = statistics.peak_bytes;
  request->polls += statistics.poll_count;
  if (status == EIGEN_OK) {
    status = eigen_eval(view->expression, view->answer, sizeof(view->answer));
    statistics = eigen_statistics();
    if (statistics.peak_bytes > request->peak_bytes)
      request->peak_bytes = statistics.peak_bytes;
    request->polls += statistics.poll_count;
  }
  /* The serialized previous session remains unchanged until export succeeds.
   * An expression error, cancellation, OOM or export failure cannot commit
   * partial bindings. No replay is needed before unloading this fresh engine. */
  if (status == EIGEN_OK) {
    size_t answer_bytes = strlen(view->answer) + 1;
    char* answer_copy = malloc(answer_bytes);
    if (!answer_copy)
      status = EIGEN_OOM;
    else {
      /* answer_bytes is the terminated eval output length and the allocation extent. */
      // NOLINTNEXTLINE(clang-analyzer-security.insecureAPI.DeprecatedOrUnsafeBufferHandling)
      memcpy(answer_copy, view->answer, answer_bytes);
      /* Output is no longer borrowed by eval. Reuse that existing buffer for
       * the candidate instead of allocating another full 4 KiB save buffer. */
      status = eigen_export_session(view->answer, sizeof(view->answer));
      statistics = eigen_statistics();
      if (statistics.peak_bytes > request->peak_bytes)
        request->peak_bytes = statistics.peak_bytes;
      request->polls += statistics.poll_count;
      if (status == EIGEN_OK)
        /* Successful export is terminated within the same 4096-byte capacity. */
        // NOLINTNEXTLINE(clang-analyzer-security.insecureAPI.DeprecatedOrUnsafeBufferHandling)
        memcpy(request->session, view->answer, strlen(view->answer) + 1);
      /* Restore the exact saved output into its original checked extent. */
      // NOLINTNEXTLINE(clang-analyzer-security.insecureAPI.DeprecatedOrUnsafeBufferHandling)
      memcpy(view->answer, answer_copy, answer_bytes);
      free(answer_copy);
    }
  }
  if (status != EIGEN_OK) {
    eigen_snprintf(view->answer, sizeof(view->answer), "%s",
                   eigen_error()[0]      ? eigen_error()
                   : status == EIGEN_OOM ? "memory exhausted"
                                         : "session export failed");
    eigen_snprintf(view->message, sizeof(view->message), "Previous bindings preserved");
  } else
    eigen_snprintf(view->message, sizeof(view->message), "OK");
  view->answer_page = 0;
  view->result_selection = UINT16_MAX;
  view->replace_end = 0;
  view->result_text = 0;
  eigen_set_interrupt(NULL, NULL);
  eigen_reset();
  request->live_bytes = eigen_statistics().live_bytes;
  cas_set_host(NULL);
  unsigned retained = cas_runtime_end();
  request->status = status;
  return request->live_bytes || retained || cas_paged_statistics()->retained ? AX_E_RESOURCE
                                                                             : AX_OK;
}
