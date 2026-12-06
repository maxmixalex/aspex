#include "common.h"
/* Update for the same application id. The existing stock numeric service
 * adds original integer/real objects; fractional operands are now accepted.
 * No IEEE-double conversion and no new arithmetic implementation. */
ax_status axf_app_entry(const struct ax_api* api, const struct ax_call* call,
                        struct ax_result* out) {
  ax_status status = ax_check(api, call, out, AX_CAP_NUMERIC_ADD);
  if (status != AX_OK)
    return status;
  /* Produces a stock object; immediately transfer it through Core. */
  return api->numeric_add(call, out);
}
