/* SPDX-License-Identifier: GPL-2.0-or-later */
#ifndef EIGEN_COMPACT_PAGED_MATH_H
#define EIGEN_COMPACT_PAGED_MATH_H
#include "aspex.h"
#include <stddef.h>
#ifdef __cplusplus
extern "C" {
#endif
struct cas_paged_report {
  ax_u32 matrices, logical_bytes, ram_bytes, page_reads, page_writes, io_errors;
  ax_u32 cleanup_failures, retained;
  ax_u32 ram_matrices, row_cached_matrices;
};
/* One synchronous evaluation owns at most one store. A retained owner makes
 * the entire application terminal: only Core's scope cleanup may follow. */
ax_status cas_paged_begin(const struct ax_api*);
ax_status cas_paged_cleanup(void);
const struct cas_paged_report* cas_paged_statistics(void);
/* Compact-port quota bookkeeping for memory owned directly by the Core scope.
 * These callbacks never longjmp while the pager is allocating or doing I/O. */
int eigen_external_acquire(size_t);
/* Optional fast-path request: refusal does not poison evaluator status. */
int eigen_external_try_acquire(size_t);
void eigen_external_release(size_t);
void eigen_external_oom(void);
#ifdef __cplusplus
}
/* Called only from the generated determinant entry, with its input in p1.
 * Zero means the unchanged upstream algorithm must handle this matrix. */
int cas_paged_determinant(void);
#endif
#endif
