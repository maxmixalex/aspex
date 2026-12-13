/* SPDX-License-Identifier: GPL-2.0-or-later
 * Host oracle only; production calls the supervisor-owned AXRT leaf. */
#include "nroots_api.h"
extern "C" int32_t cas_nroots_calculate(struct cas_nroots_request* request) {
  return cas_nroots_entry(request);
}
