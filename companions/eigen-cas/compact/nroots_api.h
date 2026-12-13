/* SPDX-License-Identifier: GPL-2.0-or-later */
#ifndef EIGEN_COMPACT_NROOTS_API_H
#define EIGEN_COMPACT_NROOTS_API_H
#include <stdint.h>
#ifdef __cplusplus
extern "C" {
#endif
#define CAS_NROOTS_VERSION 1u
#define CAS_NROOTS_MAX_COEFFICIENTS 101u
enum cas_nroots_status {
  CAS_NR_OK,
  CAS_NR_ARGUMENT,
  CAS_NR_NONFINITE,
  CAS_NR_CONVERGENCE,
  CAS_NR_RESIDUAL,
  CAS_NR_CANCELLED,
  CAS_NR_WORK_LIMIT,
  CAS_NR_CALLBACK
};
/* The synchronous callback returns OK, CANCELLED or WORK_LIMIT; it must not
 * allocate, throw or longjmp. No pointer survives the leaf's return. */
typedef int32_t (*cas_nroots_poll_fn)(void*);
/* Caller owns count interleaved (real,imaginary) coefficient pairs, in ascending
 * powers. On success the first count-1 pairs contain roots. On error the buffer
 * is scratch and must be discarded. No allocation or nonlocal exit in leaf. */
struct cas_nroots_request {
  uint32_t version, bytes, count, capacity;
  double* coefficients;
  cas_nroots_poll_fn poll;
  void* context;
};
typedef int32_t (*cas_nroots_fn)(struct cas_nroots_request*);
int32_t cas_nroots_entry(struct cas_nroots_request*);
#ifdef __cplusplus
}
#endif
#endif
