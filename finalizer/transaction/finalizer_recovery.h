#ifndef ASPEX_FINALIZER_RECOVERY_H
#define ASPEX_FINALIZER_RECOVERY_H
#include "ax_removal_journal.h"
/* Pure binding of a freshly inspected healthy pair to the immutable admission.
 * No filesystem state or action postcondition is inferred from this record. */
int32_t ax_finalizer_recovery_record(const struct ax_removal_record*,
                                     const struct ax_removal_snapshot*, struct ax_removal_record*);
#endif
