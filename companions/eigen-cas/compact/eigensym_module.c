/* SPDX-License-Identifier: GPL-2.0-or-later
 * Complete optional leaf entry and private newlib errno, as for math_module.c.
 * No newlib reentrancy/stdio allocation is part of this module's closure. */
#include "eigensym_api.h"
static int error_number;
int* __errno(void) {
  return &error_number;
}
#ifndef CAS_ES_NO_ENTRY
__attribute__((section(".text.ax_runtime_dispatch")))
int32_t ax_runtime_dispatch(struct cas_eigensym_request* request) {
  return cas_eigensym_entry(request);
}
#endif
