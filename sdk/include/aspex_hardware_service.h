/* SPDX-License-Identifier: MIT */
#ifndef ASPEX_SDK_HARDWARE_SERVICE_H
#define ASPEX_SDK_HARDWARE_SERVICE_H
#include "aspex_services.h"

#define AX_HARDWARE_VERSION 1u
#define AX_HW_VALID_CHIP 0x0001u
#define AX_HW_VALID_MICROSECONDS 0x0002u
#define AX_HW_VALID_CPU 0x0004u
#define AX_HW_VALID_HBUS 0x0008u
#define AX_HW_VALID_HBUS_SLOW 0x0010u
#define AX_HW_VALID_XBUS 0x0020u
#define AX_HW_VALID_RTC_SECONDS 0x0040u
#define AX_HW_VALID_RTC_MILLISECONDS 0x0080u
#define AX_HW_VALID_BATTERY_MV 0x0100u

#define AX_HW_CLOCKS_UNSTABLE 0x0001u
#define AX_HW_HBUS_AUTO_SLOW 0x0002u
#define AX_HW_CPU_WAIT_GATING 0x0004u
#define AX_HW_RTC_SOURCE_32K 0x0008u
#define AX_HW_RTC_SHADOW_UNSTABLE 0x0010u
#define AX_HW_CONFIGURED_CLOCKS 0x0020u
#define AX_HW_BATTERY_UNVERIFIED 0x0040u

/* AX_SERVICE_HARDWARE v1. Set size before snapshot(). On failure the output is
 * unchanged. On success only fields selected by valid may be interpreted.
 * Clock Hz are configured nominal rates, rounded down, not CPU utilization or
 * measured instantaneous rates. Auto-slow and interrupt-wait can gate clocks.
 * The microsecond counter has a hardware-defined 1 MHz scale from the nominal
 * 24 MHz crystal, independent of CPU dividers; this is not external calibration.
 * It wraps at 2^32 microseconds. Unsigned subtraction is valid only for elapsed
 * intervals shorter than one wrap, within one uninterrupted timer lifetime.
 * RTC seconds have no asserted epoch. RTC milliseconds are an independent
 * counter, NOT the fractional part of rtc_seconds, and do not survive OFF.
 * battery_mv remains invalid until a board/profile proves the sampling source;
 * raw_battery_monitor alone is not a measurement or a charge percentage.
 * Snapshot fields are bounded observations, not an atomic hardware transaction.
 */
struct ax_hardware_snapshot {
  ax_u32 size, version, valid, flags;
  ax_u32 chip_id, cpu_hz, hbus_hz, hbus_slow_hz, xbus_hz;
  ax_u32 microseconds, microseconds_hz;
  ax_u32 rtc_seconds, rtc_milliseconds, rtc_millisecond_resolution;
  ax_u32 battery_mv;
  ax_u32 raw_pll0, raw_cpu, raw_hbus, raw_xbus, raw_xtal, raw_frac, raw_clkseq;
  ax_u32 raw_rtc_ctrl, raw_rtc_stat, raw_rtc_persistent0, raw_battery_monitor;
};

struct ax_hardware_api {
  ax_u32 size, version;
  ax_status (*snapshot)(void* context, struct ax_hardware_snapshot* output);
  /* Read-only fast path. AX_E_UNAVAILABLE when the 1 MHz source is gated or
   * changes while sampled. Does not start, stop or reset any timer. */
  ax_status (*microseconds)(void* context, ax_u32* output);
};

/* Optional discovery for clients whose minimum ABI remains 1.7. A missing or
 * malformed provider does not change the caller's output. The borrowed table
 * and context remain valid only during this foreground application scope. */
static inline ax_status aspex_hardware_query(const struct ax_api* api, struct ax_service* output) {
  if (!output)
    return AX_E_ARGUMENT;
  struct ax_service service;
  service.size = sizeof(service);
  ax_status status = aspex_query_service(api, AX_SERVICE_HARDWARE, AX_HARDWARE_VERSION, &service);
  if (status)
    return status;
  if (service.size < sizeof(service) || service.id != AX_SERVICE_HARDWARE ||
      service.version != AX_HARDWARE_VERSION || !service.context || !service.table ||
      service.table_bytes < sizeof(struct ax_hardware_api) ||
      !(service.flags & AX_SERVICE_UI_THREAD) ||
      (service.flags & ~(AX_SERVICE_EXPERIMENTAL | AX_SERVICE_UI_THREAD)))
    return AX_E_ABI;
  const struct ax_hardware_api* table = service.table;
  if (table->size < sizeof(*table) || table->version != AX_HARDWARE_VERSION || !table->snapshot ||
      !table->microseconds)
    return AX_E_ABI;
  *output = service;
  return AX_OK;
}

/* Failed reads also preserve the caller's snapshot. */
static inline ax_status aspex_hardware_snapshot(const struct ax_api* api,
                                                struct ax_hardware_snapshot* output) {
  if (!output || output->size < sizeof(*output))
    return AX_E_ARGUMENT;
  struct ax_service service;
  ax_status status = aspex_hardware_query(api, &service);
  if (status)
    return status;
  const struct ax_hardware_api* table = service.table;
  struct ax_hardware_snapshot value = {0};
  value.size = sizeof(value);
  status = table->snapshot(service.context, &value);
  if (status)
    return status;
  if (value.size != sizeof(value) || value.version != AX_HARDWARE_VERSION)
    return AX_E_ABI;
  *output = value;
  return AX_OK;
}
#ifdef __arm__
#if defined(__cplusplus)
static_assert(sizeof(struct ax_hardware_snapshot) == 104, "hardware snapshot v1");
static_assert(sizeof(struct ax_hardware_api) == 16, "hardware API v1");
#else
_Static_assert(sizeof(struct ax_hardware_snapshot) == 104, "hardware snapshot v1");
_Static_assert(sizeof(struct ax_hardware_api) == 16, "hardware API v1");
#endif
#endif
#endif
