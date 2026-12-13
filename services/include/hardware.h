/* SPDX-License-Identifier: MIT */
#ifndef ASPEX_INTERNAL_HARDWARE_H
#define ASPEX_INTERNAL_HARDWARE_H
#include "aspex_hardware_service.h"

/* Internal injectable read-only bus. No caller-supplied MMIO address is exposed
 * by the public service, and there is deliberately no write callback. */
struct ax_hardware_reader {
  void* context;
  ax_u32 (*read32)(void* context, ax_u32 address);
};
ax_status ax_hardware_read_snapshot(const struct ax_hardware_reader*, struct ax_hardware_snapshot*);
ax_status ax_hardware_read_microseconds(const struct ax_hardware_reader*, ax_u32*);
ax_status ax_hardware_snapshot(void*, struct ax_hardware_snapshot*);
ax_status ax_hardware_microseconds(void*, ax_u32*);
#endif
