/* SPDX-License-Identifier: MIT */
#include "hardware.h"
#include <assert.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>

enum { CHIP, US, PLL, CPU, HBUS, XBUS, XTAL, FRAC, SEQ, CTRL, STAT, MS, SEC, P0, BATT, N };
static const ax_u32 addresses[N] = {0x8001C310u, 0x8001C0C0u, 0x80040000u, 0x80040020u,
                                    0x80040030u, 0x80040040u, 0x80040050u, 0x800400D0u,
                                    0x800400E0u, 0x8005C000u, 0x8005C010u, 0x8005C020u,
                                    0x8005C030u, 0x8005C060u, 0x800440D0u};
static struct fixture {
  ax_u32 words[N], reads, hits[N];
  int unstable_clocks, rollover_once, unstable_seconds, gate_during_timer;
} fixture;

static ax_u32 read32(void* opaque, ax_u32 address) {
  struct fixture* f = opaque;
  assert(f == &fixture);
  ++f->reads;
  for (unsigned i = 0; i < N; ++i) {
    if (address != addresses[i])
      continue;
    ++f->hits[i];
    if (i == CPU && f->unstable_clocks)
      return f->words[i] + (f->hits[i] & 1u);
    if (i == SEC && f->unstable_seconds)
      return ++f->words[i];
    if (i == SEC && f->rollover_once && f->hits[i] == 2u)
      ++f->words[i];
    if (i == US && f->gate_during_timer)
      f->words[XTAL] |= 0x08000000u;
    return f->words[i];
  }
  assert(!"Unapproved MMIO read address");
  return 0;
}
static const struct ax_hardware_reader bus = {&fixture, read32};

static void reset(void) {
  /* Clear exactly the complete local fixture object. */
  // NOLINTNEXTLINE(clang-analyzer-security.insecureAPI.DeprecatedOrUnsafeBufferHandling)
  memset(&fixture, 0, sizeof(fixture));
  fixture.words[CHIP] = 0x37000001u;
  fixture.words[US] = 0xFFFFFFF0u;
  fixture.words[PLL] = 0x00010000u;
  fixture.words[CPU] = 0x00010001u;
  fixture.words[HBUS] = 0x00130002u;
  fixture.words[XBUS] = 1u;
  fixture.words[FRAC] = 27u;
  fixture.words[STAT] = 0x98000000u;
  fixture.words[MS] = 9876543u;
  fixture.words[SEC] = 123456789u;
  fixture.words[P0] = 0x00000161u;
  fixture.words[BATT] = 187u << 16;
}
static struct ax_hardware_snapshot snapshot(void) {
  struct ax_hardware_snapshot out;
  /* Poison exactly this result object to detect omitted output fields. */
  // NOLINTNEXTLINE(clang-analyzer-security.insecureAPI.DeprecatedOrUnsafeBufferHandling)
  memset(&out, 0xA5, sizeof(out));
  out.size = sizeof(out);
  assert(ax_hardware_read_snapshot(&bus, &out) == AX_OK);
  assert(out.size == sizeof(out) && out.version == 1u);
  assert(!(out.valid & AX_HW_VALID_BATTERY_MV) && !out.battery_mv);
  assert(out.flags & AX_HW_BATTERY_UNVERIFIED);
  return out;
}

