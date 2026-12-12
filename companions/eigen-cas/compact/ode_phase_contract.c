/* SPDX-License-Identifier: GPL-2.0-or-later
 * Matched production ARM engine and loader with synthetic OS APIs.
 * The observer counts only entry into the receipt-bound dsolve function,
 * validates the rooted dispatch and full request, then arms cancellation.
 */
#include "phase_contract.c"
#include "ode_cases.h"
#include <stddef.h>
_Static_assert(CAS_PHASE_VERSION == 0x0001000au, "observer phase version");
_Static_assert(offsetof(struct cas_view, expression) == 16, "observer source pointer offset");
_Static_assert(offsetof(struct cas_view, expression_capacity) == 20,
               "observer source extent offset");
_Static_assert(offsetof(struct cas_view, answer) == 24, "observer answer offset");
_Static_assert(sizeof(struct cas_view) == 6360, "observer view extent");
_Static_assert(CAS_SESSION_BYTES == 4096, "observer session extent");
_Static_assert(sizeof(arena) == 262144, "observer arena extent");
_Static_assert(sizeof(struct block) == 16, "observer engine allocation offset");

struct ode_record {
  ax_u32 budget, status, peak, api_peak, polls, allocations;
  ax_i32 returned;
  ax_u32 live, files, kind, index, entries, cancel_poll, work_limit;
};
struct ode_record ode_record;
ax_u32 ode_cases, ode_failure, ode_entries, ode_ready;
static ax_u32 ode_cancel, ode_cancel_poll, ode_work_limit;
static char ode_prior[CAS_SESSION_BYTES];
__attribute__((noinline)) void ode_checkpoint(void) {
  __asm__ volatile("nop");
}
static void ode_fresh(void) {
  first = (struct block*)arena.bytes;
  *first = (struct block){0, sizeof(arena.bytes) - sizeof(*first), 1, 0};
  // Clear exactly the compile-time provider descriptor array.
  // NOLINTNEXTLINE(clang-analyzer-security.insecureAPI.DeprecatedOrUnsafeBufferHandling)
  memset(files, 0, sizeof(files));
  fixture_live = fixture_peak = fixture_calls = fixture_publish = fixture_file_open = 0;
  fixture_reads = fixture_phase_peak = fixture_key_polls = 0;
  fixture_io = (struct io_record){0};
  fixture_fail_after_allocation = 0;
  fixture_leaf_mode = fixture_leaf_fault = fixture_leaf_loading = fixture_leaf_cancel_after = 0;
  fixture_leaf_polls = fixture_leaf_opens = fixture_leaf_release_failures = 0;
  fixture_active_request = NULL;
  fixture_leaf_allocation = NULL;
  current_key = AX_KEY_NONE;
  ode_cancel = ode_cancel_poll = ode_entries = ode_ready = 0;
  ode_work_limit = 1000000;
  view = (struct cas_view){.magic = CAS_PHASE_MAGIC,
                           .version = CAS_PHASE_VERSION,
                           .bytes = sizeof(view),
                           .expression = expression,
                           .expression_capacity = sizeof(expression)};
  strcpy(session, "a=quote(7)\nx=quote(11)\ny(t)=quote(t+2)\nD=quote(13)\nlast=quote(1/3)\n");
}
static ax_u32 ode_key(ax_u32 wait) {
  ax_u32 key = key_wait(wait);
  if (ode_cancel && ode_ready) {
    /* The import and evaluate calls each restart the engine poll counter.
     * During evaluation request.polls contains only the completed import. */
    ode_cancel_poll = 64u * (fixture_key_polls - fixture_active_request->polls / 64u);
    return AX_KEY_ON_C;
  }
  return key;
}
static int ode_check(const char* expression, ax_u32 budget, ax_u32 expected, const char* answer,
                     ax_u32 kind, ax_u32 index) {
  size_t bytes = strlen(expression);
  if (bytes >= CAS_EXPRESSION_BYTES)
    return 1;
  // The complete generated input and terminator fit the checked destination.
  // NOLINTNEXTLINE(clang-analyzer-security.insecureAPI.DeprecatedOrUnsafeBufferHandling)
  memcpy(view.expression, expression, bytes + 1);
  // Identically sized owned arrays; retain every previous session byte.
  // NOLINTNEXTLINE(clang-analyzer-security.insecureAPI.DeprecatedOrUnsafeBufferHandling)
  memcpy(ode_prior, session, sizeof(session));
  ode_entries = ode_ready = ode_cancel_poll = fixture_key_polls = 0;
  fixture_peak = fixture_live;
  struct ax_api observed = api;
  observed.key_wait = ode_key;
  struct cas_evaluation request = {.version = CAS_PHASE_VERSION,
                                   .bytes = sizeof(request),
                                   .view = &view,
                                   .session = session,
                                   .session_capacity = sizeof(session),
                                   .heap_budget = budget,
                                   .work_limit = ode_work_limit};
  ode_record = (struct ode_record){.budget = budget, .kind = kind, .index = index};
  fixture_active_request = &request;
  ax_i32 returned = cas_evaluate_phase(&observed, &request);
  fixture_active_request = NULL;
  ode_record = (struct ode_record){
      budget,        request.status, request.peak_bytes, fixture_peak,      request.polls,
      fixture_calls, returned,       fixture_live,       fixture_file_open, kind,
      index,         ode_entries,    ode_cancel_poll,    ode_work_limit};
  ++ode_cases;
  ode_checkpoint();
  if (request.peak_bytes > budget || request.live_bytes || fixture_live || fixture_file_open)
    return 2;
  if (expected == UINT32_MAX) {
    if (!returned && request.status == EIGEN_OK)
      return 3; /* The selected public allocation failure must take effect. */
  } else if (returned || (ax_u32)request.status != expected)
    return 4;
  if ((returned || request.status != EIGEN_OK) && strcmp(ode_prior, session))
    return 5;
  if (answer && strcmp(view.answer, answer))
    return 6;
  return 0;
}
#define ODE_CHECK(expression, budget, status, answer, kind, index)                                 \
  do {                                                                                             \
    int result = ode_check(expression, budget, status, answer, kind, index);                       \
    if (result) {                                                                                  \
      ode_failure = result;                                                                        \
      return (int)ode_cases;                                                                       \
    }                                                                                              \
  } while (0)
