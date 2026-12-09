/* SPDX-License-Identifier: GPL-2.0-or-later
 * Actual production engine/math AXRTs with the maintained synthetic OS provider.
 * Keep the ordinary 28-case entry unchanged; this is a separate bounded entry. */
#include "phase_contract.c"
ax_u32 capacity_budgets[64];
char capacity_answers[64][64];
__attribute__((noinline)) void capacity_checkpoint(void) {
  __asm__ volatile("nop");
}
static int capacity_case(const char* expression, ax_u32 budget, ax_u32 status, const char* answer) {
  if (fixture_cases >= 64 || evaluate(expression, budget, status) || strcmp(view.answer, answer))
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
  for (unsigned large = 0; large != 2; ++large) {
    ax_u32 budget = large ? CAS_ENGINE_HEAP_LARGE : CAS_ENGINE_HEAP_BUDGET;
    if (capacity_case("solve(x^2=1,x)", budget, EIGEN_OK, "(-1,1)\n"))
      return 117;
    if (capacity_case("solve((2*x+y+z-2,x-2*y+z-15/2,3*x+y-z+7/2),(x,y,z))",
                      budget, EIGEN_OK, "(1/2,-2,3)\n"))
      return 118;
    if (capacity_case("nsolve(cos(x)-x,x,0,1)", budget, EIGEN_OK, "0.7390851332\n"))
      return 119;
    if (capacity_case("solve((x+y-3,2*x+2*y-6),(x,y))", budget, EIGEN_ERROR,
                      "solve: underdetermined system"))
      return 120;
    if (capacity_case("solve((x*y-1,x+y-2),(x,y))", budget, EIGEN_ERROR,
                      "solve: nonlinear system is not supported"))
      return 121;
    if (capacity_case("x=7\nsolve((x+y-3,2*x-y),(x,y))\nx", budget, EIGEN_OK,
                      "(1,2)\n7\n"))
      return 122;
  }
  for (unsigned large = 0; large != 2; ++large) {
    ax_u32 budget = large ? CAS_ENGINE_HEAP_LARGE : CAS_ENGINE_HEAP_BUDGET;
    if (capacity_case("2+3", budget, EIGEN_OK, "5\n") ||
        capacity_case("last+1", budget, EIGEN_OK, "6\n") ||
        capacity_case("a=11", budget, EIGEN_OK, "") ||
        capacity_case("last", budget, EIGEN_OK, "6\n") ||
        capacity_case("last=99", budget, EIGEN_ERROR, "last is reserved for Ans") ||
        capacity_case("last", budget, EIGEN_OK, "6\n") ||
        capacity_case("1/0", budget, EIGEN_ERROR, "divide by zero") ||
        capacity_case("last", budget, EIGEN_OK, "6\n"))
      return 123;
    current_key = AX_KEY_ON_C;
    if (capacity_case("nsolve(cos(x)-x,x,0,1)", budget, EIGEN_CANCELLED, "cancelled"))
      return 124;
    current_key = AX_KEY_NONE;
    if (capacity_case("last", budget, EIGEN_OK, "6\n") ||
        capacity_case("x=quote(x)", budget, EIGEN_OK, "") ||
        capacity_case("x", budget, EIGEN_OK, "x\n") ||
        capacity_case("x=9", budget, EIGEN_OK, "") ||
        capacity_case("last", budget, EIGEN_OK, "x\n"))
      return 125;
  }
  return 0;
}