int main(void) {
  reset();
  struct ax_hardware_snapshot out = snapshot();
  assert(out.valid == 255u && out.chip_id == 0x37000001u);
  assert(out.cpu_hz == 320000000u && out.hbus_hz == 160000000u);
  assert(out.hbus_slow_hz == 20000000u && out.xbus_hz == 24000000u);
  assert(out.microseconds == 0xFFFFFFF0u && out.microseconds_hz == 1000000u);
  assert(out.rtc_seconds == 123456789u && out.rtc_milliseconds == 9876543u);
  assert(out.rtc_millisecond_resolution == 1u && out.raw_battery_monitor == 187u << 16);
  assert(out.flags & AX_HW_HBUS_AUTO_SLOW);
  assert(fixture.reads <= 32u);
  struct ax_hardware_snapshot unchanged = out;
  unsigned before = fixture.reads;
  assert(ax_hardware_read_snapshot(NULL, &out) == AX_E_ARGUMENT);
  assert(ax_hardware_read_snapshot(&bus, NULL) == AX_E_ARGUMENT);
  struct ax_hardware_reader missing = {0};
  assert(ax_hardware_read_snapshot(&missing, &out) == AX_E_ARGUMENT);
  assert(!memcmp(&out, &unchanged, sizeof(out)) && fixture.reads == before);
  out.size--;
  unchanged = out;
  assert(ax_hardware_read_snapshot(&bus, &out) == AX_E_ARGUMENT);
  assert(!memcmp(&out, &unchanged, sizeof(out)) && fixture.reads == before);
  out.size = sizeof(out);
  unchanged = out;
  fixture.words[CHIP] = 0x37800000u;
  assert(ax_hardware_read_snapshot(&bus, &out) == AX_E_FIRMWARE);
  assert(!memcmp(&out, &unchanged, sizeof(out)) && fixture.reads == before + 1u);
  fixture.words[CHIP] = 0x37B00000u;
  out = snapshot();
  assert(out.valid & AX_HW_VALID_CHIP);

  /* Independent 64-bit rational oracle; production uses bounded 32-bit
   * arithmetic. Exercise every documented PFD value and integer CPU divider. */
  unsigned rates = 0;
  for (unsigned fraction = 18; fraction <= 35; ++fraction) {
    for (unsigned divisor = 1; divisor <= 1023; ++divisor) {
      reset();
      fixture.words[FRAC] = fraction | ((divisor & 1u) << 6);
      fixture.words[CPU] = 0x10000u | divisor;
      fixture.words[HBUS] = 0x20u | ((divisor % 31u) + 1u);
      out = snapshot();
      uint64_t numerator = UINT64_C(480000000) * 18u;
      uint64_t denominator = fraction * divisor;
      assert(out.cpu_hz == numerator / denominator);
      assert(out.hbus_hz == numerator * (fixture.words[HBUS] & 31u) / (denominator * 32u));
      ++rates;
    }
  }
  for (unsigned divisor = 1; divisor <= 1023; ++divisor) {
    reset();
    fixture.words[SEQ] = 0x80u;
    fixture.words[PLL] = 0;
    fixture.words[FRAC] = 0x80u;
    fixture.words[CPU] = (divisor << 16) | 0x04000000u;
    fixture.words[HBUS] = 0x20u | 31u;
    out = snapshot();
    assert(out.cpu_hz == UINT64_C(24000000) * divisor / 1024u);
    assert(out.hbus_hz == UINT64_C(24000000) * divisor * 31u / 32768u);
    fixture.words[CPU] &= ~0x04000000u;
    out = snapshot();
    assert(out.cpu_hz == 24000000u / divisor);
    rates += 2u;
  }
  static const struct {
    unsigned reg;
    ax_u32 value;
  } invalid_cpu[] = {{CPU, 0x10000u}, {CPU, 0x10010401u}, {CPU, 0x20010001u}, {CPU, 0x00010401u},
                     {PLL, 0},        {PLL, 0x110000u},   {PLL, 0x210000u},   {PLL, 0x310000u},
                     {FRAC, 17u},     {FRAC, 36u},        {FRAC, 0u},         {FRAC, 0x9Bu}};
  for (unsigned i = 0; i < sizeof(invalid_cpu) / sizeof(invalid_cpu[0]); ++i) {
    reset();
    fixture.words[invalid_cpu[i].reg] = invalid_cpu[i].value;
    out = snapshot();
    assert(!(out.valid & (AX_HW_VALID_CPU | AX_HW_VALID_HBUS | AX_HW_VALID_HBUS_SLOW)));
    assert(!out.cpu_hz && !out.hbus_hz && !out.hbus_slow_hz);
    assert(out.valid & AX_HW_VALID_XBUS);
  }
  reset();
  fixture.words[SEQ] = 0x80u;
  fixture.words[CPU] = 0;
  out = snapshot();
  assert(!(out.valid & AX_HW_VALID_CPU));
  static const ax_u32 invalid_xbus[] = {0, 0x80000001u, 0x401u};
  for (unsigned i = 0; i < 3u; ++i) {
    reset();
    fixture.words[XBUS] = invalid_xbus[i];
    out = snapshot();
    assert(!(out.valid & AX_HW_VALID_XBUS) && !out.xbus_hz);
  }
  for (unsigned divisor = 0; divisor <= 31u; ++divisor) {
    reset();
    fixture.words[HBUS] = divisor;
    out = snapshot();
    if (divisor)
      assert(out.hbus_hz == 320000000u / divisor);
    else
      assert(!(out.valid & AX_HW_VALID_HBUS));
  }
  reset();
  fixture.words[HBUS] = 0x20000002u;
  out = snapshot();
  assert(!(out.valid & AX_HW_VALID_HBUS));
  for (unsigned slow = 0; slow < 8u; ++slow) {
    reset();
    fixture.words[HBUS] = 2u | (slow << 16);
    out = snapshot();
    assert(out.valid & AX_HW_VALID_HBUS);
    if (slow <= 5u)
      assert(out.hbus_slow_hz == (160000000u >> slow));
    else
      assert(!(out.valid & AX_HW_VALID_HBUS_SLOW));
  }
  reset();
  fixture.unstable_clocks = 1;
  out = snapshot();
  assert(out.flags & AX_HW_CLOCKS_UNSTABLE);
  assert(!(out.valid & (AX_HW_VALID_CPU | AX_HW_VALID_HBUS | AX_HW_VALID_XBUS)));
  assert(fixture.hits[CPU] == 6u && fixture.reads < 75u);

  reset();
  ax_u32 tick = 123u;
  assert(ax_hardware_read_microseconds(NULL, &tick) == AX_E_ARGUMENT && tick == 123u);
  assert(ax_hardware_read_microseconds(&missing, &tick) == AX_E_ARGUMENT && tick == 123u);
  assert(ax_hardware_read_microseconds(&bus, NULL) == AX_E_ARGUMENT);
  assert(ax_hardware_read_microseconds(&bus, &tick) == AX_OK && tick == 0xFFFFFFF0u);
  fixture.words[US] = 0x20u;
  ax_u32 after;
  assert(ax_hardware_read_microseconds(&bus, &after) == AX_OK && after - tick == 48u);
  fixture.words[XTAL] = 0x08000000u;
  assert(ax_hardware_read_microseconds(&bus, &tick) == AX_E_UNAVAILABLE && tick == 0xFFFFFFF0u);
  out = snapshot();
  assert(!(out.valid & AX_HW_VALID_MICROSECONDS) && !out.microseconds_hz);
  reset();
  fixture.gate_during_timer = 1;
  assert(ax_hardware_read_microseconds(&bus, &tick) == AX_E_UNAVAILABLE && tick == 0xFFFFFFF0u);

  reset();
  fixture.rollover_once = 1;
  out = snapshot();
  assert(out.rtc_seconds == 123456790u && fixture.hits[SEC] == 4u);
  reset();
  fixture.unstable_seconds = 1;
  out = snapshot();
  assert(out.flags & AX_HW_RTC_SHADOW_UNSTABLE);
  assert(!(out.valid & (AX_HW_VALID_RTC_SECONDS | AX_HW_VALID_RTC_MILLISECONDS)));
  assert(fixture.hits[SEC] == 6u && fixture.reads < 75u);
  const ax_u32 pending[] = {0x00010000u, 0x00000100u, 0x00800000u, 0x00008000u};
  for (unsigned i = 0; i < 4u; ++i) {
    reset();
    fixture.words[STAT] |= pending[i];
    out = snapshot();
    assert(!(out.valid & AX_HW_VALID_RTC_SECONDS));
    if (i < 2u)
      assert(!(out.valid & AX_HW_VALID_RTC_MILLISECONDS));
    else
      assert(out.valid & AX_HW_VALID_RTC_MILLISECONDS);
  }
  for (unsigned i = 0; i < 2u; ++i) {
    reset();
    fixture.words[CTRL] = 0x40000000u << i;
    out = snapshot();
    assert(!(out.valid & (AX_HW_VALID_RTC_SECONDS | AX_HW_VALID_RTC_MILLISECONDS)));
  }
  reset();
  fixture.words[STAT] &= ~0x80000000u;
  out = snapshot();
  assert(!(out.valid & (AX_HW_VALID_RTC_SECONDS | AX_HW_VALID_RTC_MILLISECONDS)));
  reset();
  fixture.words[P0] &= ~0x20u;
  out = snapshot();
  assert(!(out.valid & AX_HW_VALID_RTC_SECONDS) && (out.valid & AX_HW_VALID_RTC_MILLISECONDS));
  fixture.words[P0] &= ~1u;
  out = snapshot();
  assert(out.valid & AX_HW_VALID_RTC_SECONDS);
  assert(!(out.flags & AX_HW_RTC_SOURCE_32K));
  for (unsigned resolution = 0; resolution < 32u; ++resolution) {
    reset();
    fixture.words[P0] = 0x61u | (resolution << 8);
    out = snapshot();
    assert(!!(out.valid & AX_HW_VALID_RTC_MILLISECONDS) ==
           !!(resolution && !(resolution & (resolution - 1u))));
    assert(out.valid & AX_HW_VALID_RTC_SECONDS);
  }
  reset();
  struct {
    struct ax_hardware_snapshot value;
    ax_u32 canary;
  } enlarged;
  enlarged.value.size = sizeof(enlarged);
  enlarged.canary = 0xCAFEBABEu;
  assert(ax_hardware_read_snapshot(&bus, &enlarged.value) == AX_OK);
  assert(enlarged.canary == 0xCAFEBABEu);
  printf("hardware: %u independent rational clock cases; bounded read-only, timer wrap, RTC and "
         "invalid-output gates PASS\n",
         rates);
  return 0;
}
