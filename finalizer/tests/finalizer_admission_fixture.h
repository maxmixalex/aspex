#ifndef ASPEX_FINALIZER_ADMISSION_FIXTURE_H
#define ASPEX_FINALIZER_ADMISSION_FIXTURE_H
#include "ax_finalizer_admission.h"
/* Unit fixture only. These bytes deliberately are not a real backup, consent,
 * original image or deployment authorization and must never leave tests. */
struct ax_finalizer_admission_fixture {
  uint8_t canonical[8192], package[8192];
  _Alignas(8) uint8_t live[256];
  struct ax_finalizer_admission admission;
};
int ax_finalizer_admission_fixture(struct ax_finalizer_admission_fixture*,
                                   struct ax_removal_record* sealed, uint8_t* capsule,
                                   uint32_t capsule_bytes);
int ax_finalizer_admission_fixture_image(struct ax_finalizer_admission_fixture*,
                                         struct ax_removal_record* sealed, uint8_t* capsule,
                                         uint32_t capsule_bytes, const uint8_t* code,
                                         uint32_t code_bytes);
#endif