#define ODE_RECOVER(budget)                                                                        \
  do {                                                                                             \
    fixture_fail_after_allocation = ode_cancel = 0;                                                \
    ode_work_limit = 1000000;                                                                      \
    ODE_CHECK("2+2", budget, EIGEN_OK, "4\n", 2, 0);                                               \
  } while (0)

int cas_ode_phase_entry(void) {
  for (unsigned large = 0; large < 2; ++large) {
    ax_u32 budget = large ? 49152 : 32768;
    for (unsigned index = 0; index < ODE_INPUT_COUNT; ++index) {
      ode_fresh();
      const struct ode_input* input = &ode_inputs[index];
      ODE_CHECK(input->expression, budget, input->status, input->answer, input->kind, index);
      if (input->status)
        ODE_RECOVER(budget);
    }
    ode_fresh();
    ode_cancel = 1;
    ODE_CHECK("a=99\nr=dsolve(2*d(y(x),x)+3*y(x)-exp(x),y(x),x,K)", budget, EIGEN_CANCELLED,
              "cancelled", 4, 0);
    if (!ode_entries || !ode_cancel_poll)
      return 200;
    ax_u32 work_limit = ode_cancel_poll - 1;
    ODE_RECOVER(budget);
    ode_fresh();
    ode_work_limit = work_limit;
    ODE_CHECK("a=99\nr=dsolve(2*d(y(x),x)+3*y(x)-exp(x),y(x),x,K)", budget, EIGEN_LIMIT,
              "work limit reached", 5, 0);
    if (!ode_entries)
      return 201;
    ODE_RECOVER(budget);
    ode_fresh();
    ODE_CHECK(ode_inputs[20].expression, budget, EIGEN_OK, NULL, 1, 20);
    ax_u32 allocations = fixture_calls;
    for (ax_u32 cut = 1; cut < allocations; ++cut) {
      ode_fresh();
      fixture_fail_after_allocation = cut;
      ODE_CHECK(ode_inputs[20].expression, budget, UINT32_MAX, NULL, 6, cut);
      ODE_RECOVER(budget);
    }
  }
  return 0;
}
