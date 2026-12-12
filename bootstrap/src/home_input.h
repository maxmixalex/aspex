#ifndef ASPEX_BOOT_HOME_INPUT_H
#define ASPEX_BOOT_HOME_INPUT_H
#include "aspex_boot.h"
#include "aspex.h"

#define AX_HOME_INPUT_MAX 30u
struct ax_boot_home_state {
  uint32_t units;
  uint16_t text[AX_HOME_INPUT_MAX + 1u];
};
struct ax_boot_home_target {
  uintptr_t widget;
  uint32_t capacity;
};
/* Exact original adapter. Inspect performs reads only and rejects non-Home,
 * modal/other focus, nonempty input and inconsistent cursor/buffer state. */
int32_t ax_boot_home_inspect(struct ax_boot_home_target*);
int32_t ax_boot_home_insert(uintptr_t, const uint16_t*);
int32_t ax_boot_home_capture(void*, const char*);
int32_t ax_boot_home_finish(struct ax_boot_home_state*, uintptr_t result);
#endif
