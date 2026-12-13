/* SPDX-License-Identifier: MIT */
#include "hardware.h"

/* STMP3770 data sheet v1.04, chapters 4, 7, 19 and 29. These are ordinary
 * register reads; no SET/CLR/TOG alias or read-to-clear peripheral is used. */
#define CHIP_ID 0x8001C310u
#define MICROSECONDS 0x8001C0C0u
#define PLL0 0x80040000u
#define CPU 0x80040020u
#define HBUS 0x80040030u
#define XBUS 0x80040040u
#define XTAL 0x80040050u
#define FRAC 0x800400D0u
#define CLKSEQ 0x800400E0u
#define RTC_CTRL 0x8005C000u
#define RTC_STAT 0x8005C010u
#define RTC_MS 0x8005C020u
#define RTC_SECONDS 0x8005C030u
#define RTC_PERSISTENT0 0x8005C060u
#define BATTERY_MONITOR 0x800440D0u
#define MICROSECONDS_GATE 0x08000000u
#define RTC_RESET_GATE 0xC0000000u
#define RTC_SECONDS_PENDING 0x00808000u
#define RTC_PERSISTENT_PENDING 0x00010100u

struct clocks {
  ax_u32 pll0, cpu, hbus, xbus, xtal, frac, clkseq;
};

static ax_u32 read_word(const struct ax_hardware_reader* bus, ax_u32 address) {
  return bus->read32(bus->context, address);
}

static struct clocks read_clocks(const struct ax_hardware_reader* bus) {
  struct clocks words;
  words.pll0 = read_word(bus, PLL0);
  words.cpu = read_word(bus, CPU);
  words.hbus = read_word(bus, HBUS);
  words.xbus = read_word(bus, XBUS);
  words.xtal = read_word(bus, XTAL);
  words.frac = read_word(bus, FRAC);
  words.clkseq = read_word(bus, CLKSEQ);
  return words;
}

static int same_clocks(const struct clocks* a, const struct clocks* b) {
  return a->pll0 == b->pll0 && a->cpu == b->cpu && a->hbus == b->hbus && a->xbus == b->xbus &&
         a->xtal == b->xtal && a->frac == b->frac && a->clkseq == b->clkseq;
}

/* floor(base * multiplier / divisor), without a 64-bit divide. All callers
 * validate ranges: quotient*multiplier <=480000000 and remainder*multiplier
 * <1073741824. Keep the CPU rational until the HBUS divide to avoid rounding
 * once at CPU Hz and a second time at the fractional HBUS boundary. */
static ax_u32 rate(ax_u32 base, ax_u32 multiplier, ax_u32 divisor) {
  return (base / divisor) * multiplier + ((base % divisor) * multiplier) / divisor;
}

static void decode_clocks(const struct clocks* c, struct ax_hardware_snapshot* out) {
  ax_u32 base = 24000000u, multiplier = 1u, divisor = 0u;
  if (c->hbus & 0x00100000u)
    out->flags |= AX_HW_HBUS_AUTO_SLOW;
  if (c->cpu & 0x00001000u)
    out->flags |= AX_HW_CPU_WAIT_GATING;
  if (!(c->cpu & 0x30000000u)) {
    if (c->clkseq & 0x80u) {
      ax_u32 xtal_div = (c->cpu >> 16) & 0x3FFu;
      if (xtal_div) {
        if (c->cpu & 0x04000000u) {
          multiplier = xtal_div;
          divisor = 1024u;
        } else {
          divisor = xtal_div;
        }
      }
    } else {
      ax_u32 fraction = c->frac & 63u, cpu_div = c->cpu & 1023u;
      /* PLLCTRL1 is reserved, and CPU_STABLE is a toggle, not a lock bit.
       * DIV_SEL test modes and the reserved DIV_CPU_FRAC_EN are unsupported. */
      if ((c->pll0 & 0x00310000u) == 0x00010000u && !(c->cpu & 0x400u) && !(c->frac & 0x80u) &&
          fraction >= 18u && fraction <= 35u && cpu_div) {
        base = 480000000u;
        multiplier = 18u;
        divisor = fraction * cpu_div;
      }
    }
  }
  if (divisor) {
    out->cpu_hz = rate(base, multiplier, divisor);
    out->valid |= AX_HW_VALID_CPU;
    ax_u32 hdiv = c->hbus & 31u;
    if (!(c->hbus & 0x20000000u) && hdiv) {
      out->hbus_hz = (c->hbus & 0x20u) ? rate(base, multiplier * hdiv, divisor * 32u)
                                       : rate(base, multiplier, divisor * hdiv);
      out->valid |= AX_HW_VALID_HBUS;
      ax_u32 slow = (c->hbus >> 16) & 7u;
      if (slow <= 5u) {
        out->hbus_slow_hz = out->hbus_hz >> slow;
        out->valid |= AX_HW_VALID_HBUS_SLOW;
      }
    }
  }
  ax_u32 xdiv = c->xbus & 1023u;
  /* XBUS fractional mode is reserved in this silicon's public specification. */
  if (!(c->xbus & 0x80000400u) && xdiv) {
    out->xbus_hz = 24000000u / xdiv;
    out->valid |= AX_HW_VALID_XBUS;
  }
}

