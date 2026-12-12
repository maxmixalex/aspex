/* SPDX-License-Identifier: GPL-2.0-or-later
 * Actual matched ARM engine/loader/phase. The OS allocator/files/key API is
 * synthetic; cancellation is armed only at the new numerical workspace call
 * after the observer proves the complete current matrix input and extent. */
#include "phase_contract.c"
#include "inverse_cases.h"
#include <stddef.h>
_Static_assert(CAS_PHASE_VERSION == 0x0001000au, "observer phase version");
_Static_assert(offsetof(struct cas_view, expression) == 16, "observer source pointer offset");
_Static_assert(offsetof(struct cas_view, expression_capacity) == 20,
               "observer source extent offset");
_Static_assert(offsetof(struct cas_view, answer) == 24, "observer answer offset");
_Static_assert(sizeof(struct cas_view) == 6360, "observer view extent");
_Static_assert(CAS_SESSION_BYTES == 4096, "observer session extent");
_Static_assert(sizeof(struct block) == 16, "observer engine allocation offset");

struct inverse_record {
  ax_u32 budget, status, peak, api_peak, polls, allocations;
  ax_i32 returned;
  ax_u32 live, files, kind, index, entries, cancel_poll, work_limit;
};
struct inverse_record inverse_record;
ax_u32 inverse_cases, inverse_failure, inverse_entries;
static ax_u32 inverse_cancel, inverse_cancel_poll, inverse_work_limit;
static char inverse_prior[CAS_SESSION_BYTES];
__attribute__((noinline)) void inverse_checkpoint(void) {
  __asm__ volatile("nop");
}
static void inverse_fresh(void) {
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
  inverse_cancel = inverse_cancel_poll = inverse_entries = 0;
  inverse_work_limit = 1000000;
  view = (struct cas_view){.magic = CAS_PHASE_MAGIC,
                           .version = CAS_PHASE_VERSION,
                           .bytes = sizeof(view),
                           .expression = expression,
                           .expression_capacity = sizeof(expression)};
  strcpy(session, "a=quote(7)\nD=quote(11)\nQ=quote(13)\nlast=quote(1/3)\n");
}
static ax_u32 inverse_key(ax_u32 wait) {
  ax_u32 key = key_wait(wait);
  if (inverse_cancel && inverse_entries) {
    /* The import and evaluate calls each restart the engine poll counter.
     * During evaluation request.polls contains only the completed import. */
    inverse_cancel_poll = 64u * (fixture_key_polls - fixture_active_request->polls / 64u);
    return AX_KEY_ON_C;
  }
  return key;
}
static int inverse_check(const char* expression, ax_u32 budget, ax_u32 expected, const char* answer,
                         ax_u32 kind, ax_u32 index) {
  size_t bytes = strlen(expression);
  if (bytes >= CAS_EXPRESSION_BYTES)
    return 1;
  // The complete generated input and terminator fit the checked destination.
  // NOLINTNEXTLINE(clang-analyzer-security.insecureAPI.DeprecatedOrUnsafeBufferHandling)
  memcpy(view.expression, expression, bytes + 1);
  // Identically sized owned arrays; retain every previous session byte.
  // NOLINTNEXTLINE(clang-analyzer-security.insecureAPI.DeprecatedOrUnsafeBufferHandling)
  memcpy(inverse_prior, session, sizeof(session));
  inverse_entries = inverse_cancel_poll = fixture_key_polls = 0;
  fixture_peak = fixture_live;
  struct ax_api observed = api;
  observed.key_wait = inverse_key;
  struct cas_evaluation request = {.version = CAS_PHASE_VERSION,
                                   .bytes = sizeof(request),
                                   .view = &view,
                                   .session = session,
                                   .session_capacity = sizeof(session),
                                   .heap_budget = budget,
                                   .work_limit = inverse_work_limit};
  inverse_record = (struct inverse_record){.budget = budget, .kind = kind, .index = index};
  fixture_active_request = &request;
  ax_i32 returned = cas_evaluate_phase(&observed, &request);
  fixture_active_request = NULL;
  inverse_record = (struct inverse_record){
      budget,        request.status,  request.peak_bytes,  fixture_peak,      request.polls,
      fixture_calls, returned,        fixture_live,        fixture_file_open, kind,
      index,         inverse_entries, inverse_cancel_poll, inverse_work_limit};
  ++inverse_cases;
  inverse_checkpoint();
  if (request.peak_bytes > budget || request.live_bytes || fixture_live || fixture_file_open)
    return 2;
  if (expected == UINT32_MAX) {
    if (!returned && request.status == EIGEN_OK)
      return 3; /* The selected public allocation failure must take effect. */
  } else if (returned || (ax_u32)request.status != expected)
    return 4;
  if ((returned || request.status != EIGEN_OK) && strcmp(inverse_prior, session))
    return 5;
  if (answer && strcmp(view.answer, answer))
    return 6;
  return 0;
}
#define INVERSE_CHECK(expression, budget, status, answer, kind, index)                             \
  do {                                                                                             \
    int result = inverse_check(expression, budget, status, answer, kind, index);                   \
    if (result) {                                                                                  \
      inverse_failure = result;                                                                    \
      return (int)inverse_cases;                                                                   \
    }                                                                                              \
  } while (0)
#define INVERSE_RECOVER(budget)                                                                    \
  do {                                                                                             \
    fixture_fail_after_allocation = inverse_cancel = 0;                                            \
    inverse_work_limit = 1000000;                                                                  \
    INVERSE_CHECK("2+2", budget, EIGEN_OK, "4\n", 2, 0);                                           \
  } while (0)

int cas_inverse_phase_entry(void) {
  for (unsigned large = 0; large < 2; ++large) {
    ax_u32 budget = large ? 49152 : 32768;
    for (unsigned index = 0; index < INVERSE_INPUT_COUNT; ++index) {
      inverse_fresh();
      const struct inverse_input* input = &inverse_inputs[index];
      INVERSE_CHECK(input->expression, budget, input->status, input->answer, input->kind, index);
      if (input->status)
        INVERSE_RECOVER(budget);
    }
    inverse_fresh();
    INVERSE_CHECK("a=99\ninv(float(unit(32)))[1,1]", budget, EIGEN_OOM, NULL, 3, 0);
    if (!inverse_entries)
      return 202;
    INVERSE_RECOVER(budget);
    inverse_fresh();
    inverse_cancel = 1;
    INVERSE_CHECK("a=99\ninv(float(unit(12)))[1,1]", budget, EIGEN_CANCELLED, "cancelled", 4, 0);
    if (!inverse_entries || !inverse_cancel_poll)
      return 200;
    ax_u32 work_limit = inverse_cancel_poll - 1;
    INVERSE_RECOVER(budget);
    inverse_fresh();
    inverse_work_limit = work_limit;
    INVERSE_CHECK("a=99\ninv(float(unit(12)))[1,1]", budget, EIGEN_LIMIT, "work limit reached", 5,
                  0);
    if (!inverse_entries)
      return 201;
    INVERSE_RECOVER(budget);
    inverse_fresh();
    INVERSE_CHECK(inverse_inputs[0].expression, budget, EIGEN_OK, NULL, 1, 0);
    ax_u32 allocations = fixture_calls;
    for (ax_u32 cut = 1; cut < allocations; ++cut) {
      inverse_fresh();
      fixture_fail_after_allocation = cut;
      INVERSE_CHECK(inverse_inputs[0].expression, budget, UINT32_MAX, NULL, 6, cut);
      INVERSE_RECOVER(budget);
    }
  }
  return 0;
}
