/* SPDX-License-Identifier: GPL-2.0-or-later */
#ifndef EIGEN_COMPACT_EIGENSYM_API_H
#define EIGEN_COMPACT_EIGENSYM_API_H
#include <stdint.h>
#ifdef __cplusplus
extern "C" {
#endif

#define CAS_EIGENSYM_VERSION 1u
#define CAS_EIGENSYM_MAX_ORDER 64u
#define CAS_EIGENSYM_MAX_SWEEPS 64u

enum cas_eigensym_status {
  CAS_ES_OK,
  CAS_ES_ARGUMENT,
  CAS_ES_STORAGE,
  CAS_ES_NONFINITE,
  CAS_ES_NONSYMMETRIC,
  CAS_ES_CONVERGENCE,
  CAS_ES_ACCURACY,
  CAS_ES_RANGE,
  CAS_ES_CANCELLED,
  CAS_ES_WORK_LIMIT,
  CAS_ES_CALLBACK
};

/* A callback may return OK, CANCELLED or WORK_LIMIT. It must not allocate,
 * unload code, throw or longjmp. No callback or pointer survives this call. */
typedef int32_t (*cas_eigensym_poll_fn)(void*);

/* All arrays use row-major binary64. Input is immutable and must occupy a
 * separate region from this request and work. Work has 2*n*n+n doubles:
 * on success [diagonal D][eigenvector rows Q][ascending eigenvalues].
 * A Q^T = Q^T D. Work is scratch and invalid on every nonzero return.
 * Caller owns all regions, including on failure. No allocation occurs here.
 * Pointers and the request must have their C type's ordinary alignment. */
struct cas_eigensym_request {
  uint32_t version, bytes, order, work_doubles, max_sweeps, flags;
  const double* input;
  double* work;
  cas_eigensym_poll_fn poll;
  void* context;
  /* Written by the module. Certificates concern A/scale and normalized D,
   * so they cannot overflow merely because the finite input is large.
   * residual = ||(A/scale)Q^T-Q^T(D/scale)||_F / ||A/scale||_F.
   * orthogonality = ||Q Q^T-I||_F. tolerance = 64*n*DBL_EPSILON.
   * A zero matrix has residual zero. No relative accuracy for an eigenvalue
   * close to zero, nor uniqueness of a repeated-eigenvalue basis, is promised. */
  uint32_t sweeps, rotations, polls;
  double scale, norm, residual, orthogonality, tolerance;
};

typedef int32_t (*cas_eigensym_fn)(struct cas_eigensym_request*);
int32_t cas_eigensym_entry(struct cas_eigensym_request*);
#ifdef __cplusplus
}
#endif
#endif