ax_status ax_hardware_read_microseconds(const struct ax_hardware_reader* bus, ax_u32* output) {
  if (!bus || !bus->read32 || !output)
    return AX_E_ARGUMENT;
  ax_u32 before = read_word(bus, XTAL);
  if (before & MICROSECONDS_GATE)
    return AX_E_UNAVAILABLE;
  ax_u32 value = read_word(bus, MICROSECONDS);
  if ((read_word(bus, XTAL) ^ before) & MICROSECONDS_GATE)
    return AX_E_UNAVAILABLE;
  *output = value;
  return AX_OK;
}

static void read_rtc(const struct ax_hardware_reader* bus, struct ax_hardware_snapshot* out) {
  ax_u32 ctrl = 0u, stat = 0u, persistent = 0u, seconds = 0u, ms = 0u;
  int stable = 0;
  for (unsigned attempt = 0; attempt < 3u; ++attempt) {
    ctrl = read_word(bus, RTC_CTRL);
    stat = read_word(bus, RTC_STAT);
    if (!(stat & 0x80000000u) || (ctrl & RTC_RESET_GATE))
      break;
    persistent = read_word(bus, RTC_PERSISTENT0);
    seconds = read_word(bus, RTC_SECONDS);
    ms = read_word(bus, RTC_MS);
    ax_u32 seconds_after = read_word(bus, RTC_SECONDS);
    ax_u32 persistent_after = read_word(bus, RTC_PERSISTENT0);
    ax_u32 stat_after = read_word(bus, RTC_STAT);
    ax_u32 ctrl_after = read_word(bus, RTC_CTRL);
    if (seconds == seconds_after && persistent == persistent_after && stat == stat_after &&
        !((ctrl ^ ctrl_after) & RTC_RESET_GATE)) {
      stable = 1;
      break;
    }
  }
  out->raw_rtc_ctrl = ctrl;
  out->raw_rtc_stat = stat;
  out->raw_rtc_persistent0 = persistent;
  if (!stable) {
    out->flags |= AX_HW_RTC_SHADOW_UNSTABLE;
    return;
  }
  if (persistent & 1u)
    out->flags |= AX_HW_RTC_SOURCE_32K;
  if (stat & RTC_PERSISTENT_PENDING) {
    out->flags |= AX_HW_RTC_SHADOW_UNSTABLE;
    return;
  }
  ax_u32 resolution = (persistent >> 8) & 31u;
  if (resolution && !(resolution & (resolution - 1u))) {
    out->rtc_milliseconds = ms;
    out->rtc_millisecond_resolution = resolution;
    out->valid |= AX_HW_VALID_RTC_MILLISECONDS;
  }
  if (stat & RTC_SECONDS_PENDING) {
    out->flags |= AX_HW_RTC_SHADOW_UNSTABLE;
    return;
  }
  if ((persistent & 1u) &&
      (!(persistent & 0x20u) || !(stat & ((persistent & 0x40u) ? 0x08000000u : 0x10000000u))))
    return;
  out->rtc_seconds = seconds;
  out->valid |= AX_HW_VALID_RTC_SECONDS;
}

ax_status ax_hardware_read_snapshot(const struct ax_hardware_reader* bus,
                                    struct ax_hardware_snapshot* output) {
  if (!bus || !bus->read32 || !output || output->size < sizeof(*output))
    return AX_E_ARGUMENT;
  struct ax_hardware_snapshot value = {0};
  value.chip_id = read_word(bus, CHIP_ID);
  ax_u32 product = value.chip_id >> 16;
  if (product != 0x3700u && product != 0x37B0u)
    return AX_E_FIRMWARE;
  value.size = sizeof(value);
  value.version = AX_HARDWARE_VERSION;
  value.valid = AX_HW_VALID_CHIP;
  value.flags = AX_HW_CONFIGURED_CLOCKS | AX_HW_BATTERY_UNVERIFIED;
  struct clocks words, after;
  int stable = 0;
  for (unsigned attempt = 0; attempt < 3u; ++attempt) {
    words = read_clocks(bus);
    after = read_clocks(bus);
    if (same_clocks(&words, &after)) {
      stable = 1;
      break;
    }
  }
  value.raw_pll0 = words.pll0;
  value.raw_cpu = words.cpu;
  value.raw_hbus = words.hbus;
  value.raw_xbus = words.xbus;
  value.raw_xtal = words.xtal;
  value.raw_frac = words.frac;
  value.raw_clkseq = words.clkseq;
  if (stable)
    decode_clocks(&words, &value);
  else
    value.flags |= AX_HW_CLOCKS_UNSTABLE;
  if (ax_hardware_read_microseconds(bus, &value.microseconds) == AX_OK) {
    value.microseconds_hz = 1000000u;
    value.valid |= AX_HW_VALID_MICROSECONDS;
  }
  read_rtc(bus, &value);
  value.raw_battery_monitor = read_word(bus, BATTERY_MONITOR);
  /* BATTMONITOR is software-writable. Without proven live LRADC routing and
   * sample freshness, do not convert this register into a voltage claim. */
  *output = value;
  return AX_OK;
}
