/* SPDX-License-Identifier: GPL-2.0-or-later
 * Actual production engine/math AXRTs with the maintained synthetic OS provider.
 * Keep the ordinary 28-case entry unchanged; this is a separate bounded entry. */
#include "supervisor.h"
#ifdef CAS_SPECIAL_CONTRACT
static int32_t special_evaluate_phase(const struct ax_api*, struct cas_evaluation*);
#define cas_evaluate_phase special_evaluate_phase
#endif
#include "phase_contract.c"
#ifdef CAS_SPECIAL_CONTRACT
#undef cas_evaluate_phase
static unsigned special_fault;
ax_u32 special_opens[5], capacity_special_opens[64][5];
static const char* const special_paths[] = {
    "/Resources/CAS/math-erf.axrt", "/Resources/CAS/math-erfc.axrt", "/Resources/CAS/math-jn.axrt",
    "/Resources/CAS/math-yn.axrt", "/Resources/CAS/math-tgamma.axrt"};
static ax_i32 special_open(void* context, const char* path, ax_u32 mode) {
  for (unsigned i = 0; i < 5; ++i)
    if (!strcmp(path, special_paths[i])) {
      ++special_opens[i];
      if (special_fault == 1)
        return AX_E_NOT_FOUND;
    }
  return open_path(context, path, mode);
}
static int special_file(ax_i32 file) {
  if ((ax_u32)file >= 4 || !files[file].used)
    return 0;
  const char* path = fixture_resources[files[file].index].path;
  for (unsigned i = 0; i < 5; ++i)
    if (!strcmp(path, special_paths[i]))
      return 1;
  return 0;
}
static ax_i32 special_read(void* context, ax_i32 file, void* output, ax_u32 bytes) {
  int leaf = special_file(file);
  if (leaf && special_fault == 2)
    return 0;
  ax_u32 position = (ax_u32)file < 4 ? files[file].position : 0;
  ax_i32 result = read_file(context, file, output, bytes);
  if (leaf && special_fault == 3 && result > 0 && position <= 100 &&
      position + (ax_u32)result > 100)
    ((unsigned char*)output)[100 - position] ^= 1;
  return result;
}
static ax_i32 special_close(void* context, ax_i32 file) {
  int leaf = special_file(file);
  ax_i32 result = close_file(context, file);
  return leaf && special_fault == 4 ? AX_E_IO : result;
}
static int32_t special_evaluate_phase(const struct ax_api* original,
                                      struct cas_evaluation* evaluation) {
  struct ax_api modified = *original;
  struct ax_path_api special_paths_api = *original->paths;
  special_paths_api.open = special_open;
  modified.paths = &special_paths_api;
  modified.file_read = special_read;
  modified.file_close = special_close;
  memset(special_opens, 0, sizeof(special_opens));
  int32_t result = cas_evaluate_phase(&modified, evaluation);
  if (fixture_cases < 64)
    memcpy(capacity_special_opens[fixture_cases], special_opens, sizeof(special_opens));
  return result;
}
#endif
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
#ifdef CAS_SPECIAL_CONTRACT
  for (unsigned large = 0; large != 2; ++large) {
    ax_u32 budget = large ? CAS_ENGINE_HEAP_LARGE : CAS_ENGINE_HEAP_BUDGET;
    if (capacity_case("a=7\n1/3", budget, EIGEN_OK, "1/3\n") ||
        capacity_case("erf(0.000000000001)", budget, EIGEN_OK, "1.128379167e-12\n") ||
        capacity_case("erfc(8.0)", budget, EIGEN_OK, "1.122429717e-29\n") ||
        capacity_case("besselj(2.5,-3)", budget, EIGEN_OK, "-0.216600391\n") ||
        capacity_case("bessely(1.0,2)", budget, EIGEN_OK, "-1.650682607\n") ||
        capacity_case("Gamma(float(1/3))", budget, EIGEN_OK, "2.678938535\n") ||
        capacity_case("float(defint(exp(-x^2),x,0,1))", budget, EIGEN_OK, "0.7468241328\n") ||
        capacity_case("Gamma(-3/2)/sqrt(pi)", budget, EIGEN_OK, "4/3\n") ||
        capacity_case("d(bessely(x,0),x)+bessely(x,1)", budget, EIGEN_OK, "0\n") ||
        capacity_case("besselj(1.0,4096)", budget, EIGEN_OK, "0\n") ||
        capacity_case("besselj(1.0,4097)", budget, EIGEN_ERROR,
                      "Bessel numeric order exceeds 4096") ||
        capacity_case("bessely(0.0,0)", budget, EIGEN_ERROR,
                      "bessely requires a positive real argument") ||
        capacity_case("Gamma(172.0)", budget, EIGEN_ERROR, "Gamma pole or nonfinite result") ||
        capacity_case("1/3", budget, EIGEN_OK, "1/3\n"))
      return 301;
    for (special_fault = 1; special_fault <= 4; ++special_fault) {
      if (capacity_case("a=99\nerf(1.0)", budget, EIGEN_ERROR, "numeric resource unavailable") ||
          capacity_case("a+last", budget, EIGEN_OK, "22/3\n") ||
          capacity_case("1/3", budget, EIGEN_OK, "1/3\n"))
        return 302;
    }
    special_fault = 0;
    current_key = AX_KEY_ON_C;
    if (capacity_case("a=99\nGamma(99999/2)", budget, EIGEN_CANCELLED, "cancelled"))
      return 303;
    current_key = AX_KEY_NONE;
    if (capacity_case("a+last", budget, EIGEN_OK, "22/3\n"))
      return 304;
    fixture_fail_after_allocation = fixture_calls + 1u;
    if (capacity_case("Gamma(1.0)", budget, EIGEN_OOM, "allocator exhausted"))
      return 305;
    fixture_fail_after_allocation = 0;
    if (capacity_case("last", budget, EIGEN_OK, "22/3\n"))
      return 306;
  }
  return 0;
