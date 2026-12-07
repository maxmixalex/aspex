#ifndef ASPEX_INSPECT_INTERNAL_H
#define ASPEX_INSPECT_INTERNAL_H
#include "ax_exchange_inspect.h"
/* Storage-internal ownership token, never exposed to ordinary Apps. */
int ax_exchange_inspection_available(void);
ax_status ax_exchange_inspection_reserve(const void* owner);
void ax_exchange_inspection_release(const void* owner);
ax_status ax_exchange_open_readonly_reserved(const struct ax_exchange_backend*,
                                             struct ax_exchange_inspect_report*,
                                             struct ax_exchange**, const void* owner);
#endif
