#ifndef ASPEX_FINALIZER_ADMISSION_FIXTURE_H
#define ASPEX_FINALIZER_ADMISSION_FIXTURE_H
#include "ax_finalizer_admission.h"
/* Unit fixture only. These bytes deliberately are not a real backup, consent,
 * original image or deployment authorization and must never leave tests. */
struct ax_finalizer_admission_fixture {
  uint8_t package[8192], live[68];
  struct ax_finalizer_admission admission;
};
int ax_finalizer_admission_fixture(struct ax_finalizer_admission_fixture*,
                                   struct ax_removal_record* sealed, uint8_t* capsule,
                                   uint32_t capsule_bytes);
#endif