#elif defined(CAS_LIMIT_CONTRACT)
  for (unsigned large = 0; large != 2; ++large) {
    ax_u32 budget = large ? CAS_ENGINE_HEAP_LARGE : CAS_ENGINE_HEAP_BUDGET;
    if (capacity_case("x=7", budget, EIGEN_OK, "") ||
        capacity_case("limit(sin(x)/x,x,0)", budget, EIGEN_OK, "1\n") ||
        capacity_case("limit((1-cos(x))/x^2,x,0)", budget, EIGEN_OK, "1/2\n") ||
        capacity_case("limit((exp(x)-1-x)/x^2,x,0)", budget, EIGEN_OK, "1/2\n") ||
        capacity_case("limit(log(1+x)/x,x,0)", budget, EIGEN_OK, "1\n") ||
        capacity_case("limit((sqrt(1+x)-1)/x,x,0)", budget, EIGEN_OK, "1/2\n") ||
        capacity_case("limit((sin(x)-x)/x^3,x,0)", budget, EIGEN_OK, "-1/6\n") ||
        capacity_case("limit(1/x,x,0,1)", budget, EIGEN_OK, "infty\n") ||
        capacity_case("limit(1/x,x,0,-1)", budget, EIGEN_OK, "minfty\n") ||
        capacity_case("limit(-1/x^2,x,0)", budget, EIGEN_OK, "minfty\n") ||
        capacity_case("limit(1/x,x,0)", budget, EIGEN_ERROR,
                      "limit: left and right limits differ") ||
        capacity_case("limit((3*x^2+2)/(x^2-1),x,infty)", budget, EIGEN_OK, "3\n") ||
        capacity_case("limit(x,x,-infty)", budget, EIGEN_OK, "minfty\n") ||
        capacity_case("limit(1/x,x,minfty)", budget, EIGEN_OK, "0\n") ||
        capacity_case("x", budget, EIGEN_OK, "7\n") ||
        capacity_case("limit((b*x)/(b*x),x,0)", budget, EIGEN_ERROR,
                      "limit: coefficient zero/nonzero is not proved") ||
        capacity_case("limit(sin(1/x),x,0)", budget, EIGEN_ERROR,
                      "limit: denominator neighborhood is not proved") ||
        capacity_case("limit(sqrt(x),x,0,1)", budget, EIGEN_ERROR,
                      "limit: positive real branch is not proved") ||
        capacity_case("limit(sin(x)/x^33,x,0)", budget, EIGEN_ERROR,
                      "limit: Taylor order budget exhausted; result undetermined") ||
        capacity_case("infty=2", budget, EIGEN_ERROR, "infty and minfty are reserved constants") ||
        capacity_case("infty-infty", budget, EIGEN_ERROR, "indeterminate infinity sum") ||
        capacity_case("1/7", budget, EIGEN_OK, "1/7\n") ||
        capacity_case("x=99\nlimit(b/x,x,0,1)", budget, EIGEN_ERROR,
                      "limit: coefficient zero/nonzero is not proved") ||
        capacity_case("x+last", budget, EIGEN_OK, "50/7\n"))
      return 201;
    current_key = AX_KEY_ON_C;
    if (capacity_case("limit(sin(x)/x,x,0)", budget, EIGEN_CANCELLED, "cancelled"))
      return 202;
    current_key = AX_KEY_NONE;
    if (capacity_case("last", budget, EIGEN_OK, "50/7\n"))
      return 203;
    fixture_fail_after_allocation = fixture_calls + 1u;
    if (capacity_case("limit(sin(x)/x,x,0)", budget, EIGEN_OOM, "allocator exhausted"))
      return 204;
    fixture_fail_after_allocation = 0;
    if (capacity_case("last", budget, EIGEN_OK, "50/7\n"))
      return 205;
  }
  return 0;
#else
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
    if (capacity_case("solve((2*x+y+z-2,x-2*y+z-15/2,3*x+y-z+7/2),(x,y,z))", budget, EIGEN_OK,
                      "(1/2,-2,3)\n"))
      return 118;
    if (capacity_case("nsolve(cos(x)-x,x,0,1)", budget, EIGEN_OK, "0.7390851332\n"))
      return 119;
    if (capacity_case("solve((x+y-3,2*x+2*y-6),(x,y))", budget, EIGEN_ERROR,
                      "solve: underdetermined system"))
      return 120;
    if (capacity_case("solve((x*y-1,x+y-2),(x,y))", budget, EIGEN_ERROR,
                      "solve: nonlinear system is not supported"))
      return 121;
    if (capacity_case("x=7\nsolve((x+y-3,2*x-y),(x,y))\nx", budget, EIGEN_OK, "(1,2)\n7\n"))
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
        capacity_case("x", budget, EIGEN_OK, "x\n") || capacity_case("x=9", budget, EIGEN_OK, "") ||
        capacity_case("last", budget, EIGEN_OK, "x\n"))
      return 125;
  }
  return 0;
#endif
}
