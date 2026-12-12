/* SPDX-License-Identifier: GPL-2.0-or-later
 * Host oracle backend only. Production uses math_bridge + supervisor AXRT. */
#include "eigensym_api.h"
extern "C" int32_t cas_eigensym_calculate(struct cas_eigensym_request* request) {
  return cas_eigensym_entry(request);
}
