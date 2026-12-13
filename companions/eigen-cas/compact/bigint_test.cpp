/* SPDX-License-Identifier: GPL-2.0-or-later
 * Exact generated arithmetic with Python-integer oracle cases and faulting
 * host storage. This measures neither ARM nor original-OS heap capacity. */
#include <cassert>
#include <csetjmp>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <initializer_list>
#include "defs.h"
#undef malloc
#undef free
#undef strdup

int endian = 1;
void eigen_reset_bignum(void);
struct bigint_case {
  char operation;
  unsigned exponent;
  int sign_a, sign_b, sign_result;
  unsigned length_a, length_b, length_result;
  const unsigned *a, *b, *result;
};
#include "bigint_cases.h"
static std::jmp_buf failed;
static struct allocation {
  void* value;
  size_t bytes;
} blocks[4096];
static unsigned allocation_count, poll_count, allocation_limit, poll_limit;
static size_t live, peak, maximum_peak;

void stop(char* message) {
  assert(message);
  std::longjmp(failed, 1);
}
void eigen_poll(void) {
  if (++poll_count == poll_limit)
    stop((char*)"injected cancellation");
}
void* eigen_malloc(size_t bytes) {
  if (allocation_count++ == allocation_limit)
    stop((char*)"injected allocation refusal");
  for (auto& block : blocks)
    if (!block.value) {
      block = {std::malloc(bytes), bytes};
      assert(block.value);
      live += bytes;
      if (live > peak)
        peak = live;
      return block.value;
    }
  assert(0);
  return nullptr;
}
void eigen_free(void* value) {
  assert(value);
  for (auto& block : blocks)
    if (block.value == value) {
      live -= block.bytes;
      std::free(value);
      block = {nullptr, 0};
      return;
    }
  assert(0);
}
static void retire(void) {
  for (auto& block : blocks)
    if (block.value)
      eigen_free(block.value);
  assert(!live);
  eigen_reset_bignum();
}
static unsigned* number(const unsigned* limbs, unsigned length, int sign) {
  assert(length && length <= INT_MAX);
  unsigned* value = mnew((int)length);
  MLENGTH(value) = (int)length;
  MSIGN(value) = sign;
  for (unsigned i = 0; i < length; ++i)
    value[i] = limbs[i];
  return value;
}
static void equal(const unsigned* value, const unsigned* limbs, unsigned length, int sign) {
  assert(MLENGTH(value) == (int)length && MSIGN(value) == sign);
  for (unsigned i = 0; i < length; ++i)
    assert(value[i] == limbs[i]);
}
static bool evaluate(const bigint_case& test, unsigned fail_at, unsigned cancel_at) {
  assert(!live);
  allocation_count = poll_count = 0;
  peak = 0;
  allocation_limit = fail_at;
  poll_limit = cancel_at;
  bool success = !setjmp(failed);
  if (success) {
    unsigned* a = number(test.a, test.length_a, test.sign_a);
    unsigned* b = number(test.b, test.length_b, test.sign_b);
    unsigned* result = test.operation == 'p'   ? mpow(a, test.exponent)
                       : test.operation == 'm' ? mmul(a, b)
                                               : mmod(a, b);
    equal(result, test.result, test.length_result, test.sign_result);
    equal(a, test.a, test.length_a, test.sign_a);
    equal(b, test.b, test.length_b, test.sign_b);
    mfree(result);
    mfree(a);
    mfree(b);
    assert(!mtotal);
  }
  if (peak > maximum_peak)
    maximum_peak = peak;
  retire();
  return success;
}
int main(void) {
  unsigned cases = 0, failures = 0, cancellations = 0;
  for (const auto& test : bigint_cases) {
    assert(evaluate(test, UINT_MAX, UINT_MAX));
    ++cases;
  }
  /* Exercise every allocation position in each arithmetic operation. Inputs
   * and temporaries may both be interrupted; engine-wide retirement is required. */
  for (unsigned index : bigint_fault_cases) {
    unsigned attempt = 0;
    for (; attempt < 128; ++attempt) {
      if (evaluate(bigint_cases[index], attempt, UINT_MAX))
        break;
      ++failures;
    }
    assert(attempt < 128);
    for (unsigned cancel_at : {1u, 2u, 4u, 16u, 64u, 128u, 512u})
      if (!evaluate(bigint_cases[index], UINT_MAX, cancel_at))
        ++cancellations;
    assert(evaluate(bigint_cases[index], UINT_MAX, UINT_MAX));
  }
  assert(failures && cancellations && !live);
  // Fixed-format metrics contain no input strings or unbounded data.
  // NOLINTNEXTLINE(clang-analyzer-security.insecureAPI.DeprecatedOrUnsafeBufferHandling)
  std::printf("{\"cases\":%u,\"allocation_failures\":%u,\"cancellations\":%u,"
              "\"host_raw_peak_bytes\":%zu,\"final_live\":0}\n",
              cases, failures, cancellations, maximum_peak);
}
