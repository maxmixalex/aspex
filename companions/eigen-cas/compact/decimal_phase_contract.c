/* SPDX-License-Identifier: GPL-2.0-or-later
 * Actual ARM engine and integer parser; observation reads LAST before export. */
#include "phase_contract.c"
#include "decimal_cases.h"
ax_u32 decimal_index, decimal_replay, decimal_budget, decimal_count, decimal_failure;
ax_u32 decimal_status, decimal_peak, decimal_api_peak;
__attribute__((noinline)) void decimal_checkpoint(void) {
  __asm__ volatile("nop");
}
int cas_decimal_phase_entry(void) {
  for (unsigned large = 0; large < 2; ++large) {
    decimal_budget = large ? 49152 : 32768;
    for (decimal_index = 0; decimal_index < DECIMAL_CASE_COUNT; ++decimal_index) {
      first = (struct block*)arena.bytes;
      *first = (struct block){0, sizeof(arena.bytes) - sizeof(*first), 1, 0};
      fixture_live = fixture_peak = fixture_calls = fixture_file_open = 0;
      memset(files, 0, sizeof(files));
      memset(&view, 0, sizeof(view));
      view.magic = CAS_PHASE_MAGIC;
      view.version = CAS_PHASE_VERSION;
      view.bytes = sizeof(view);
      view.expression = expression;
      view.expression_capacity = sizeof(expression);
      session[0] = 0;
      for (decimal_replay = 0; decimal_replay < 2; ++decimal_replay) {
        const char* expression = decimal_replay ? "last" : decimal_cases[decimal_index].text;
        strcpy(view.expression, expression);
        struct cas_evaluation request = {CAS_PHASE_VERSION,
                                         sizeof(request),
                                         &view,
                                         session,
                                         sizeof(session),
                                         decimal_budget,
                                         1000000,
                                         0,
                                         0,
                                         0,
                                         0,
                                         0,
                                         NULL,
                                         0,
                                         NULL,
                                         0};
        int result = cas_evaluate_phase(&api, &request);
        decimal_status = (ax_u32)request.status;
        decimal_peak = request.peak_bytes;
        decimal_api_peak = fixture_peak;
        ++decimal_count;
        decimal_checkpoint();
        if (result || fixture_live || fixture_file_open || request.live_bytes ||
            request.peak_bytes > decimal_budget ||
            decimal_status != decimal_cases[decimal_index].status) {
          decimal_failure = 1;
          return (int)decimal_count;
        }
        if (decimal_status)
          break;
      }
    }
  }
  return 0;
}
