/* SPDX-License-Identifier: GPL-2.0-or-later
 * Preserve the pinned newlib Jn/Yn arithmetic. Missing scalar dependencies
 * return to the current entry's live jump frame; no frame escapes the leaf. */
#include "bessel.h"
#include <math.h>
#include <setjmp.h>
#include <stddef.h>
#if defined(__arm__)
#include <unwind.h>
/* Like the engine runtime, this C-only leaf does not unwind C++ frames.
 * The pinned setjmp assembly references this EHABI personality. */
_Unwind_Reason_Code __aeabi_unwind_cpp_pr0(_Unwind_State state, _Unwind_Control_Block* exception,
                                           struct _Unwind_Context* context) {
  (void)state;
  (void)exception;
  (void)context;
  return _URC_FAILURE;
}
#endif
static struct cas_bessel_request* active;
static jmp_buf* escape;
static int error_number;
int* __errno(void) {
  return &error_number;
}

static double scalar(uint32_t dependency, double argument) {
  if (!active || !escape)
    return NAN;
  for (uint32_t i = 0; i < active->cache_count; ++i)
    if (active->cache[i].dependency == dependency &&
        cas_bessel_same_double(active->cache[i].argument, argument))
      return active->cache[i].value;
  active->wanted = dependency;
  active->wanted_argument = argument;
  longjmp(*escape, 1);
}
#define SCALAR(name, code)                                                                         \
  double cas_bessel_##name(double argument) {                                                      \
    return scalar(code, argument);                                                                 \
  }
SCALAR(j0, CAS_BESSEL_J0)
SCALAR(j1, CAS_BESSEL_J1)
SCALAR(y0, CAS_BESSEL_Y0)
SCALAR(y1, CAS_BESSEL_Y1)
SCALAR(log, CAS_BESSEL_LOG)
SCALAR(sin, CAS_BESSEL_SIN)
SCALAR(cos, CAS_BESSEL_COS)
SCALAR(sqrt, CAS_BESSEL_SQRT)

int32_t cas_bessel_entry(struct cas_bessel_request* request) {
#if CAS_BESSEL_IS_YN
  const uint32_t kind = CAS_BESSEL_YN;
#else
  const uint32_t kind = CAS_BESSEL_JN;
#endif
  if (active || escape || !request || request->version != CAS_BESSEL_VERSION ||
      request->bytes != sizeof(*request) || request->kind != kind || request->reserved ||
      request->cache_count > CAS_BESSEL_CACHE || !isfinite(request->argument) ||
      !(request->order >= -4096 && request->order <= 4096) || request->order != (int)request->order)
    return -1;
  for (uint32_t i = 0; i < request->cache_count; ++i) {
    if (request->cache[i].dependency >= CAS_BESSEL_DEPENDENCIES || request->cache[i].reserved)
      return -1;
    for (uint32_t j = 0; j < i; ++j)
      if (request->cache[i].dependency == request->cache[j].dependency &&
          cas_bessel_same_double(request->cache[i].argument, request->cache[j].argument))
        return -1;
  }
  request->wanted = CAS_BESSEL_DEPENDENCIES;
  request->wanted_argument = 0;
  jmp_buf frame;
  active = request;
  escape = &frame;
  int needed = 0;
  if (setjmp(frame) == 0) {
#if CAS_BESSEL_IS_YN
    request->result = yn((int)request->order, request->argument);
#else
    request->result = jn((int)request->order, request->argument);
#endif
  } else {
    needed = 1;
  }
  escape = NULL;
  active = NULL;
  return needed ? CAS_BESSEL_NEED_SCALAR : 0;
}
