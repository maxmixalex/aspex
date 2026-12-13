/* SPDX-License-Identifier: GPL-2.0-or-later
 * Independent Eigenmath companion API. No Aspex Runtime ABI changes. */
#ifndef EIGEN_CAS_H
#define EIGEN_CAS_H
#include <stddef.h>
#ifdef __cplusplus
extern "C" {
#endif
enum eigen_status {
  EIGEN_OK,
  EIGEN_ERROR,
  EIGEN_OOM,
  EIGEN_LIMIT,
  EIGEN_OUTPUT_FULL,
  EIGEN_INVALID,
  EIGEN_CANCELLED
};
struct eigen_stats {
  size_t live_bytes, peak_bytes, allocations, poll_count;
};
/* One synchronous global session. budget includes allocator bookkeeping.
 * Reset releases all owned allocations; expression errors also clear session.
 * Input <= 4096 bytes; returned output is always zero-terminated when cap>0.
 * poll_limit counts cooperative work checks, not machine instructions/time. */
void eigen_configure(size_t budget_bytes, size_t poll_limit);
void eigen_reset(void);
int eigen_eval(const char* input, char* output, size_t capacity);
const char* eigen_error(void);
struct eigen_stats eigen_statistics(void);
void eigen_fail_after(size_t successful_allocations); /* failure injection; SIZE_MAX disables */
typedef int (*eigen_interrupt)(void* context);
/* Polled every 64 cooperative work checks; must not reenter the engine. */
void eigen_set_interrupt(eigen_interrupt callback, void* context);
/* Export ordinary variable/function bindings as replayable Eigenmath input.
 * Internal constants/control symbols and the last result are not included.
 * EIGEN_INVALID preserves the session and rejects unrepresentable values:
 * tensor axes of length one, nonfinite floats, quoted/newline strings, or
 * expressions too deeply nested for the replay parser. OUTPUT_FULL also
 * preserves bindings. Other failures reset as for eval. */
int eigen_export_session(char* output, size_t capacity);
#ifdef __cplusplus
}
#endif
#endif
