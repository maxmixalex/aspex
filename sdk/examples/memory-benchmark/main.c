/* SPDX-License-Identifier: MIT. Bounded independent AXF workload. */
#include "aspex_paged.h"
#include "aspex_display.h"
#include "aspex_sdk.h"
#include "aspex_text.h"

struct run_result {
  ax_status workload, cleanup;
  ax_u32 verified_bytes, pin_guard, limit_guard;
  struct axp_stats stats;
};
struct allocation_result {
  ax_u32 largest_tested, first_failed, attempts, recovery;
  ax_status status;
};
static ax_status display_status;
static ax_status present(const struct ax_api* api) {
  display_status = aspex_display_present(api);
  /* The older ordinary display configuration can still refresh periodically.
   * Unavailable is retained for the result screen, never called LCD success. */
  return display_status == AX_E_UNAVAILABLE ? AX_OK : display_status;
}
static void clear(const struct ax_api* api, void* surface) {
  for (ax_i32 y = 0; y < 127; ++y)
    api->line(surface, 0, y, 255, y, 0);
}
static void number(const struct ax_api* api, void* surface, ax_i32 y, const char* label,
                   ax_u32 value) {
  char row[42], digits[10];
  ax_u32 length = 0, count = 0;
  while (*label && length < 30)
    row[length++] = *label++;
  do {
    digits[count++] = (char)('0' + value % 10u);
    value /= 10u;
  } while (value);
  while (count)
    row[length++] = digits[--count];
  row[length] = 0;
  aspex_draw_text(api, surface, 4, y, row, 7);
}
static ax_u8 pattern(ax_u32 offset) {
  return (ax_u8)((offset * 37u) ^ (offset >> 8) ^ (offset >> 16) ^ 0xa5u);
}
static ax_status progress(const struct ax_api* api, void* surface, const char* phase,
                          ax_u32 offset) {
  clear(api, surface);
  aspex_draw_text(api, surface, 4, 4, "MEMORY BENCHMARK", 7);
  aspex_draw_text(api, surface, 4, 24, phase, 7);
  number(api, surface, 42, "BYTES ", offset);
  aspex_draw_text(api, surface, 4, 67, "8 KIB CACHE / 4 KIB PAGES", 7);
  aspex_draw_text(api, surface, 4, 84, "EXPLICIT FILE BACKED WORKLOAD", 7);
  aspex_draw_text(api, surface, 4, 116, "F6 OR ON CANCEL", 7);
  ax_status status = present(api);
  if (status)
    return status;
  ax_u32 key = api->key_wait(0);
  return key == AX_KEY_F6 || key == AX_KEY_ON_C ? AX_E_CANCELLED : AX_OK;
}
static void allocate_trials(const struct ax_api* api, void* surface,
                            struct allocation_result* result) {
  static const ax_u32 sizes[] = {1024,  4096,  8192,  16384,  24576,  32768,
                                 49152, 65536, 98304, 131072, 196608, 262144};
  *result = (struct allocation_result){0};
  if (!api->mem_alloc || !api->mem_free) {
    result->status = AX_E_UNAVAILABLE;
    return;
  }
  for (ax_u32 n = 0; n < sizeof(sizes) / sizeof(sizes[0]); ++n) {
    result->status = progress(api, surface, "ALLOCATION REQUEST BYTES", sizes[n]);
    if (result->status)
      return;
    void* owner = api->mem_alloc(api->context, sizes[n]);
    ++result->attempts;
    if (!owner) {
      result->first_failed = sizes[n];
      break;
    }
    volatile ax_u8* bytes = owner;
    /* Touch both ends of each 1 KiB span while the ordinary allocation lives. */
    for (ax_u32 i = 0; i < sizes[n]; i += 1024) {
      bytes[i] = (ax_u8)(i >> 10);
      bytes[i + 1023] = (ax_u8) ~(i >> 10);
    }
    for (ax_u32 i = 0; i < sizes[n]; i += 1024)
      if (bytes[i] != (ax_u8)(i >> 10) || bytes[i + 1023] != (ax_u8) ~(i >> 10))
        result->status = AX_E_TYPE;
    ax_status released = api->mem_free(api->context, owner);
    if (released)
      result->status = released;
    if (result->status)
      return;
    result->largest_tested = sizes[n];
  }
  void* recovery = api->mem_alloc(api->context, 1024);
  if (recovery) {
    result->status = api->mem_free(api->context, recovery);
    result->recovery = result->status == AX_OK;
  } else {
    result->status = AX_E_RESOURCE;
  }
}
static void show_allocations(const struct ax_api* api, void* surface,
                             const struct allocation_result* result) {
  clear(api, surface);
  aspex_draw_text(api, surface, 4, 3, "BOUNDED ALLOCATION TRIALS", 7);
  number(api, surface, 18, "LARGEST TESTED BYTES ", result->largest_tested);
  number(api, surface, 32, "FIRST FAILED BYTES ", result->first_failed);
  number(api, surface, 46, "ATTEMPTS ", result->attempts);
  number(api, surface, 60, "1 KIB RECOVERY PASS ", result->recovery);
  number(api, surface, 74, "ERROR ", 0u - (ax_u32)result->status);
  aspex_draw_text(api, surface, 4, 89, "NOT TOTAL RAM OR EXACT MAX", 7);
  aspex_draw_text(api, surface, 4, 103, "FAIL 0 = NOT FOUND TO 256 KIB", 7);
  aspex_draw_text(api, surface, 4, 119, "F4 AGAIN F5 MENU      F6 SHELL", 7);
}
static ax_status verify(const struct ax_api* api, void* surface, struct axp_store* store,
                        ax_u32 logical_bytes, struct run_result* result) {
  ax_u8 buffer[512];
  ax_u32 completed;
  for (ax_u32 offset = 0; offset < logical_bytes; offset += sizeof(buffer)) {
    if (!(offset % 32768u)) {
      ax_status status = progress(api, surface, "VERIFY SEQUENTIAL", offset);
      if (status)
        return status;
    }
    ax_status status = axp_read(store, offset, buffer, sizeof(buffer), &completed);
    if (status)
      return status;
    if (completed != sizeof(buffer))
      return AX_E_IO;
    for (ax_u32 i = 0; i < sizeof(buffer); ++i)
      if (buffer[i] != pattern(offset + i))
        return AX_E_TYPE;
    result->verified_bytes += completed;
  }
  /* Read across page boundaries after eviction; cache remains two pages. */
  ax_u32 random = 0x721a1359u;
  for (ax_u32 n = 0; n < 128; ++n) {
    if (!(n % 16u)) {
      ax_status status = progress(api, surface, "VERIFY CROSS PAGE", n * sizeof(buffer));
      if (status)
        return status;
    }
    random = random * 1664525u + 1013904223u;
    ax_u32 page = 1u + random % (logical_bytes / 4096u - 1u);
    ax_u32 offset = page * 4096u - 127u;
    ax_status status = axp_read(store, offset, buffer, sizeof(buffer), &completed);
    if (status)
      return status;
    if (completed != sizeof(buffer))
      return AX_E_IO;
    for (ax_u32 i = 0; i < sizeof(buffer); ++i)
      if (buffer[i] != pattern(offset + i))
        return AX_E_TYPE;
    result->verified_bytes += completed;
  }
  return AX_OK;
}
static ax_status exercise(const struct ax_api* api, void* surface, struct axp_store* store,
                          ax_u32 logical_bytes, struct run_result* result) {
  ax_u8 buffer[512];
  for (ax_u32 offset = 0; offset < logical_bytes; offset += sizeof(buffer)) {
    if (!(offset % 32768u)) {
      ax_status status = progress(api, surface, "WRITE SEQUENTIAL", offset);
      if (status)
        return status;
    }
    for (ax_u32 i = 0; i < sizeof(buffer); ++i)
      buffer[i] = pattern(offset + i);
    ax_u32 completed;
    ax_status status = axp_write(store, offset, buffer, sizeof(buffer), &completed);
    if (status)
      return status;
    if (completed != sizeof(buffer))
      return AX_E_IO;
  }
  ax_status status = axp_flush(store);
  if (status)
    return status;
  status = verify(api, surface, store, logical_bytes, result);
  if (status)
    return status;
  struct axp_view a, b, third;
  status = axp_pin(store, 0, AXP_READ, &a);
  if (status)
    return status;
  status = axp_pin(store, 4096, AXP_READ, &b);
  if (status) {
    axp_unpin(store, &a);
    return status;
  }
  result->pin_guard = axp_pin(store, 8192, AXP_READ, &third) == AX_E_BUSY;
  axp_unpin(store, &a);
  axp_unpin(store, &b);
  if (!result->pin_guard)
    return AX_E_TYPE;
  struct axp_config limited = {sizeof(limited), logical_bytes, 4096, 2, 1};
  struct axp_store* rejected = 0;
  result->limit_guard = axp_create(api, &limited, &rejected) == AX_E_RESOURCE && !rejected;
  if (rejected)
    axp_destroy(&rejected);
  return result->limit_guard ? AX_OK : AX_E_TYPE;
}
static void run(const struct ax_api* api, void* surface, ax_u32 bytes, struct axp_store** owner,
                struct run_result* result) {
  *result = (struct run_result){.stats = {.size = sizeof(result->stats)}};
  struct axp_config config = {sizeof(config), bytes, 4096, 2, 16384};
  result->workload = axp_create(api, &config, owner);
  if (!result->workload) {
    result->workload = exercise(api, surface, *owner, bytes, result);
  }
  if (*owner) {
    axp_get_stats(*owner, &result->stats);
    result->cleanup = axp_destroy(owner);
  }
}
static void show_result(const struct ax_api* api, void* surface, const struct run_result* r,
                        ax_u32 detail) {
  clear(api, surface);
  const char* title = r->workload == AX_E_UNAVAILABLE ? "PAGING SERVICE UNAVAILABLE"
                      : r->workload == AX_E_CANCELLED ? "MEMORY WORKLOAD CANCELLED"
                      : r->workload || r->cleanup     ? "MEMORY WORKLOAD ERROR"
                                                      : "MEMORY WORKLOAD PASS";
  aspex_draw_text(api, surface, 4, 3, title, 7);
  if (!detail) {
    number(api, surface, 17, "LOGICAL BYTES ", r->stats.logical_bytes);
    number(api, surface, 30, "LIBRARY RAM BYTES ", r->stats.allocated_ram_bytes);
    number(api, surface, 43, "CACHE BYTES ", r->stats.cache_bytes);
    number(api, surface, 56, "VERIFIED BYTES ", r->verified_bytes);
    number(api, surface, 69, "PAGE READS ", r->stats.page_reads);
    number(api, surface, 82, "PAGE WRITES ", r->stats.page_writes);
    number(api, surface, 95, "EVICTIONS ", r->stats.evictions);
  } else {
    number(api, surface, 17, "CACHE HITS ", r->stats.hits);
    number(api, surface, 30, "CACHE MISSES ", r->stats.misses);
    number(api, surface, 43, "READ BYTES ", r->stats.read_bytes);
    number(api, surface, 56, "WRITE BYTES ", r->stats.write_bytes);
    number(api, surface, 69, "IO ERRORS ", r->stats.io_errors);
    number(api, surface, 82, "WORKLOAD ERROR ", 0u - (ax_u32)r->workload);
    number(api, surface, 95, "CLEANUP ERROR ", 0u - (ax_u32)r->cleanup);
  }
  number(api, surface, 108, "DISPLAY STATUS ", 0u - (ax_u32)display_status);
  aspex_draw_text(api, surface, 4, 119, "F1 RUN F2 VIEW F3 CLOSE F6 EXIT", 7);
}
int main(void) {
  const struct ax_api* api = aspex_api();
  if (!api || !api->managed_surface || !api->managed_redraw || !api->key_wait)
    return 1;
  void* surface = api->managed_surface(api->context);
  if (!surface)
    return 2;
  struct axp_store* owner = 0;
  struct run_result result = {0};
  struct allocation_result allocation = {0};
  ax_u32 logical = 256u * 1024u, has_result = 0, detail = 0, allocation_screen = 0;
  for (;;) {
    if (allocation_screen) {
      show_allocations(api, surface, &allocation);
    } else if (has_result) {
      show_result(api, surface, &result, detail);
    } else {
      clear(api, surface);
      aspex_draw_text(api, surface, 4, 5, "MEMORY BENCHMARK", 7);
      aspex_draw_text(api, surface, 4, 25, "F1 256 KIB LOGICAL WORKLOAD", 7);
      aspex_draw_text(api, surface, 4, 42, "F2 1 MIB LOGICAL WORKLOAD", 7);
      aspex_draw_text(api, surface, 4, 59, "F4 BOUNDED ALLOCATION TRIALS", 7);
      aspex_draw_text(api, surface, 4, 80, "8 KIB CACHE - TEMPORARY FILE", 7);
      aspex_draw_text(api, surface, 4, 98, "NO PHYSICAL RAM OR TIME CLAIM", 7);
      aspex_draw_text(api, surface, 4, 116, "F6 SHELL", 7);
    }
    if (present(api)) {
      if (owner)
        axp_destroy(&owner);
      api->managed_redraw(api->context);
      return 4;
    }
    for (;;) {
      ax_u32 key = api->key_wait(100);
      if (key == AX_KEY_F6 || key == AX_KEY_ON_C)
        return api->managed_redraw(api->context) == AX_OK ? 0 : 3;
      if (key == AX_KEY_F5 && !owner) {
        has_result = allocation_screen = 0;
        break;
      }
      if (key == AX_KEY_F4 && !owner) {
        allocate_trials(api, surface, &allocation);
        allocation_screen = 1;
        break;
      }
      if (allocation_screen)
        continue;
      if (key == AX_KEY_F3 && owner) {
        result.cleanup = axp_destroy(&owner);
        break;
      }
      if (has_result && key == AX_KEY_F2) {
        detail = !detail;
        break;
      }
      if ((key == AX_KEY_F1 || (!has_result && key == AX_KEY_F2)) && !owner) {
        if (!has_result)
          logical = key == AX_KEY_F2 ? 1024u * 1024u : 256u * 1024u;
        run(api, surface, logical, &owner, &result);
        has_result = 1;
        detail = 0;
        break;
      }
    }
  }
}
