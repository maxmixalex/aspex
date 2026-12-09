/* SPDX-License-Identifier: GPL-2.0-or-later
 * Actual production engine/math AXRTs with the maintained synthetic OS provider.
 * Keep the ordinary 28-case entry unchanged; this is a separate bounded entry. */
#include "phase_contract.c"
ax_u32 capacity_budgets[24];
char capacity_answers[24][64];
__attribute__((noinline)) void capacity_checkpoint(void) {
  __asm__ volatile("nop");
}
static int capacity_case(const char* expression, ax_u32 budget, ax_u32 status, const char* answer) {
  if (fixture_cases >= 24 || evaluate(expression, budget, status) || strcmp(view.answer, answer))
    return 1;
  capacity_budgets[fixture_cases] = budget;
  memcpy(capacity_answers[fixture_cases], view.answer, strlen(view.answer) + 1);
  ++fixture_cases;
  capacity_checkpoint();
  return 0;
}
int cas_capacity_entry(void) {
  first = (struct block*)arena.bytes;
  *first = (struct block){0, sizeof(arena.bytes) - sizeof(*first), 1, 0};
  current_key = AX_KEY_NONE;
  view.magic = CAS_PHASE_MAGIC;
  view.version = CAS_PHASE_VERSION;
  view.bytes = sizeof(view);
  if (capacity_case("a=7", CAS_ENGINE_HEAP_BUDGET, EIGEN_OK, ""))
    return 101;
  if (capacity_case("mod(2^100000,97)", CAS_ENGINE_HEAP_BUDGET, EIGEN_OK, "61\n"))
    return 102;
  if (capacity_case("a+1", CAS_ENGINE_HEAP_BUDGET, EIGEN_OK, "8\n"))
    return 103;
  if (capacity_case("mod(2^150000,97)", CAS_ENGINE_HEAP_BUDGET, EIGEN_OOM,
                    "memory budget exhausted"))
    return 104;
  if (capacity_case("a=99\nmod(2^150000,97)", CAS_ENGINE_HEAP_BUDGET, EIGEN_OOM,
                    "memory budget exhausted"))
    return 112;
  if (capacity_case("a+1", CAS_ENGINE_HEAP_BUDGET, EIGEN_OK, "8\n"))
    return 105;
  /* Independent host modular arithmetic also checks 61 in the runner. */
  if (capacity_case("mod(2^100000,97)", CAS_ENGINE_HEAP_LARGE, EIGEN_OK, "61\n"))
    return 106;
  if (capacity_case("mod(2^150000,97)", CAS_ENGINE_HEAP_LARGE, EIGEN_OK, "1\n"))
    return 113;
  if (capacity_case("a+1", CAS_ENGINE_HEAP_LARGE, EIGEN_OK, "8\n"))
    return 107;
  current_key = AX_KEY_ON_C;
  if (capacity_case("mod(2^100000,97)", CAS_ENGINE_HEAP_LARGE, EIGEN_CANCELLED, "cancelled"))
    return 108;
  current_key = AX_KEY_NONE;
  if (capacity_case("a+1", CAS_ENGINE_HEAP_BUDGET, EIGEN_OK, "8\n"))
    return 109;
  /* Allow the engine module, then refuse its first real allocator arena. */
  fixture_fail_after_allocation = fixture_calls + 1u;
  if (capacity_case("a=99", CAS_ENGINE_HEAP_LARGE, EIGEN_OOM, "allocator exhausted"))
    return 110;
  fixture_fail_after_allocation = 0;
  if (capacity_case("a+1", CAS_ENGINE_HEAP_BUDGET, EIGEN_OK, "8\n"))
    return 111;
  for (unsigned large = 0; large != 2; ++large) {
    ax_u32 budget = large ? CAS_ENGINE_HEAP_LARGE : CAS_ENGINE_HEAP_BUDGET;
    if (capacity_case("hermite(x,4)-(16*x^4-48*x^2+12)", budget, EIGEN_OK, "0\n"))
      return 114;
    if (capacity_case("laguerre(x,3,2)-(-x^3/6+5*x^2/2-10*x+10)", budget, EIGEN_OK, "0\n"))
      return 115;
    if (capacity_case("legendre(x,3,2)-15*x*(1-x^2)", budget, EIGEN_OK, "0\n"))
      return 116;
  }
  return 0;
}
