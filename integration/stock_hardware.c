/* SPDX-License-Identifier: MIT */
#include "hardware.h"
#include "stock_services.h"

/* Only built by the exact Rev19148 target. No original function is invoked. */
static ax_u32 hardware_read32(void* context, ax_u32 address) {
  (void)context;
  /* Fixed MMIO addresses have no originating object pointer to preserve. */
  // NOLINTNEXTLINE(performance-no-int-to-ptr)
  return *(volatile const ax_u32*)(unsigned long)address;
}
static const struct ax_hardware_reader reader = {0, hardware_read32};

static ax_status foreground(void* context) {
  const struct ax_service_scope* scope = ax_resource_scope(context);
  if (!scope)
    return AX_E_HANDLE;
  return scope->child_scopes ? AX_E_BUSY : AX_OK;
}

ax_status ax_hardware_snapshot(void* context, struct ax_hardware_snapshot* output) {
  ax_status status = foreground(context);
  return status ? status : ax_hardware_read_snapshot(&reader, output);
}

ax_status ax_hardware_microseconds(void* context, ax_u32* output) {
  ax_status status = foreground(context);
  return status ? status : ax_hardware_read_microseconds(&reader, output);
}
